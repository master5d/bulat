from datetime import date
from decimal import Decimal as D

from bulat.load import LoadPlan, section_load
from bulat.workcal import WorkCalendar


CAL = WorkCalendar(frozenset({0, 1, 2, 3, 4}), frozenset())
A = LoadPlan(D("160"), date(2026, 11, 9), date(2026, 11, 13), None)
B = LoadPlan(D("40"), date(2026, 11, 12), date(2026, 11, 13), None)


def days(plans, people=4):
    return {
        d.day: d
        for d in section_load(
            plans, CAL, people, D("8"), date(2026, 11, 9), date(2026, 11, 15)
        )
    }


def test_load_and_overload():
    r = days([A, B])
    assert r[date(2026, 11, 9)].load == 1 and not r[date(2026, 11, 9)].overloaded
    assert (r[date(2026, 11, 12)].planned_hours, r[date(2026, 11, 12)].load) == (
        D("52"),
        D("1.625"),
    )
    assert r[date(2026, 11, 12)].overloaded
    assert r[date(2026, 11, 14)].load is None and not r[date(2026, 11, 14)].overloaded


def test_completed_plan_stops_loading():
    assert days(
        [LoadPlan(D("160"), date(2026, 11, 9), date(2026, 11, 13), date(2026, 11, 11)), B]
    )[date(2026, 11, 12)].load == D("0.625")


def test_plan_without_working_days_is_flagged():
    d = days([LoadPlan(D("16"), date(2026, 11, 14), date(2026, 11, 15), None)])[date(2026, 11, 14)]
    assert d.planned_hours == D("16") and d.overloaded


def test_zero_people():
    d = days([A], people=0)[date(2026, 11, 9)]
    assert d.load is None and d.overloaded
