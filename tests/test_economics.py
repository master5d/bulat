from datetime import date
from decimal import Decimal as D
from uuid import uuid4

from bulat.domain import (
    Coefficients,
    CostKind,
    CostLine,
    Entry,
    EntryCost,
    Labor,
    OrderSectionPlan,
    SectionState,
)
from bulat.economics import order_economics, readiness


ZAG, SB = uuid4(), uuid4()
COEF = Coefficients(date(2026, 1, 1), D("0.30"), D("0.50"))
PLANS = [
    OrderSectionPlan(ZAG, D("100"), D("400"), None, date(2026, 11, 2), date(2026, 11, 13), True),
    OrderSectionPlan(SB, D("200"), D("450"), D("10"), date(2026, 11, 10), date(2026, 11, 29), False),
]
EST = [
    CostLine(CostKind.MATERIALS, D("300000")),
    CostLine(CostKind.PURCHASED, D("20000")),
    CostLine(CostKind.SUBCONTRACT, D("60000")),
    CostLine(CostKind.LOGISTICS, D("15000")),
]


def ec(section, wages):
    e = Entry(uuid4(), uuid4(), uuid4(), section, date(2026, 11, 12), D("10"), None)
    return EntryCost(e, D(wages), D(wages) * D("0.30"), D(wages) * D("0.50"))


def econ(entry_costs=(), done=None, fact_lines=(), plans=PLANS, closed=False):
    return order_economics(
        price_net=D("1000000"),
        order_closed=closed,
        plans=plans,
        estimate_lines=EST,
        estimate_coefficients=COEF,
        entry_costs=list(entry_costs),
        done_quantity=done or {},
        fact_lines=list(fact_lines),
        today=date(2026, 11, 20),
    )


def test_estimate_only_has_no_fact():
    r = econ()
    assert (r.estimate_total, r.margin_estimate, r.forecast_total) == (D("629000"), D("371000"), D("629000"))
    assert r.fact_total is None and r.margin_fact is None and r.costs_fact is None
    assert [s.method for s in r.sections] == ["done_no_fact", "estimate"]


def test_worked_example():
    r = econ([ec(ZAG, "44000"), ec(SB, "40000")], {SB: D("4")}, [CostLine(CostKind.MATERIALS, D("310000"))])
    assert (r.fact_total, r.margin_fact) == (D("461200"), D("538800"))
    assert (r.forecast_total, r.margin_forecast) == (D("664200"), D("335800"))
    zag, sb = r.sections
    assert (zag.state, zag.method) == (SectionState.DONE, "done")
    assert (sb.state, sb.method, sb.readiness) == (SectionState.IN_PROGRESS, "extrapolated", D("0.4"))
    assert sb.forecast == Labor(D("100000"), D("30000"), D("50000"))
    assert r.costs_forecast == {
        CostKind.MATERIALS: D("310000"),
        CostKind.PURCHASED: D("20000"),
        CostKind.SUBCONTRACT: D("60000"),
        CostKind.LOGISTICS: D("15000"),
    }


def test_readiness_by_elapsed_time():
    p = OrderSectionPlan(SB, D("200"), D("450"), None, date(2026, 11, 10), date(2026, 11, 29), False)
    assert readiness(p, D("0"), date(2026, 11, 19)) == D("0.5")
    assert readiness(p, D("0"), date(2026, 11, 1)) == 0 and readiness(p, D("0"), date(2026, 12, 5)) == 1
    assert readiness(OrderSectionPlan(SB, D("1"), D("1"), None, None, None, False), D("0"), date(2026, 11, 19)) is None


def test_too_early_takes_larger_of_estimate_and_fact():
    sb = econ([ec(SB, "4000")], {SB: D("0.5")}).sections[1]  # готовность 0,05
    assert (sb.method, sb.forecast) == ("too_early", sb.estimate)


def test_volume_done_but_not_closed_uses_fact():
    sb = econ([ec(SB, "95000")], {SB: D("12")}).sections[1]
    assert (sb.method, sb.forecast) == ("volume_done", sb.fact)


def test_closed_order_non_labor_forecast_is_fact():
    r = econ([ec(ZAG, "44000")], fact_lines=[CostLine(CostKind.MATERIALS, D("310000"))], closed=True)
    assert r.costs_forecast[CostKind.PURCHASED] == 0


def test_closed_order_without_fact_forecasts_zero_non_labor():
    r = econ(closed=True)
    assert r.costs_forecast == {
        CostKind.MATERIALS: 0,
        CostKind.PURCHASED: 0,
        CostKind.SUBCONTRACT: 0,
        CostKind.LOGISTICS: 0,
    }
    assert r.costs_fact is None
    assert r.fact_total is None
    assert r.forecast_total == D("234000")


def test_unplanned_section_counts_as_fact():
    stray = uuid4()
    s = econ([ec(stray, "1000")]).sections[2]
    assert (s.section_id, s.method, s.estimate.total, s.forecast) == (stray, "unplanned", 0, s.fact)
