"""Шаг раскроя (план 11): черновик заказа с деталями и ценами → `order.cutting.apply`.

Модель не участвует: расчёт полностью детерминированный. По одному отпечатку входа — одно предложение.
"""

from decimal import Decimal

from bulat.dispatcher.outcomes import StepResult
from bulat.dispatcher.runner import DispatcherContext, act, read, report_error
from bulat.dispatcher.templates import rub

STEP = "cutting"
REASON_LIMIT = 500

_ACTED = {"done": "applied", "proposed": "proposed", "disabled": "disabled"}
_VARIANT_LABELS = {"no_splice": "без стыков", "splice": "со стыками"}
_MANUAL_MATERIALS_WARNING = "в смете есть материалы, внесённые вручную, — проверьте, не посчитан ли металл дважды"


def _cost_text(value: str | None) -> str:
    return "—" if value is None else f"{rub(Decimal(value))} руб."


def _pct_text(value: str) -> str:
    return str(value).replace(".", ",")


def _variant_summary(key: str, variant: dict) -> str:
    label = _VARIANT_LABELS.get(key, key)
    kg = rub(Decimal(variant["purchased_kg"]))
    waste_pct = _pct_text(variant["waste_pct"])
    cost = _cost_text(variant.get("cost"))
    return (
        f"{label}: хлыстов {variant['bars']}, к закупке {kg} кг, "
        f"отход {waste_pct}%, стыков {variant['splices']}, {cost}"
    )


def cutting_reason(data: dict, *, manual_materials: bool) -> str:
    """Формирует однострочное обоснование выбора варианта раскроя с цифрами обоих вариантов и плоской оценкой."""
    recommended = data["recommended"]
    rec_label = _VARIANT_LABELS.get(recommended, recommended)
    by_key = {item["key"]: item for item in data["variants"]}
    parts = [f"рекомендуется {rec_label}"]
    for key in ("no_splice", "splice"):
        if key in by_key:
            parts.append(_variant_summary(key, by_key[key]))
    flat = data["flat"]
    parts.append(f"плоская оценка {_pct_text(flat['allowance_pct'])}%: {_cost_text(flat.get('cost'))}")
    if manual_materials:
        parts.append(_MANUAL_MATERIALS_WARNING)
    return " · ".join(parts)[:REASON_LIMIT]


def run(ctx: DispatcherContext) -> StepResult:
    """Проверяет заказы-черновики и предлагает или применяет рекомендуемый вариант раскроя."""
    result = StepResult()
    for order in read(ctx, "/orders"):
        if order.get("status") != "draft":
            result.add("not_draft")
            continue
        order_id = str(order["id"])
        state = read(ctx, f"/orders/{order_id}/cutting-plan")
        if state["parts"] == 0:
            result.add("no_parts")
            continue
        if state.get("applied"):
            result.add("already_applied")
            continue
        if state.get("proposed"):
            result.add("already_proposed")
            continue
        preview = read(ctx, f"/orders/{order_id}/cutting-plan/preview")
        data = preview["data"]
        recommended = data.get("recommended")
        if not recommended:
            result.add("uncuttable")
            continue
        variant = next((item for item in data["variants"] if item["key"] == recommended), None)
        if variant is None or not variant.get("cost_complete") or variant.get("cost") is None:
            result.add("no_prices")
            continue
        fingerprint = str(preview["fingerprint"])
        reason = cutting_reason(data, manual_materials=bool(state.get("manual_materials")))
        outcome, _ = act(
            ctx,
            "order.cutting.apply",
            {
                "order_id": order_id,
                "variant": recommended,
                "fingerprint": fingerprint,
                "max_cost": str(variant["cost"]),
            },
            reason=reason,
            source_doc=f"cutting_plan:{order_id}:{fingerprint}",
            propose=False,
        )
        if outcome in _ACTED:
            result.add(_ACTED[outcome])
        else:
            report_error(ctx, result, STEP, outcome)
    return result


__all__ = ["cutting_reason", "run"]
