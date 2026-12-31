from datetime import date
from decimal import Decimal as D

import pytest

from bulat.workcal import (
    WorkCalendar,
    capacity_hours,
    mask_to_workdays,
    month_norm_hours,
    working_days,
    working_hours,
    workdays_to_mask,
)

NOV = WorkCalendar(frozenset({0, 1, 2, 3, 4}), frozenset({date(2026, 11, 4)}))


def test_mask_roundtrip():
    assert mask_to_workdays(31) == frozenset({0, 1, 2, 3, 4})
    assert workdays_to_mask({0, 1, 2, 3, 4, 5}) == 63


@pytest.mark.parametrize("days", [{7}, {-1}])
def test_workdays_to_mask_rejects_invalid_weekday(days):
    with pytest.raises(ValueError, match=r"^weekday must be in 0\.\.6$"):
        workdays_to_mask(days)


def test_november_2026():
    assert len(working_days(NOV, date(2026, 11, 1), date(2026, 11, 30))) == 20
    assert month_norm_hours(NOV, 2026, 11, D("8")) == D("160")


def test_december_2026():
    assert month_norm_hours(
        WorkCalendar(frozenset({0, 1, 2, 3, 4}), frozenset()), 2026, 12, D("8")
    ) == D("184")


def test_capacity():
    assert capacity_hours(NOV, date(2026, 11, 5), 4, D("8")) == D("32")
    assert capacity_hours(NOV, date(2026, 11, 4), 4, D("8")) == 0  # праздник
    assert capacity_hours(NOV, date(2026, 11, 7), 4, D("8")) == 0  # суббота


def test_empty_range():
    assert working_days(NOV, date(2026, 11, 10), date(2026, 11, 9)) == []


def test_hours_include_both_ends_and_skip_holidays_only_on_workdays():
    cal = WorkCalendar(frozenset({0, 2, 4}), frozenset({date(2026, 11, 4), date(2026, 11, 7)}))
    start, end = date(2026, 11, 2), date(2026, 11, 9)
    assert working_hours(cal, start, end, D("7.5")) == D("22.5")
    assert working_hours(cal, start, start, D("7.5")) == D("7.5")
    assert working_hours(cal, end, start, D("7.5")) == 0
    assert working_hours(cal, date.max, date.max, D("8")) == D("8")
