from datetime import date, datetime, time, timedelta
from decimal import Decimal, ROUND_HALF_UP
from typing import Sequence
from zoneinfo import ZoneInfo

from .errors import InvalidInterval


def _duration_hours(duration: timedelta) -> Decimal:
    seconds = Decimal(duration.days * 86400 + duration.seconds)
    seconds += Decimal(duration.microseconds) / Decimal(1_000_000)
    return seconds / Decimal(3600)


def paid_hours(
    started_at: datetime,
    ended_at: datetime,
    tz: ZoneInfo,
    unpaid_breaks: Sequence[tuple[time, time]],
) -> Decimal:
    if started_at.tzinfo is None or ended_at.tzinfo is None:
        raise InvalidInterval()
    start = started_at.astimezone(tz)
    end = ended_at.astimezone(tz)
    if end <= start:
        raise InvalidInterval()

    unpaid = timedelta(0)
    current = start.date()
    last = end.date()
    while current <= last:
        for break_start, break_end in unpaid_breaks:
            break_interval_start = datetime.combine(current, break_start, tzinfo=tz)
            break_interval_end = datetime.combine(current, break_end, tzinfo=tz)
            overlap_start = max(start, break_interval_start)
            overlap_end = min(end, break_interval_end)
            if overlap_end > overlap_start:
                unpaid += overlap_end - overlap_start
        current += timedelta(days=1)

    result = _duration_hours(end - start - unpaid)
    return result.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def work_date(started_at: datetime, tz: ZoneInfo) -> date:
    if started_at.tzinfo is None:
        raise InvalidInterval()
    return started_at.astimezone(tz).date()
