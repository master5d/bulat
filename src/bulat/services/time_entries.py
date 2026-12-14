from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from typing import Sequence
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.costing import effective
from bulat.db.models import (
    CostCoefficients,
    Order,
    PayRate,
    PieceRate,
    Section,
    ShopSettings,
    TimeEntry,
    User,
    Worker,
    WorkTask,
)
from bulat.domain import EntrySource, EntryStatus, OrderStatus, PayScheme, UserRole
from bulat.errors import (
    EntryInFuture,
    InvalidEntry,
    InvalidState,
    NoEffectiveRate,
    NotFound,
    OrderClosed,
    OrderNotActive,
    SectionForbidden,
    SelfApprovalForbidden,
    TimeEntryConflict,
    TimeEntryOverlap,
    TimeEntryOrderRequired,
)
from bulat.journal import Actor, acting
from bulat.services.settings import get_shop
from bulat.timeclock import paid_hours, work_date


FUTURE_SLACK = timedelta(minutes=5)
_HOUR_QUANTUM = Decimal("0.01")
_QUANTITY_QUANTUM = Decimal("0.001")


@dataclass(frozen=True)
class StaffScope:
    # Права пользователя на отметки: мастер ограничен своим участком и не утверждает свои; scope=None — системный вызов.
    role: UserRole
    section_id: UUID | None
    worker_id: UUID | None


@dataclass(frozen=True)
class DayApproval:
    approved: int
    skipped_own: int


def _is_master(scope: StaffScope | None) -> bool:
    return scope is not None and scope.role == UserRole.MASTER


def _check_section(scope: StaffScope | None, section_id: UUID) -> None:
    # Мастер проверяется по участку отметки, а не по участку работника: помощник из другого участка законен.
    if _is_master(scope) and section_id != scope.section_id:
        raise SectionForbidden()


@dataclass(frozen=True)
class TimeEntryInput:
    id: UUID
    worker_id: UUID
    order_id: UUID | None
    section_id: UUID
    source: EntrySource
    started_at: datetime | None = None
    ended_at: datetime | None = None
    work_date: date | None = None
    hours: Decimal | None = None
    quantity: Decimal | None = None
    task_id: UUID | None = None


def _rounded(value: Decimal | None, quantum: Decimal) -> Decimal | None:
    if value is None:
        return None
    try:
        return Decimal(value).quantize(quantum, rounding=ROUND_HALF_UP)
    except (InvalidOperation, ValueError, TypeError):
        raise InvalidEntry(code="invalid_amount") from None


def _normalise(data: TimeEntryInput, shop: ShopSettings) -> dict:
    has_start = data.started_at is not None
    has_end = data.ended_at is not None
    if has_start != has_end:
        raise InvalidEntry(code="incomplete_interval")

    hours = _rounded(data.hours, _HOUR_QUANTUM)
    quantity = _rounded(data.quantity, _QUANTITY_QUANTUM)
    if has_start and has_end:
        if data.work_date is not None or data.hours is not None:
            raise InvalidEntry(code="ambiguous_entry")
        # Предел суток — по длине отрезка до вычета перерывов: иначе 24,5 ч с обедом проходят как 23,5.
        if data.ended_at - data.started_at > timedelta(hours=24):
            raise InvalidEntry(code="too_many_hours")
        tz = ZoneInfo(shop.timezone)
        breaks: Sequence[tuple[time, time]] = tuple(
            (time.fromisoformat(start), time.fromisoformat(end))
            for start, end in (shop.unpaid_breaks or [])
        )
        hours = paid_hours(data.started_at, data.ended_at, tz, breaks)
        entry_date = work_date(data.started_at, tz)
    else:
        if data.work_date is None or (hours is None and quantity is None):
            raise InvalidEntry(code="missing_amount")
        entry_date = data.work_date

    if hours is None:
        hours = Decimal("0.00")
    if hours < 0 or (quantity is not None and quantity < 0):
        raise InvalidEntry(code="negative_amount")
    if hours > Decimal("24.00"):
        raise InvalidEntry(code="too_many_hours")
    if hours == 0 and (quantity is None or quantity == 0):
        raise InvalidEntry(code="missing_amount")
    return {
        "id": data.id,
        "worker_id": data.worker_id,
        "order_id": data.order_id,
        "task_id": data.task_id,
        "section_id": data.section_id,
        "source": data.source,
        "started_at": data.started_at,
        "ended_at": data.ended_at,
        "work_date": entry_date,
        "hours": hours,
        "quantity": quantity,
    }


def _same(entry: TimeEntry, values: dict) -> bool:
    for key in ("worker_id", "order_id", "task_id", "section_id", "work_date", "hours", "quantity", "source"):
        if getattr(entry, key) != values[key]:
            return False
    for key in ("started_at", "ended_at"):
        left, right = getattr(entry, key), values[key]
        if left is None or right is None:
            if left is not right:
                return False
        elif left.astimezone(timezone.utc) != right.astimezone(timezone.utc):
            return False
    return True


def lock_worker(s: Session, worker_id: UUID) -> None:
    """Блокировка рабочего до конца транзакции. Порядок везде один: сначала она, потом строка задания."""
    lock_key = int.from_bytes(worker_id.bytes[:8], "big", signed=True)
    s.execute(select(func.pg_advisory_xact_lock(lock_key)))


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def is_master_worker(s: Session, worker_id: UUID) -> bool:
    user = s.scalar(
        select(User.id).where(
            User.worker_id == worker_id,
            User.role == UserRole.MASTER,
            User.active.is_(True),
        ).limit(1)
    )
    return user is not None


def list_day_entries(
    s: Session, *, scope: StaffScope | None, section_id: UUID, work_date: date
) -> list[TimeEntry]:
    _check_section(scope, section_id)
    return list(
        s.scalars(
            select(TimeEntry)
            .where(TimeEntry.section_id == section_id, TimeEntry.work_date == work_date)
            .order_by(TimeEntry.created_at, TimeEntry.id)
        ).all()
    )


def submit_time_entry(
    s: Session,
    actor: Actor,
    data: TimeEntryInput,
    *,
    scope: StaffScope | None = None,
    now: datetime | None = None,
) -> tuple[TimeEntry, bool]:
    # 1. участок мастера (правило плана 3, держит tests/test_time_entries.py::test_master_other_section_forbidden)
    _check_section(scope, data.section_id)
    # 2. нормализация
    shop = get_shop(s)
    values = _normalise(data, shop)
    # 3. повтор UUID
    existing = s.get(TimeEntry, data.id)
    if existing is not None:
        if _same(existing, values):
            return existing, False
        raise TimeEntryConflict()

    task = s.get(WorkTask, data.task_id) if data.task_id is not None else None
    if data.order_id is None and (task is None or task.order_id is not None):
        raise TimeEntryOrderRequired()
    if data.task_id is not None and task is None:
        raise NotFound()
    if task is not None and (task.worker_id, task.section_id, task.order_id) != (
        data.worker_id, data.section_id, data.order_id,
    ):
        raise InvalidEntry(code="invalid_entry", detail={"reason": "task_mismatch"})

    # 4. будущее
    if now is not None:
        cmp_now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
        if values["ended_at"] is not None:
            if values["ended_at"] > cmp_now + FUTURE_SLACK:
                raise EntryInFuture(detail={"now": cmp_now.isoformat()})
        else:
            shop_tz = ZoneInfo(shop.timezone)
            today = work_date(cmp_now, shop_tz)
            if values["work_date"] > today:
                raise EntryInFuture(detail={"now": cmp_now.isoformat()})

    # 5. блокировка и пересечение
    if values["started_at"] is not None and values["ended_at"] is not None:
        lock_worker(s, values["worker_id"])
        overlap = s.scalars(
            select(TimeEntry)
            .where(
                TimeEntry.id != values["id"],
                TimeEntry.worker_id == values["worker_id"],
                TimeEntry.status != EntryStatus.REJECTED,
                TimeEntry.started_at.is_not(None),
                TimeEntry.ended_at.is_not(None),
                TimeEntry.started_at < values["ended_at"],
                TimeEntry.ended_at > values["started_at"],
            )
            .order_by(TimeEntry.started_at, TimeEntry.id)
        ).first()
        if overlap is not None:
            raise TimeEntryOverlap(detail={"entry_id": str(overlap.id)})

    # 6. своя отметка мастера
    worker = _required(s, Worker, values["worker_id"])
    order = _required(s, Order, data.order_id) if data.order_id is not None else None
    section = _required(s, Section, values["section_id"])
    if order is not None:
        if order.status is OrderStatus.CLOSED:
            raise OrderClosed()
        if order.status is OrderStatus.DRAFT:
            raise OrderNotActive()
    rates = s.scalars(select(PayRate).where(PayRate.worker_id == worker.id)).all()
    pay_rate = effective(rates, values["work_date"])
    coefficients = s.scalars(select(CostCoefficients)).all()
    effective(coefficients, values["work_date"])
    if order is not None and pay_rate.scheme is PayScheme.PIECE and values["quantity"] is not None and values["quantity"] > 0:
        piece_rates = s.scalars(select(PieceRate).where(PieceRate.section_id == values["section_id"])).all()
        effective(piece_rates, values["work_date"])

    is_master = is_master_worker(s, values["worker_id"])
    auto_approve = section.auto_approve and not is_master
    entry = TimeEntry(**values, status=EntryStatus.APPROVED if auto_approve else EntryStatus.PENDING)
    if auto_approve:
        entry.approved_at = datetime.now(timezone.utc)

    # 7. вставка
    with acting(s, actor, action="time_entry.submit", reason="auto_approve" if auto_approve else None):
        try:
            with s.begin_nested():
                s.add(entry)
                s.flush()
        except IntegrityError:
            # Параллельный запрос с тем же UUID успел раньше: это повтор, а не новая отметка.
            existing = s.get(TimeEntry, data.id)
            if existing is None:
                raise
            if _same(existing, values):
                return existing, False
            raise TimeEntryConflict() from None
    return entry, True


def approve_day(
    s: Session, actor: Actor, *, scope: StaffScope | None, section_id: UUID, work_date: date
) -> DayApproval:
    _check_section(scope, section_id)
    entries = list(s.scalars(select(TimeEntry).where(
        TimeEntry.section_id == section_id,
        TimeEntry.work_date == work_date,
        TimeEntry.status == EntryStatus.PENDING,
    )).all())
    # Свои отметки мастер не утверждает: они остаются pending до другого утверждающего.
    own = [entry for entry in entries if _is_master(scope) and entry.worker_id == scope.worker_id]
    approved = [entry for entry in entries if not (_is_master(scope) and entry.worker_id == scope.worker_id)]
    approver_id = scope.worker_id if scope else None
    now = datetime.now(timezone.utc)
    with acting(s, actor, action="time_entry.approve"):
        for entry in approved:
            entry.status = EntryStatus.APPROVED
            entry.approved_by = approver_id
            entry.approved_at = now
            s.flush()
    return DayApproval(approved=len(approved), skipped_own=len(own))


def reject_entry(s: Session, actor: Actor, *, scope: StaffScope | None, entry_id: UUID, reason: str) -> TimeEntry:
    entry = _required(s, TimeEntry, entry_id)
    _check_section(scope, entry.section_id)
    if _is_master(scope) and entry.worker_id == scope.worker_id:
        raise SelfApprovalForbidden()
    if entry.status is not EntryStatus.PENDING:
        raise InvalidState(code="entry_not_pending")
    with acting(s, actor, action="time_entry.reject", reason=reason):
        entry.status = EntryStatus.REJECTED
        s.flush()
    return entry
