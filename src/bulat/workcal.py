from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from typing import Iterable


@dataclass(frozen=True)
class WorkCalendar:
    workdays: frozenset[int]
    holidays: frozenset[date]


def mask_to_workdays(mask: int) -> frozenset[int]:
    return frozenset(day for day in range(7) if mask & (1 << day))


def workdays_to_mask(days: Iterable[int]) -> int:
    mask = 0
    for day in days:
        if day not in range(7):
            raise ValueError("weekday must be in 0..6")
        mask |= 1 << day
    return mask


def is_working_day(cal: WorkCalendar, day: date) -> bool:
    return day.weekday() in cal.workdays and day not in cal.holidays


def working_hours(cal: WorkCalendar, start: date, end: date, shift_hours: Decimal) -> Decimal:
    """Часы одной смены в каждый рабочий день, включая обе границы."""
    if end < start:
        return Decimal(0)
    # Срок может быть далёким. Считаем полные недели без списка всех дат до него.
    weeks, tail = divmod((end - start).days + 1, 7)
    days = weeks * len(cal.workdays)
    days += sum((start.weekday() + offset) % 7 in cal.workdays for offset in range(tail))
    days -= sum(start <= day <= end and day.weekday() in cal.workdays for day in cal.holidays)
    return days * shift_hours


def working_days(cal: WorkCalendar, start: date, end: date) -> list[date]:
    if start > end:
        return []
    result = []
    current = start
    while current <= end:
        if is_working_day(cal, current):
            result.append(current)
        current = current.fromordinal(current.toordinal() + 1)
    return result


def month_norm_hours(cal: WorkCalendar, year: int, month: int, shift_hours: Decimal) -> Decimal:
    if month == 12:
        next_month = date(year + 1, 1, 1)
    else:
        next_month = date(year, month + 1, 1)
    first = date(year, month, 1)
    days = working_days(cal, first, next_month.fromordinal(next_month.toordinal() - 1))
    return shift_hours * len(days)


def capacity_hours(cal: WorkCalendar, day: date, people: int, shift_hours: Decimal) -> Decimal:
    if not is_working_day(cal, day):
        return Decimal(0)
    return shift_hours * people
