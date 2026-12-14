"""Действие reminder.send и очередь outbox (D7, D13): напоминание ложится строкой в outbox, писем нет."""

from datetime import date
from decimal import Decimal as D
from uuid import UUID

import pytest
from sqlalchemy import func, select, text

from bulat.db.models import Decision, JournalEntry, LegalEntity, Outbox, ShopSettings
from bulat.domain import MoneyCategory, MoneyDirection
from bulat.errors import NotFound
from bulat.journal import acting
from bulat.services.accounts import AllocationInput, OperationInput, allocate_operation, import_statement
from bulat.services.invoices import create_invoice, issue_invoice
from bulat.services.settings import create_counterparty, create_legal_entity
from factories import SYS, make_bank_account, make_order, make_shop


DAY = date(2026, 11, 2)
REMINDER = {"subject": "Напоминание", "body": "Текст"}


def _body(response):
    return response.status_code, response.json()


def _count(session, model, *where):
    return session.scalar(select(func.count()).select_from(model).where(*where))


def _draft(session, number="R-1"):
    make_shop(session)
    order = make_order(session, number=number)
    return create_invoice(session, SYS, order.id, amount=D("1000.00"), issued_on=DAY)


def _issued(session, number="R-1"):
    return issue_invoice(session, SYS, _draft(session, number).id)


def _pay_in_full(session, invoice):
    account = make_bank_account(session, session.get(LegalEntity, invoice.legal_entity_id))
    operation = import_statement(session, SYS, account.id, period_start=DAY, period_end=DAY,
                                 operations=[OperationInput(DAY, MoneyDirection.IN, D("1000.00"))]).created[0]
    allocate_operation(session, SYS, operation.id,
                       [AllocationInput(D("1000.00"), MoneyCategory.CLIENT_RECEIPT, invoice_id=invoice.id)])


def test_reminder_send_queues_outbox_row(client, session):
    invoice = _issued(session)
    response = client.post(f"/api/v1/invoices/{invoice.id}/reminders", json=REMINDER)
    assert response.status_code == 201, response.text
    session.expire_all()
    row = session.scalars(select(Outbox)).one()
    assert row.kind == "payment_reminder"
    assert row.status == "queued"
    assert row.invoice_id == invoice.id
    assert row.created_by == "human:test"
    assert (row.subject, row.body) == ("Напоминание", "Текст")
    [payload] = response.json()
    assert payload["id"] == str(row.id)
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "reminder.send")).one()
    assert entry.actor == "human:test"


def test_reminder_send_invoice_not_open_draft(client, session):
    invoice = _draft(session)
    response = client.post(f"/api/v1/invoices/{invoice.id}/reminders", json=REMINDER)
    assert _body(response) == (409, {"error": "invoice_not_open"})
    assert _count(session, Outbox) == 0


def test_reminder_send_invoice_not_open_paid(client, session):
    invoice = _issued(session)
    _pay_in_full(session, invoice)
    response = client.post(f"/api/v1/invoices/{invoice.id}/reminders", json=REMINDER)
    assert _body(response) == (409, {"error": "invoice_not_open"})
    assert _count(session, Outbox) == 0


def test_reminder_agent_stage1_proposes(client, agent_client, session):
    invoice = _issued(session)
    agent = agent_client()
    response = agent.post("/api/v1/agent/actions/reminder.send",
                          json={"payload": {"invoice_id": str(invoice.id), **REMINDER}, "reason": "срок оплаты прошёл"})
    assert response.status_code == 201, response.text
    decision = response.json()["decision"]
    assert decision["status"] == "pending"
    assert _count(session, Outbox) == 0
    approved = client.post(f"/api/v1/decisions/{decision['id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    session.expire_all()
    row = session.scalars(select(Outbox)).one()
    assert approved.json()["result"][0]["id"] == str(row.id)
    assert session.get(Decision, UUID(decision["id"])).result[0]["id"] == str(row.id)
    assert row.created_by == "human:test"


def test_outbox_humans_only(client, agent_client, session):
    agent = agent_client()
    assert _body(agent.get("/api/v1/outbox")) == (403, {"error": "humans_only"})
    invoice = _issued(session)
    assert client.post(f"/api/v1/invoices/{invoice.id}/reminders", json=REMINDER).status_code == 201
    response = client.get("/api/v1/outbox")
    assert response.status_code == 200
    rows = response.json()
    assert [row["invoice_id"] for row in rows] == [str(invoice.id)]


def test_reminder_payload_limits(client, session):
    invoice = _issued(session)
    path = f"/api/v1/invoices/{invoice.id}/reminders"
    for body in ({"subject": "x" * 256, "body": "Текст"}, {"subject": "Напоминание", "body": "x" * 4001},
                 {"subject": "", "body": "Текст"}):
        response = client.post(path, json=body)
        assert response.status_code == 422, body
        assert response.json()["error"] == "invalid_request"
    assert _count(session, Outbox) == 0


def test_invoice_last_reminder_on(client, session):
    first = _issued(session, "R-1")
    second = issue_invoice(session, SYS, create_invoice(session, SYS, first.order_id, amount=D("500.00"), issued_on=DAY).id)
    assert client.post(f"/api/v1/invoices/{first.id}/reminders", json=REMINDER).status_code == 201
    session.execute(text("UPDATE outbox SET created_at = '2026-11-20T22:30:00+00:00' WHERE invoice_id = :id"),
                    {"id": first.id})
    rows = {row["id"]: row for row in client.get("/api/v1/invoices").json()}
    # 22:30 UTC — уже 21 ноября в Москве: дата берётся в часовом поясе цеха.
    assert rows[str(first.id)]["last_reminder_on"] == "2026-11-21"
    assert rows[str(second.id)]["last_reminder_on"] is None


def test_invoice_last_reminder_on_without_shop_settings(client, session):
    invoice = _issued(session, "R-1")
    assert client.post(f"/api/v1/invoices/{invoice.id}/reminders", json=REMINDER).status_code == 201
    session.execute(text("UPDATE outbox SET created_at = '2026-11-20T22:30:00+00:00' WHERE invoice_id = :id"),
                    {"id": invoice.id})
    with acting(session, SYS):
        session.delete(session.get(ShopSettings, 1))
        session.flush()
    response = client.get("/api/v1/invoices")
    assert response.status_code == 200
    rows = {row["id"]: row for row in response.json()}
    # Строку настроек удалили руками: дата берётся в поясе цеха по умолчанию (Москва), список не падает.
    assert rows[str(invoice.id)]["last_reminder_on"] == "2026-11-21"


def test_invoice_chain_needs_shop_settings(session):
    """На этот инвариант опираются last_reminders и прочие расчёты «даты цеха»: без настроек цеха цепочки нет."""
    with pytest.raises(NotFound):
        create_legal_entity(session, SYS, name="ООО Демо", tax_id="0012345673", tax_branch_code="001601001",
                            vat_mode="vat")
    with pytest.raises(NotFound):
        create_counterparty(session, SYS, name="Клиент Демо", tax_id="0098765437")
