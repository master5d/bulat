from collections.abc import Mapping, Sequence
from datetime import date
from decimal import Decimal
from uuid import UUID

from .domain import (
    Coefficients,
    CostKind,
    CostLine,
    EntryCost,
    Labor,
    OrderEconomics,
    OrderSectionPlan,
    SectionEconomics,
    SectionState,
)


READINESS_FLOOR = Decimal("0.10")
_COST_KINDS = tuple(CostKind)
_ZERO = Decimal(0)


def readiness(plan: OrderSectionPlan, done_quantity: Decimal, today: date) -> Decimal | None:
    if plan.planned_quantity is not None and plan.planned_quantity > 0:
        return done_quantity / plan.planned_quantity
    if (
        plan.planned_start is not None
        and plan.planned_end is not None
        and plan.planned_end >= plan.planned_start
    ):
        length = (plan.planned_end - plan.planned_start).days + 1
        elapsed = (today - plan.planned_start).days + 1
        return Decimal(max(0, min(elapsed, length))) / Decimal(length)
    return None


def _labor_from_costs(costs: Sequence[EntryCost]) -> Labor:
    return Labor(
        sum((cost.wages for cost in costs), _ZERO),
        sum((cost.charges for cost in costs), _ZERO),
        sum((cost.overhead for cost in costs), _ZERO),
    )


def _costs(lines: Sequence[CostLine]) -> dict[CostKind, Decimal]:
    result = {kind: _ZERO for kind in _COST_KINDS}
    for line in lines:
        result[line.kind] += line.amount
    return result


def order_economics(
    *,
    price_net: Decimal,
    order_closed: bool,
    plans: Sequence[OrderSectionPlan],
    estimate_lines: Sequence[CostLine],
    estimate_coefficients: Coefficients,
    entry_costs: Sequence[EntryCost],
    done_quantity: Mapping[UUID, Decimal],
    fact_lines: Sequence[CostLine],
    today: date,
) -> OrderEconomics:
    costs_estimate = _costs(estimate_lines)
    costs_from_fact_lines = _costs(fact_lines)
    entries_by_section: dict[UUID, list[EntryCost]] = {}
    for cost in entry_costs:
        entries_by_section.setdefault(cost.entry.section_id, []).append(cost)

    sections: list[SectionEconomics] = []
    planned_ids: set[UUID] = set()
    for plan in plans:
        planned_ids.add(plan.section_id)
        estimate_wages = plan.norm_hours * plan.planned_rate
        estimate = Labor(
            estimate_wages,
            estimate_wages * estimate_coefficients.payroll_charges,
            estimate_wages * estimate_coefficients.overhead,
        )
        section_costs = entries_by_section.get(plan.section_id, [])
        fact = _labor_from_costs(section_costs) if section_costs else None
        if plan.completed:
            state = SectionState.DONE
        elif fact is not None:
            state = SectionState.IN_PROGRESS
        else:
            state = SectionState.NOT_STARTED

        section_readiness = readiness(
            plan, done_quantity.get(plan.section_id, _ZERO), today
        )
        if plan.completed:
            forecast, method = (
                (fact, "done")
                if fact is not None
                else (estimate, "done_no_fact")
            )
        elif fact is None:
            forecast, method = estimate, "estimate"
        else:
            progress = section_readiness
            if progress is None or progress < READINESS_FLOOR:
                forecast = estimate if estimate.total >= fact.total else fact
                method = "too_early"
            elif progress >= 1:
                forecast, method = fact, "volume_done"
            else:
                forecast = Labor(
                    fact.wages / progress,
                    fact.charges / progress,
                    fact.overhead / progress,
                )
                method = "extrapolated"
        sections.append(
            SectionEconomics(
                plan.section_id,
                state,
                section_readiness,
                method,
                estimate,
                fact,
                forecast,
            )
        )

    for section_id in sorted(set(entries_by_section) - planned_ids, key=str):
        fact = _labor_from_costs(entries_by_section[section_id])
        sections.append(
            SectionEconomics(
                section_id,
                SectionState.IN_PROGRESS,
                None,
                "unplanned",
                Labor(_ZERO, _ZERO, _ZERO),
                fact,
                fact,
            )
        )

    costs_fact: dict[CostKind, Decimal] | None
    if entry_costs or fact_lines:
        costs_fact = costs_from_fact_lines
    else:
        costs_fact = None
    costs_forecast = {
        kind: costs_from_fact_lines[kind]
        if order_closed
        else max(
            costs_estimate[kind],
            costs_fact[kind] if costs_fact is not None else _ZERO,
        )
        for kind in _COST_KINDS
    }

    estimate_total = sum(
        (section.estimate.total for section in sections), _ZERO
    ) + sum(costs_estimate.values(), _ZERO)
    fact_total = None
    if costs_fact is not None:
        fact_total = sum(
            (section.fact.total for section in sections if section.fact is not None),
            _ZERO,
        ) + sum(costs_fact.values(), _ZERO)
    forecast_total = sum(
        (section.forecast.total for section in sections), _ZERO
    ) + sum(costs_forecast.values(), _ZERO)
    return OrderEconomics(
        price_net,
        sections,
        costs_estimate,
        costs_fact,
        costs_forecast,
        estimate_total,
        fact_total,
        forecast_total,
        price_net - estimate_total,
        None if fact_total is None else price_net - fact_total,
        price_net - forecast_total,
    )
