"""Вход агента для плана дня: остаток нормы по позициям и свободные часы работников (считает сервер)."""

import hashlib
import json
from collections import defaultdict
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import (
    Decision, Holiday, Order, OrderPart, OrderSection, Section, ShopSettings, TimeEntry, Worker, WorkTask,
)
from bulat.domain import DecisionStatus, EntryStatus, OrderStatus, TaskStatus
from bulat.workcal import WorkCalendar, is_working_day, mask_to_workdays

ACTION = "task.plan_day"
BUSY = (TaskStatus.DRAFT, TaskStatus.ISSUED, TaskStatus.STARTED, TaskStatus.BLOCKED, TaskStatus.RETURNED)
DAY_LIMIT = 4
PARTS_LIMIT = 20
ZERO = Decimal(0)


def _q(value: Decimal) -> str:
    return f"{value:.2f}"


def _holidays(s: Session) -> frozenset[date]:
    return frozenset(s.scalars(select(Holiday.day)).all())


def shop_today(s: Session, now: datetime | None = None) -> date:
    now = now or datetime.now(timezone.utc)
    shop = s.get(ShopSettings, 1)
    tz = ZoneInfo(shop.timezone) if shop is not None else timezone.utc
    return now.astimezone(tz).date()


def next_working_date(s: Session, after: date) -> date:
    # Рабочий день цеха: будни и не праздник; маски участков здесь не учитываются.
    cal = WorkCalendar(workdays=frozenset(range(5)), holidays=_holidays(s))
    day = after + timedelta(days=1)
    for _ in range(400):
        if is_working_day(cal, day):
            return day
        day += timedelta(days=1)
    return day


def fingerprint(data: dict) -> str:
    body = {k: v for k, v in data.items() if k not in ("fingerprint", "pending_fingerprint")}
    raw = json.dumps(body, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode()).hexdigest()


def pending_fingerprint(s: Session, target: date) -> str | None:
    prefix = f"day_plan:{target.isoformat()}:"
    rows = s.scalars(
        select(Decision).where(Decision.action == ACTION, Decision.status == DecisionStatus.PENDING)
        .order_by(Decision.created_at.desc())
    ).all()
    for row in rows:
        if row.source_doc and row.source_doc.startswith(prefix):
            return row.source_doc[len(prefix):]
    return None


def worker_load(s: Session, worker_id, target: date) -> tuple[int, Decimal]:
    """Сколько заданий и часов нормы уже занято у работника на дату (те же статусы, что учитывает вход агента)."""
    tasks = s.scalars(select(WorkTask).where(
        WorkTask.worker_id == worker_id, WorkTask.task_date == target, WorkTask.status.in_(BUSY))).all()
    return len(tasks), sum((t.norm_hours or ZERO for t in tasks), ZERO)


def build_input(s: Session, target: date) -> dict:
    holidays = _holidays(s)
    sections = [
        sec for sec in s.scalars(select(Section).order_by(Section.position, Section.name)).all()
        if is_working_day(WorkCalendar(mask_to_workdays(sec.workdays_mask), holidays), target)
    ]
    out: dict = {"date": target.isoformat(), "sections": []}
    if not sections:
        out["fingerprint"] = fingerprint(out)
        return out
    section_ids = [sec.id for sec in sections]

    day_tasks = s.scalars(
        select(WorkTask).where(WorkTask.task_date == target, WorkTask.status.in_(BUSY))
    ).all()
    busy_hours: dict = defaultdict(lambda: ZERO)
    busy_count: dict = defaultdict(int)
    planned: dict = defaultdict(lambda: ZERO)
    for task in day_tasks:
        norm = task.norm_hours or ZERO
        busy_hours[task.worker_id] += norm
        busy_count[task.worker_id] += 1
        planned[(task.order_id, task.section_id)] += norm

    marked: dict = defaultdict(lambda: ZERO)
    for order_id, section_id, hours in s.execute(
        select(TimeEntry.order_id, TimeEntry.section_id, TimeEntry.hours)
        .where(TimeEntry.status != EntryStatus.REJECTED, TimeEntry.order_id.is_not(None))
    ).all():
        marked[(order_id, section_id)] += hours
    with_entries = set(s.scalars(select(TimeEntry.task_id).where(TimeEntry.task_id.is_not(None))).all())
    for task in s.scalars(select(WorkTask).where(
            WorkTask.status == TaskStatus.ACCEPTED, WorkTask.order_id.is_not(None))).all():
        if task.id not in with_entries:
            marked[(task.order_id, task.section_id)] += task.norm_hours or ZERO

    workers: dict = defaultdict(list)
    for w in s.scalars(select(Worker).where(Worker.archived_at.is_(None), Worker.section_id.in_(section_ids))
                       .order_by(Worker.personnel_no)).all():
        workers[w.section_id].append(w)

    rows = s.execute(
        select(OrderSection, Order).join(Order, Order.id == OrderSection.order_id)
        .where(OrderSection.section_id.in_(section_ids), OrderSection.completed_at.is_(None),
               Order.status == OrderStatus.ACTIVE)
    ).all()
    parts_cache: dict = {}

    def parts_of(order_id):
        if order_id not in parts_cache:
            parts_cache[order_id] = [
                {"profile": p.profile, "length_mm": p.length_mm, "quantity": p.quantity,
                 "marks": list(p.marks or [])}
                for p in s.scalars(select(OrderPart).where(OrderPart.order_id == order_id)
                                   .order_by(OrderPart.position).limit(PARTS_LIMIT)).all()
            ]
        return parts_cache[order_id]

    by_section: dict = defaultdict(list)
    for os_, order in rows:
        key = (order.id, os_.section_id)
        remaining = os_.norm_hours - marked[key] - planned[key]
        if remaining <= 0:
            continue
        by_section[os_.section_id].append((order.ready_by is None, order.ready_by or date.max, os_.position, order.number, {
            "order_id": str(order.id), "order_title": order.title,
            "ready_by": order.ready_by.isoformat() if order.ready_by else None,
            "position": os_.position, "remaining_hours": _q(remaining), "parts": parts_of(order.id),
        }))

    for sec in sections:
        people = []
        for w in workers[sec.id]:
            free = max(sec.shift_hours - busy_hours[w.id], ZERO)
            people.append({"worker_id": str(w.id), "free_hours": _q(free),
                           "free_slots": max(DAY_LIMIT - busy_count[w.id], 0)})
        positions = [item[4] for item in sorted(by_section[sec.id], key=lambda i: i[:4])]
        out["sections"].append({"section_id": str(sec.id), "name": sec.name, "shift_hours": _q(sec.shift_hours),
                                "workers": people, "positions": positions})
    out["fingerprint"] = fingerprint(out)
    return out
