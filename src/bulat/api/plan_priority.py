"""Общие данные плана дня и «Утра» по всему маршруту активного заказа."""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bulat.db.models import Holiday, Order, OrderSection, Section, TimeEntry, WorkTask
from bulat.dispatcher.priority import priority
from bulat.domain import EntryStatus, OrderStatus, TaskStatus
from bulat.services.day_plan import BUSY
from bulat.workcal import WorkCalendar, mask_to_workdays, working_hours


@dataclass
class Route:
    remaining: Decimal = Decimal(0)
    first: Section | None = None


def _routes(session: Session, target: date) -> dict[str, Route]:
    # build_input пропускает нерабочие участки и нулевые остатки. Здесь нужны и те и другие.
    # Как в build_input, принятое задание заменяет отметку только при отсутствии записи табеля.
    active = select(Order.id).where(Order.status == OrderStatus.ACTIVE)
    entries = select(TimeEntry.order_id, TimeEntry.section_id, func.sum(TimeEntry.hours)).where(
        TimeEntry.status != EntryStatus.REJECTED, TimeEntry.order_id.in_(active)
    ).group_by(TimeEntry.order_id, TimeEntry.section_id)
    has_entry = select(TimeEntry.id).where(TimeEntry.task_id == WorkTask.id).exists()
    tasks = select(WorkTask.order_id, WorkTask.section_id, func.sum(WorkTask.norm_hours)).where(
        WorkTask.order_id.in_(active),
        ((WorkTask.task_date == target) & WorkTask.status.in_(BUSY))
        | ((WorkTask.status == TaskStatus.ACCEPTED) & ~has_entry),
    ).group_by(WorkTask.order_id, WorkTask.section_id)
    used = {(oid, sid): hours for oid, sid, hours in session.execute(entries)}
    for oid, sid, hours in session.execute(tasks):
        used[oid, sid] = used.get((oid, sid), 0) + (hours or 0)

    rows = (select(OrderSection, Section).join(Section, Section.id == OrderSection.section_id)
            .where(OrderSection.order_id.in_(active))
            .order_by(OrderSection.position, OrderSection.id))
    routes = {}
    for step, section in session.execute(rows):
        route = routes.setdefault(str(step.order_id), Route())
        if step.completed_at is not None:
            continue
        left = step.norm_hours - used.get((step.order_id, step.section_id), 0)
        if left > 0:
            route.remaining += left
            if route.first is None:
                route.first = section
    return routes


def _hours(section: Section, holidays: frozenset[date], target: date, due: date | None) -> Decimal | None:
    if due is None:
        return None
    calendar = WorkCalendar(mask_to_workdays(section.workdays_mask), holidays)
    return working_hours(calendar, target, due, section.shift_hours)


def add_plan_hours(session: Session, target: date, sections: list[dict]) -> None:
    if not any(section["positions"] for section in sections):
        return
    routes = _routes(session, target)
    holidays = frozenset(session.scalars(select(Holiday.day)))
    by_id = {str(s.id): s for s in session.scalars(select(Section))}
    for section in sections:
        for pos in section["positions"]:
            route = routes.get(pos["order_id"])
            due = date.fromisoformat(pos["ready_by"]) if pos["ready_by"] else None
            available = _hours(by_id[section["section_id"]], holidays, target, due)
            pos["route_remaining_hours"] = f"{route.remaining:.2f}" if route else None
            pos["working_hours"] = f"{available:.2f}" if available is not None else None


def add_order_priorities(session: Session, on: date, orders: list[dict]) -> None:
    routes = _routes(session, on)
    holidays = frozenset(session.scalars(select(Holiday.day)))
    for row in orders:
        if row["status"] != OrderStatus.ACTIVE.value:
            continue
        route = routes.get(row["id"])
        section = route.first if route else None
        due = date.fromisoformat(row["ready_by"]) if row["ready_by"] else None
        available = _hours(section, holidays, on, due) if section else None
        result = priority(route.remaining if route else None, available, due, on)
        row["priority"] = {"zone": result.zone, "reason": result.reason,
                           "section": section.name if section else None}
