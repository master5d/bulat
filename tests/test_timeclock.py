from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal as D
from zoneinfo import ZoneInfo

import pytest

from bulat.errors import InvalidInterval
from bulat.timeclock import paid_hours, work_date


MSK, LUNCH = ZoneInfo("Europe/Moscow"), [(time(12), time(13))]


def at(d, h, m=0):
    return datetime(2026, 11, d, h, m, tzinfo=MSK)


def test_lunch_is_not_paid():
    assert paid_hours(at(10, 9), at(10, 17), MSK, LUNCH) == D("7.00")
    assert paid_hours(at(10, 11, 30), at(10, 12, 30), MSK, LUNCH) == D("0.50")


def test_across_midnight():
    assert paid_hours(at(10, 22), at(11, 2), MSK, LUNCH) == D("4.00")
    assert work_date(at(10, 22), MSK) == date(2026, 11, 10)


def test_utc_input():
    s = datetime(2026, 11, 10, 6, tzinfo=timezone.utc)
    assert paid_hours(s, s + timedelta(hours=8), MSK, LUNCH) == D("7.00")


@pytest.mark.parametrize(
    "s,e",
    [
        (at(10, 17), at(10, 9)),
        (at(10, 9), at(10, 9)),
        (datetime(2026, 11, 10, 9), datetime(2026, 11, 10, 17)),
    ],
)
def test_bad_intervals(s, e):
    with pytest.raises(InvalidInterval):
        paid_hours(s, e, MSK, LUNCH)
