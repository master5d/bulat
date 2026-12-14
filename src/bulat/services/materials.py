"""Сервисные операции ведомости деталей заказа, правил материалов цеха и плана раскроя."""

from __future__ import annotations

import math
import os
from datetime import datetime, timezone
from decimal import Decimal
from io import BytesIO
from typing import Any
from uuid import UUID

from openpyxl import Workbook
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.serialize import json_value, money
from bulat.cutting import input_fingerprint, plan_cutting, plan_to_json, summarize
from bulat.cutting.model import PartLine, Rules, rules_from_json, rules_have_twins, rules_to_json
from bulat.db.models import Decision, Order, OrderCostLine, OrderCuttingPlan, OrderPart
from bulat.demo.kmd_package import part_rows
from bulat.domain import CostKind, CostSource, DecisionStatus, OrderStatus
from bulat.errors import (
    BulatError,
    CuttingCostChanged,
    CuttingCostIncomplete,
    CuttingPlanMissing,
    CuttingPlanStale,
    CuttingVariantUncuttable,
    EmptyParts,
    MaterialRulesInvalid,
    NotFound,
    OrderClosed,
    OrderHasNoParts,
)
from bulat.journal import Actor, acting
from bulat.money import q2
from bulat.services.settings import get_shop

DEFAULT_CUTTING_BUDGET_SECONDS = 20.0
_PROPOSED_STATUSES = (
    DecisionStatus.PENDING,
    DecisionStatus.APPROVED,
    DecisionStatus.REJECTED,
    DecisionStatus.EXPIRED,
)
_VARIANT_NOTES = {
    "no_splice": "Раскрой: без стыков",
    "splice": "Раскрой: со стыками",
}


def _require_order(s: Session, order_id: UUID) -> Order:
    order = s.get(Order, order_id)
    if order is None:
        raise NotFound()
    return order


def require_open_order(s: Session, order_id: UUID) -> Order:
    """Проверяет, что заказ существует и открыт для изменения ведомости деталей и раскроя."""
    order = _require_order(s, order_id)
    if order.status is OrderStatus.CLOSED:
        raise OrderClosed()
    return order


def _require_open_order_locked(s: Session, order_id: UUID) -> Order:
    order = s.scalar(
        select(Order).where(Order.id == order_id).with_for_update().execution_options(populate_existing=True)
    )
    if order is None:
        raise NotFound()
    if order.status is OrderStatus.CLOSED:
        raise OrderClosed()
    return order


def replace_order_parts(s: Session, actor: Actor, order_id: UUID, parts: list[PartLine]) -> int:
    """Заменяет ведомость деталей заказа целиком."""
    require_open_order(s, order_id)
    if not parts:
        raise EmptyParts()

    with acting(s, actor, action="order.parts.replace"):
        old = list(s.scalars(select(OrderPart).where(OrderPart.order_id == order_id)).all())
        for item in old:
            s.delete(item)
        s.flush()
        rows = [
            OrderPart(
                order_id=order_id,
                position=part.position,
                profile=part.profile,
                standard=part.standard,
                steel=part.steel,
                length_mm=part.length_mm,
                quantity=part.quantity,
                weight_kg=part.weight_kg,
                marks=[[mark, count] for mark, count in part.marks],
            )
            for part in parts
        ]
        s.add_all(rows)
        s.flush()
    return len(rows)


def order_parts(s: Session, order_id: UUID) -> list[PartLine]:
    """Возвращает детали заказа по возрастанию позиции."""
    _require_order(s, order_id)
    rows = s.scalars(
        select(OrderPart).where(OrderPart.order_id == order_id).order_by(OrderPart.position.asc())
    ).all()
    return [
        PartLine(
            position=row.position,
            profile=row.profile,
            standard=row.standard,
            steel=row.steel,
            length_mm=row.length_mm,
            quantity=row.quantity,
            weight_kg=row.weight_kg,
            marks=tuple((str(mark), int(count)) for mark, count in (row.marks or ())),
        )
        for row in rows
    ]


def material_rules(s: Session) -> Rules:
    """Возвращает разобранные правила материалов цеха."""
    shop = get_shop(s)
    return rules_from_json(shop.material_rules or {})


def set_material_rules(s: Session, actor: Actor, data: dict) -> Rules:
    """Проверяет и сохраняет правила материалов цеха."""
    shop = get_shop(s)
    try:
        rules = rules_from_json(data)
    except ValueError:
        raise MaterialRulesInvalid() from None
    if rules_have_twins(rules):
        raise MaterialRulesInvalid()

    with acting(s, actor, action="shop.material_rules"):
        shop.material_rules = rules_to_json(rules)
        s.flush()
    return rules


def parts_template_xlsx() -> bytes:
    """Формирует шаблон ведомости деталей .xlsx с шапкой демо-пакета и одной строкой-примером."""
    sample = part_rows()[0]
    book = Workbook()
    sheet = book.active
    sheet.title = "Ведомость деталей"
    sheet.append([
        "Позиция",
        "Профиль",
        "ГОСТ профиля",
        "Марка стали",
        "Длина, мм",
        "Кол-во",
        "Масса детали, кг",
        "Масса всех, кг",
        "Отправочные марки",
    ])
    sheet.append([
        sample.position,
        sample.profile,
        sample.gost,
        sample.steel,
        sample.length_mm,
        sample.quantity,
        sample.weight_kg,
        sample.total_kg,
        "; ".join(f"{mark} ({count})" for mark, count in sample.marks),
    ])
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def cutting_budget() -> float:
    """Возвращает бюджет времени раскроя из BULAT_CUTTING_BUDGET_SECONDS или 20 с по умолчанию."""
    raw = os.environ.get("BULAT_CUTTING_BUDGET_SECONDS")
    if raw is None or not raw.strip():
        return DEFAULT_CUTTING_BUDGET_SECONDS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_CUTTING_BUDGET_SECONDS
    if not math.isfinite(value) or value <= 0:
        return DEFAULT_CUTTING_BUDGET_SECONDS
    return value


def _require_parts(s: Session, order_id: UUID) -> list[PartLine]:
    parts = order_parts(s, order_id)
    if not parts:
        raise OrderHasNoParts()
    return parts


def _compute_plan_data(
    parts: list[PartLine],
    rules: Rules,
    *,
    budget_seconds: float | None = None,
) -> tuple[str, dict[str, Any]]:
    budget = cutting_budget() if budget_seconds is None else float(budget_seconds)
    plan = plan_cutting(parts, rules, budget_seconds=budget)
    return input_fingerprint(parts, rules), plan_to_json(plan, rules)


def _save_cutting_plan(
    s: Session,
    actor: Actor,
    order_id: UUID,
    *,
    fingerprint: str,
    data: dict[str, Any],
) -> OrderCuttingPlan:
    computed_at = datetime.now(timezone.utc)
    with acting(s, actor, action="order.cutting.compute"):
        row = s.get(OrderCuttingPlan, order_id, populate_existing=True)
        if row is None:
            row = OrderCuttingPlan(
                order_id=order_id,
                fingerprint=fingerprint,
                computed_at=computed_at,
                data=data,
            )
            s.add(row)
        else:
            row.fingerprint = fingerprint
            row.computed_at = computed_at
            row.data = data
        s.flush()
    return row


def compute_cutting_plan(
    s: Session,
    actor: Actor,
    order_id: UUID,
    *,
    budget_seconds: float | None = None,
) -> OrderCuttingPlan:
    """Считает и сохраняет план раскроя заказа, не трогая поля applied_* прежней строки."""
    require_open_order(s, order_id)
    parts = _require_parts(s, order_id)
    rules = material_rules(s)
    fingerprint, data = _compute_plan_data(parts, rules, budget_seconds=budget_seconds)
    return _save_cutting_plan(s, actor, order_id, fingerprint=fingerprint, data=data)


def preview_cutting_plan(
    s: Session,
    actor: Actor,
    order_id: UUID,
    *,
    budget_seconds: float | None = None,
) -> dict[str, Any]:
    """Возвращает свежий сохранённый план или считает, сохраняет и возвращает его."""
    require_open_order(s, order_id)
    parts = _require_parts(s, order_id)
    rules = material_rules(s)
    fingerprint = input_fingerprint(parts, rules)
    stored = s.get(OrderCuttingPlan, order_id, populate_existing=True)
    if stored is not None and stored.fingerprint == fingerprint:
        return {"fingerprint": fingerprint, "data": stored.data, "stored": True}
    _, data = _compute_plan_data(parts, rules, budget_seconds=budget_seconds)
    row = _save_cutting_plan(s, actor, order_id, fingerprint=fingerprint, data=data)
    return {"fingerprint": row.fingerprint, "data": row.data, "stored": True}


def _has_manual_materials(s: Session, order_id: UUID) -> bool:
    return (
        s.scalar(
            select(OrderCostLine.id)
            .where(
                OrderCostLine.order_id == order_id,
                OrderCostLine.kind == CostKind.MATERIALS,
                OrderCostLine.source == CostSource.MANUAL,
            )
            .limit(1)
        )
        is not None
    )


def _has_cutting_proposal(s: Session, order_id: UUID, fingerprint: str) -> bool:
    return (
        s.scalar(
            select(Decision.id)
            .where(
                Decision.action == "order.cutting.apply",
                Decision.status.in_(_PROPOSED_STATUSES),
                Decision.payload["order_id"].astext == str(order_id),
                Decision.payload["fingerprint"].astext == fingerprint,
            )
            .limit(1)
        )
        is not None
    )


def _summary_payload(parts: list[PartLine]) -> list[dict[str, Any]]:
    return [
        {
            "group": item.group,
            "standard": item.standard,
            "steel": item.steel,
            "plate": item.plate,
            "parts": item.parts,
            "length_mm": item.length_mm,
            "net_kg": str(item.net_kg),
        }
        for item in summarize(parts)
    ]


def cutting_state(s: Session, order_id: UUID) -> dict[str, Any]:
    """Возвращает сводку деталей, состояние сохранённого плана, применения и предложения."""
    _require_order(s, order_id)
    parts = order_parts(s, order_id)
    fingerprint = input_fingerprint(parts, material_rules(s)) if parts else None
    stored = s.get(OrderCuttingPlan, order_id)

    plan_payload = None
    applied_payload = None
    if stored is not None:
        plan_payload = {
            "fingerprint": stored.fingerprint,
            "computed_at": json_value(stored.computed_at),
            "stale": stored.fingerprint != fingerprint,
            "data": stored.data,
        }
        if stored.applied_variant is not None:
            applied_payload = {
                "variant": stored.applied_variant,
                "fingerprint": stored.applied_fingerprint,
                "at": json_value(stored.applied_at),
                "amount": money(stored.applied_amount),
            }

    return {
        "parts": len(parts),
        "fingerprint": fingerprint,
        "summary": _summary_payload(parts),
        "plan": plan_payload,
        "applied": applied_payload,
        "manual_materials": _has_manual_materials(s, order_id),
        "proposed": False if fingerprint is None else _has_cutting_proposal(s, order_id, fingerprint),
    }


def _validate_variant_cost(
    data: dict[str, Any],
    variant: str,
    max_cost: Decimal | None,
) -> Decimal:
    variant_data = next((item for item in data.get("variants", ()) if item.get("key") == variant), None)
    if variant_data is None:
        raise CuttingPlanMissing()
    if variant_data.get("uncuttable"):
        raise CuttingVariantUncuttable()
    if not variant_data.get("cost_complete") or variant_data.get("cost") is None:
        raise CuttingCostIncomplete()
    cost = q2(Decimal(str(variant_data["cost"])))
    if max_cost is not None and cost > max_cost:
        raise CuttingCostChanged()
    return cost


def apply_cutting_variant(
    s: Session,
    actor: Actor,
    order_id: UUID,
    *,
    variant: str,
    fingerprint: str,
    max_cost: Decimal | None = None,
    compute_if_missing: bool = False,
) -> dict[str, Any]:
    """Применяет вариант раскроя к смете заказа и заполняет applied_* в плане."""
    if variant not in _VARIANT_NOTES:
        raise BulatError(code="invalid_request")
    _require_open_order_locked(s, order_id)
    parts = _require_parts(s, order_id)
    rules = material_rules(s)
    current_fp = input_fingerprint(parts, rules)
    if fingerprint != current_fp:
        raise CuttingPlanStale()

    plan_row = s.get(OrderCuttingPlan, order_id, populate_existing=True)
    needs_save = plan_row is None or plan_row.fingerprint != current_fp
    if needs_save:
        if not compute_if_missing:
            raise CuttingPlanMissing()
        _, data = _compute_plan_data(parts, rules)
    else:
        assert plan_row is not None
        data = plan_row.data

    cost = _validate_variant_cost(data, variant, max_cost)

    if needs_save:
        plan_row = _save_cutting_plan(s, actor, order_id, fingerprint=current_fp, data=data)
    assert plan_row is not None

    applied_at = datetime.now(timezone.utc)
    with acting(s, actor, action="order.cutting.apply"):
        old_cutting = list(
            s.scalars(
                select(OrderCostLine)
                .where(
                    OrderCostLine.order_id == order_id,
                    OrderCostLine.source == CostSource.CUTTING,
                )
                .execution_options(populate_existing=True)
            ).all()
        )
        for item in old_cutting:
            s.delete(item)
        s.flush()
        s.add(
            OrderCostLine(
                order_id=order_id,
                kind=CostKind.MATERIALS,
                amount=cost,
                source=CostSource.CUTTING,
                note=_VARIANT_NOTES[variant],
            )
        )
        plan_row.applied_variant = variant
        plan_row.applied_fingerprint = current_fp
        plan_row.applied_at = applied_at
        plan_row.applied_amount = cost
        s.flush()

    return {
        "amount": money(cost),
        "variant": variant,
        "fingerprint": current_fp,
        "manual_materials": _has_manual_materials(s, order_id),
    }
