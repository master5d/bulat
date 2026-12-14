"""Текстовый отчёт и JSON-представление плана раскроя проката."""

from __future__ import annotations

from collections import Counter
from decimal import Decimal
from typing import Any

from bulat.cutting.layout import Bar, Piece, remnant_mm
from bulat.cutting.model import Rule, Rules
from bulat.cutting.plan import CuttingPlan, GroupResult, Variant
from bulat.money import q2

_METHOD_LABELS = {
    "optimal": "оптимум доказан",
    "improved": "улучшено за отведённое время",
    "heuristic": "быстрая раскладка",
}
_VARIANT_LABELS = {
    "no_splice": "Без стыков",
    "splice": "Со стыками",
}
_RECOMMENDED_BY_LABELS = {
    "cost": "по стоимости",
    "mass": "по массе",
}


def _flat_allowance_pct(rules: Rules) -> Decimal:
    return rules.flat_allowance * Decimal(100)


def _format_pct(pct: Decimal) -> str:
    text = format(pct.normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


def _rule_for_group(grp: GroupResult, rules: Rules) -> Rule:
    return rules.rule_for(grp.group, grp.steel)


def _format_piece(piece: Piece) -> str:
    if piece.part == 0:
        return str(piece.length_mm)
    return f"{piece.length_mm}·ч.{piece.part} (поз. {piece.position})"


def _format_cost(cost: Decimal | None) -> str:
    return "—" if cost is None else f"{q2(cost)} ₽"


def _variant_bars_count(variant: Variant) -> int:
    return sum(len(grp.plan.bars) for grp in variant.groups)


def _render_summary_lines(plan: CuttingPlan) -> list[str]:
    lines = ["Сводная ведомость"]
    if not plan.summary:
        lines.append("  (нет деталей)")
        return lines

    rows = [
        (
            item.group,
            item.steel,
            str(item.parts),
            "—" if item.plate else str(q2(Decimal(item.length_mm) / Decimal(1000))),
            str(q2(item.net_kg)),
        )
        for item in plan.summary
    ]
    headers = ("Профиль", "Сталь", "Деталей", "м", "кг")
    widths = [
        max(len(headers[col]), *(len(row[col]) for row in rows))
        for col in range(len(headers))
    ]
    lines.append(
        f"  {headers[0]:<{widths[0]}}  {headers[1]:<{widths[1]}}  "
        f"{headers[2]:>{widths[2]}}  {headers[3]:>{widths[3]}}  {headers[4]:>{widths[4]}}"
    )
    for group, steel, parts, metres, weight in rows:
        lines.append(
            f"  {group:<{widths[0]}}  {steel:<{widths[1]}}  "
            f"{parts:>{widths[2]}}  {metres:>{widths[3]}}  {weight:>{widths[4]}}"
        )
    return lines


def _render_variants_lines(plan: CuttingPlan) -> list[str]:
    lines = ["Варианты"]
    for variant in plan.variants:
        label = _VARIANT_LABELS.get(variant.key, variant.key)
        bars_count = _variant_bars_count(variant)
        notes: list[str] = []
        if plan.recommended == variant.key:
            by_label = _RECOMMENDED_BY_LABELS.get(plan.recommended_by, plan.recommended_by)
            notes.append(f"рекомендуется ({by_label})")
        if not variant.cost_complete:
            notes.append("цены заданы не для всех профилей")
        if variant.uncuttable:
            notes.append(f"не раскраивается поз.: {', '.join(str(p) for p in variant.uncuttable)}")

        line = (
            f"  {label}: хлыстов {bars_count}, "
            f"к закупке {q2(variant.purchased_kg)} кг, "
            f"отход {q2(variant.waste_kg)} кг ({variant.waste_pct} %), "
            f"стыков {variant.splices}, "
            f"стоимость {_format_cost(variant.cost)}"
        )
        if notes:
            line = f"{line} — {'; '.join(notes)}"
        lines.append(line)
    return lines


def _render_flat_lines(plan: CuttingPlan, rules: Rules) -> list[str]:
    pct_str = _format_pct(_flat_allowance_pct(rules))
    total_kg = q2(plan.flat.rolled_kg + plan.flat.plate_kg)
    line = (
        f"  прокат {q2(plan.flat.rolled_kg)} кг, "
        f"лист {q2(plan.flat.plate_kg)} кг, "
        f"всего {total_kg} кг, "
        f"стоимость {_format_cost(plan.flat.cost)}"
    )
    if not plan.flat.cost_complete:
        line = f"{line} — цены заданы не для всех профилей"
    return [
        f"Плоская оценка {pct_str} %",
        line,
    ]


def _render_uncuttable_lines(plan: CuttingPlan) -> list[str]:
    if not any(variant.uncuttable for variant in plan.variants):
        return []
    lines = ["Не раскраивается"]
    for variant in plan.variants:
        if not variant.uncuttable:
            continue
        label = _VARIANT_LABELS.get(variant.key, variant.key)
        positions = ", ".join(str(pos) for pos in variant.uncuttable)
        lines.append(f"  {label}: поз. {positions}")
    return lines


def _render_cutting_map_lines(plan: CuttingPlan, rules: Rules) -> list[str]:
    chosen = plan.variants[1] if plan.recommended == "splice" else plan.variants[0]
    label = _VARIANT_LABELS.get(chosen.key, chosen.key)
    lines = [f"Карта реза — {label}"]
    if not chosen.groups:
        lines.append("  (проката к раскрою нет)")
        return lines

    for grp in chosen.groups:
        method_label = _METHOD_LABELS.get(grp.plan.method, grp.plan.method)
        std_suffix = f" ({grp.standard})" if grp.standard else ""
        lines.append(
            f"  {grp.group}, {grp.steel}{std_suffix} — "
            f"метод: {method_label}, нижняя граница хлыстов: {grp.plan.lower_bound_bars}"
        )
        if grp.plan.uncuttable:
            positions = ", ".join(str(pos) for pos in grp.plan.uncuttable)
            lines.append(f"    не раскраиваются позиции: {positions}")

        rule = _rule_for_group(grp, rules)
        bar_counts = Counter((bar.stock_mm, bar.pieces) for bar in grp.plan.bars)
        for (stock_mm, pieces), count in bar_counts.items():
            rem = remnant_mm(Bar(stock_mm=stock_mm, pieces=pieces), rule)
            pieces_str = " + ".join(_format_piece(piece) for piece in pieces)
            lines.append(f"    ×{count}  {stock_mm}: {pieces_str} | остаток {rem}")
    return lines


def render_report(plan: CuttingPlan, rules: Rules) -> str:
    """Формирует текстовый отчёт раскроя для консоли."""
    sections = [
        _render_summary_lines(plan),
        _render_variants_lines(plan),
        _render_flat_lines(plan, rules),
    ]
    uncuttable_lines = _render_uncuttable_lines(plan)
    if uncuttable_lines:
        sections.append(uncuttable_lines)
    sections.append(_render_cutting_map_lines(plan, rules))
    return "\n\n".join("\n".join(section) for section in sections)


def plan_to_json(plan: CuttingPlan, rules: Rules) -> dict[str, Any]:
    """Сериализует CuttingPlan в JSON-совместимый словарь (массы и деньги — строками)."""
    return {
        "summary": [
            {
                "group": item.group,
                "standard": item.standard,
                "steel": item.steel,
                "plate": item.plate,
                "parts": item.parts,
                "length_mm": item.length_mm,
                "net_kg": str(item.net_kg),
            }
            for item in plan.summary
        ],
        "variants": [
            {
                "key": variant.key,
                "net_kg": str(variant.net_kg),
                "purchased_kg": str(variant.purchased_kg),
                "waste_kg": str(variant.waste_kg),
                "waste_pct": str(variant.waste_pct),
                "splices": variant.splices,
                "bars": _variant_bars_count(variant),
                "plate_kg": str(variant.plate_kg),
                "cost": None if variant.cost is None else str(variant.cost),
                "cost_complete": variant.cost_complete,
                "uncuttable": list(variant.uncuttable),
                "groups": [
                    {
                        "group": grp.group,
                        "standard": grp.standard,
                        "steel": grp.steel,
                        "bars_by_stock": {str(k): v for k, v in grp.bars_by_stock.items()},
                        "net_kg": str(grp.net_kg),
                        "purchased_kg": str(grp.purchased_kg),
                        "waste_kg": str(grp.waste_kg),
                        "splices": grp.splices,
                        "cost": None if grp.cost is None else str(grp.cost),
                        "method": grp.plan.method,
                        "lower_bound_bars": grp.plan.lower_bound_bars,
                        "uncuttable": list(grp.plan.uncuttable),
                        "bars": [
                            {
                                "stock_mm": bar.stock_mm,
                                "remnant_mm": remnant_mm(bar, _rule_for_group(grp, rules)),
                                "pieces": [
                                    {
                                        "position": piece.position,
                                        "length_mm": piece.length_mm,
                                        "part": piece.part,
                                    }
                                    for piece in bar.pieces
                                ],
                            }
                            for bar in grp.plan.bars
                        ],
                    }
                    for grp in variant.groups
                ],
            }
            for variant in plan.variants
        ],
        "flat": {
            "allowance_pct": _format_pct(_flat_allowance_pct(rules)),
            "rolled_kg": str(plan.flat.rolled_kg),
            "plate_kg": str(plan.flat.plate_kg),
            "cost": None if plan.flat.cost is None else str(plan.flat.cost),
            "cost_complete": plan.flat.cost_complete,
        },
        "recommended": plan.recommended,
        "recommended_by": plan.recommended_by,
    }
