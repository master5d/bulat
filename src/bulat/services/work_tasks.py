from dataclasses import asdict, dataclass, replace
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.api.serialize import entity, fixed
from bulat.autonomy.registry import ACTIONS
from bulat.db.models import BlockReason, JournalEntry, Order, Section, TimeEntry, User, Worker, WorkTask
from bulat.domain import EntrySource, EntryStatus, OrderStatus, TaskStatus, UserRole
from bulat.errors import (
    BlockNoteRequired, EntryInFuture, InvalidEntry, InvalidInterval, NotFound, OrderClosed, OrderNotActive,
    RoleForbidden, SectionForbidden, TaskAlreadyStarted, TaskConflict, TaskEndRequired, TaskOwnAcceptance, TimeEntryConflict,
    TaskTransitionInvalid,
)
from bulat.journal import Actor, acting
from bulat.services.settings import get_shop
from bulat.services.time_entries import FUTURE_SLACK, StaffScope, TimeEntryInput, lock_worker, submit_time_entry
from bulat.timeclock import paid_hours


@dataclass(frozen=True)
class TaskInput:
    id: UUID
    worker_id: UUID
    section_id: UUID
    order_id: UUID | None
    task_date: date
    text: str
    norm_hours: Decimal | None


_TRANSITIONS = {
    TaskStatus.DRAFT: {TaskStatus.ISSUED, TaskStatus.CANCELLED},
    TaskStatus.ISSUED: {TaskStatus.STARTED, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
    TaskStatus.STARTED: {TaskStatus.SUBMITTED, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
    TaskStatus.SUBMITTED: {TaskStatus.ACCEPTED, TaskStatus.RETURNED, TaskStatus.CANCELLED},
    TaskStatus.ACCEPTED: set(),
    TaskStatus.BLOCKED: {TaskStatus.ISSUED, TaskStatus.CANCELLED},
    TaskStatus.RETURNED: {TaskStatus.STARTED, TaskStatus.BLOCKED, TaskStatus.CANCELLED},
    TaskStatus.CANCELLED: set(),
}
_EDITABLE = {TaskStatus.DRAFT, TaskStatus.ISSUED}
_TAILS = {TaskStatus.ISSUED, TaskStatus.STARTED, TaskStatus.BLOCKED, TaskStatus.RETURNED}
_TASK_FIELDS = set(TaskInput.__dataclass_fields__) - {"id"}


def _require_status(task: WorkTask, allowed: set[TaskStatus]) -> None:
    if task.status not in allowed:
        raise TaskTransitionInvalid(detail={"status": task.status.value})


def _require_transition(task: WorkTask, target: TaskStatus) -> None:
    _require_status(task, {source for source, targets in _TRANSITIONS.items() if target in targets})


def _check_section(scope: StaffScope | None, section_id: UUID) -> None:
    if scope is not None and scope.role == UserRole.MASTER and section_id != scope.section_id:
        raise SectionForbidden()


def _required(s: Session, model, key):
    row = s.get(model, key)
    if row is None:
        raise NotFound()
    return row


def _locked_task(s: Session, task_id: UUID, scope: StaffScope | None) -> WorkTask:
    # Сначала блокировка рабочего, потом строка задания — тот же порядок, что у submit_time_entry
    # (там блокировка рабочего, затем KEY SHARE на задание при вставке отметки). Иначе возможен взаимный захват.
    for _ in range(3):
        worker_id = s.scalar(select(WorkTask.worker_id).where(WorkTask.id == task_id))
        if worker_id is None:
            raise NotFound()
        lock_worker(s, worker_id)
        task = s.get(WorkTask, task_id, with_for_update=True, populate_existing=True)
        if task is None:
            raise NotFound()
        if task.worker_id == worker_id:
            break
    else:
        raise TaskConflict()
    _check_section(scope, task.section_id)
    return task


def _check_order(s: Session, order_id: UUID | None) -> None:
    if order_id is None:
        return
    order = _required(s, Order, order_id)
    if order.status == OrderStatus.CLOSED:
        raise OrderClosed()
    if order.status == OrderStatus.DRAFT:
        raise OrderNotActive()


def _next_position(s: Session, worker_id: UUID, task_date: date) -> int:
    # Отдельное пространство двух int-ключей: не пересекается с bigint-блокировкой отметок времени.
    s.execute(select(func.pg_advisory_xact_lock(53, func.hashtext(f"{worker_id}:{task_date}"))))
    maximum = s.scalar(select(func.max(WorkTask.position)).where(
        WorkTask.worker_id == worker_id, WorkTask.task_date == task_date,
    ))
    return (maximum if maximum is not None else 0) + 1


def _task_fields(task: WorkTask) -> dict:
    return {key: getattr(task, key) for key in _TASK_FIELDS}


def _create_retry(existing: WorkTask, data: TaskInput, scope: StaffScope | None) -> tuple[WorkTask, bool]:
    _check_section(scope, existing.section_id)
    if any(getattr(existing, field) != getattr(data, field) for field in _TASK_FIELDS):
        raise TaskConflict()
    return existing, False


def create_task(s: Session, actor: Actor, data: TaskInput, *, scope: StaffScope | None = None) -> tuple[WorkTask, bool]:
    _check_section(scope, data.section_id)
    existing = s.get(WorkTask, data.id)
    if existing is not None:
        return _create_retry(existing, data, scope)
    _required(s, Worker, data.worker_id)
    _required(s, Section, data.section_id)
    _check_order(s, data.order_id)
    task = WorkTask(**asdict(data), status=TaskStatus.DRAFT, position=_next_position(s, data.worker_id, data.task_date))
    try:
        with acting(s, actor, action="task.create"), s.begin_nested():
            s.add(task)
            s.flush()
    except IntegrityError:
        existing = s.get(WorkTask, data.id)
        if existing is None:
            raise
        return _create_retry(existing, data, scope)
    return task, True


def update_task(s: Session, actor: Actor, task_id: UUID, changes: dict, *, scope: StaffScope | None = None) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _require_status(task, _EDITABLE)
    if changes.keys() - (_TASK_FIELDS | {"position"}):
        raise InvalidEntry(code="invalid_request")
    data = _task_fields(task) | changes
    _check_section(scope, data["section_id"])
    _required(s, Worker, data["worker_id"])
    _required(s, Section, data["section_id"])
    _check_order(s, data["order_id"])
    if "position" not in changes and (task.worker_id, task.task_date) != (data["worker_id"], data["task_date"]):
        changes = changes | {"position": _next_position(s, data["worker_id"], data["task_date"])}
    with acting(s, actor, action="task.update"):
        for key, value in changes.items():
            setattr(task, key, value)
        s.flush()
    return task


def issue_tasks(s: Session, actor: Actor, task_ids: list[UUID], user_id: UUID, now: datetime, *,
                scope: StaffScope | None = None) -> list[WorkTask]:
    ids = list(dict.fromkeys(task_ids))
    # Берём строки в едином порядке; ответ остаётся в порядке запроса.
    locked = {task_id: _locked_task(s, task_id, scope) for task_id in sorted(ids)}
    tasks = [locked[task_id] for task_id in ids]
    for task in tasks:
        _require_status(task, {TaskStatus.DRAFT})
        _require_transition(task, TaskStatus.ISSUED)
        _check_order(s, task.order_id)
    with acting(s, actor, action="task.issue"), s.begin_nested():
        for task in tasks:
            task.status = TaskStatus.ISSUED
            task.issued_by = user_id
            task.issued_at = now
        s.flush()
    return tasks


def unblock_task(s: Session, actor: Actor, task_id: UUID, *, scope: StaffScope | None = None) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _require_status(task, {TaskStatus.BLOCKED})
    _require_transition(task, TaskStatus.ISSUED)
    _check_order(s, task.order_id)
    with acting(s, actor, action="task.unblock"):
        task.status = TaskStatus.ISSUED
        s.flush()
    return task


def _close_interval(s: Session, actor: Actor, task: WorkTask, ended_at: datetime | None,
                    entry_id: UUID | None, *, source: EntrySource, now: datetime, scope: StaffScope | None = None,
                    quantity: Decimal | None = None) -> None:
    if task.status != TaskStatus.STARTED:
        return
    if ended_at is None or entry_id is None or task.started_at is None:
        raise TaskEndRequired()
    end = _utc(ended_at)
    if end - _utc(task.started_at) > timedelta(days=1):
        raise InvalidEntry(code="too_many_hours")
    _check_future(end, now)
    if quantity is not None and quantity < 0:
        raise InvalidEntry(code="negative_amount")
    shop = get_shop(s)
    breaks = [(time.fromisoformat(start), time.fromisoformat(stop)) for start, stop in (shop.unpaid_breaks or [])]
    if paid_hours(task.started_at, end, ZoneInfo(shop.timezone), breaks) == 0:
        return
    data = TimeEntryInput(entry_id, task.worker_id, task.order_id, task.section_id, source,
                          started_at=task.started_at, ended_at=end, task_id=task.id, quantity=quantity)
    submit_time_entry(s, actor, data, scope=scope, now=now)


def _utc(at: datetime) -> datetime:
    if at.utcoffset() is None:
        raise InvalidInterval()
    return at.astimezone(timezone.utc)


def _check_future(at: datetime, now: datetime) -> None:
    cmp_now = now if now.tzinfo is not None else now.replace(tzinfo=timezone.utc)
    if at > cmp_now + FUTURE_SLACK:
        raise EntryInFuture(detail={"now": cmp_now.isoformat()})


def _locked_worker_task(s: Session, task_id: UUID, worker_id: UUID, section_id: UUID | None = None) -> WorkTask:
    # section_id — участок планшета: проверяется здесь, уже под блокировкой рабочего и строки задания.
    task = _locked_task(s, task_id, None)
    if task.worker_id != worker_id:
        raise RoleForbidden()
    if section_id is not None and task.section_id != section_id:
        raise SectionForbidden()
    return task


def start_task(s: Session, actor: Actor, task_id: UUID, *, worker_id: UUID, at: datetime,
               now: datetime, section_id: UUID | None = None) -> tuple[WorkTask, bool]:
    task = _locked_worker_task(s, task_id, worker_id, section_id)
    at = _utc(at)
    if task.status == TaskStatus.STARTED:
        if task.started_at == at:
            return task, False
        raise TaskAlreadyStarted(detail={"task_id": str(task.id)})
    _require_transition(task, TaskStatus.STARTED)
    _check_order(s, task.order_id)
    _check_future(at, now)
    # Блокировку рабочего уже взял _locked_task: два одновременных «Начал» одного рабочего идут по очереди.
    started = s.scalar(select(WorkTask.id).where(
        WorkTask.worker_id == worker_id, WorkTask.status == TaskStatus.STARTED,
    ).order_by(WorkTask.id).limit(1))
    if started is not None:
        raise TaskAlreadyStarted(detail={"task_id": str(started)})
    with acting(s, actor, action="task.start"):
        task.started_at = at
        task.status = TaskStatus.STARTED
        s.flush()
    return task, True


def _entry_key(entry_id: UUID | None) -> str | None:
    # Ключ запроса хранится в журнале даже у отрезка с нулём оплачиваемых часов.
    return f"entry_id:{entry_id}" if entry_id is not None else None


def _same_entry_key(s: Session, task: WorkTask, action: str, entry_id: UUID | None) -> bool:
    event = s.scalar(select(JournalEntry).where(
        JournalEntry.entity == WorkTask.__tablename__, JournalEntry.entity_id == str(task.id),
        JournalEntry.action == action,
    ).order_by(JournalEntry.id.desc()).limit(1))
    return event is not None and event.source_doc == _entry_key(entry_id)


def submit_task(s: Session, actor: Actor, task_id: UUID, *, worker_id: UUID, entry_id: UUID,
                ended_at: datetime, quantity: Decimal | None, source: EntrySource,
                now: datetime, section_id: UUID | None = None) -> tuple[WorkTask, bool]:
    task = _locked_worker_task(s, task_id, worker_id, section_id)
    end = _utc(ended_at)
    if (task.status == TaskStatus.SUBMITTED and task.submitted_at == end
            and _same_entry_key(s, task, "task.submit", entry_id)):
        saved = s.get(TimeEntry, entry_id)
        if saved is not None and quantity is not None and saved.quantity is not None and saved.quantity != quantity:
            raise TimeEntryConflict()
        return task, False
    _require_transition(task, TaskStatus.SUBMITTED)
    with s.begin_nested():
        _close_interval(s, actor, task, end, entry_id, source=source, now=now, quantity=quantity)
        with acting(s, actor, action="task.submit", source_doc=_entry_key(entry_id)):
            task.submitted_at = end
            task.status = TaskStatus.SUBMITTED
            s.flush()
    return task, True


def block_task(s: Session, actor: Actor, task_id: UUID, *, worker_id: UUID, reason_id: UUID, note: str | None,
               at: datetime, entry_id: UUID | None, source: EntrySource, now: datetime,
               section_id: UUID | None = None) -> tuple[WorkTask, bool]:
    task = _locked_worker_task(s, task_id, worker_id, section_id)
    at = _utc(at)
    note = (note or "").strip() or None
    if (task.status == TaskStatus.BLOCKED and task.blocked_at == at and task.blocked_reason_id == reason_id
            and task.blocked_note == note and _same_entry_key(s, task, "task.block", entry_id)):
        return task, False
    _require_transition(task, TaskStatus.BLOCKED)
    _check_future(at, now)
    reason = s.get(BlockReason, reason_id)
    if reason is None or not reason.active:
        raise InvalidEntry(detail={"reason_id": str(reason_id)})
    if reason.requires_note and note is None:
        raise BlockNoteRequired()
    if note is not None and len(note) > 1000:
        raise InvalidEntry(code="invalid_request")
    with s.begin_nested():
        _close_interval(s, actor, task, at, entry_id, source=source, now=now)
        with acting(s, actor, action="task.block", source_doc=_entry_key(entry_id)):
            task.blocked_reason_id = reason_id
            task.blocked_note = note
            task.blocked_at = at
            task.status = TaskStatus.BLOCKED
            s.flush()
    return task, True


def _check_acceptance(task: WorkTask, scope: StaffScope | None) -> None:
    if scope is not None and scope.role == UserRole.MASTER and task.worker_id == scope.worker_id:
        raise TaskOwnAcceptance()


def accept_task(s: Session, actor: Actor, task_id: UUID, *, user_id: UUID, scope: StaffScope | None,
                now: datetime) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _check_acceptance(task, scope)
    _require_transition(task, TaskStatus.ACCEPTED)
    with s.begin_nested():
        entries = list(s.scalars(select(TimeEntry).where(
            TimeEntry.task_id == task.id, TimeEntry.status == EntryStatus.PENDING,
        ).order_by(TimeEntry.id).with_for_update().execution_options(populate_existing=True)))
        # Отметки утверждает только тот, кто вправе их утверждать; у остальных они ждут мастера или владельца.
        may_approve = scope is None or scope.role in ACTIONS["time_entry.approve"].roles
        with acting(s, actor, action="time_entry.approve"):
            for entry in entries if may_approve else []:
                if scope is not None and scope.role == UserRole.MASTER and entry.worker_id == scope.worker_id:
                    continue  # свои отметки мастер не утверждает, как и в approve_day
                entry.status = EntryStatus.APPROVED
                entry.approved_by = scope.worker_id if scope is not None else None
                entry.approved_at = now
            s.flush()
        with acting(s, actor, action="task.accept"):
            task.status = TaskStatus.ACCEPTED
            task.accepted_by = user_id
            task.accepted_at = now
            s.flush()
    return task


def return_task(s: Session, actor: Actor, task_id: UUID, *, note: str, scope: StaffScope | None) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _check_acceptance(task, scope)
    _require_transition(task, TaskStatus.RETURNED)
    note = note.strip()
    if not 1 <= len(note) <= 1000:
        raise InvalidEntry(code="invalid_request")
    with acting(s, actor, action="task.return"):
        task.return_note = note
        task.status = TaskStatus.RETURNED
        s.flush()
    return task


def cancel_task(s: Session, actor: Actor, task_id: UUID, ended_at: datetime | None, entry_id: UUID | None, *,
                scope: StaffScope | None = None) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _require_transition(task, TaskStatus.CANCELLED)
    with s.begin_nested():
        _close_interval(s, actor, task, ended_at, entry_id, source=EntrySource.MASTER,
                        now=datetime.now(timezone.utc), scope=scope)
        with acting(s, actor, action="task.cancel"):
            task.status = TaskStatus.CANCELLED
            s.flush()
    return task


def carry_task(s: Session, actor: Actor, task_id: UUID, new_id: UUID, task_date: date, ended_at: datetime | None,
               entry_id: UUID | None, *, scope: StaffScope | None = None) -> WorkTask:
    task = _locked_task(s, task_id, scope)
    _require_status(task, _TAILS)
    _require_transition(task, TaskStatus.CANCELLED)
    existing = s.get(WorkTask, new_id)
    if existing is not None:
        _check_section(scope, existing.section_id)
        raise TaskConflict()
    _check_order(s, task.order_id)
    at = datetime.now(timezone.utc)
    user_id = s.scalar(select(User.id).where(User.login == actor.name)) if actor.kind == "human" else None
    data = replace(TaskInput(id=new_id, **_task_fields(task)), task_date=task_date)
    new = WorkTask(**asdict(data), position=_next_position(s, data.worker_id, task_date),
                   carried_from=task.id, status=TaskStatus.ISSUED, issued_at=at, issued_by=user_id)
    try:
        with s.begin_nested():
            _close_interval(s, actor, task, ended_at, entry_id, source=EntrySource.MASTER, now=at, scope=scope)
            with acting(s, actor, action="task.carry"):
                task.status = TaskStatus.CANCELLED
                s.add(new)
                s.flush()
    except IntegrityError:
        existing = s.get(WorkTask, new_id)
        if existing is None:
            raise
        _check_section(scope, existing.section_id)
        raise TaskConflict() from None
    return new


def _list(s: Session, scope: StaffScope | None, section_id: UUID | None, *conditions) -> list[WorkTask]:
    if section_id is not None:
        _check_section(scope, section_id)
    stmt = select(WorkTask).where(*conditions)
    if scope is not None and scope.role == UserRole.MASTER:
        section_id = scope.section_id
        # У мастера без привязки нет доступных участков.
        stmt = stmt.where(WorkTask.section_id == section_id)
    elif section_id is not None:
        stmt = stmt.where(WorkTask.section_id == section_id)
    return list(s.scalars(stmt.order_by(WorkTask.task_date, WorkTask.worker_id, WorkTask.position, WorkTask.id)))


def list_tasks(s: Session, *, scope: StaffScope | None, task_date: date, section_id: UUID | None) -> list[WorkTask]:
    return _list(s, scope, section_id, WorkTask.task_date == task_date)


def list_tails(s: Session, *, scope: StaffScope | None, before: date, section_id: UUID | None) -> list[WorkTask]:
    return _list(s, scope, section_id, WorkTask.task_date < before, WorkTask.status.in_(_TAILS))


def list_awaiting(s: Session, *, scope: StaffScope | None, section_id: UUID | None) -> list[WorkTask]:
    return _list(s, scope, section_id, WorkTask.status == TaskStatus.SUBMITTED)


def list_reasons(s: Session, *, active_only: bool) -> list[BlockReason]:
    stmt = select(BlockReason).order_by(BlockReason.position, BlockReason.id)
    if active_only:
        stmt = stmt.where(BlockReason.active.is_(True))
    return list(s.scalars(stmt))


def create_reason(s: Session, actor: Actor, code: str, name: str, requires_note: bool, *,
                  scope: StaffScope | None = None) -> BlockReason:
    _check_reason_scope(scope)
    s.execute(select(func.pg_advisory_xact_lock(53, 0)))
    maximum = s.scalar(select(func.max(BlockReason.position)))
    with acting(s, actor, action="block_reason.create"):
        reason = BlockReason(code=code, name=name, requires_note=requires_note,
                             position=(maximum if maximum is not None else 0) + 1)
        s.add(reason)
        s.flush()
    return reason


def _check_reason_scope(scope: StaffScope | None) -> None:
    if scope is not None and scope.role != UserRole.OWNER:
        raise RoleForbidden()


def update_reason(s: Session, actor: Actor, reason_id: UUID, changes: dict, *,
                  scope: StaffScope | None = None) -> BlockReason:
    _check_reason_scope(scope)
    reason = _required(s, BlockReason, reason_id)
    if changes.keys() - {"name", "position", "active", "requires_note"}:
        raise InvalidEntry(code="invalid_request")
    with acting(s, actor, action="block_reason.update"):
        for key, value in changes.items():
            setattr(reason, key, value)
        s.flush()
    return reason


def task_payloads(s: Session, tasks: list[WorkTask]) -> dict[UUID, dict]:
    ids = list({task.id for task in tasks})
    if not ids:
        return {}
    hours = (select(TimeEntry.task_id, func.sum(TimeEntry.hours).label("total"))
             .where(TimeEntry.task_id.in_(ids), TimeEntry.status != EntryStatus.REJECTED)
             .group_by(TimeEntry.task_id).subquery())
    stmt = (select(WorkTask.id, Worker.full_name, Order.number, Section.name, BlockReason.name, hours.c.total)
            .join(Worker, Worker.id == WorkTask.worker_id)
            .join(Section, Section.id == WorkTask.section_id)
            .outerjoin(Order, Order.id == WorkTask.order_id)
            .outerjoin(BlockReason, BlockReason.id == WorkTask.blocked_reason_id)
            .outerjoin(hours, hours.c.task_id == WorkTask.id)
            .where(WorkTask.id.in_(ids)))
    extras = {
        task_id: dict(worker_name=worker_name, order_number=order_number, section_name=section_name,
                      blocked_reason_name=reason_name, hours=fixed(total or Decimal(0), 2))
        for task_id, worker_name, order_number, section_name, reason_name, total in s.execute(stmt)
    }
    return {task.id: entity(task) | extras[task.id] for task in tasks}
