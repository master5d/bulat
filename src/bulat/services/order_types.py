from uuid import UUID

from psycopg.errors import UniqueViolation
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.db.models import OrderType
from bulat.errors import BulatError, NotFound, OrderTypeExists
from bulat.journal import Actor, acting
from bulat.services.orders import UNSET


def list_order_types(s: Session, *, include_archived=False) -> list[OrderType]:
    query = select(OrderType).order_by(OrderType.position, OrderType.name).execution_options(populate_existing=True)
    if not include_archived:
        query = query.where(OrderType.archived.is_(False))
    return list(s.scalars(query))


def _lock_catalog(s: Session) -> None:
    # Блокирует также вставку в пустой справочник. Чтение заказов остаётся доступным.
    s.execute(text("LOCK TABLE order_types IN SHARE ROW EXCLUSIVE MODE"))


def _flush_name(s: Session) -> None:
    try:
        s.flush()
    except IntegrityError as exc:
        # Точное совпадение может нарушить любой из двух UNIQUE из миграции справочника.
        if isinstance(exc.orig, UniqueViolation) and exc.orig.diag.constraint_name in {
            "uq_order_types_name",
            "uq_order_types_normalized_name",
        }:
            raise OrderTypeExists() from None
        raise


def _name(name: str, rows: list[OrderType], own_id: UUID | None = None) -> str:
    name = name.strip()
    if not name or len(name) > 255:
        raise BulatError(code="invalid_request")
    folded = name.casefold()
    if any(row.id != own_id and row.name.strip().casefold() == folded for row in rows):
        raise OrderTypeExists()
    return name


def add_order_type(s: Session, actor: Actor, *, name: str) -> OrderType:
    _lock_catalog(s)
    rows = list_order_types(s, include_archived=True)
    row = OrderType(name=_name(name, rows), position=(rows[-1].position if rows else 0) + 1)
    with s.begin_nested(), acting(s, actor, action="order_type.add"):
        s.add(row)
        _flush_name(s)
    return row


def update_order_type(s: Session, actor: Actor, type_id: UUID, *, name=UNSET, position=UNSET) -> OrderType:
    _lock_catalog(s)
    rows = list_order_types(s, include_archived=True)
    row = next((r for r in rows if r.id == type_id), None)
    if row is None:
        raise NotFound()
    if name is not UNSET:
        name = _name(name, rows, type_id)
    if position is not UNSET and position < 1:
        raise BulatError(code="invalid_request")
    with s.begin_nested(), acting(s, actor, action="order_type.rename"):
        if name is not UNSET:
            row.name = name
        if position is not UNSET:
            rows.remove(row)
            rows.insert(min(position - 1, len(rows)), row)
            for index, item in enumerate(rows, 1):
                item.position = index
        _flush_name(s)
    return row


def set_order_type_archived(s: Session, actor: Actor, type_id: UUID, *, archived: bool) -> OrderType:
    _lock_catalog(s)
    row = s.get(OrderType, type_id, populate_existing=True)
    if row is None:
        raise NotFound()
    with acting(s, actor, action="order_type.archive"):
        row.archived = archived
        s.flush()
    return row
