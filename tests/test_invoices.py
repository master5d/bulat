from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from bulat.country.ru import complete_inn
from bulat.db.models import JournalEntry, LegalEntity
from bulat.domain import InvoiceStatus, MoneyCategory, MoneyDirection
from bulat.errors import InvalidInvoice, InvalidState
from bulat.journal import Actor
from bulat.services.accounts import AllocationInput, OperationInput, allocate_operation, import_statement
from bulat.services.invoices import (
    cancel_invoice,
    create_invoice,
    create_stage_invoice,
    invoice_paid,
    issue_invoice,
    list_invoices,
    next_invoice_number,
    payment_state,
)
from bulat.services.orders import PaymentStageInput, create_order, replace_payment_stages
from bulat.services.settings import create_legal_entity
from factories import make_bank_account, make_order


ACTOR = Actor("human", "test")
DAY = date(2026, 11, 1)


def _stages(session, order, shares=("0.3333", "0.3333", "0.3334"), due_date=None):
    return replace_payment_stages(session, ACTOR, order.id, [
        PaymentStageInput(f"Этап {position}", D(share), due_date) for position, share in enumerate(shares, 1)
    ])


def _invoice(session, order, amount="10", **kw):
    return create_invoice(session, ACTOR, order.id, amount=D(amount), issued_on=kw.pop("issued_on", DAY), **kw)


def _bank_account(session, order):
    return make_bank_account(session, session.get(LegalEntity, order.legal_entity_id))


def _pay(session, account, invoice, amount, direction):
    operations = [OperationInput(DAY, direction, D(amount))]
    operation = import_statement(session, ACTOR, account.id, period_start=DAY, period_end=DAY, operations=operations).created[0]
    allocate_operation(session, ACTOR, operation.id, [AllocationInput(D(amount), MoneyCategory.CLIENT_RECEIPT, invoice_id=invoice.id)])
    return invoice_paid(session, [invoice.id])[invoice.id]


def test_stage_invoices_sum_to_gross_price(session):
    order = make_order(session, price_net=D("1000.00"))
    stages = _stages(session, order)
    # Последний этап закрывает остаток, в каком бы порядке ни выставлялись счета.
    by_position = {stage.position: create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY) for stage in reversed(stages)}
    invoices = [by_position[position] for position in sorted(by_position)]
    assert [invoice.amount for invoice in invoices] == [D("399.96"), D("399.96"), D("400.08")]
    assert [invoice.vat_amount for invoice in invoices] == [D("66.66"), D("66.66"), D("66.68")]
    assert sum(invoice.amount for invoice in invoices) == D("1200.00")
    assert sum(invoice.vat_amount for invoice in invoices) == D("200.00")
    assert {(invoice.status, invoice.order_id, invoice.legal_entity_id) for invoice in invoices} == {
        (InvoiceStatus.DRAFT, order.id, order.legal_entity_id),
    }


def test_manual_invoice_vat(session):
    order = make_order(session)
    assert _invoice(session, order, "1200").vat_amount == D("200.00")
    sole_trader = create_legal_entity(session, ACTOR, name="ИП Демо", tax_id=complete_inn("0012345678"), vat_mode="usn")
    usn_order = create_order(
        session, ACTOR, number="U-1", legal_entity_id=sole_trader.id, counterparty_id=order.counterparty_id,
        title="Заказ ИП", price_net=D("500"), vat_rate=D("0"), estimate_date=DAY,
    )
    invoice = _invoice(session, usn_order, "500")
    assert (invoice.amount, invoice.vat_amount, invoice.legal_entity_id) == (D("500.00"), D("0.00"), sole_trader.id)


def test_invoice_numbers_per_entity(session):
    order = make_order(session, "N-1")
    assert [_invoice(session, order).number for _ in range(2)] == ["1", "2"]
    assert _invoice(session, order, number="15").number == "15"
    assert _invoice(session, order).number == "16"
    assert _invoice(session, order, number="Д-7").number == "Д-7"
    assert _invoice(session, order).number == "17"
    with pytest.raises(IntegrityError):
        with session.begin_nested():
            _invoice(session, order, number="15")
    # make_order заводит новое юрлицо: у него своя нумерация.
    other = make_order(session, "N-2")
    assert other.legal_entity_id != order.legal_entity_id
    assert next_invoice_number(session, other.legal_entity_id) == "1"
    assert _invoice(session, other).number == "1"
    assert next_invoice_number(session, order.legal_entity_id) == "18"


def test_invoice_lifecycle(session):
    order = make_order(session)
    [stage] = _stages(session, order, shares=("1",))
    invoice = create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY)
    assert invoice.status is InvoiceStatus.DRAFT
    assert issue_invoice(session, ACTOR, invoice.id).status is InvoiceStatus.ISSUED
    with pytest.raises(InvalidState) as error:
        issue_invoice(session, ACTOR, invoice.id)
    assert error.value.code == "invoice_not_draft"
    assert cancel_invoice(session, ACTOR, invoice.id).status is InvoiceStatus.CANCELLED
    with pytest.raises(InvalidState) as error:
        cancel_invoice(session, ACTOR, invoice.id)
    assert error.value.code == "invalid_status_transition"
    again = create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY)
    assert (again.payment_stage_id, again.status, again.amount) == (stage.id, InvoiceStatus.DRAFT, invoice.amount)
    draft = _invoice(session, order)
    assert cancel_invoice(session, ACTOR, draft.id).status is InvoiceStatus.CANCELLED
    actions = session.scalars(select(JournalEntry.action).where(
        JournalEntry.entity == "invoices", JournalEntry.entity_id == str(invoice.id)).order_by(JournalEntry.id)).all()
    assert actions == ["invoice.create", "invoice.issue", "invoice.cancel"]


def test_list_invoices_order_and_filter(session):
    order, other = make_order(session, "L-1"), make_order(session, "L-2")
    later = _invoice(session, order, issued_on=date(2026, 11, 5))
    earlier = _invoice(session, order, issued_on=date(2026, 11, 3))
    foreign = _invoice(session, other)
    assert list_invoices(session, order_id=order.id) == [earlier, later]
    assert set(list_invoices(session)) == {earlier, later, foreign}


def test_stage_already_invoiced(session):
    order = make_order(session)
    stage = _stages(session, order)[0]
    first = create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY)
    with pytest.raises(InvalidInvoice) as error:
        create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY)
    assert error.value.code == "stage_already_invoiced"
    issue_invoice(session, ACTOR, first.id)
    with pytest.raises(InvalidInvoice) as error:
        create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY)
    assert error.value.code == "stage_already_invoiced"


def test_due_date_not_before_issue(session):
    order = make_order(session)
    with pytest.raises(InvalidInvoice) as error:
        create_invoice(session, ACTOR, order.id, amount=D("10"), issued_on=date(2026, 11, 2), due_date=DAY)
    assert error.value.code == "invalid_due_date"
    assert _invoice(session, order, due_date=DAY).due_date == DAY
    [stage] = _stages(session, order, shares=("1",), due_date=date(2026, 11, 10))
    assert create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY).due_date == date(2026, 11, 10)


def test_paid_and_state(session):
    order = make_order(session)
    invoice = _invoice(session, order, "1200")
    issue_invoice(session, ACTOR, invoice.id)
    account = _bank_account(session, order)
    assert invoice_paid(session, [invoice.id]) == {invoice.id: D("0")}
    assert payment_state(invoice.amount, D("0")) == "unpaid"
    assert payment_state(invoice.amount, D("-100")) == "unpaid"
    steps = [
        ("500", MoneyDirection.IN, "500", "partial"),
        ("700", MoneyDirection.IN, "1200", "paid"),
        ("100", MoneyDirection.OUT, "1100", "partial"),  # возврат клиенту
        ("300", MoneyDirection.IN, "1400", "overpaid"),
    ]
    for amount, direction, paid, state in steps:
        got = _pay(session, account, invoice, amount, direction)
        assert (got, payment_state(invoice.amount, got)) == (D(paid), state)


def test_cancel_refused_with_payments(session):
    order = make_order(session)
    invoice = _invoice(session, order)
    issue_invoice(session, ACTOR, invoice.id)
    _pay(session, _bank_account(session, order), invoice, "10", MoneyDirection.IN)
    with pytest.raises(InvalidInvoice) as error:
        cancel_invoice(session, ACTOR, invoice.id)
    assert error.value.code == "invoice_has_payments"
    assert invoice.status is InvoiceStatus.ISSUED


def test_stage_invoice_after_stage_due_date(session):
    # Аванс забыли выставить вовремя: срок этапа прошёл. Без явного срока счёт берёт срок не раньше дня счёта;
    # явный срок раньше дня счёта — по-прежнему ошибка; у этапа без срока и счёт без срока.
    order = make_order(session, "S-1")
    first, second = _stages(session, order, shares=("0.5", "0.5"), due_date=date(2026, 10, 20))
    assert create_stage_invoice(session, ACTOR, first.id, issued_on=DAY).due_date == DAY
    with pytest.raises(InvalidInvoice) as error:
        create_stage_invoice(session, ACTOR, second.id, issued_on=DAY, due_date=date(2026, 10, 25))
    assert error.value.code == "invalid_due_date"
    [undated] = _stages(session, make_order(session, "S-2"), shares=("1",))
    assert create_stage_invoice(session, ACTOR, undated.id, issued_on=DAY).due_date is None


def test_manual_number_trimmed_and_not_blank(session):
    # Пустой номер нашёлся бы почти в любом назначении платежа — такой счёт не заводится; пробелы по краям — не номер.
    order = make_order(session, "B-1")
    for blank in ("", "  "):
        with pytest.raises(InvalidInvoice) as error:
            _invoice(session, order, number=blank)
        assert error.value.code == "invalid_number"
    assert _invoice(session, order, number=" 7 ").number == "7"
    assert _invoice(session, order).number == "8"
    [stage] = _stages(session, order, shares=("1",))
    with pytest.raises(InvalidInvoice) as error:
        create_stage_invoice(session, ACTOR, stage.id, issued_on=DAY, number=" ")
    assert error.value.code == "invalid_number"


def test_list_invoices_numbers_in_numeric_order(session):
    # В один день номера идут по числу («9» раньше «10»), номера не из цифр — после них.
    order = make_order(session, "L-3")
    numbers = [_invoice(session, order).number for _ in range(10)]
    _invoice(session, order, number="Д-7")
    assert [invoice.number for invoice in list_invoices(session, order_id=order.id)] == numbers + ["Д-7"]
