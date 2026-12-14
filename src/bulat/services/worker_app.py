from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from bulat.api.deps import Principal
from bulat.api.serialize import fixed, json_value, money
from bulat.costing import effective
from bulat.db.models import (
    DEFAULT_SHOP_TIMEZONE,
    Order,
    OrderSection,
    PayRate,
    PieceRate,
    Section,
    ShopSettings,
    TimeEntry,
    Worker,
    WorkTask,
)
from bulat.domain import EntryStatus, OrderStatus, PayScheme, TaskStatus, TokenKind
from bulat.errors import NoEffectiveRate, NotFound
from bulat.services.work_tasks import task_payloads
from bulat.timeclock import work_date


def shop_today(s: Session, now: datetime) -> date:
    shop = s.get(ShopSettings, 1)
    tz_str = shop.timezone if shop is not None else DEFAULT_SHOP_TIMEZONE
    tz = ZoneInfo(tz_str)
    cmp_now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    return work_date(cmp_now, tz)


def worker_me(s: Session, principal: Principal, *, now: datetime) -> dict[str, Any]:
    shop = s.get(ShopSettings, 1)
    tz_str = shop.timezone if shop is not None else DEFAULT_SHOP_TIMEZONE
    today = shop_today(s, now)
    sections = s.scalars(select(Section).order_by(Section.position)).all()
    sections_data = [{"id": str(sec.id), "name": sec.name, "position": sec.position} for sec in sections]

    if principal.kind == TokenKind.WORKER:
        w = principal.worker or s.get(Worker, principal.worker_id)
        rates = s.scalars(select(PayRate).where(PayRate.worker_id == w.id)).all()
        try:
            rate = effective(rates, today)
            scheme = rate.scheme.value if hasattr(rate.scheme, "value") else str(rate.scheme)
        except NoEffectiveRate:
            scheme = None
        worker_data = {
            "id": str(w.id),
            "full_name": w.full_name,
            "personnel_no": w.personnel_no,
            "section_id": str(w.section_id),
            "scheme": scheme,
        }
        tablet_data = None
        kind = "worker"
    elif principal.kind == TokenKind.TABLET:
        worker_data = None
        tablet_data = {
            "id": str(principal.token.id),
            "label": principal.token.label,
            "section_id": str(principal.token.section_id),
        }
        kind = "tablet"
    else:
        worker_data = None
        tablet_data = None
        kind = "human"

    return {
        "kind": kind,
        "worker": worker_data,
        "tablet": tablet_data,
        "today": today.isoformat(),
        "timezone": tz_str,
        "sections": sections_data,
    }


def worker_orders(s: Session, *, order_id: UUID | None = None) -> list[dict[str, Any]]:
    if order_id is not None:
        order = s.get(Order, order_id)
        if order is None:
            raise NotFound()
        orders = [order]
    else:
        orders = list(s.scalars(select(Order).where(Order.status == OrderStatus.ACTIVE).order_by(Order.number)).all())

    all_sections = {sec.id: sec for sec in s.scalars(select(Section)).all()}
    result = []
    for ord_obj in orders:
        order_secs = list(
            s.scalars(
                select(OrderSection)
                .where(OrderSection.order_id == ord_obj.id)
                .order_by(OrderSection.position)
            ).all()
        )
        sec_payload = []
        for os in order_secs:
            sec = all_sections.get(os.section_id)
            sec_payload.append({
                "section_id": str(os.section_id),
                "name": sec.name if sec else "",
                "position": os.position,
                "unit": os.unit,
                "planned_quantity": fixed(os.planned_quantity, 3) if os.planned_quantity is not None else None,
                "completed": bool(os.completed_at is not None),
            })
        result.append({
            "id": str(ord_obj.id),
            "number": ord_obj.number,
            "title": ord_obj.title,
            "mass_t": fixed(ord_obj.mass_t, 3) if ord_obj.mass_t is not None else None,
            "status": ord_obj.status.value if hasattr(ord_obj.status, "value") else str(ord_obj.status),
            "sections": sec_payload,
        })
    return result


def worker_summary(s: Session, worker_id: UUID, on: date, *, include_pay: bool) -> dict[str, Any]:
    worker = s.get(Worker, worker_id)
    if worker is None:
        raise NotFound()

    rates = list(s.scalars(select(PayRate).where(PayRate.worker_id == worker_id)).all())
    try:
        cur_rate = effective(rates, on)
        scheme = cur_rate.scheme.value if hasattr(cur_rate.scheme, "value") else str(cur_rate.scheme)
    except NoEffectiveRate:
        scheme = None

    month_start = on.replace(day=1)
    month_entries = list(
        s.scalars(
            select(TimeEntry).where(
                TimeEntry.worker_id == worker_id,
                TimeEntry.work_date >= month_start,
                TimeEntry.work_date <= on,
            )
        ).all()
    )
    day_entries = [e for e in month_entries if e.work_date == on]

    day_hours_approved = sum((e.hours for e in day_entries if e.status == EntryStatus.APPROVED), Decimal("0.00"))
    day_hours_pending = sum((e.hours for e in day_entries if e.status == EntryStatus.PENDING), Decimal("0.00"))
    month_hours_approved = sum((e.hours for e in month_entries if e.status == EntryStatus.APPROVED), Decimal("0.00"))
    month_hours_pending = sum((e.hours for e in month_entries if e.status == EntryStatus.PENDING), Decimal("0.00"))

    if include_pay:
        piece_rates_by_section: dict[UUID, list[PieceRate]] = {}

        def calc_entry_pay(entry: TimeEntry) -> Decimal:
            if entry.order_id is None or not entry.quantity or entry.quantity <= 0:
                return Decimal("0.00")
            try:
                w_rate = effective(rates, entry.work_date)
            except NoEffectiveRate:
                return Decimal("0.00")
            if w_rate.scheme != PayScheme.PIECE:
                return Decimal("0.00")
            if entry.section_id not in piece_rates_by_section:
                piece_rates_by_section[entry.section_id] = list(
                    s.scalars(select(PieceRate).where(PieceRate.section_id == entry.section_id)).all()
                )
            p_rates = piece_rates_by_section[entry.section_id]
            try:
                p_rate = effective(p_rates, entry.work_date)
                return p_rate.rate * entry.quantity
            except NoEffectiveRate:
                return Decimal("0.00")

        day_pay_approved = sum((calc_entry_pay(e) for e in day_entries if e.status == EntryStatus.APPROVED), Decimal("0.00"))
        day_pay_pending = sum((calc_entry_pay(e) for e in day_entries if e.status == EntryStatus.PENDING), Decimal("0.00"))
        month_pay_approved = sum((calc_entry_pay(e) for e in month_entries if e.status == EntryStatus.APPROVED), Decimal("0.00"))
        month_pay_pending = sum((calc_entry_pay(e) for e in month_entries if e.status == EntryStatus.PENDING), Decimal("0.00"))

        day_piece_pay = money(day_pay_approved)
        day_piece_pay_pending = money(day_pay_pending)
        month_piece_pay = money(month_pay_approved)
        month_piece_pay_pending = money(month_pay_pending)
    else:
        day_piece_pay = None
        day_piece_pay_pending = None
        month_piece_pay = None
        month_piece_pay_pending = None

    # Sort day_entries: started_at (empty at end), created_at, id
    def entry_sort_key(e: TimeEntry):
        has_start = 0 if e.started_at is not None else 1
        start_val = e.started_at if e.started_at is not None else datetime.max.replace(tzinfo=timezone.utc)
        created_val = e.created_at if e.created_at is not None else datetime.min.replace(tzinfo=timezone.utc)
        return (has_start, start_val, created_val, e.id)

    day_entries_sorted = sorted(day_entries, key=entry_sort_key)
    order_ids = {e.order_id for e in day_entries_sorted if e.order_id is not None}
    orders_map = {
        o.id: o.number
        for o in s.scalars(select(Order).where(Order.id.in_(order_ids))).all()
    } if order_ids else {}

    formatted_entries = []
    for e in day_entries_sorted:
        formatted_entries.append({
            "id": str(e.id),
            "order_id": json_value(e.order_id),
            "order_number": orders_map.get(e.order_id, ""),
            "section_id": str(e.section_id),
            "started_at": json_value(e.started_at),
            "ended_at": json_value(e.ended_at),
            "work_date": json_value(e.work_date),
            "hours": fixed(e.hours, 2),
            "quantity": fixed(e.quantity, 3) if e.quantity is not None else None,
            "status": e.status.value if hasattr(e.status, "value") else str(e.status),
            "source": e.source.value if hasattr(e.source, "value") else str(e.source),
        })

    return {
        "on": on.isoformat(),
        "scheme": scheme,
        "day": {
            "hours": fixed(day_hours_approved, 2),
            "hours_pending": fixed(day_hours_pending, 2),
            "piece_pay": day_piece_pay,
            "piece_pay_pending": day_piece_pay_pending,
        },
        "month": {
            "hours": fixed(month_hours_approved, 2),
            "hours_pending": fixed(month_hours_pending, 2),
            "piece_pay": month_piece_pay,
            "piece_pay_pending": month_piece_pay_pending,
        },
        "entries": formatted_entries,
    }


def tablet_roster(s: Session, section_id: UUID, *, now: datetime | None = None) -> list[dict[str, Any]]:
    today = shop_today(s, now if now is not None else datetime.now(timezone.utc))
    workers = list(s.scalars(select(Worker).where(Worker.archived_at.is_(None))).all())
    workers.sort(key=lambda w: (w.section_id != section_id, w.personnel_no))

    all_pay_rates = list(s.scalars(select(PayRate)).all())
    result = []
    for w in workers:
        badge_hash = w.credential.badge_hash if w.credential and w.credential.badge_hash else None
        has_pin = bool(w.credential and w.credential.pin_hash is not None)
        rates = [r for r in all_pay_rates if r.worker_id == w.id]
        try:
            cur_rate = effective(rates, today)
            scheme = cur_rate.scheme.value if hasattr(cur_rate.scheme, "value") else str(cur_rate.scheme)
        except NoEffectiveRate:
            scheme = None

        result.append({
            "worker_id": str(w.id),
            "full_name": w.full_name,
            "personnel_no": w.personnel_no,
            "section_id": str(w.section_id),
            "badge_hash": badge_hash,
            "has_pin": has_pin,
            "scheme": scheme,
        })
    return result



def worker_tasks(s: Session, *, worker_id: UUID, on: date, section_id: UUID | None) -> list[dict]:
    visible = (TaskStatus.ISSUED, TaskStatus.STARTED, TaskStatus.SUBMITTED, TaskStatus.RETURNED, TaskStatus.BLOCKED)
    stmt = select(WorkTask).where(
        WorkTask.worker_id == worker_id,
        or_(and_(WorkTask.task_date == on, WorkTask.status.in_(visible)),
            and_(WorkTask.task_date < on, WorkTask.status == TaskStatus.STARTED)),
    )
    if section_id is not None:
        stmt = stmt.where(WorkTask.section_id == section_id)
    tasks = list(s.scalars(stmt.order_by(WorkTask.position, WorkTask.task_date, WorkTask.id)))
    payloads = task_payloads(s, tasks)
    return [payloads[task.id] for task in tasks]
