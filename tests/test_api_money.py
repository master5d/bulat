from uuid import UUID, uuid4

from bulat.country.ru import complete_inn
from bulat.db.models import Counterparty
from factories import make_order, make_shop


SIX = ("by_rules", "by_agent", "manual", "queue", "proposed", "agent_approved")



def _legal_entity(client, session):
    make_shop(session)
    response = client.post("/api/v1/legal-entities", json={
        "name": "ООО Деньги Демо", "tax_id": complete_inn("001112223"),
        "tax_branch_code": "001601001", "vat_mode": "vat",
    })
    assert response.status_code == 201
    return response.json()


def _account(client, session, number="00702810000000000001"):
    legal = _legal_entity(client, session)
    response = client.post("/api/v1/accounts", json={
        "name": "Банк Демо", "kind": "bank", "legal_entity_id": legal["id"],
        "number": number, "bank_code": "000000000",
    })
    assert response.status_code == 201
    return response.json(), legal


def _statement(client, account_id, operations, start="2026-11-01", end="2026-11-30"):
    return client.post(f"/api/v1/accounts/{account_id}/statements", json={
        "period_start": start, "period_end": end, "operations": operations,
    })


def test_statement_roundtrip(client, session):
    account, legal = _account(client, session)
    assert [row["number"] for row in client.get("/api/v1/accounts").json()] == [account["number"]]
    operations = [
        {"day": "2026-11-02", "direction": "out", "amount": "100.00", "external_id": "tr-1",
         "counterparty_tax_id": legal["tax_id"], "purpose": "Перевод собственных средств"},
        {"day": "2026-11-03", "direction": "out", "amount": "50.00", "external_id": "other-1",
         "purpose": "неизвестная операция"},
    ]
    first = _statement(client, account["id"], operations)
    assert first.status_code == 201
    body = first.json()
    assert (body["created"], body["duplicates"]) == (2, 0)
    report = body["report"]
    assert report["statement_id"] == body["statement"]["id"]
    assert (report["total"], report["by_rules"], report["by_agent"], report["manual"], report["queue"],
            report["proposed"], report["agent_approved"]) == (2, 1, 0, 0, 1, 0, 0)
    assert report["shares"] == {"by_rules": "0.5000", "by_agent": "0.0000", "manual": "0.0000", "queue": "0.5000",
                                "proposed": "0.0000", "agent_approved": "0.0000"}
    assert client.get(f"/api/v1/statements/{body['statement']['id']}/report").json() == report
    second = _statement(client, account["id"], operations)
    assert second.status_code == 201
    assert (second.json()["created"], second.json()["duplicates"]) == (0, 2)
    pending = client.get("/api/v1/operations", params={"status": "unallocated"}).json()
    assert [row["external_id"] for row in pending] == ["other-1"]
    assert pending[0]["status"] == "unallocated" and pending[0]["allocations"] == []


def test_conflict_is_409(client, session):
    account, _ = _account(client, session)
    operation = {"day": "2026-11-02", "direction": "in", "amount": "10.00", "external_id": "same"}
    assert _statement(client, account["id"], [operation]).status_code == 201
    response = _statement(client, account["id"], [{**operation, "external_id": "new"}, {**operation, "amount": "11.00"}])
    assert response.status_code == 409
    assert response.json() == {"error": "operation_conflict", "detail": {"external_id": "same"}}
    assert [row["external_id"] for row in client.get("/api/v1/operations").json()] == ["same"]


def test_manual_allocation_via_api(client, session):
    account, _ = _account(client, session)
    _statement(client, account["id"], [{"day": "2026-11-02", "direction": "out", "amount": "10.00", "external_id": "manual"}])
    operation_id = client.get("/api/v1/operations").json()[0]["id"]
    response = client.put(f"/api/v1/operations/{operation_id}/allocation",
                          json=[{"amount": "4.00", "category": "rent"}, {"amount": "6.00", "category": "utilities"}])
    assert response.status_code == 200
    assert sorted((line["category"], line["amount"], line["method"]) for line in response.json()) == [
        ("rent", "4.00", "manual"), ("utilities", "6.00", "manual"),
    ]
    allocated = client.get("/api/v1/operations").json()[0]
    assert allocated["status"] == "allocated" and len(allocated["allocations"]) == 2
    bad = client.put(f"/api/v1/operations/{operation_id}/allocation", json=[{"amount": "9.00", "category": "rent"}])
    assert bad.status_code == 422 and bad.json()["error"] == "allocation_sum_mismatch"
    assert client.delete(f"/api/v1/operations/{operation_id}/allocation").status_code == 204
    cleared = client.get("/api/v1/operations").json()[0]
    assert cleared["status"] == "unallocated" and cleared["allocations"] == []


def test_invoice_flow_via_api(client, session):
    make_shop(session)
    order = make_order(session, number="API-INV")
    payer = session.get(Counterparty, order.counterparty_id)
    stages = client.put(f"/api/v1/orders/{order.id}/payment-stages", json=[{"name": "полная оплата", "share": "1"}])
    assert stages.status_code == 200
    invoice = client.post(f"/api/v1/orders/{order.id}/invoices",
                          json={"payment_stage_id": stages.json()[0]["id"], "issued_on": "2026-11-01"})
    assert invoice.status_code == 201
    assert (invoice.json()["number"], invoice.json()["amount"], invoice.json()["status"]) == ("1", "1200000.00", "draft")
    assert (invoice.json()["paid"], invoice.json()["outstanding"], invoice.json()["payment_state"]) == ("0.00", "1200000.00", "unpaid")
    invoice_id = invoice.json()["id"]
    issued = client.post(f"/api/v1/invoices/{invoice_id}/issue")
    assert issued.status_code == 200 and issued.json()["status"] == "issued"
    extra = client.post(f"/api/v1/orders/{order.id}/invoices", json={"amount": "5000.00", "issued_on": "2026-11-01"})
    assert extra.status_code == 201 and (extra.json()["number"], extra.json()["amount"]) == ("2", "5000.00")
    cancelled = client.post(f"/api/v1/invoices/{extra.json()['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["status"] == "cancelled"
    account = client.post("/api/v1/accounts", json={
        "name": "Банк Демо", "kind": "bank", "legal_entity_id": str(order.legal_entity_id),
        "number": "00702810000000000002", "bank_code": "000000000",
    })
    assert account.status_code == 201
    statement = _statement(client, account.json()["id"], [{
        "day": "2026-11-03", "direction": "in", "amount": "1200000.00", "external_id": "payment",
        "counterparty_tax_id": payer.tax_id, "purpose": "Оплата по счету № 1 от 01.11.2026",
    }])
    assert statement.status_code == 201
    report = statement.json()["report"]
    assert tuple(report[key] for key in SIX) == (1, 0, 0, 0, 0, 0)
    listed = {row["id"]: row for row in client.get("/api/v1/invoices", params={"order_id": str(order.id)}).json()}
    assert (listed[invoice_id]["payment_state"], listed[invoice_id]["paid"], listed[invoice_id]["outstanding"]) == ("paid", "1200000.00", "0.00")
    assert listed[extra.json()["id"]]["status"] == "cancelled"


def test_invoice_needs_stage_or_amount(client, session):
    make_shop(session)
    order = make_order(session, number="API-VALID")
    for body in ({}, {"amount": "1", "payment_stage_id": "00000000-0000-0000-0000-000000000001"}):
        response = client.post(f"/api/v1/orders/{order.id}/invoices", json=body)
        assert response.status_code == 422 and response.json() == {"error": "invoice_needs_stage_or_amount"}
    missing = client.post(f"/api/v1/orders/{order.id}/invoices",
                          json={"payment_stage_id": "00000000-0000-0000-0000-000000000001"})
    assert missing.status_code == 404 and missing.json()["error"] == "not_found"


def test_rules_api(client, session):
    account, _ = _account(client, session, "00702810000000000003")
    statement = _statement(client, account["id"], [
        {"day": "2026-11-02", "direction": "out", "amount": "10.00", "external_id": "rule", "purpose": "Комиссия банка за ведение счёта"},
    ])
    assert tuple(statement.json()["report"][key] for key in SIX) == (0, 0, 0, 1, 0, 0)
    rule = client.post("/api/v1/allocation-rules", json={
        "name": "комиссия банка", "category": "other_operating", "purpose_contains": "комиссия", "direction": "out",
    })
    assert rule.status_code == 201 and rule.json()["active"] is True
    assert [row["id"] for row in client.get("/api/v1/allocation-rules").json()] == [rule.json()["id"]]
    run = client.post("/api/v1/allocation/run")
    assert run.status_code == 200
    assert run.json()["statement_id"] is None
    assert (run.json()["total"], *(run.json()[key] for key in SIX)) == (1, 1, 0, 0, 0, 0, 0)
    allocated = client.get("/api/v1/operations", params={"status": "allocated"}).json()
    assert [line["category"] for line in allocated[0]["allocations"]] == ["other_operating"]
    deactivated = client.post(f"/api/v1/allocation-rules/{rule.json()['id']}/deactivate")
    assert deactivated.status_code == 200 and deactivated.json()["active"] is False


def test_profit_endpoint(client, session):
    account, _ = _account(client, session, "00702810000000000004")
    assert client.put("/api/v1/shop/started-on", json={"started_on": "2026-11-01"}).status_code == 200
    for month, last in (("05", "31"), ("06", "30"), ("07", "31"), ("08", "31"), ("09", "30"), ("10", "31"), ("11", "30")):
        operations = []
        if month == "05":
            operations = [{"day": "2026-05-15", "direction": "in", "amount": "600.00", "external_id": "may-receipt"}]
        assert _statement(client, account["id"], operations, start=f"2026-{month}-01", end=f"2026-{month}-{last}").status_code == 201
    may = client.get("/api/v1/operations", params={"status": "unallocated"}).json()
    assert [row["external_id"] for row in may] == ["may-receipt"]
    assert client.put(f"/api/v1/operations/{may[0]['id']}/allocation",
                      json=[{"amount": "600.00", "category": "client_receipt"}]).status_code == 200
    response = client.get("/api/v1/money/profit", params={"as_of": "2026-11-20"})
    assert response.status_code == 200
    payload = response.json()
    assert payload["method"] == "operating_profit_v1" and payload["as_of"] == "2026-11-20"
    assert payload["month"]["start"] == "2026-11-01" and payload["month"]["end"] == "2026-11-20"
    assert payload["rolling"]["start"] == "2026-08-21"
    assert payload["base"]["months"] == [f"2026-{month}" for month in ("05", "06", "07", "08", "09", "10")]
    assert payload["base"]["missing"] == [] and payload["base"]["without_cash"] is False
    assert payload["base"]["per_month"] == "100.00"
    assert payload["comparable"] is None


def test_money_writes_need_actor(anon_client):
    response = anon_client.post("/api/v1/accounts", json={"name": "x", "kind": "cash"})
    assert response.status_code == 401 and response.json() == {"error": "auth_required"}
    for method, path, body in (
        ("post", "/api/v1/allocation/run", None),
        ("put", "/api/v1/shop/started-on", {"started_on": "2026-11-01"}),
        ("post", "/api/v1/allocation-rules", {"name": "x", "category": "rent", "purpose_contains": "x"}),
        ("delete", f"/api/v1/operations/{uuid4()}/allocation", None),
    ):
        response = anon_client.request(method, path, json=body)
        assert (response.status_code, response.json()) == (401, {"error": "auth_required"})


def test_api_run_returns_run_id(client, session):
    run = client.post("/api/v1/allocation/run")
    assert run.status_code == 200
    payload = run.json()
    assert payload["initiated_by"] == "human:test"
    assert str(UUID(payload["run_id"])) == payload["run_id"]
    assert {"statement_id", "total", "by_rules", "by_agent", "manual", "queue", "shares"} <= set(payload)
    rule = client.post("/api/v1/allocation-rules", json={"name": "x", "category": "rent", "purpose_contains": "x"})
    moved = client.post(f"/api/v1/allocation-rules/{rule.json()['id']}/move", json={"position": 0})
    assert moved.status_code == 422 and moved.json()["error"] == "invalid_request"
