from datetime import date
from decimal import Decimal

from bulat.domain import AccountKind, MoneyCategory, MoneyDirection
from bulat.profit import (
    ALL_SOURCES,
    Base,
    MoneyLine,
    MonthCoverage,
    Period,
    base_months,
    base_profit,
    covers,
    month_of,
    profit_for,
    rolling_period,
)


def line(day, source, direction, amount, category, vat=None, vat_payer=False):
    return MoneyLine(
        day, source, direction, Decimal(str(amount)), vat, vat_payer, category
    )


def test_month_and_base_months():
    assert month_of(date(2026, 11, 20)) == Period(date(2026, 11, 1), date(2026, 11, 30))
    months = base_months(date(2026, 11, 20))
    assert len(months) == 6
    assert months[0] == Period(date(2026, 5, 1), date(2026, 5, 31))
    assert months[-1] == Period(date(2026, 10, 1), date(2026, 10, 31))
    assert base_months(date(2026, 1, 15))[0] == Period(date(2025, 7, 1), date(2025, 7, 31))
    assert base_months(date(2026, 1, 15))[-1] == Period(date(2025, 12, 1), date(2025, 12, 31))


def test_rolling_period():
    assert rolling_period(date(2026, 11, 20)) == Period(date(2026, 8, 21), date(2026, 11, 20))
    assert rolling_period(date(2026, 5, 31)) == Period(date(2026, 3, 1), date(2026, 5, 31))


def test_covers():
    p = Period(date(2026, 11, 1), date(2026, 11, 30))
    assert covers([Period(date(2026, 11, 1), date(2026, 11, 10)), Period(date(2026, 11, 11), date(2026, 11, 30))], p)
    assert not covers([Period(date(2026, 11, 1), date(2026, 11, 10)), Period(date(2026, 11, 12), date(2026, 11, 30))], p)
    assert covers([Period(date(2026, 10, 15), date(2026, 11, 20)), Period(date(2026, 11, 5), date(2026, 12, 3))], p)
    assert not covers([], p)


def test_profit_categories_and_signs():
    d = date(2026, 11, 15)
    rows = [
        line(d, AccountKind.BANK, MoneyDirection.IN, 1000, MoneyCategory.CLIENT_RECEIPT),
        line(d, AccountKind.BANK, MoneyDirection.IN, 50, MoneyCategory.MATERIALS),
        line(d, AccountKind.BANK, MoneyDirection.IN, 1000, MoneyCategory.LOAN),
        line(d, AccountKind.BANK, MoneyDirection.IN, 70, None),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 300, MoneyCategory.SALARY),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 200, MoneyCategory.MATERIALS),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 100, MoneyCategory.CLIENT_RECEIPT),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 500, MoneyCategory.EQUIPMENT),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 400, MoneyCategory.TRANSFER),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 30, None),
    ]
    figure = profit_for(rows, month_of(d))
    assert figure.receipts == Decimal("900")
    assert figure.write_offs[MoneyCategory.SALARY] == Decimal("300")
    assert figure.write_offs[MoneyCategory.MATERIALS] == Decimal("150")
    assert figure.operating_profit == Decimal("450")
    assert figure.equipment == Decimal("500")
    assert figure.excluded == {MoneyCategory.LOAN: Decimal("1000"), MoneyCategory.TRANSFER: Decimal("-400"), MoneyCategory.OWNER: Decimal(0), MoneyCategory.TAX: Decimal(0)}
    assert (figure.unallocated_count, figure.unallocated_in, figure.unallocated_out, figure.vat_unknown) == (2, Decimal("70"), Decimal("30"), 0)


def test_profit_vat_by_payer():
    d = date(2026, 11, 15)
    figure = profit_for([
        line(d, AccountKind.BANK, MoneyDirection.IN, 1200, MoneyCategory.CLIENT_RECEIPT, Decimal("200"), True),
        line(d, AccountKind.BANK, MoneyDirection.IN, 1200, MoneyCategory.CLIENT_RECEIPT, Decimal("200")),
        line(d, AccountKind.BANK, MoneyDirection.OUT, 600, MoneyCategory.MATERIALS, None, True),
    ], month_of(d))
    assert figure.receipts == Decimal("2200")
    assert figure.write_offs[MoneyCategory.MATERIALS] == Decimal("600")
    assert figure.operating_profit == Decimal("1600")
    assert figure.vat_unknown == 1


def test_profit_period_and_sources():
    figure = profit_for([
        line(date(2026, 10, 31), AccountKind.BANK, MoneyDirection.IN, 100, MoneyCategory.CLIENT_RECEIPT),
        line(date(2026, 11, 30), AccountKind.BANK, MoneyDirection.IN, 200, MoneyCategory.CLIENT_RECEIPT),
        line(date(2026, 11, 30), AccountKind.CASH, MoneyDirection.IN, 300, MoneyCategory.CLIENT_RECEIPT),
    ], month_of(date(2026, 11, 30)), frozenset({AccountKind.BANK}))
    assert figure.receipts == Decimal("200")


def coverage(months, cash_missing=None):
    return [MonthCoverage(p, i != 1, i != cash_missing) for i, p in enumerate(months)]


def monthly_rows(months, amounts):
    return [line(p.start, AccountKind.BANK, MoneyDirection.IN, amount, MoneyCategory.CLIENT_RECEIPT) for p, amount in zip(months, amounts)]


def test_base_skips_months_without_bank():
    months = base_months(date(2026, 11, 20))
    result = base_profit(monthly_rows(months, [100, 999, 200, 300, 400, 500]), coverage(months))
    assert result.per_month == Decimal("300")
    assert result.missing == [months[1]]
    assert len(result.months) == 5
    assert result.without_cash is False
    assert result.sources == ALL_SOURCES


def test_base_without_cash():
    months = base_months(date(2026, 11, 20))
    rows = monthly_rows(months, [100, 999, 200, 300, 400, 500])
    rows.append(line(months[4].start, AccountKind.CASH, MoneyDirection.IN, 1000, MoneyCategory.CLIENT_RECEIPT))
    result = base_profit(rows, coverage(months, cash_missing=3))
    assert result.without_cash is True
    assert result.sources == frozenset({AccountKind.BANK})
    assert result.per_month == Decimal("300")


def test_no_base_without_statements():
    months = base_months(date(2026, 11, 20))
    result = base_profit([], [MonthCoverage(p, False, True) for p in months])
    assert result.months == []
    assert result.per_month is None
    assert result.missing == months
    assert result.without_cash is False
