"""Очередь исходящих (D7, D13): напоминание об оплате ложится строкой в outbox, письма не отправляются."""

from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bulat.db.models import DEFAULT_SHOP_TIMEZONE, Invoice, Outbox, ShopSettings
from bulat.domain import InvoiceStatus
from bulat.errors import InvoiceNotOpen, NotFound
from bulat.journal import Actor, acting
from bulat.services.invoices import invoice_paid
from bulat.services.reports import _local_date

PAYMENT_REMINDER = "payment_reminder"


def queue_reminder(s: Session, actor: Actor, invoice_id: UUID, *, subject: str, body: str) -> Outbox:
    invoice = s.get(Invoice, invoice_id)
    if invoice is None:
        raise NotFound()
    if invoice.status is not InvoiceStatus.ISSUED:
        raise InvoiceNotOpen()
    if Decimal(invoice.amount) - invoice_paid(s, [invoice.id])[invoice.id] <= 0:
        raise InvoiceNotOpen()
    row = Outbox(kind=PAYMENT_REMINDER, invoice_id=invoice.id, subject=subject, body=body, created_by=actor.label())
    with acting(s, actor, action="reminder.send"):
        s.add(row)
        s.flush()
    s.refresh(row)
    return row


def list_outbox(s: Session) -> list[Outbox]:
    return list(s.scalars(select(Outbox).order_by(Outbox.created_at.desc(), Outbox.id)).all())


def last_reminders(s: Session, invoice_ids: list[UUID]) -> dict[UUID, date]:
    # Дата последней строки outbox по счёту в часовом поясе цеха; счёта без напоминаний в словаре нет.
    if not invoice_ids:
        return {}
    rows = s.execute(select(Outbox.invoice_id, func.max(Outbox.created_at)).where(
        Outbox.invoice_id.in_(invoice_ids)).group_by(Outbox.invoice_id)).all()
    if not rows:
        return {}
    # Когда есть счёт, настройки цеха есть всегда: без них цепочка до счёта не создаётся
    # (test_invoice_chain_needs_shop_settings). Для базы, где строку настроек удалили руками, —
    # пояс цеха по умолчанию, чтобы список счетов не падал.
    shop = s.get(ShopSettings, 1)
    timezone = shop.timezone if shop is not None else DEFAULT_SHOP_TIMEZONE
    return {invoice_id: _local_date(last, timezone) for invoice_id, last in rows}


__all__ = ["PAYMENT_REMINDER", "last_reminders", "list_outbox", "queue_reminder"]
