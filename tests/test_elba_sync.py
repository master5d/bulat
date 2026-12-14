"""Выгрузка счёта, акт и УПД в Эльбу и опрос ленты document-news (план 8, задача 8, D8, D9)."""

import json
from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select, text

from bulat.api.serialize import invoice_payload
from bulat.cli import main
from bulat.country.ru import complete_inn
from bulat.country.ru.elba.client import ElbaClient, ElbaError
from bulat.country.ru.elba.sync import PollOutcome, create_act, create_upd, export_invoice, poll_news
from bulat.db.models import Counterparty, ExternalLink, JournalEntry, LegalEntity
from bulat.errors import InvoiceNotIssued
from bulat.journal import acting
from bulat.services import invoices as invoices_service
from bulat.services.orders import create_order
from bulat.services.settings import create_legal_entity
from elba_stub import ElbaStub
from factories import SYS, make_bank_account, make_counterparty, make_legal_entity, make_order, make_shop


def _issued_invoice(session, *, order=None, amount=D("12000.00"), issued_on=date(2026, 11, 5)):
    if order is None:
        order = make_order(session, number="E-1", price_net=D("10000.00"))
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=amount, issued_on=issued_on)
    return invoices_service.issue_invoice(session, SYS, draft.id), order


def _elba_with_org(session, order):
    stub = ElbaStub()
    entity = session.get(LegalEntity, order.legal_entity_id)
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    client = ElbaClient("https://elba.example", stub.api_key, transport=stub)
    return stub, org, client


def test_export_creates_contractor_and_bill(session):
    invoice, order = _issued_invoice(session)
    counterparty = session.get(Counterparty, order.counterparty_id)
    stub, org, elba = _elba_with_org(session, order)

    assert invoice_payload(session, invoice)["elba"] is None

    link = export_invoice(session, SYS, invoice.id, elba)

    assert link.system == "elba"
    assert link.kind == "bill"
    assert link.local_id == invoice.id
    assert link.organization_id == org["id"]
    assert link.number == invoice.number
    assert link.status == "notPaid"
    assert link.paid == D("0.00")

    contractors = stub.contractors[org["id"]]
    assert len(contractors) == 1
    assert contractors[0]["inn"] == counterparty.tax_id
    assert contractors[0]["kpp"] == counterparty.tax_branch_code
    assert contractors[0]["name"] == counterparty.name

    bills = stub.bills[org["id"]]
    assert len(bills) == 1
    bill = bills[link.external_id]
    assert bill["number"] == invoice.number
    assert bill["date"] == "2026-11-05"
    assert bill["withNDS"] is True
    assert bill["sumsWithNds"] is True
    assert bill["contractorId"] == contractors[0]["id"]
    assert len(bill["warehouseItems"]) == 1
    item = bill["warehouseItems"][0]
    assert item["productName"] == f"Оплата по заказу {order.number}: {order.title}"
    assert item["unitName"] == "усл."
    assert item["quantity"] == 1.0
    assert item["price"] == 12000.0
    assert item["ndsRate"] == "nds20"

    contractor_link = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "contractor",
            ExternalLink.local_id == counterparty.id,
        )
    ).one()
    assert contractor_link.external_id == contractors[0]["id"]

    bill_link = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "bill",
            ExternalLink.local_id == invoice.id,
        )
    ).one()
    assert bill_link.id == link.id

    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "invoice.export")).all()
    assert entries

    payload = invoice_payload(session, invoice)
    assert payload["elba"] == {
        "status": "notPaid",
        "paid": "0.00",
        "number": invoice.number,
        "synced_at": payload["elba"]["synced_at"],
    }
    assert payload["elba"]["synced_at"] is not None


def test_export_draft_refused(session):
    order = make_order(session, number="E-DRAFT")
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("5000.00"), issued_on=date(2026, 11, 5))
    stub, _, elba = _elba_with_org(session, order)

    for fn in (export_invoice, create_act, create_upd):
        with pytest.raises(InvoiceNotIssued) as exc_info:
            fn(session, SYS, draft.id, elba)
        assert exc_info.value.code == "invoice_not_issued"
    assert stub.request_count == 0


def test_export_contractor_conflict_reuses_found(session):
    invoice, order = _issued_invoice(session)
    counterparty = session.get(Counterparty, order.counterparty_id)
    stub = ElbaStub()
    entity = session.get(LegalEntity, order.legal_entity_id)
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    existing = stub.add_contractor(
        org["id"],
        name=counterparty.name,
        inn=counterparty.tax_id,
        kpp=counterparty.tax_branch_code,
    )

    search_calls = 0

    def flaky_search_transport(method: str, url: str, headers: dict[str, str], body: bytes | None):
        nonlocal search_calls
        if method.upper() == "POST" and url.endswith("/contractors/search"):
            search_calls += 1
            if search_calls == 1:
                stub.request_count += 1
                stub.requests.append({"method": method, "url": url, "headers": dict(headers), "body": body})
                return 200, b'{"contractors": []}'
        return stub(method, url, headers, body)

    elba = ElbaClient("https://elba.example", stub.api_key, transport=flaky_search_transport)
    link = export_invoice(session, SYS, invoice.id, elba)

    assert search_calls == 2
    assert len(stub.contractors[org["id"]]) == 1
    contractor_link = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "contractor",
            ExternalLink.local_id == counterparty.id,
        )
    ).one()
    assert contractor_link.external_id == existing["id"]
    assert stub.bills[org["id"]][link.external_id]["contractorId"] == existing["id"]


def test_export_retry_after_link_no_second_bill(session):
    invoice, order = _issued_invoice(session)
    stub, org, elba = _elba_with_org(session, order)

    first = export_invoice(session, SYS, invoice.id, elba)
    second = export_invoice(session, SYS, invoice.id, elba)

    assert second.id == first.id
    assert second.external_id == first.external_id
    assert len(stub.bills[org["id"]]) == 1


def test_export_unknown_organization(session):
    invoice, _ = _issued_invoice(session)
    stub = ElbaStub()
    stub.add_organization(inn="0099999999", kpp="009901001")
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)

    with pytest.raises(ElbaError) as exc_info:
        export_invoice(session, SYS, invoice.id, elba)
    assert exc_info.value.code == "elba_organization_not_found"
    assert session.scalars(select(ExternalLink)).all() == []


def test_export_bank_account_matched_by_number(session):
    # 1. Счёт юрлица не найден в Эльбе — поля bankAccountId в теле запроса нет.
    invoice1, order1 = _issued_invoice(session)
    stub1, org1, elba1 = _elba_with_org(session, order1)
    stub1.add_bank_account(org1["id"], account_number="00702810000000009999")
    export_invoice(session, SYS, invoice1.id, elba1)
    bill_reqs1 = [r for r in stub1.requests if r["method"] == "POST" and r["url"].endswith("/bills")]
    assert len(bill_reqs1) == 1
    body1 = json.loads(bill_reqs1[0]["body"].decode("utf-8"))
    assert "bankAccountId" not in body1

    # 2. Банковский счёт юрлица есть и в Булате, и в Эльбе — bankAccountId передан.
    entity2 = create_legal_entity(
        session, SYS, name="ООО Демо 2", tax_id="0066558004", tax_branch_code="006655001", vat_mode="vat"
    )
    make_bank_account(session, entity2, number="00702810000000000001")
    counterparty2 = make_counterparty(session)
    order2 = create_order(
        session,
        SYS,
        number="E-BANK",
        legal_entity_id=entity2.id,
        counterparty_id=counterparty2.id,
        title="Заказ со счётом",
        price_net=D("10000.00"),
        vat_rate=D("0.20"),
        estimate_date=date(2026, 11, 1),
    )
    draft2 = invoices_service.create_invoice(session, SYS, order2.id, amount=D("12000.00"), issued_on=date(2026, 11, 5))
    invoice2 = invoices_service.issue_invoice(session, SYS, draft2.id)

    stub2 = ElbaStub()
    org2 = stub2.add_organization(inn=entity2.tax_id, kpp=entity2.tax_branch_code)
    elba_acc = stub2.add_bank_account(org2["id"], account_number="00702810000000000001")
    elba2 = ElbaClient("https://elba.example", stub2.api_key, transport=stub2)

    export_invoice(session, SYS, invoice2.id, elba2)
    bill_reqs2 = [r for r in stub2.requests if r["method"] == "POST" and r["url"].endswith("/bills")]
    assert len(bill_reqs2) == 1
    body2 = json.loads(bill_reqs2[0]["body"].decode("utf-8"))
    assert body2["bankAccountId"] == elba_acc["id"]


def test_export_vat_rate_mapping(session):
    make_shop(session)
    counterparty = make_counterparty(session)
    vat_entity = make_legal_entity(session)
    no_vat_entity = create_legal_entity(
        session, SYS, name="ООО Без НДС", tax_id="0066558004", tax_branch_code="006655001", vat_mode="usn"
    )

    stub = ElbaStub()
    vat_org = stub.add_organization(inn=vat_entity.tax_id, kpp=vat_entity.tax_branch_code)
    no_vat_org = stub.add_organization(inn=no_vat_entity.tax_id, kpp=no_vat_entity.tax_branch_code)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)

    def make_issued(entity, number: str, vat_rate: D):
        order = create_order(
            session,
            SYS,
            number=number,
            legal_entity_id=entity.id,
            counterparty_id=counterparty.id,
            title=f"Заказ {number}",
            price_net=D("10000.00"),
            vat_rate=vat_rate,
            estimate_date=date(2026, 11, 1),
        )
        draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("10000.00"), issued_on=date(2026, 11, 5))
        return invoices_service.issue_invoice(session, SYS, draft.id)

    inv_22 = make_issued(vat_entity, "E-VAT-22", D("0.22"))
    link_22 = export_invoice(session, SYS, inv_22.id, elba)
    bill_22 = stub.bills[vat_org["id"]][link_22.external_id]
    assert bill_22["withNDS"] is True
    assert bill_22["warehouseItems"][0]["ndsRate"] == "nds22"

    inv_0 = make_issued(vat_entity, "E-VAT-0", D("0"))
    link_0 = export_invoice(session, SYS, inv_0.id, elba)
    bill_0 = stub.bills[vat_org["id"]][link_0.external_id]
    assert bill_0["withNDS"] is True
    assert bill_0["warehouseItems"][0]["ndsRate"] == "nds0"

    inv_no_vat = make_issued(no_vat_entity, "E-NO-VAT", D("0"))
    link_no_vat = export_invoice(session, SYS, inv_no_vat.id, elba)
    bill_no_vat = stub.bills[no_vat_org["id"]][link_no_vat.external_id]
    assert bill_no_vat["withNDS"] is False
    assert bill_no_vat["warehouseItems"][0]["ndsRate"] == "withoutNds"

    inv_18 = make_issued(vat_entity, "E-VAT-18", D("0.18"))
    with pytest.raises(ElbaError) as exc_info:
        export_invoice(session, SYS, inv_18.id, elba)
    assert exc_info.value.code == "elba_vat_rate_unsupported"


def test_act_and_upd_never_class(client, agent_client, session):
    invoice, order = _issued_invoice(session)
    stub, org, elba = _elba_with_org(session, order)
    session.info["elba_client"] = elba
    session.commit()

    # Попытка поднять ступень выше 1 через API отвергается (never=2).
    resp_stage = client.put("/api/v1/actions/invoice.upd.create/stage", json={"stage": 2})
    assert resp_stage.status_code == 422
    assert resp_stage.json()["error"] == "never_above_stage_1"

    # Даже при подделанной ступени 2 в БД агент не исполняет, а создаёт решение pending.
    session.execute(
        text(
            "INSERT INTO action_stages (action, stage, updated_at) "
            "VALUES ('invoice.upd.create', 2, now()) "
            "ON CONFLICT (action) DO UPDATE SET stage = 2"
        )
    )
    session.commit()

    agent = agent_client("elba-bot")
    proposed = agent.post(
        "/api/v1/agent/actions/invoice.upd.create",
        json={"payload": {"invoice_id": str(invoice.id)}, "reason": "Отгрузка завершена"},
    )
    assert proposed.status_code == 201
    decision = proposed.json()["decision"]
    assert decision["status"] == "pending"
    assert stub.upds[org["id"]] == {}

    # Человек одобряет — УПД создан со статусом status1 у плательщика НДС.
    approved = client.post(f"/api/v1/decisions/{decision['id']}/approve", json={})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    upds = stub.upds[org["id"]]
    assert len(upds) == 1
    upd = next(iter(upds.values()))
    assert upd["status"] == "status1"
    assert upd["warehouseItems"][0]["productType"] == "service"
    assert upd["warehouseItems"][0]["ndsRate"] == "nds20"

    upd_link = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "upd",
            ExternalLink.local_id == invoice.id,
        )
    ).one()
    assert upd_link.status == "status1"


def test_poll_updates_bill_status(session):
    invoice, order = _issued_invoice(session)
    stub, org, elba = _elba_with_org(session, order)

    bill_link = export_invoice(session, SYS, invoice.id, elba)
    stub.add_bill_payment_news(
        org["id"],
        bill_id=bill_link.external_id,
        bill_status="partiallyPaid",
        bill_sum=12000.0,
        related_payments_sum=5000.0,
    )

    outcome1 = poll_news(session, elba)
    assert outcome1 == PollOutcome(news=1, bills=1)

    session.expire_all()
    refreshed = session.get(ExternalLink, bill_link.id)
    assert refreshed.status == "partiallyPaid"
    assert refreshed.paid == D("5000.00")

    # Оплата Булата по выписке не изменилась.
    assert invoices_service.invoice_paid(session, [invoice.id])[invoice.id] == D("0.00")

    # Запись журнала elba.sync.
    sync_entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "elba.sync")).all()
    assert sync_entries
    assert {entry.actor for entry in sync_entries} == {"system:elba"}

    # Повторный опрос той же ленты не вызывает подписку повторно и не обрабатывает ту же новость второй раз.
    outcome2 = poll_news(session, elba)
    assert outcome2 == PollOutcome(news=0, bills=0)

    sub_reqs = [r for r in stub.requests if r["method"] == "POST" and r["url"].endswith("/document-news/subscription")]
    assert len(sub_reqs) == 1


def test_poll_without_key_noop(monkeypatch, capsys):
    monkeypatch.delenv("BULAT_ELBA_KEY", raising=False)
    monkeypatch.delenv("BULAT_ELBA_URL", raising=False)
    rc = main(["elba", "poll"])
    captured = capsys.readouterr()
    assert rc == 0
    assert captured.out.strip() == "elba=disabled"
    assert captured.err == ""


def test_integrations_endpoint(client, monkeypatch):
    monkeypatch.delenv("BULAT_ELBA_KEY", raising=False)
    resp_off = client.get("/api/v1/integrations")
    assert resp_off.status_code == 200
    assert resp_off.json() == {"elba": False}

    secret_key = "super-secret-elba-key-999"
    monkeypatch.setenv("BULAT_ELBA_KEY", secret_key)
    resp_on = client.get("/api/v1/integrations")
    assert resp_on.status_code == 200
    assert resp_on.json() == {"elba": True}
    assert secret_key not in resp_on.text


def test_get_invoices_returns_elba_status(session, client):
    inv1, order1 = _issued_invoice(session)
    order2 = make_order(session, number="E-2", price_net=D("10000.00"))
    inv2, _ = _issued_invoice(session, order=order2)
    stub, org, elba = _elba_with_org(session, order1)
    export_invoice(session, SYS, inv1.id, elba)

    resp = client.get("/api/v1/invoices")
    assert resp.status_code == 200
    by_id = {item["id"]: item for item in resp.json()}
    assert by_id[str(inv1.id)]["elba"] is not None
    assert by_id[str(inv1.id)]["elba"]["status"] == "notPaid"
    assert by_id[str(inv1.id)]["elba"]["number"] == inv1.number
    assert by_id[str(inv2.id)]["elba"] is None


def test_poll_news_reverse_order(session):
    invoice, order = _issued_invoice(session)
    stub, org, elba = _elba_with_org(session, order)
    bill_link = export_invoice(session, SYS, invoice.id, elba)

    org_link = session.scalars(
        select(ExternalLink).where(ExternalLink.kind == "organization", ExternalLink.local_id == order.legal_entity_id)
    ).one()
    with acting(session, SYS):
        org_link.data = {"last_news_id": 100, "subscribed": True}
        session.flush()

    # Заглушка отдаёт новости с id 105, 104, 103 (в обратном порядке)
    stub.news[org["id"]] = [
        {"id": 105, "newsType": "billPaymentNews", "newsContent": {"billId": bill_link.external_id, "billStatus": "partiallyPaid", "relatedPaymentsSum": 1000.0}},
        {"id": 104, "newsType": "billPaymentNews", "newsContent": {"billId": bill_link.external_id, "billStatus": "partiallyPaid", "relatedPaymentsSum": 2000.0}},
        {"id": 103, "newsType": "billPaymentNews", "newsContent": {"billId": bill_link.external_id, "billStatus": "paid", "relatedPaymentsSum": 12000.0}},
    ]

    outcome = poll_news(session, elba)
    assert outcome.news == 3
    assert outcome.bills == 3

    session.refresh(org_link)
    assert org_link.data["last_news_id"] == 105


def test_export_contractor_per_organization(session):
    make_shop(session)
    # Два юрлица цеха
    inn1 = complete_inn("001111111")
    inn2 = complete_inn("0022222222")
    entity1 = create_legal_entity(session, SYS, name="ООО Цех", tax_id=inn1, tax_branch_code="001601001", vat_mode="vat")
    entity2 = create_legal_entity(session, SYS, name="ИП Цех", tax_id=inn2, vat_mode="usn")

    # Один клиент (контрагент)
    counterparty = make_counterparty(session)

    # По заказу и счёту от каждого юрлица
    order1 = create_order(
        session, SYS, number="ORD-1", legal_entity_id=entity1.id, counterparty_id=counterparty.id,
        title="Заказ 1", price_net=D("10000.00"), vat_rate=D("0.20"), estimate_date=date(2026, 11, 1),
    )
    order2 = create_order(
        session, SYS, number="ORD-2", legal_entity_id=entity2.id, counterparty_id=counterparty.id,
        title="Заказ 2", price_net=D("20000.00"), vat_rate=D("0.00"), estimate_date=date(2026, 11, 1),
    )

    inv1, _ = _issued_invoice(session, order=order1, amount=D("12000.00"))
    inv2, _ = _issued_invoice(session, order=order2, amount=D("20000.00"))

    # Заглушка с двумя организациями
    stub = ElbaStub()
    org1 = stub.add_organization(inn=entity1.tax_id, kpp=entity1.tax_branch_code)
    org2 = stub.add_organization(inn=entity2.tax_id, kpp=None)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)

    # Выгрузка счёта первого юрлица
    link1 = export_invoice(session, SYS, inv1.id, elba)
    assert link1.organization_id == org1["id"]

    # Выгрузка счёта второго юрлица
    link2 = export_invoice(session, SYS, inv2.id, elba)
    assert link2.organization_id == org2["id"]

    # В заглушке в каждой организации создан свой контрагент
    assert len(stub.contractors[org1["id"]]) == 1
    assert len(stub.contractors[org2["id"]]) == 1
    assert stub.contractors[org1["id"]][0]["inn"] == counterparty.tax_id
    assert stub.contractors[org2["id"]][0]["inn"] == counterparty.tax_id

    # В базе две связи contractor с разными organization_id
    contractor_links = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "contractor",
            ExternalLink.local_id == counterparty.id,
        )
    ).all()
    assert len(contractor_links) == 2
    assert {link.organization_id for link in contractor_links} == {org1["id"], org2["id"]}






def test_export_with_bad_elba_settings_is_503(session, client, monkeypatch):
    invoice, _order = _issued_invoice(session)
    monkeypatch.setenv("BULAT_ELBA_KEY", "k-bad-settings")
    monkeypatch.setenv("BULAT_ELBA_TIMEOUT", "abc")
    resp = client.post(f"/api/v1/invoices/{invoice.id}/export")
    assert resp.status_code == 503
    assert resp.json() == {"error": "elba_config_invalid", "detail": {"reason": "elba_timeout_invalid"}}
    assert "k-bad-settings" not in resp.text
    # Кабина по-прежнему видит, что Эльба включена: кнопка нажимается и называет причину.
    assert client.get("/api/v1/integrations").json() == {"elba": True}


def test_poll_with_bad_elba_settings_rc2(monkeypatch, capsys):
    monkeypatch.setenv("BULAT_ELBA_KEY", "k-bad-settings")
    monkeypatch.setenv("BULAT_ELBA_URL", "ftp://x")
    rc = main(["elba", "poll"])
    captured = capsys.readouterr()
    assert rc == 2
    assert captured.err.strip() == "elba: elba_config_invalid"
    assert "k-bad-settings" not in captured.err + captured.out


def test_external_link_requires_organization(session):
    from uuid import uuid4

    from sqlalchemy.exc import IntegrityError

    with acting(session, SYS):
        session.add(ExternalLink(system="elba", kind="contractor", local_id=uuid4(), external_id="c-1", data={}))
        with pytest.raises(IntegrityError):
            session.flush()
