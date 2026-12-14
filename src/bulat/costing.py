from datetime import date
from decimal import Decimal
from typing import Mapping, Protocol, Sequence, TypeVar
from uuid import UUID

from .domain import Coefficients, Entry, EntryCost, PayRate, PayScheme, PieceRate
from .errors import NoEffectiveRate


class _Dated(Protocol):
    valid_from: date


T = TypeVar("T", bound=_Dated)


def effective(items: Sequence[T], on: date) -> T:
    eligible = [item for item in items if item.valid_from <= on]
    if not eligible:
        raise NoEffectiveRate(detail={"on": on.isoformat()})
    return max(eligible, key=lambda item: item.valid_from)


def salary_wages(
    monthly: Decimal,
    norm_hours: Decimal,
    marked_hours: Decimal,
    hours: Decimal,
) -> Decimal:
    denominator = max(norm_hours, marked_hours)
    if denominator == 0:
        return Decimal(0)
    return monthly * hours / denominator


def salary_unmarked_wages(
    monthly: Decimal,
    norm_hours: Decimal,
    marked_hours: Decimal,
) -> Decimal:
    denominator = max(norm_hours, marked_hours)
    if denominator == 0:
        return monthly
    return monthly * (denominator - marked_hours) / denominator


def cost_entries(
    entries: Sequence[Entry],
    pay_rates: Mapping[UUID, Sequence[PayRate]],
    piece_rates: Mapping[UUID, Sequence[PieceRate]],
    coefficients: Sequence[Coefficients],
    month_norm_hours: Mapping[tuple[UUID, int, int], Decimal],
    month_marked_hours: Mapping[tuple[UUID, int, int], Decimal],
) -> list[EntryCost]:
    result = []
    for entry in entries:
        day = entry.work_date
        rate = effective(pay_rates.get(entry.worker_id, ()), day)
        if rate.scheme is PayScheme.HOURLY:
            wages = rate.amount * entry.hours
        elif rate.scheme is PayScheme.PIECE:
            quantity = entry.quantity
            if entry.order_id is None or quantity is None or quantity <= 0:
                wages = Decimal(0)
            else:
                piece_rate = effective(piece_rates.get(entry.section_id, ()), day)
                wages = piece_rate.rate * quantity
        else:
            month_key = (entry.worker_id, day.year, day.month)
            wages = salary_wages(
                rate.amount,
                month_norm_hours[month_key],
                month_marked_hours[month_key],
                entry.hours,
            )
        coefficient = effective(coefficients, day)
        result.append(
            EntryCost(
                entry=entry,
                wages=wages,
                charges=wages * coefficient.payroll_charges,
                overhead=wages * coefficient.overhead,
            )
        )
    return result
