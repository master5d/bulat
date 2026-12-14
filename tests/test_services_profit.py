from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from bulat.country.ru import complete_inn
from bulat.db.models import JournalEntry, MoneyOperation
from bulat.domain import AccountKind, MoneyCategory, MoneyDirection
from bulat.errors import NotFound
from bulat.journal import Actor
from bulat.profit import Period
from bulat.services.accounts import AllocationInput, OperationInput, allocate_operation, create_account, import_statement
from bulat.services.allocation import import_and_allocate
from bulat.services.profit import money_lines, profit_report
from bulat.services.settings import create_legal_entity, set_started_on
from factories import make_bank_account, make_cash_account, make_legal_entity, make_shop


ACTOR = Actor("human", "profit-tests")
IN, OUT = MoneyDirection.IN, MoneyDirection.OUT
AS_OF = date(2026, 11, 20)
NOV_1, NOV_30 = date(2026, 11, 1), date(2026, 11, 30)


def _statement(session, account, start, end, operations=()):
    return import_statement(
        session, ACTOR, account.id, period_start=start, period_end=end,
        operations=list(operations),
    )


def _months():
    return [
        Period(date(2026, 5, 1), date(2026, 5, 31)),
        Period(date(2026, 6, 1), date(2026, 6, 30)),
        Period(date(2026, 7, 1), date(2026, 7, 31)),
        Period(date(2026, 8, 1), date(2026, 8, 31)),
        Period(date(2026, 9, 1), date(2026, 9, 30)),
        Period(date(2026, 10, 1), date(2026, 10, 31)),
    ]


def _sole_trader(session):
    return create_legal_entity(session, ACTOR, name="ИП Демо", tax_id=complete_inn("0012345678"), vat_mode="usn")


def _receipt(session, operation):
    allocate_operation(session, ACTOR, operation.id, [AllocationInput(operation.amount, MoneyCategory.CLIENT_RECEIPT)])


def test_month_and_rolling_periods(session):
    make_shop(session)
    bank = make_bank_account(session, make_legal_entity(session))
    _statement(session, bank, NOV_1, NOV_30, [
        OperationInput(date(2026, 11, 20), IN, D("1000"), external_id="nov-20"),
        OperationInput(date(2026, 11, 21), IN, D("2000"), external_id="nov-21"),
    ])
    for operation in session.scalars(select(MoneyOperation)).all():
        _receipt(session, operation)
    report = profit_report(session, AS_OF)
    assert report.month.period == Period(date(2026, 11, 1), date(2026, 11, 20))
    assert report.rolling.period == Period(date(2026, 8, 21), date(2026, 11, 20))
    # Операция 11-21 — после даты отчёта: ни в месяц, ни в скользящее.
    assert (report.month.receipts, report.rolling.receipts) == (D("1000"), D("1000"))


def test_base_needs_every_day_of_bank(session):
    make_shop(session)
    bank = make_bank_account(session, make_legal_entity(session))
    may, june, july, *rest = _months()
    receipt = _statement(session, bank, may.start, may.end, [OperationInput(date(2026, 5, 10), IN, D("600"), external_id="may")])
    _receipt(session, receipt.created[0])
    _statement(session, bank, june.start, date(2026, 6, 15))
    _statement(session, bank, date(2026, 6, 16), june.end)
    for period in rest:
        _statement(session, bank, period.start, period.end)
    set_started_on(session, ACTOR, date(2026, 11, 1))
    report = profit_report(session, AS_OF)
    assert report.base.months == [may, june, *rest]
    assert report.base.missing == [july]
    # Строки базы грузятся с начала первого месяца базы: майский приход делится на пять вошедших месяцев.
    assert report.base.per_month == D("120")


def test_account_opened_mid_base(session):
    make_shop(session)
    entity = make_legal_entity(session)
    first = make_bank_account(session, entity)
    second = create_account(
        session, ACTOR, name="Второй банк", kind=AccountKind.BANK, legal_entity_id=entity.id,
        number="00702810000000000002", opened_on=date(2026, 9, 15),
    )
    for period in _months():
        _statement(session, first, period.start, period.end)
    set_started_on(session, ACTOR, date(2026, 11, 1))
    _statement(session, second, date(2026, 10, 1), date(2026, 10, 31))
    # Без сентябрьской выписки второго счёта сентябрь не покрыт.
    september = _months()[4]
    assert profit_report(session, AS_OF).base.missing == [september]
    _statement(session, second, date(2026, 9, 15), date(2026, 9, 30))
    base = profit_report(session, AS_OF).base
    assert (base.months, base.missing) == (_months(), [])


def test_no_base(session):
    # Без строки цеха базы нет и ошибки нет.
    assert profit_report(session, AS_OF).base is None
    make_shop(session)
    assert profit_report(session, AS_OF).base is None
    set_started_on(session, ACTOR, date(2026, 11, 1))
    base = profit_report(session, AS_OF).base
    assert (base.per_month, base.months, base.missing) == (None, [], _months())


def test_without_cash_comparable(session):
    make_shop(session)
    bank = make_bank_account(session, make_legal_entity(session))
    cash = make_cash_account(session)
    for period in _months():
        _statement(session, bank, period.start, period.end)
        if period.start.month != 10:
            _statement(session, cash, period.start, period.end)
    result = _statement(session, cash, NOV_1, NOV_30, [OperationInput(date(2026, 11, 10), IN, D("1000"), external_id="cash-1")])
    _receipt(session, result.created[0])
    set_started_on(session, ACTOR, date(2026, 11, 1))
    report = profit_report(session, AS_OF)
    assert report.base.without_cash is True
    assert report.base.sources == {AccountKind.BANK}
    assert report.comparable_month.sources == report.comparable_rolling.sources == {AccountKind.BANK}
    assert report.month.receipts - report.comparable_month.receipts == D("1000")
    assert report.rolling.receipts - report.comparable_rolling.receipts == D("1000")


def test_internal_transfer_does_not_move_profit(session):
    make_shop(session)
    company = make_legal_entity(session)
    company_bank = make_bank_account(session, company)
    sole = _sole_trader(session)
    sole_bank = create_account(
        session, ACTOR, name="Банк ИП", kind=AccountKind.BANK, legal_entity_id=sole.id, number="00702810000000000002",
    )
    cash = make_cash_account(session, company)
    receipt = _statement(session, company_bank, NOV_1, NOV_30, [OperationInput(date(2026, 11, 1), IN, D("1000"), external_id="receipt")])
    _receipt(session, receipt.created[0])
    before = profit_report(session, AS_OF).month

    def load(account, direction, amount, external_id, tax_id, number=None):
        operation = OperationInput(
            date(2026, 11, 10), direction, D(amount), external_id=external_id,
            counterparty_tax_id=tax_id, counterparty_account=number,
        )
        return import_and_allocate(session, ACTOR, account.id, period_start=NOV_1, period_end=NOV_30, operations=[operation])[1]

    reports = [
        load(company_bank, OUT, "200000", "to-ip", sole.tax_id, sole_bank.number),
        load(sole_bank, IN, "200000", "from-ooo", company.tax_id, company_bank.number),
        load(company_bank, OUT, "15000", "cash-out", company.tax_id),
        load(cash, IN, "15000", "cash-in", company.tax_id),
    ]
    assert [(report.by_rules, report.queue) for report in reports] == [(1, 0)] * 4
    after = profit_report(session, AS_OF).month
    assert (after.operating_profit, after.receipts, after.unallocated_count) == (
        before.operating_profit, before.receipts, before.unallocated_count,
    )
    assert after.excluded[MoneyCategory.TRANSFER] == 0


def test_reimport_keeps_profit(session):
    make_shop(session)
    bank = make_bank_account(session, make_legal_entity(session))
    operations = [OperationInput(date(2026, 11, 10), IN, D("1000"), external_id="same")]
    first = _statement(session, bank, NOV_1, NOV_30, operations)
    _receipt(session, first.created[0])
    before = profit_report(session, AS_OF).month
    again = _statement(session, bank, NOV_1, NOV_30, operations)
    assert (again.created, again.duplicates) == ([], 1)
    assert profit_report(session, AS_OF).month == before


def test_split_vat_share(session):
    make_shop(session)
    payer = make_bank_account(session, make_legal_entity(session))
    simple = create_account(
        session, ACTOR, name="Банк ИП", kind=AccountKind.BANK, legal_entity_id=_sole_trader(session).id,
        number="00702810000000000002",
    )
    split = [AllocationInput(D("600"), MoneyCategory.MATERIALS), AllocationInput(D("600"), MoneyCategory.RENT)]
    paid = _statement(session, payer, NOV_1, NOV_30, [
        OperationInput(date(2026, 11, 10), OUT, D("1200"), external_id="vat", vat_amount=D("200")),
        OperationInput(date(2026, 11, 12), IN, D("300"), external_id="open", vat_amount=D("50")),
    ])
    allocate_operation(session, ACTOR, paid.created[0].id, split)
    usn = _statement(session, simple, NOV_1, NOV_30, [
        OperationInput(date(2026, 11, 25), OUT, D("1200"), external_id="usn", vat_amount=D("200")),
    ])
    allocate_operation(session, ACTOR, usn.created[0].id, split)
    month = profit_report(session, AS_OF).month
    assert (month.write_offs[MoneyCategory.MATERIALS], month.write_offs[MoneyCategory.RENT]) == (D("500"), D("500"))
    # НДС строки — доля НДС операции при любом режиме; режим учитывает расчёт прибыли по vat_payer.
    lines = money_lines(session, NOV_1, NOV_30)
    assert [(line.day.day, line.category, line.amount, line.vat, line.vat_payer) for line in lines] == [
        (10, MoneyCategory.MATERIALS, D("600"), D("100"), True),
        (10, MoneyCategory.RENT, D("600"), D("100"), True),
        (12, None, D("300"), D("50"), True),
        (25, MoneyCategory.MATERIALS, D("600"), D("100"), False),
        (25, MoneyCategory.RENT, D("600"), D("100"), False),
    ]
    # У неплательщика сумма идёт в прибыль целиком.
    late = profit_report(session, date(2026, 11, 30)).month
    assert (late.write_offs[MoneyCategory.MATERIALS], late.write_offs[MoneyCategory.RENT]) == (D("1100"), D("1100"))


def test_set_started_on_journaled(session):
    with pytest.raises(NotFound):
        set_started_on(session, ACTOR, date(2026, 11, 1))
    make_shop(session)
    assert set_started_on(session, ACTOR, date(2026, 11, 1)).started_on == date(2026, 11, 1)
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "shop.started_on")).one()
    assert (entry.entity, entry.actor) == ("shop_settings", "human:profit-tests")
