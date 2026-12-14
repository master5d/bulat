"""Демо-задания рабочим на день: все рабочие статусы, одно без заказа, одно «не могу», одно ждёт приёмки."""

from __future__ import annotations

from datetime import date, datetime, time, timezone
from decimal import Decimal
from uuid import NAMESPACE_URL, UUID, uuid5
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import BlockReason, Order, User, Worker, WorkTask
from bulat.domain import EntrySource, OrderStatus
from bulat.journal import Actor
from bulat.services import work_tasks
from bulat.services.settings import get_shop
from bulat.services.users import scope_of
from bulat.services.work_tasks import TaskInput

# (ключ, финальный статус, с заказом, текст, норма, начало, конец)
_PLAN = (
    ("issued", "issued", True, "Собрать раму по листу 3", "2.00", None, None),
    ("orderless", "issued", False, "Прибрать и разложить заготовки на участке", "1.00", None, None),
    ("started", "started", True, "Прихватить косынки", "3.00", time(8), None),
    ("submitted", "submitted", True, "Зачистить швы секции", "3.00", time(8), time(11)),
    ("accepted", "accepted", True, "Сварить опору", "3.00", time(8), time(11)),
    ("blocked", "blocked", True, "Покрасить короб", "2.00", time(8), time(10)),
    ("returned", "returned", True, "Выставить раму по чертежу", "3.00", time(8), time(11)),
)


def _id(today: date, key: str) -> UUID:
    return uuid5(NAMESPACE_URL, f"bulat-demo-task/{today.isoformat()}/{key}")


def seed_tasks(s: Session, actor: Actor, *, today: date) -> int:
    """Выдаёт демо-задания на `today`; повторный вызов на тот же день ничего не добавляет. Возвращает число новых."""
    if s.get(WorkTask, _id(today, _PLAN[0][0])) is not None:
        return 0
    owner = s.scalars(select(User).where(User.login == "owner")).one()
    order = s.scalars(
        select(Order).where(Order.status == OrderStatus.ACTIVE).order_by(Order.number, Order.id)
    ).first()
    reason = s.scalars(select(BlockReason).where(BlockReason.code == "no_parts")).one()
    workers = list(s.scalars(select(Worker).where(Worker.archived_at.is_(None)).order_by(Worker.personnel_no)))
    if order is None or len(workers) < len(_PLAN):
        return 0

    tz = ZoneInfo(get_shop(s).timezone)

    def at(clock: time) -> datetime:
        return datetime.combine(today, clock, tz).astimezone(timezone.utc)

    now = at(time(18))
    scope = scope_of(owner)
    created = 0
    for worker, (key, final, with_order, text, norm, begin, end) in zip(workers, _PLAN):
        task_id = _id(today, key)
        task, _ = work_tasks.create_task(s, actor, TaskInput(
            task_id, worker.id, worker.section_id, order.id if with_order else None,
            today, text, Decimal(norm),
        ))
        work_tasks.issue_tasks(s, actor, [task.id], owner.id, now)
        created += 1
        if begin is None:
            continue
        work_tasks.start_task(s, actor, task.id, worker_id=worker.id, at=at(begin), now=now)
        entry_id = _id(today, f"{key}/entry")
        if final == "submitted" or final == "accepted" or final == "returned":
            work_tasks.submit_task(s, actor, task.id, worker_id=worker.id, entry_id=entry_id, ended_at=at(end),
                                   quantity=None, source=EntrySource.TABLET, now=now)
        if final == "accepted":
            work_tasks.accept_task(s, actor, task.id, user_id=owner.id, scope=scope, now=now)
        if final == "returned":
            work_tasks.return_task(s, actor, task.id, note="Проверить размеры по чертежу", scope=scope)
        if final == "blocked":
            work_tasks.block_task(s, actor, task.id, worker_id=worker.id, reason_id=reason.id, note=None,
                                  at=at(end), entry_id=entry_id, source=EntrySource.TABLET, now=now)
    s.flush()
    return created


__all__ = ["seed_tasks"]
