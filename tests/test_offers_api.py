from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from urllib.parse import unquote
from uuid import UUID, uuid4

from openpyxl import load_workbook
import pytest
from sqlalchemy import select, text

from bulat.db.models import JournalEntry, Offer
from bulat.domain import OfferStatus, UserRole
from bulat.offers.documents import document_name
from test_offers import _create_priced_inquiry
from test_inquiries import state, tariff, update, TONNAGE
from test_inquiry_review import confirm, submit
from test_offer_requisites import FULL_LEGAL_REQUISITES
from factories import SYS, make_counterparty, make_legal_entity, make_section
from bulat.services.settings import set_counterparty_requisites, set_legal_requisites


@pytest.fixture
def office(client_as):
    return client_as(UserRole.STAFF, login="api-offer-office")


@pytest.fixture
def reviewer(client_as):
    return client_as(UserRole.TECHNOLOGIST, login="api-offer-tech")


@pytest.fixture
def master(client_as, session):
    section = make_section(session, "Участок КП API")
    return client_as(UserRole.MASTER, login="api-offer-master", section=section)


@pytest.fixture
def legal_entity(session, office):
    entity = make_legal_entity(session)
    set_legal_requisites(session, SYS, entity.id, FULL_LEGAL_REQUISITES)
    session.flush()
    return entity


@pytest.fixture
def counterparty(session, office):
    cp = make_counterparty(session)
    set_counterparty_requisites(session, SYS, cp.id, {"address": "000000, г. Демо, ул. Заводская, д. 5"})
    session.flush()
    return cp


@pytest.fixture
def offer_tariffs(client, office):
    tariff(client, "2026-03-01", "100.00")
    resp = client.post("/api/v1/settings/tariffs", json={
        "product_type": TONNAGE["product_type"], "class_name": "Класс Б",
        "valid_from": "2026-03-01", "price_per_t": "200.00",
    })
    assert resp.status_code == 201, resp.text


@pytest.fixture
def confirmed_inquiry(office, reviewer, offer_tariffs, legal_entity, counterparty):
    path = _create_priced_inquiry(
        office, number="OFF-API-1", legal_entity_id=legal_entity.id, counterparty_id=counterparty.id,
    )
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    return UUID(path.rsplit("/", 1)[1]), path


def test_offers_full_lifecycle_documents_and_versions(client, office, reviewer, session, confirmed_inquiry):
    inq_id, inq_path = confirmed_inquiry
    card = state(office, inq_path)
    low = Decimal(card["quote"]["total_min"])
    high = Decimal(card["quote"]["total_max"])
    assert high > low

    # Create v1 draft with null vat_rate.
    created = office.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": None})
    assert created.status_code == 201, created.text
    v1 = created.json()
    v1_id = v1["id"]
    assert "snapshot" not in v1
    assert v1["inquiry_id"] == str(inq_id)
    assert v1["version"] == 1
    assert v1["status"] == "draft"
    assert v1["vat_rate"] is None
    assert v1["vat_amount"] is None
    assert v1["price_gross"] is None
    assert v1["expired"] is False
    assert set(v1["missing"]) == {"price_net", "vat_rate", "valid_until", "payment_terms"}

    # Draft document is rejected with 409 offer_not_issued.
    draft_doc = office.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "client", "format": "pdf"})
    assert (draft_doc.status_code, draft_doc.json()) == (409, {"error": "offer_not_issued"})

    # Stale revision on PUT returns 409 in inquiry_stale format.
    stale_put = office.put(f"/api/v1/offers/{v1_id}", json={
        "revision": v1["revision"] + 1,
        "note": "Устаревшая ревизия",
    })
    assert (stale_put.status_code, stale_put.json()) == (
        409, {"error": "offer_revision_conflict", "detail": {"revision": v1["revision"]}},
    )

    # PUT with price in fork, vat_rate, valid_until, lead_time, payment_terms summing to 100%.
    future_date = (date.today() + timedelta(days=30)).isoformat()
    updated = office.put(f"/api/v1/offers/{v1_id}", json={
        "revision": v1["revision"],
        "price_net": str(low),
        "vat_rate": "0.20",
        "valid_until": future_date,
        "lead_time": "15 рабочих дней",
        "payment_terms": [{"share": "40", "days": 0}, {"share": "60", "days": 14}],
        "note": "Условия по договору",
    })
    assert updated.status_code == 200, updated.text
    v1_up = updated.json()
    assert v1_up["revision"] == v1["revision"] + 1
    assert v1_up["missing"] == []
    assert Decimal(v1_up["price_net"]) == low
    assert Decimal(v1_up["vat_rate"]) == Decimal("0.20")
    assert Decimal(v1_up["vat_amount"]) == (low * Decimal("0.20")).quantize(Decimal("0.01"))
    assert Decimal(v1_up["price_gross"]) == low + Decimal(v1_up["vat_amount"])

    # Partial PUT preserves previously set fields.
    partial = office.put(f"/api/v1/offers/{v1_id}", json={
        "revision": v1_up["revision"],
        "note": "Уточнённое примечание",
    })
    assert partial.status_code == 200, partial.text
    assert partial.json()["note"] == "Уточнённое примечание"
    assert Decimal(partial.json()["price_net"]) == low
    assert partial.json()["missing"] == []

    # GET /offers/{id} shows missing == [].
    fetched = reviewer.get(f"/api/v1/offers/{v1_id}")
    assert fetched.status_code == 200, fetched.text
    assert fetched.json()["missing"] == []
    assert "snapshot" not in fetched.json()

    # Issue v1.
    issued = office.post(f"/api/v1/offers/{v1_id}/issue")
    assert issued.status_code == 200, issued.text
    v1_issued = issued.json()
    assert v1_issued["status"] == "issued"
    assert v1_issued["issued_by"] == "human:api-offer-office"
    assert v1_issued["issued_at"] is not None
    assert v1_issued["expired"] is False

    # Re-issue returns 409 offer_not_draft.
    reissue = office.post(f"/api/v1/offers/{v1_id}/issue")
    assert (reissue.status_code, reissue.json()) == (409, {"error": "offer_not_draft"})

    # Стороны зафиксированы при выпуске: правка справочника документ не меняет.
    from bulat.services.offers import document_data
    legal_id = session.get(Offer, UUID(v1_id)).legal_entity_id
    before = document_data(session, UUID(v1_id)).legal["requisites"]
    set_legal_requisites(session, SYS, legal_id, {**FULL_LEGAL_REQUISITES, "bank_name": "Другой банк"})
    session.flush()
    assert document_data(session, UUID(v1_id)).legal["requisites"] == before
    assert before["bank_name"] == FULL_LEGAL_REQUISITES["bank_name"]

    # Client PDF.
    c_pdf = office.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "client", "format": "pdf"})
    assert c_pdf.status_code == 200
    assert c_pdf.headers["content-type"] == "application/pdf"
    expected_client_name = document_name(v1_issued["number"], 1, "client", "pdf")
    assert expected_client_name in unquote(c_pdf.headers["content-disposition"])
    assert c_pdf.content.startswith(b"%PDF")

    # Internal PDF & XLSX.
    i_pdf = office.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "internal", "format": "pdf"})
    assert i_pdf.status_code == 200
    assert i_pdf.headers["content-type"] == "application/pdf"
    assert i_pdf.content.startswith(b"%PDF")

    i_xlsx = office.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "internal", "format": "xlsx"})
    assert i_xlsx.status_code == 200
    assert i_xlsx.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    expected_xlsx_name = document_name(v1_issued["number"], 1, "internal", "xlsx")
    assert expected_xlsx_name in unquote(i_xlsx.headers["content-disposition"])
    wb = load_workbook(BytesIO(i_xlsx.content))
    assert wb.sheetnames == ["КП", "Расшифровка"]

    # Client XLSX is unsupported -> 422 offer_document_unsupported.
    c_xlsx = office.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "client", "format": "xlsx"})
    assert (c_xlsx.status_code, c_xlsx.json()) == (422, {"error": "offer_document_unsupported"})

    # Create and issue v2 -> GET /inquiries/{id}/offers returns [v2, v1] and v1 is replaced.
    v2_resp = office.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": "0.20"})
    assert v2_resp.status_code == 201, v2_resp.text
    v2 = v2_resp.json()
    assert (v2["number"], v2["version"]) == (v1_issued["number"], 2)

    v2_up = office.put(f"/api/v1/offers/{v2['id']}", json={
        "revision": v2["revision"],
        "price_net": str(high),
        "valid_until": future_date,
        "payment_terms": [{"share": "100", "days": 0}],
    })
    assert v2_up.status_code == 200, v2_up.text
    v2_issued = office.post(f"/api/v1/offers/{v2['id']}/issue")
    assert v2_issued.status_code == 200, v2_issued.text

    listed = reviewer.get(f"/api/v1/inquiries/{inq_id}/offers")
    assert listed.status_code == 200, listed.text
    versions = listed.json()
    assert [row["version"] for row in versions] == [2, 1]
    assert [row["status"] for row in versions] == ["issued", "replaced"]
    assert all("snapshot" not in row for row in versions)

    # Replaced v1 document is still downloadable.
    v1_doc_after = reviewer.get(f"/api/v1/offers/{v1_id}/document", params={"kind": "client", "format": "pdf"})
    assert v1_doc_after.status_code == 200 and v1_doc_after.content.startswith(b"%PDF")


def test_master_forbidden_on_all_offer_endpoints(office, master, confirmed_inquiry):
    inq_id, _ = confirmed_inquiry
    offer = office.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": "0.20"}).json()
    offer_id = offer["id"]

    forbidden = (403, {"error": "role_forbidden"})
    for resp in (
        master.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": "0.20"}),
        master.get(f"/api/v1/inquiries/{inq_id}/offers"),
        master.get(f"/api/v1/offers/{offer_id}"),
        master.put(f"/api/v1/offers/{offer_id}", json={"revision": 1, "note": "нет доступа"}),
        master.post(f"/api/v1/offers/{offer_id}/issue"),
        master.get(f"/api/v1/offers/{offer_id}/document", params={"kind": "client", "format": "pdf"}),
    ):
        assert (resp.status_code, resp.json()) == forbidden


def test_offer_expired_flag_and_agent_execution(client, office, agent_client, session, confirmed_inquiry):
    inq_id, inq_path = confirmed_inquiry
    card = state(office, inq_path)
    low = Decimal(card["quote"]["total_min"])

    agent = agent_client("offer-bot")
    # Agent cannot read or mutate offer human routes.
    assert agent.get(f"/api/v1/inquiries/{inq_id}/offers").status_code == 403
    assert agent.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": None}).status_code == 403

    # Stage 1 -> propose offer.create, approve by office.
    prop = agent.post("/api/v1/agent/actions/offer.create", json={
        "payload": {"inquiry_id": str(inq_id), "vat_rate": "0.20"},
        "reason": "Подготовка черновика КП",
    })
    assert prop.status_code == 201, prop.text
    dec_id = prop.json()["decision"]["id"]
    approved = office.post(f"/api/v1/decisions/{dec_id}/approve", json={})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    offer_id = approved.json()["result"]["id"]

    # Stage 2 -> agent executes offer.update directly, preserving unset fields.
    assert client.put("/api/v1/actions/offer.update/stage", json={"stage": 2}).status_code == 200
    past_date = (date.today() - timedelta(days=2)).isoformat()
    upd = agent.post("/api/v1/agent/actions/offer.update", json={
        "payload": {
            "offer_id": offer_id,
            "revision": 1,
            "price_net": str(low),
            "valid_until": past_date,
            "payment_terms": [{"share": "100", "days": 0}],
        },
        "reason": "Заполнение цены и срока действия",
    })
    assert upd.status_code == 200, upd.text
    result = upd.json()["result"]
    assert Decimal(result["vat_rate"]) == Decimal("0.20")  # vat_rate was NOT wiped!
    assert result["missing"] == []
    assert result["expired"] is False  # draft is never expired

    issued = office.post(f"/api/v1/offers/{offer_id}/issue")
    assert issued.status_code == 200, issued.text
    assert issued.json()["expired"] is True

    # Journal has agent:offer-bot for offer.update.
    entries = session.scalars(
        select(JournalEntry).where(JournalEntry.entity == "offers", JournalEntry.entity_id == offer_id)
    ).all()
    assert any(e.action == "offer.update" and e.actor == "agent:offer-bot" for e in entries)


def _issued_offer(office, confirmed_inquiry):
    inq_id, path = confirmed_inquiry
    price = state(office, path)["quote"]["total_min"]
    offer = office.post(f"/api/v1/inquiries/{inq_id}/offers", json={"vat_rate": "0.20"}).json()
    updated = office.put(f"/api/v1/offers/{offer['id']}", json={
        "revision": offer["revision"], "price_net": price,
        "valid_until": (date.today() + timedelta(days=30)).isoformat(),
        "payment_terms": [{"share": "40", "days": 0}, {"share": "60", "days": 14}],
    })
    assert updated.status_code == 200, updated.text
    issued = office.post(f"/api/v1/offers/{offer['id']}/issue")
    assert issued.status_code == 200, issued.text
    return issued.json()


def test_send_accept_order_and_payment_stages(office, confirmed_inquiry):
    offer = _issued_offer(office, confirmed_inquiry)
    path = f"/api/v1/offers/{offer['id']}"
    sent = office.post(path + "/send", json={"note": "Отправлено"})
    assert sent.status_code == 200
    assert sent.json()["sent_note"] == "Отправлено"
    assert sent.json()["sent_at"] and sent.json()["sent_by"]
    accepted = office.post(path + "/accept", json={"number": "DEMO-ORDER-25"})
    assert accepted.status_code == 201, accepted.text
    result = accepted.json()
    assert result["offer"]["status"] == "accepted"
    assert result["offer"]["accepted_at"] and result["offer"]["accepted_by"]
    assert result["offer"]["order_id"] == result["order_id"]
    order = office.get(f"/api/v1/orders/{result['order_id']}")
    assert order.status_code == 200
    assert Decimal(order.json()["price_net"]) == Decimal(offer["price_net"])
    stages = office.get(f"/api/v1/orders/{result['order_id']}/payment-stages")
    assert stages.status_code == 200
    assert [Decimal(row["share"]) for row in stages.json()] == [Decimal("0.4"), Decimal("0.6")]
    repeat = office.post(path + "/accept", json={"number": "DEMO-ORDER-25"})
    assert repeat.status_code == 200 and repeat.json()["order_id"] == result["order_id"]
    other = office.post(path + "/accept", json={"number": "DEMO-ORDER-26"})
    assert (other.status_code, other.json()) == (
        409, {"error": "offer_already_accepted", "detail": {"order_id": result["order_id"]}},
    )


def test_decline_document_and_expired_accept(office, session, confirmed_inquiry):
    offer = _issued_offer(office, confirmed_inquiry)
    path = f"/api/v1/offers/{offer['id']}"
    assert office.post(path + "/decline", json={}).status_code == 422
    assert office.post(path + "/decline", json={"reason": "  "}).status_code == 422
    session.execute(text("UPDATE offers SET valid_until = :day WHERE id = :id"),
                    {"day": date.today() - timedelta(days=2), "id": UUID(offer["id"])})
    expired = office.post(path + "/accept", json={"number": "DEMO-EXPIRED"})
    assert (expired.status_code, expired.json()) == (409, {"error": "offer_expired"})
    declined = office.post(path + "/decline", json={"reason": "Не подходит"})
    assert declined.status_code == 200, declined.text
    assert declined.json()["decline_reason"] == "Не подходит"
    assert declined.json()["declined_at"] and declined.json()["declined_by"]
    doc = office.get(path + "/document", params={"kind": "client", "format": "pdf"})
    assert doc.status_code == 200 and doc.content.startswith(b"%PDF")


def test_offer_transitions_forbidden_to_master_and_agent(client, office, master, agent_client, session, confirmed_inquiry):
    offer = _issued_offer(office, confirmed_inquiry)
    path = f"/api/v1/offers/{offer['id']}"
    agent = agent_client("offer-transition-bot")
    bodies = {"send": {"note": None}, "accept": {"number": "DEMO-AGENT"}, "decline": {"reason": "Нет"}}
    before_orders = office.get("/api/v1/orders").json()
    for action, body in bodies.items():
        response = master.post(f"{path}/{action}", json=body)
        assert (response.status_code, response.json()) == (403, {"error": "role_forbidden"})
        response = agent.post(f"{path}/{action}", json=body)
        assert (response.status_code, response.json()) == (403, {"error": "humans_only"})
        for stage in (0, 1, 2):
            session.execute(text("INSERT INTO action_stages (action, stage, updated_at) VALUES (:action, :stage, now()) "
                                 "ON CONFLICT (action) DO UPDATE SET stage = :stage"),
                            {"action": f"offer.{action}", "stage": stage})
            response = agent.post(f"/api/v1/agent/actions/offer.{action}", json={
                "payload": {"offer_id": offer["id"], **body}, "reason": "Проверка",
            })
            assert (response.status_code, response.json()) == (403, {"error": "action_not_for_agents"})
    assert office.get(path).json() == offer
    assert office.get("/api/v1/orders").json() == before_orders
