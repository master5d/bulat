"""Сборка плана раскроя заказа: два варианта, итоги, стоимость и рекомендация."""

from __future__ import annotations

import time
from collections import Counter, defaultdict
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal

from bulat.cutting import heuristic, optimize
from bulat.cutting.layout import GroupPlan, better, purchased_mm, splices, violations
from bulat.cutting.model import Demand, PartLine, Rule, Rules
from bulat.cutting.summary import GroupSummary, kg_per_mm, summarize
from bulat.money import q2

_THOUSAND = Decimal("1000")
_HUNDRED = Decimal("100")
_ONE_TENTH = Decimal("0.1")


@dataclass(frozen=True)
class GroupResult:
    """Итог раскроя одной группы проката в рамках варианта."""

    group: str
    standard: str
    steel: str
    plan: GroupPlan
    bars_by_stock: Mapping[int, int]
    net_kg: Decimal
    purchased_kg: Decimal
    waste_kg: Decimal
    splices: int
    cost: Decimal | None


@dataclass(frozen=True)
class Variant:
    """Полный вариант раскроя заказа («без стыков» или «со стыками»)."""

    key: str
    groups: tuple[GroupResult, ...]
    net_kg: Decimal
    purchased_kg: Decimal
    waste_kg: Decimal
    waste_pct: Decimal
    splices: int
    plate_kg: Decimal
    cost: Decimal | None
    cost_complete: bool
    uncuttable: tuple[int, ...]


@dataclass(frozen=True)
class FlatEstimate:
    """Плоская оценка расхода и стоимости металла с процентной надбавкой."""

    rolled_kg: Decimal
    plate_kg: Decimal
    cost: Decimal | None
    cost_complete: bool


@dataclass(frozen=True)
class CuttingPlan:
    """Полный результат расчёта раскроя по заказу."""

    summary: tuple[GroupSummary, ...]
    variants: tuple[Variant, Variant]
    flat: FlatEstimate
    recommended: str | None
    recommended_by: str


def _bars_by_stock(plan: GroupPlan) -> dict[int, int]:
    counts = Counter(bar.stock_mm for bar in plan.bars)
    return dict(sorted(counts.items()))


def _cuttable_weight(demand: Sequence[Demand], plan: GroupPlan) -> int:
    uncut = set(plan.uncuttable)
    count = sum(item.quantity for item in demand if item.position not in uncut and item.quantity > 0)
    return count if 0 < count <= optimize.MAX_EXACT_PIECES else 0


def _row_cost(mass_kg: Decimal, price_per_tonne: Decimal) -> Decimal:
    return q2(mass_kg / _THOUSAND * price_per_tonne)


def _flat_row_cost(net_kg: Decimal, multiplier: Decimal, price_per_tonne: Decimal) -> Decimal:
    return _row_cost(q2(net_kg * multiplier), price_per_tonne)


def _build_group_result(
    summary_item: GroupSummary,
    group_parts: Sequence[PartLine],
    linear_mass: Decimal,
    plan: GroupPlan,
    rule: Rule,
) -> GroupResult:
    uncut = set(plan.uncuttable)
    net_kg = q2(
        sum((part.weight_kg * part.quantity for part in group_parts if part.position not in uncut), Decimal(0))
    )
    purchased_kg = q2(Decimal(purchased_mm(plan)) * linear_mass)
    waste_kg = purchased_kg - net_kg
    cost = None if rule.price_per_tonne is None else _row_cost(purchased_kg, rule.price_per_tonne)
    return GroupResult(
        group=summary_item.group,
        standard=summary_item.standard,
        steel=summary_item.steel,
        plan=plan,
        bars_by_stock=_bars_by_stock(plan),
        net_kg=net_kg,
        purchased_kg=purchased_kg,
        waste_kg=waste_kg,
        splices=splices(plan),
        cost=cost,
    )


def _plate_totals(
    plate_summaries: Sequence[GroupSummary],
    rules: Rules,
) -> tuple[Decimal, Decimal, bool, bool]:
    multiplier = Decimal(1) + rules.flat_allowance
    plate_net = sum((item.net_kg for item in plate_summaries), Decimal(0))
    plate_kg = q2(plate_net * multiplier)
    plate_cost = Decimal(0)
    complete = True
    any_priced = False
    for item in plate_summaries:
        price = rules.rule_for(item.group, item.steel).price_per_tonne
        if price is None:
            complete = False
        else:
            any_priced = True
            plate_cost += _flat_row_cost(item.net_kg, multiplier, price)
    return plate_kg, plate_cost, complete, any_priced


def _build_variant(
    key: str,
    groups: tuple[GroupResult, ...],
    plate_kg: Decimal,
    plate_cost: Decimal,
    plate_cost_complete: bool,
    any_plate_priced: bool,
    splice_price: Decimal,
) -> Variant:
    net_kg = sum((g.net_kg for g in groups), Decimal(0))
    purchased_kg = sum((g.purchased_kg for g in groups), Decimal(0))
    waste_kg = purchased_kg - net_kg
    waste_pct = (
        Decimal("0.0")
        if purchased_kg == Decimal(0)
        else (waste_kg / purchased_kg * _HUNDRED).quantize(_ONE_TENTH, rounding=ROUND_HALF_UP)
    )
    total_splices = sum(g.splices for g in groups)
    uncuttable = tuple(pos for g in groups for pos in g.plan.uncuttable)

    any_rolled_priced = any(g.cost is not None for g in groups)
    all_rolled_priced = all(g.cost is not None for g in groups)
    any_priced = any_rolled_priced or any_plate_priced
    cost_complete = any_priced and all_rolled_priced and plate_cost_complete
    if any_priced:
        rolled_cost = sum((g.cost for g in groups if g.cost is not None), Decimal(0))
        cost: Decimal | None = rolled_cost + plate_cost + q2(Decimal(total_splices) * splice_price)
    else:
        cost = None

    return Variant(
        key=key,
        groups=groups,
        net_kg=net_kg,
        purchased_kg=purchased_kg,
        waste_kg=waste_kg,
        waste_pct=waste_pct,
        splices=total_splices,
        plate_kg=plate_kg,
        cost=cost,
        cost_complete=cost_complete,
        uncuttable=uncuttable,
    )


def _flat_estimate(
    summary: Sequence[GroupSummary],
    plate_kg: Decimal,
    rules: Rules,
) -> FlatEstimate:
    multiplier = Decimal(1) + rules.flat_allowance
    rolled_net = sum((item.net_kg for item in summary if not item.plate), Decimal(0))
    rolled_kg = q2(rolled_net * multiplier)
    cost_total = Decimal(0)
    any_priced = False
    all_priced = True
    for item in summary:
        price = rules.rule_for(item.group, item.steel).price_per_tonne
        if price is not None:
            any_priced = True
            cost_total += _flat_row_cost(item.net_kg, multiplier, price)
        else:
            all_priced = False
    return FlatEstimate(
        rolled_kg=rolled_kg,
        plate_kg=plate_kg,
        cost=cost_total if any_priced else None,
        cost_complete=any_priced and all_priced,
    )


def _recommend(no_splice: Variant, splice: Variant) -> tuple[str | None, str]:
    eligible = [v for v in (no_splice, splice) if not v.uncuttable]
    if not eligible:
        return None, "none"
    if len(eligible) == 1:
        only = eligible[0]
        return only.key, ("cost" if only.cost_complete else "mass")
    if no_splice.cost_complete and splice.cost_complete:
        assert no_splice.cost is not None and splice.cost is not None
        return ("splice" if splice.cost < no_splice.cost else "no_splice"), "cost"
    return ("splice" if splice.purchased_kg < no_splice.purchased_kg else "no_splice"), "mass"


def plan_cutting(
    parts: Sequence[PartLine],
    rules: Rules,
    *,
    budget_seconds: float = 20.0,
    clock: Callable[[], float] = time.monotonic,
) -> CuttingPlan:
    """Строит сводную ведомость и два варианта 1D-раскроя проката с итогами и рекомендацией."""
    summary = tuple(summarize(parts))
    parts_by_key: dict[tuple[str, str, str], list[PartLine]] = defaultdict(list)
    for part in parts:
        parts_by_key[(part.group, part.standard, part.steel)].append(part)

    rolled_items: list[tuple[GroupSummary, list[PartLine], list[Demand], Rule, Decimal, GroupPlan, GroupPlan]] = []
    remaining_weight = 0
    for item in summary:
        if item.plate:
            continue
        group_parts = parts_by_key[(item.group, item.standard, item.steel)]
        demand = [Demand(part.position, part.length_mm, part.quantity) for part in group_parts]
        rule = rules.rule_for(item.group, item.steel)
        linear_mass = kg_per_mm(item)
        start_no = heuristic.pack(demand, rule, allow_splice=False)
        start_sp = heuristic.pack(demand, rule, allow_splice=True)
        remaining_weight += _cuttable_weight(demand, start_no) + _cuttable_weight(demand, start_sp)
        rolled_items.append((item, group_parts, demand, rule, linear_mass, start_no, start_sp))

    use_budget = budget_seconds > 0 and remaining_weight > 0
    if use_budget:
        now = clock()
        deadline = now + budget_seconds
    else:
        now = 0.0
        deadline = 0.0

    def _allocate_seconds(weight: int) -> float:
        nonlocal remaining_weight
        if not use_budget or weight == 0:
            seconds = 0.0
        else:
            remaining_budget = max(0.0, deadline - now)
            if remaining_budget <= 0.0:
                seconds = 0.0
            else:
                seconds = min(remaining_budget, remaining_budget * (weight / remaining_weight))
        remaining_weight -= weight
        return seconds

    no_splice_results: list[GroupResult] = []
    splice_results: list[GroupResult] = []

    for item, group_parts, demand, rule, linear_mass, start_no, start_sp in rolled_items:
        sec_no = _allocate_seconds(_cuttable_weight(demand, start_no))
        plan_no = optimize.improve(demand, rule, allow_splice=False, start=start_no, seconds=sec_no)
        if use_budget and sec_no > 0.0:
            now = clock()

        sec_sp = _allocate_seconds(_cuttable_weight(demand, start_sp))
        effective_start_sp = plan_no if better(plan_no, start_sp) else start_sp
        plan_sp = optimize.improve(demand, rule, allow_splice=True, start=effective_start_sp, seconds=sec_sp)
        if use_budget and sec_sp > 0.0:
            now = clock()

        if better(plan_no, plan_sp):
            plan_sp = plan_no
        if plan_sp is plan_no and plan_sp.method == "optimal":
            plan_sp = replace(plan_sp, method="improved")

        if violations(plan_no, demand, rule, allow_splice=False):
            raise RuntimeError("cutting_layout_invalid")
        if violations(plan_sp, demand, rule, allow_splice=True):
            raise RuntimeError("cutting_layout_invalid")

        no_splice_results.append(_build_group_result(item, group_parts, linear_mass, plan_no, rule))
        splice_results.append(_build_group_result(item, group_parts, linear_mass, plan_sp, rule))

    plate_summaries = [item for item in summary if item.plate]
    plate_kg, plate_cost, plate_cost_complete, any_plate_priced = _plate_totals(plate_summaries, rules)

    no_splice = _build_variant(
        "no_splice",
        tuple(no_splice_results),
        plate_kg,
        plate_cost,
        plate_cost_complete,
        any_plate_priced,
        rules.splice_price,
    )
    splice = _build_variant(
        "splice",
        tuple(splice_results),
        plate_kg,
        plate_cost,
        plate_cost_complete,
        any_plate_priced,
        rules.splice_price,
    )
    flat = _flat_estimate(summary, plate_kg, rules)
    recommended, recommended_by = _recommend(no_splice, splice)

    return CuttingPlan(
        summary=summary,
        variants=(no_splice, splice),
        flat=flat,
        recommended=recommended,
        recommended_by=recommended_by,
    )
