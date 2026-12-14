from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.db.models import Invoice, LegalEntity, MoneyAllocation, MoneyOperation, Order, PaymentStage
from bulat.domain import InvoiceStatus, MoneyDirection
from bulat.errors import InvalidInvoice, InvalidState, NotFound, StageAlreadyInvoiced
from bulat.journal import Actor, acting
from bulat.money import q2


ACTIVE_STAGE_INDEX = "uq_invoices_active_stage"


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def _number_key(number: str) -> tuple[int, int, str]:
    if number.isascii() and number.isdigit():
        return 0, int(number), ""
    return 1, 0, number


def next_invoice_number(s: Session, legal_entity_id: UUID) -> str:
    _required(s, LegalEntity, legal_entity_id)
    numbers = s.scalars(select(Invoice.number).where(Invoice.legal_entity_id == legal_entity_id)).all()
    integer_numbers = [int(number) for number in numbers if number.isascii() and number.isdigit()]
    return str(max(integer_numbers, default=0) + 1)


def _invoice_values(s: Session, order_id: UUID, amount: Decimal, issued_on: date, due_date: date | None, number: str | None, stage_id: UUID | None):
    order = _required(s, Order, order_id)
    amount = q2(Decimal(amount))
    if amount <= 0:
        raise InvalidInvoice(code="invalid_amount")
    if due_date is not None and due_date < issued_on:
        raise InvalidInvoice(code="invalid_due_date")
    if number is not None:
        number = number.strip()
        if not number:
            raise InvalidInvoice(code="invalid_number")
    return Invoice(
        legal_entity_id=order.legal_entity_id,
        counterparty_id=order.counterparty_id,
        order_id=order.id,
        payment_stage_id=stage_id,
        number=number if number is not None else next_invoice_number(s, order.legal_entity_id),
        issued_on=issued_on,
        due_date=due_date,
        amount=amount,
        vat_amount=q2(amount * order.vat_rate / (Decimal(1) + order.vat_rate)),
        status=InvoiceStatus.DRAFT,
    )


def create_invoice(s: Session, actor: Actor, order_id: UUID, *, amount: Decimal, issued_on: date, due_date: date | None = None, number: str | None = None) -> Invoice:
    invoice = _invoice_values(s, order_id, amount, issued_on, due_date, number, None)
    with acting(s, actor, action="invoice.create"):
        s.add(invoice)
        s.flush()
    return invoice


def _active_stage_invoice(s: Session, stage_id: UUID) -> Invoice | None:
    return s.scalar(select(Invoice).where(
        Invoice.payment_stage_id == stage_id, Invoice.status != InvoiceStatus.CANCELLED
    ).limit(1))


def _stage_index_violated(error: IntegrityError) -> bool:
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == ACTIVE_STAGE_INDEX


def stage_amounts(s: Session, order: Order) -> dict[UUID, Decimal]:
    all_stages = list(s.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id)).all())
    if not all_stages:
        return {}
    gross = q2(order.price_net * (Decimal(1) + order.vat_rate))
    last_position = max(item.position for item in all_stages)
    amounts = {}
    for stage in all_stages:
        if stage.position == last_position:
            amounts[stage.id] = gross - sum((q2(gross * item.share) for item in all_stages if item.id != stage.id), Decimal(0))
        else:
            amounts[stage.id] = q2(gross * stage.share)
    return amounts


def create_stage_invoice(s: Session, actor: Actor, payment_stage_id: UUID, *, issued_on: date, due_date: date | None = None, number: str | None = None) -> Invoice:
    stage = _required(s, PaymentStage, payment_stage_id)
    if _active_stage_invoice(s, stage.id) is not None:
        raise StageAlreadyInvoiced()
    order = _required(s, Order, stage.order_id)
    amount = stage_amounts(s, order)[stage.id]
    if due_date is None and stage.due_date is not None:
        due_date = max(stage.due_date, issued_on)
    invoice = _invoice_values(s, order.id, amount, issued_on, due_date, number, stage.id)
    try:
        # Предпроверка выше — для понятного ответа; гонку двух запросов ловит индекс, откатывается только точка сохранения.
        with s.begin_nested(), acting(s, actor, action="invoice.create"):
            s.add(invoice)
            s.flush()
    except IntegrityError as error:
        if _stage_index_violated(error):
            raise StageAlreadyInvoiced() from None
        raise
    return invoice


def issue_invoice(s: Session, actor: Actor, invoice_id: UUID) -> Invoice:
    invoice = _required(s, Invoice, invoice_id)
    if invoice.status is not InvoiceStatus.DRAFT:
        raise InvalidState(code="invoice_not_draft")
    with acting(s, actor, action="invoice.issue"):
        invoice.status = InvoiceStatus.ISSUED
        s.flush()
    return invoice


def cancel_invoice(s: Session, actor: Actor, invoice_id: UUID) -> Invoice:
    invoice = _required(s, Invoice, invoice_id)
    if invoice.status is InvoiceStatus.CANCELLED:
        raise InvalidState(code="invalid_status_transition")
    if invoice.status not in {InvoiceStatus.DRAFT, InvoiceStatus.ISSUED}:
        raise InvalidState(code="invalid_status_transition")
    if s.scalar(select(MoneyAllocation.id).where(MoneyAllocation.invoice_id == invoice.id).limit(1)) is not None:
        raise InvalidInvoice(code="invoice_has_payments")
    with acting(s, actor, action="invoice.cancel"):
        invoice.status = InvoiceStatus.CANCELLED
        s.flush()
    return invoice


def invoice_paid(s: Session, invoice_ids: list[UUID]) -> dict[UUID, Decimal]:
    result = {invoice_id: Decimal(0) for invoice_id in invoice_ids}
    if not invoice_ids:
        return result
    rows = s.execute(select(MoneyAllocation.invoice_id, MoneyAllocation.amount, MoneyOperation.direction).join(
        MoneyOperation, MoneyOperation.id == MoneyAllocation.operation_id
    ).where(MoneyAllocation.invoice_id.in_(invoice_ids))).all()
    for invoice_id, amount, direction in rows:
        result[invoice_id] += amount if direction is MoneyDirection.IN else -amount
    return {invoice_id: q2(amount) for invoice_id, amount in result.items()}


def payment_state(amount: Decimal, paid: Decimal) -> str:
    if paid <= 0:
        return "unpaid"
    if paid < amount:
        return "partial"
    if paid == amount:
        return "paid"
    return "overpaid"


def list_invoices(s: Session, *, order_id: UUID | None = None) -> list[Invoice]:
    query = select(Invoice)
    if order_id is not None:
        query = query.where(Invoice.order_id == order_id)
    rows = list(s.scalars(query).all())
    return sorted(rows, key=lambda invoice: (invoice.issued_on, _number_key(invoice.number), str(invoice.id)))
