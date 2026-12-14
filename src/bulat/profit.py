import calendar
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date, timedelta
from decimal import Decimal

from .domain import AccountKind, MoneyCategory, MoneyDirection


PROFIT_METHOD = "operating_profit_v1"
OPERATING = frozenset(
    {
        MoneyCategory.SALARY,
        MoneyCategory.PAYROLL_TAX,
        MoneyCategory.MATERIALS,
        MoneyCategory.PURCHASED,
        MoneyCategory.SUBCONTRACT,
        MoneyCategory.LOGISTICS,
        MoneyCategory.RENT,
        MoneyCategory.UTILITIES,
        MoneyCategory.CONSUMABLES,
        MoneyCategory.OTHER_OPERATING,
    }
)
EXCLUDED = frozenset(
    {
        MoneyCategory.LOAN,
        MoneyCategory.OWNER,
        MoneyCategory.TRANSFER,
        MoneyCategory.TAX,
    }
)
ALL_SOURCES = frozenset({AccountKind.BANK, AccountKind.CASH})
_ZERO = Decimal(0)


@dataclass(frozen=True, order=True)
class Period:
    start: date
    end: date


@dataclass(frozen=True)
class MoneyLine:
    day: date
    source: AccountKind
    direction: MoneyDirection
    amount: Decimal
    vat: Decimal | None
    vat_payer: bool
    category: MoneyCategory | None


@dataclass(frozen=True)
class ProfitFigure:
    period: Period
    sources: frozenset[AccountKind]
    receipts: Decimal
    write_offs: dict[MoneyCategory, Decimal]
    operating_profit: Decimal
    equipment: Decimal
    excluded: dict[MoneyCategory, Decimal]
    unallocated_count: int
    unallocated_in: Decimal
    unallocated_out: Decimal
    vat_unknown: int


@dataclass(frozen=True)
class MonthCoverage:
    period: Period
    bank: bool
    cash: bool


@dataclass(frozen=True)
class Base:
    months: list[Period]
    missing: list[Period]
    sources: frozenset[AccountKind]
    without_cash: bool
    figures: list[ProfitFigure]
    per_month: Decimal | None


def _shift_month(day: date, months: int) -> date:
    month_index = day.year * 12 + day.month - 1 + months
    year, month_index = divmod(month_index, 12)
    month = month_index + 1
    last_day = calendar.monthrange(year, month)[1]
    return date(year, month, min(day.day, last_day))


def month_of(day: date) -> Period:
    return Period(day.replace(day=1), day.replace(day=calendar.monthrange(day.year, day.month)[1]))


def base_months(started_on: date) -> list[Period]:
    first = started_on.replace(day=1)
    return [month_of(_shift_month(first, offset)) for offset in range(-6, 0)]


def rolling_period(as_of: date) -> Period:
    return Period(_shift_month(as_of, -3) + timedelta(days=1), as_of)


def covers(periods: Iterable[Period], need: Period) -> bool:
    cursor = need.start
    for period in sorted(periods, key=lambda item: item.start):
        if period.end < cursor:
            continue
        if period.start > cursor:
            return False
        cursor = max(cursor, period.end + timedelta(days=1))
        if cursor > need.end:
            return True
    return False


def profit_for(
    lines: Sequence[MoneyLine],
    period: Period,
    sources: frozenset[AccountKind] = ALL_SOURCES,
) -> ProfitFigure:
    write_offs = {category: _ZERO for category in OPERATING}
    excluded = {category: _ZERO for category in EXCLUDED}
    receipts = _ZERO
    equipment = _ZERO
    unallocated_count = 0
    unallocated_in = _ZERO
    unallocated_out = _ZERO
    vat_unknown = 0

    for line in lines:
        if not (period.start <= line.day <= period.end) or line.source not in sources:
            continue
        sign = 1 if line.direction is MoneyDirection.IN else -1
        net = line.amount - line.vat if line.vat_payer and line.vat is not None else line.amount
        if line.category is None:
            unallocated_count += 1
            if line.direction is MoneyDirection.IN:
                unallocated_in += line.amount
            else:
                unallocated_out += line.amount
            continue
        if line.vat_payer and line.vat is None and (
            line.category is MoneyCategory.CLIENT_RECEIPT
            or line.category in OPERATING
            or line.category is MoneyCategory.EQUIPMENT
        ):
            vat_unknown += 1
        signed_net = net if sign == 1 else -net
        if line.category is MoneyCategory.CLIENT_RECEIPT:
            receipts += signed_net
        elif line.category in OPERATING:
            write_offs[line.category] -= signed_net
        elif line.category is MoneyCategory.EQUIPMENT:
            equipment -= signed_net
        elif line.category in EXCLUDED:
            excluded[line.category] += signed_net

    return ProfitFigure(
        period,
        sources,
        receipts,
        write_offs,
        receipts - sum(write_offs.values(), _ZERO),
        equipment,
        excluded,
        unallocated_count,
        unallocated_in,
        unallocated_out,
        vat_unknown,
    )


def base_profit(lines: Sequence[MoneyLine], coverage: list[MonthCoverage]) -> Base:
    months = [item.period for item in coverage if item.bank]
    missing = [item.period for item in coverage if not item.bank]
    without_cash = any(not item.cash for item in coverage if item.bank)
    sources = frozenset({AccountKind.BANK}) if without_cash else ALL_SOURCES
    figures = [profit_for(lines, period, sources) for period in months]
    per_month = (
        sum((figure.operating_profit for figure in figures), _ZERO) / Decimal(len(figures))
        if figures
        else None
    )
    return Base(months, missing, sources, without_cash, figures, per_month)
