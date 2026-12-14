from decimal import Decimal as D
from uuid import uuid4

from sqlalchemy import func, select

from bulat.autonomy.registry import AGENT_READABLE
from bulat.db.models import Invoice
from bulat.domain import InvoiceStatus
from bulat.services.orders import PaymentStageInput, replace_payment_stages
from factories import SYS, make_order


def _stages(session, order, shares=("0.30", "0.70")):
    return replace_payment_stages(session, SYS, order.id, [
        PaymentStageInput(f"Этап {position}", D(share), None) for position, share in enumerate(shares, 1)
    ])


def _active_invoices(session, stage_id):
    return session.scalar(select(func.count()).select_from(Invoice).where(
        Invoice.payment_stage_id == stage_id, Invoice.status != InvoiceStatus.CANCELLED))


def test_stage_index_violation_is_409(client, session, monkeypatch):
    order = make_order(session, active=True)
    first, _ = _stages(session, order)
    body = {"payment_stage_id": str(first.id), "issued_on": "2026-11-02"}
    assert client.post(f"/api/v1/orders/{order.id}/invoices", json=body).status_code == 201
    # Предпроверка «не видит» первый счёт: так моделируется гонка двух запросов, ловит её индекс.
    monkeypatch.setattr("bulat.services.invoices._active_stage_invoice", lambda s, stage_id: None)
    response = client.post(f"/api/v1/orders/{order.id}/invoices", json=body)
    assert response.status_code == 409
    assert response.json()["error"] == "stage_already_invoiced"
    assert _active_invoices(session, first.id) == 1


def test_second_stage_decision_fails_with_code(client, agent_client, session):
    order = make_order(session, active=True)
    first, _ = _stages(session, order)
    agent = agent_client("dispatcher")
    body = {"payload": {"order_id": str(order.id), "payment_stage_id": str(first.id), "issued_on": "2026-11-02"},
            "reason": "срок этапа", "source_doc": None}
    decisions = []
    for _ in range(2):
        response = agent.post("/api/v1/agent/actions/invoice.create", json=body)
        assert response.status_code == 201
        decisions.append(response.json()["decision"]["id"])
    results = [client.post(f"/api/v1/decisions/{decision_id}/approve", json={}).json() for decision_id in decisions]
    assert results[0]["status"] == "approved"
    assert (results[1]["status"], results[1]["error"]) == ("failed", "stage_already_invoiced")
    assert _active_invoices(session, first.id) == 1


def test_payment_stages_route_amounts(client, session):
    order = make_order(session, active=True)
    _stages(session, order)
    response = client.get(f"/api/v1/orders/{order.id}/payment-stages")
    assert response.status_code == 200
    body = response.json()
    assert [st["name"] for st in body] == ["Этап 1", "Этап 2"]
    assert body[0]["position"] < body[1]["position"]
    assert set(body[0]) == {"id", "position", "name", "share", "due_date", "amount"}
    assert [st["amount"] for st in body] == ["360000.00", "840000.00"]
    assert [st["share"] for st in body] == ["0.3000", "0.7000"]
    assert [st["due_date"] for st in body] == [None, None]


def test_payment_stages_agent_readable(agent_client, session):
    order = make_order(session, active=True)
    _stages(session, order)
    agent = agent_client()
    response = agent.get(f"/api/v1/orders/{order.id}/payment-stages")
    assert response.status_code == 200
    assert len(response.json()) == 2
    assert "/orders/{order_id}/payment-stages" in AGENT_READABLE


def test_payment_stages_unknown_order_404(client):
    response = client.get(f"/api/v1/orders/{uuid4()}/payment-stages")
    assert (response.status_code, response.json()) == (404, {"error": "not_found"})
