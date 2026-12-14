from datetime import date, datetime, time
from decimal import Decimal as D
from zoneinfo import ZoneInfo

from bulat.workwindow import work_window, working_hours_between


MSK = ZoneInfo("Europe/Moscow")
FRI = date(2026, 12, 4)
SAT = date(2026, 12, 5)
MON = date(2026, 12, 7)


def at(day, hour, minute=0):
    return datetime.combine(day, time(hour, minute), tzinfo=MSK)


def windows(day):
    if day.weekday() < 5:
        return work_window(day, time(9), D("8"), [(time(12), time(13))], MSK)
    return None


def test_lunch_extends_window():
    assert windows(FRI) == (at(FRI, 9), at(FRI, 18))


def test_extension_can_reach_a_second_break():
    breaks = [(time(17, 30), time(18)), (time(12), time(13)), (time(8), time(9))]
    assert work_window(FRI, time(9), D("8"), breaks, MSK) == (at(FRI, 9), at(FRI, 18, 30))


def test_across_night():
    thu = date(2026, 12, 3)
    assert str(working_hours_between(at(thu, 16, 30), at(FRI, 10), windows=windows, tz=MSK)) == "2.50"


def test_across_weekend():
    assert working_hours_between(at(FRI, 17), at(MON, 10), windows=windows, tz=MSK) == D("2.00")
    assert working_hours_between(at(SAT, 9), at(SAT, 17), windows=windows, tz=MSK) == D("0.00")


def test_backwards_interval():
    assert str(working_hours_between(at(MON, 10), at(FRI, 17), windows=windows, tz=MSK)) == "0.00"


def test_overnight_shift_from_previous_day():
    def night_windows(day):
        if day == FRI:
            return work_window(day, time(22), D("8"), [(time(1), time(2))], MSK)
        return None

    assert night_windows(FRI) == (at(FRI, 22), at(SAT, 7))
    assert working_hours_between(at(SAT, 5), at(SAT, 8), windows=night_windows, tz=MSK) == D("2.00")


def test_utc_endpoints_use_shop_calendar():
    utc = ZoneInfo("UTC")

    def early_shift(day):
        if day == SAT:
            return work_window(day, time(1), D("1"), [], MSK)
        return None

    assert working_hours_between(
        datetime.combine(FRI, time(22), tzinfo=utc), datetime.combine(FRI, time(23), tzinfo=utc),
        windows=early_shift, tz=MSK,
    ) == D("1.00")
