from collections.abc import Callable, Sequence
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from zoneinfo import ZoneInfo


_DAY = timedelta(days=1)
_CENT = Decimal("0.01")


def work_window(
    day: date, shift_start: time, shift_hours: Decimal, breaks: Sequence[tuple[time, time]], tz: ZoneInfo,
) -> tuple[datetime, datetime]:
    start = datetime.combine(day, shift_start, tzinfo=tz)
    end = start + timedelta(microseconds=int(shift_hours * 3_600_000_000))
    if end <= start:
        return start, start

    # Проходим перерывы по порядку: один перерыв может удлинить окно до следующего.
    # Перекрывающиеся перерывы не суммируются дважды.
    intervals = []
    for d in (day - _DAY, day, day + _DAY):
        for a, b in breaks:
            if a == b:
                continue
            left = datetime.combine(d, a, tzinfo=tz)
            right = datetime.combine(d + _DAY if b < a else d, b, tzinfo=tz)
            if right > start:
                intervals.append((max(start, left), right))
    covered_until = start
    for left, right in sorted(intervals):
        if left >= end:
            break
        end += max(timedelta(), right - max(left, covered_until))
        covered_until = max(covered_until, right)
    return start, end


def working_hours_between(
    a: datetime, b: datetime, *, windows: Callable[[date], tuple[datetime, datetime] | None], tz: ZoneInfo,
) -> Decimal:
    start, end = a.astimezone(timezone.utc), b.astimezone(timezone.utc)
    if end <= start:
        return Decimal("0.00")
    # Перебор — по датам пояса цеха, а не пояса аргументов; день до и день после нужны для смены за полночь.
    day = a.astimezone(tz).date() - _DAY
    last = b.astimezone(tz).date() + _DAY
    total = timedelta()
    covered_until = start
    while day <= last:
        window = windows(day)
        if window is not None:
            left, right = (value.astimezone(timezone.utc) for value in window)
            right = min(end, right)
            total += max(timedelta(), right - max(covered_until, left))
            covered_until = max(covered_until, right)
        day += _DAY
    seconds = Decimal(total.days * 86_400 + total.seconds) + Decimal(total.microseconds).scaleb(-6)
    return (seconds / 3600).quantize(_CENT, rounding=ROUND_HALF_UP)
