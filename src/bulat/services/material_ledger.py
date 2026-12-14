"""Сервисные операции учёта материала по заказу и журнала движений (план 51)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import Integer, func, literal_column, null, select, union_all
from sqlalchemy.orm import Session

from bulat.api.serialize import fixed
from bulat.db.models import Order, OrderMaterialLine, OrderMaterialMovement
from bulat.domain import MaterialSource, MaterialUnit, MetalMode, MovementKind, OrderStatus
from bulat.errors import (
    BulatError,
    MaterialLineHasMovements,
    MaterialQtyInvalid,
    MaterialReturnExceedsOnHand,
    MaterialUnitLocked,
    MaterialUseExceedsOnHand,
    NotFound,
    OrderClosed,
)
from bulat.journal import Actor, acting
from bulat.services.orders import order_inquiry

QUANTUM = Decimal("0.001")
ZERO = Decimal("0.000")
MAX_QTY = Decimal("99999999999.999")

_UPDATABLE_KEYS = frozenset({"material_name", "need", "source", "note", "unit"})
_MOVEMENT_ACTIONS = {
    MovementKind.ISSUE: "material.issue",
    MovementKind.USE: "material.use",
    MovementKind.RETURN: "material.return",
}


@dataclass(frozen=True)
class LineTotals:
    issued: Decimal
    used: Decimal
    returned: Decimal
    on_hand: Decimal
    missing: Decimal


def q3(value: Decimal) -> Decimal:
    return value.quantize(QUANTUM)


def check_qty(value: Decimal, *, allow_zero: bool = False) -> Decimal:
    if isinstance(value, bool) or not isinstance(value, Decimal) or not value.is_finite():
        raise MaterialQtyInvalid()
    if value < 0 or (not allow_zero and value == 0) or value > MAX_QTY:
        raise MaterialQtyInvalid()
    exp = value.as_tuple().exponent
    if not isinstance(exp, int) or exp < -3:
        raise MaterialQtyInvalid()
    return q3(value)


def _clean_name(value: str) -> str:
    if not isinstance(value, str):
        raise BulatError(detail={"field": "material_name"}, code="invalid_request")
    cleaned = value.strip()
    if not cleaned or len(cleaned) > 255:
        raise BulatError(detail={"field": "material_name"}, code="invalid_request")
    return cleaned


def _clean_note(value: str | None) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise BulatError(detail={"field": "note"}, code="invalid_request")
    cleaned = value.strip()
    return cleaned or None


def _require_order(s: Session, order_id: UUID, *, for_update: bool = False) -> Order:
    if for_update:
        order = s.scalar(
            select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
        )
    else:
        order = s.get(Order, order_id)
    if order is None:
        raise NotFound()
    return order


def _require_line_locked(s: Session, line_id: UUID) -> OrderMaterialLine:
    line = s.scalar(
        select(OrderMaterialLine)
        .where(OrderMaterialLine.id == line_id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if line is None:
        raise NotFound()
    return line


def _lock_order_and_line(s: Session, line_id: UUID) -> tuple[Order, OrderMaterialLine]:
    # Единый порядок блокировок (сначала заказ, потом строка) сериализует операции с закрытием заказа без взаимоблокировок.
    order_id = s.scalar(select(OrderMaterialLine.order_id).where(OrderMaterialLine.id == line_id))
    if order_id is None:
        raise NotFound()
    order = _require_order(s, order_id, for_update=True)
    line = _require_line_locked(s, line_id)
    return order, line


def _has_movements(s: Session, line_id: UUID) -> bool:
    return (
        s.scalar(select(OrderMaterialMovement.id).where(OrderMaterialMovement.line_id == line_id).limit(1))
        is not None
    )


def _totals_from_sums(need: Decimal, sums: dict[MovementKind, Decimal]) -> LineTotals:
    issued = q3(sums.get(MovementKind.ISSUE, ZERO))
    used = q3(sums.get(MovementKind.USE, ZERO))
    returned = q3(sums.get(MovementKind.RETURN, ZERO))
    on_hand = q3(issued - used - returned)
    missing = q3(max(ZERO, q3(need) - issued + returned))
    return LineTotals(issued=issued, used=used, returned=returned, on_hand=on_hand, missing=missing)


def _totals_from_movements(need: Decimal, movements: list[OrderMaterialMovement]) -> LineTotals:
    sums: dict[MovementKind, Decimal] = {}
    for movement in movements:
        sums[movement.kind] = sums.get(movement.kind, ZERO) + movement.qty
    return _totals_from_sums(need, sums)


def _line_totals_row(s: Session, line: OrderMaterialLine) -> LineTotals:
    rows = s.execute(
        select(OrderMaterialMovement.kind, func.coalesce(func.sum(OrderMaterialMovement.qty), 0))
        .where(OrderMaterialMovement.line_id == line.id)
        .group_by(OrderMaterialMovement.kind)
    ).all()
    sums = {MovementKind(kind): Decimal(total) for kind, total in rows}
    return _totals_from_sums(line.need, sums)


def _source_for_order(s: Session, order_id: UUID) -> MaterialSource:
    inquiry = order_inquiry(s, order_id)
    if inquiry is not None and inquiry.metal_mode is MetalMode.CUSTOMER:
        return MaterialSource.CLIENT
    return MaterialSource.STOCK


def default_source(s: Session, order_id: UUID) -> MaterialSource:
    """Источник материала по умолчанию: из заявки с metal_mode=customer -> client, иначе stock."""
    _require_order(s, order_id)
    return _source_for_order(s, order_id)


def list_lines(s: Session, order_id: UUID) -> list[OrderMaterialLine]:
    """Строки материала заказа в порядке position без итогов и движений."""
    _require_order(s, order_id)
    return list(
        s.scalars(
            select(OrderMaterialLine)
            .where(OrderMaterialLine.order_id == order_id)
            .order_by(OrderMaterialLine.position.asc(), OrderMaterialLine.id.asc())
        ).all()
    )


def add_line(
    s: Session,
    actor: Actor,
    order_id: UUID,
    *,
    material_name: str,
    unit: MaterialUnit,
    need: Decimal,
    source: MaterialSource | None = None,
    note: str | None = None,
    allow_closed: bool = False,
) -> OrderMaterialLine:
    order = _require_order(s, order_id, for_update=True)
    if not allow_closed and order.status is OrderStatus.CLOSED:
        raise OrderClosed()
    clean_name = _clean_name(material_name)
    clean_need = check_qty(need, allow_zero=True)
    resolved_unit = MaterialUnit(unit)
    resolved_source = _source_for_order(s, order_id) if source is None else MaterialSource(source)
    clean_note = _clean_note(note)

    max_pos = s.scalar(
        select(func.coalesce(func.max(OrderMaterialLine.position), 0)).where(OrderMaterialLine.order_id == order_id)
    )
    line = OrderMaterialLine(
        order_id=order_id,
        position=int(max_pos or 0) + 1,
        material_name=clean_name,
        unit=resolved_unit,
        source=resolved_source,
        need=clean_need,
        note=clean_note,
    )
    with acting(s, actor, action="material_line.add"):
        s.add(line)
        s.flush()
    return line


def update_line(
    s: Session,
    actor: Actor,
    line_id: UUID,
    changes: dict[str, Any],
    *,
    allow_closed: bool = False,
) -> OrderMaterialLine:
    unknown = set(changes) - _UPDATABLE_KEYS
    if unknown:
        raise BulatError(detail={"fields": sorted(unknown)}, code="invalid_request")
    order, line = _lock_order_and_line(s, line_id)
    if not allow_closed and order.status is OrderStatus.CLOSED:
        raise OrderClosed()

    updates: dict[str, Any] = {}
    if "material_name" in changes:
        updates["material_name"] = _clean_name(changes["material_name"])
    if "need" in changes:
        updates["need"] = check_qty(changes["need"], allow_zero=True)
    if "source" in changes:
        if changes["source"] is None:
            raise BulatError(detail={"field": "source"}, code="invalid_request")
        updates["source"] = MaterialSource(changes["source"])
    if "unit" in changes:
        if changes["unit"] is None:
            raise BulatError(detail={"field": "unit"}, code="invalid_request")
        new_unit = MaterialUnit(changes["unit"])
        if new_unit != line.unit and _has_movements(s, line.id):
            raise MaterialUnitLocked()
        updates["unit"] = new_unit
    if "note" in changes:
        updates["note"] = _clean_note(changes["note"])

    if updates:
        with acting(s, actor, action="material_line.update"):
            for key, value in updates.items():
                setattr(line, key, value)
            s.flush()
    return line


def remove_line(s: Session, actor: Actor, line_id: UUID, *, allow_closed: bool = False) -> None:
    order, line = _lock_order_and_line(s, line_id)
    if not allow_closed and order.status is OrderStatus.CLOSED:
        raise OrderClosed()
    if _has_movements(s, line.id):
        raise MaterialLineHasMovements()
    with acting(s, actor, action="material_line.remove"):
        s.delete(line)
        s.flush()


def record_movement(
    s: Session,
    actor: Actor,
    line_id: UUID,
    *,
    kind: MovementKind,
    qty: Decimal,
    moved_on: date,
    note: str | None = None,
    allow_closed: bool = False,
) -> OrderMaterialMovement:
    resolved_kind = MovementKind(kind)
    clean_qty = check_qty(qty, allow_zero=False)
    clean_note = _clean_note(note)

    order, line = _lock_order_and_line(s, line_id)
    if not allow_closed and order.status is OrderStatus.CLOSED and resolved_kind is not MovementKind.RETURN:
        raise OrderClosed()

    if resolved_kind in (MovementKind.USE, MovementKind.RETURN):
        totals = _line_totals_row(s, line)
        if clean_qty > totals.on_hand:
            detail = {"on_hand": fixed(totals.on_hand, 3), "requested": fixed(clean_qty, 3)}
            if resolved_kind is MovementKind.USE:
                raise MaterialUseExceedsOnHand(detail=detail)
            raise MaterialReturnExceedsOnHand(detail=detail)

    movement = OrderMaterialMovement(
        line_id=line.id,
        kind=resolved_kind,
        qty=clean_qty,
        moved_on=moved_on,
        note=clean_note,
        created_at=datetime.now(timezone.utc),
    )
    with acting(s, actor, action=_MOVEMENT_ACTIONS[resolved_kind]):
        s.add(movement)
        s.flush()
    return movement


def line_totals(s: Session, line_id: UUID) -> LineTotals:
    line = s.get(OrderMaterialLine, line_id)
    if line is None:
        raise NotFound()
    return _line_totals_row(s, line)


def order_material(
    s: Session, order_id: UUID,
) -> list[tuple[OrderMaterialLine, LineTotals, list[OrderMaterialMovement]]]:
    _require_order(s, order_id)
    # Один SQL-оператор (UNION ALL) читает строки и движения в общем снимке PostgreSQL без дублей полей,
    # без списка UUID в IN (...) и с сохранением SQL-порядка движений (moved_on, created_at, id).
    line_cols = list(OrderMaterialLine.__table__.columns)
    mov_cols = list(OrderMaterialMovement.__table__.columns)
    lines_cte = select(*line_cols).where(OrderMaterialLine.order_id == order_id).cte("order_lines")
    line_select = select(
        literal_column("0", Integer).label("row_kind"),
        *(lines_cte.c[c.name].label(f"order_material_lines_{c.name}") for c in line_cols),
        *(null().cast(c.type).label(f"order_material_movements_{c.name}") for c in mov_cols),
    )
    mov_select = (
        select(
            literal_column("1", Integer).label("row_kind"),
            *(null().cast(c.type).label(f"order_material_lines_{c.name}") for c in line_cols),
            *(c.label(f"order_material_movements_{c.name}") for c in mov_cols),
        )
        .select_from(OrderMaterialMovement)
        .join(lines_cte, OrderMaterialMovement.line_id == lines_cte.c.id)
    )
    ledger_rows = union_all(line_select, mov_select).alias("ledger_rows")
    ordered_stmt = select(
        *(ledger_rows.c[f"order_material_lines_{c.name}"] for c in line_cols),
        *(ledger_rows.c[f"order_material_movements_{c.name}"] for c in mov_cols),
    ).order_by(
        ledger_rows.c.row_kind.asc(),
        ledger_rows.c.order_material_lines_position.asc().nulls_last(),
        ledger_rows.c.order_material_lines_id.asc().nulls_last(),
        ledger_rows.c.order_material_movements_moved_on.asc().nulls_last(),
        ledger_rows.c.order_material_movements_created_at.asc().nulls_last(),
        ledger_rows.c.order_material_movements_id.asc().nulls_last(),
    )
    orm_stmt = (
        select(OrderMaterialLine, OrderMaterialMovement)
        .from_statement(ordered_stmt)
        .execution_options(populate_existing=True)
    )

    lines: list[OrderMaterialLine] = []
    movements_by_line: dict[UUID, list[OrderMaterialMovement]] = {}
    for line, movement in s.execute(orm_stmt).all():
        if line is not None:
            lines.append(line)
            movements_by_line[line.id] = []
        elif movement is not None:
            movements_by_line[movement.line_id].append(movement)

    return [
        (line, _totals_from_movements(line.need, movements_by_line[line.id]), movements_by_line[line.id])
        for line in lines
    ]


__all__ = [
    "LineTotals",
    "MAX_QTY",
    "QUANTUM",
    "add_line",
    "check_qty",
    "default_source",
    "line_totals",
    "list_lines",
    "order_material",
    "q3",
    "record_movement",
    "remove_line",
    "update_line",
]
