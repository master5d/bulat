"""План 40, задача 4: правки по ревью — дубли контрагента в Эльбе, правка ИНН, снимок сторон КП."""

from datetime import date
from decimal import Decimal as D
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.autonomy.registry import ACTIONS, OFFICE
from bulat.country.ru import complete_inn
from bulat.country.ru.elba.client import ElbaClient, ElbaError
from bulat.country.ru.elba.sync import export_invoice
from bulat.db.models import Counterparty, ExternalLink, JournalEntry, LegalEntity
from bulat.errors import InvalidTaxBranchCode, InvalidTaxId, NotFound
from bulat.services import invoices as invoices_service
from bulat.services.offers import OfferUpdate, create_offer, issue_offer, update_offer
from bulat.services.orders import create_order
from bulat.services.settings import (
    create_counterparty,
    create_legal_entity,
    set_counterparty_requisites,
    set_counterparty_tax_id,
    set_legal_entity_tax_id,
    set_legal_requisites,
)
from elba_stub import ElbaStub
from factories import SYS, make_counterparty, make_legal_entity, make_shop
from test_inquiries import state
from test_inquiry_review import confirm, submit
from test_offer_requisites import FULL_LEGAL_REQUISITES
from test_offers import (  # noqa: F401 — фикстуры КП
    OFFICE_ACTOR,
    _create_priced_inquiry,
    offer_tariffs,
    office,
    reviewer,
)

OTHER = complete_inn("002222222")


# --- 1. Эльба: повтор после сбоя не плодит контрагентов без ИНН ---------------------------

class FailBillsOnce:
    """Транспорт поверх заглушки: первый POST счёта отвечает 400, остальное — как заглушка."""

    def __init__(self, stub):
        self.stub = stub
        self.failed = False

    def __call__(self, method, url, headers, body=None):
        if not self.failed and method.upper() == "POST" and url.endswith("/bills"):
            self.failed = True
            return 400, b'{"message": "demo failure"}'
        return self.stub(method, url, headers, body)


def _issued(session, entity, counterparty, number):
    order = create_order(
        session, SYS, number=number, legal_entity_id=entity.id, counterparty_id=counterparty.id,
        title="Заказ Демо", price_net=D("10000.00"), vat_rate=D("0.20"), estimate_date=date(2026, 11, 1),
    )
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("12000.00"), issued_on=date(2026, 11, 5))
    return invoices_service.issue_invoice(session, SYS, draft.id)


def test_elba_retry_after_bill_failure_reuses_contractor_without_tax_id(session):
    entity = make_legal_entity(session)
    counterparty = create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=None)
    invoice = _issued(session, entity, counterparty, "E-R-1")
    stub = ElbaStub()
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    # Тёзка с ИНН — другой контрагент; с ним связывать нельзя.
    stub.add_contractor(org["id"], name="Клиент без ИНН Демо", inn=OTHER)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=FailBillsOnce(stub))

    # Шаг целиком откатывается, как в запросе API: связь контрагента в базе не остаётся.
    with pytest.raises(ElbaError):
        with session.begin_nested():
            export_invoice(session, SYS, invoice.id, elba)
    assert session.scalars(select(ExternalLink)).all() == []
    assert len(stub.contractors[org["id"]]) == 2

    link = export_invoice(session, SYS, invoice.id, elba)

    no_inn = [c for c in stub.contractors[org["id"]] if not c.get("inn")]
    assert len(no_inn) == 1, "повтор не должен заводить второго контрагента"
    assert stub.bills[org["id"]][link.external_id]["contractorId"] == no_inn[0]["id"]
    contractor_link = session.scalars(select(ExternalLink).where(ExternalLink.kind == "contractor")).one()
    assert contractor_link.external_id == no_inn[0]["id"]


def test_elba_name_match_is_exact(session):
    entity = make_legal_entity(session)
    counterparty = create_counterparty(session, SYS, name="Клиент Демо", tax_id=None)
    invoice = _issued(session, entity, counterparty, "E-R-2")
    stub = ElbaStub()
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    longer = stub.add_contractor(org["id"], name="Клиент Демо-2")
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)

    link = export_invoice(session, SYS, invoice.id, elba)

    assert len(stub.contractors[org["id"]]) == 2
    assert stub.bills[org["id"]][link.external_id]["contractorId"] != longer["id"]


def test_elba_link_survives_tax_id_change(session):
    entity = make_legal_entity(session)
    counterparty = create_counterparty(session, SYS, name="Клиент Демо", tax_id=None)
    stub = ElbaStub()
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)
    export_invoice(session, SYS, _issued(session, entity, counterparty, "E-R-3").id, elba)

    set_counterparty_tax_id(session, SYS, counterparty.id, tax_id="0098765437", tax_branch_code=None)
    export_invoice(session, SYS, _issued(session, entity, counterparty, "E-R-4").id, elba)

    assert len(stub.contractors[org["id"]]) == 1


# --- 2. Правка ИНН -----------------------------------------------------------------------

def test_set_counterparty_tax_id(session):
    make_shop(session)
    cp = create_counterparty(session, SYS, name="Клиент Демо", tax_id=None)
    updated = set_counterparty_tax_id(session, SYS, cp.id, tax_id=" 0098765437 ", tax_branch_code="001601001")
    assert (updated.tax_id, updated.tax_branch_code) == ("0098765437", "001601001")
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "counterparty.tax_id")).one()
    assert entry.entity_id == str(cp.id)
    assert entry.before["tax_id"] is None and entry.after["tax_id"] == "0098765437"

    cleared = set_counterparty_tax_id(session, SYS, cp.id, tax_id="  ", tax_branch_code="")
    assert (cleared.tax_id, cleared.tax_branch_code) == (None, None)
    with pytest.raises(InvalidTaxId):
        set_counterparty_tax_id(session, SYS, cp.id, tax_id="0098765430", tax_branch_code=None)
    with pytest.raises(InvalidTaxBranchCode):
        set_counterparty_tax_id(session, SYS, cp.id, tax_id=None, tax_branch_code="плохой")
    with pytest.raises(NotFound):
        set_counterparty_tax_id(session, SYS, UUID(int=7), tax_id=None, tax_branch_code=None)


def test_set_legal_entity_tax_id_follows_branch_code_rules(session):
    make_shop(session)
    entity = create_legal_entity(session, SYS, name="ООО Демо", tax_id=None, vat_mode="vat")
    with pytest.raises(InvalidTaxBranchCode):
        set_legal_entity_tax_id(session, SYS, entity.id, tax_id="0012345673", tax_branch_code=None)
    updated = set_legal_entity_tax_id(session, SYS, entity.id, tax_id="0012345673", tax_branch_code="001601001")
    assert (updated.tax_id, updated.tax_branch_code) == ("0012345673", "001601001")
    sole = complete_inn("0012345678")
    with pytest.raises(InvalidTaxBranchCode):
        set_legal_entity_tax_id(session, SYS, entity.id, tax_id=sole, tax_branch_code="001601001")
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == "legal_entity.tax_id")).one()


def test_tax_id_actions_registered_for_office():
    for name in ("counterparty.tax_id", "legal_entity.tax_id"):
        spec = ACTIONS[name]
        assert (spec.roles, spec.risk, spec.agent, spec.never) == (OFFICE, "low", False, None)


def test_api_put_tax_id(client, session):
    make_shop(session)
    cp = create_counterparty(session, SYS, name="Клиент Демо", tax_id=None)
    ok = client.put(f"/api/v1/counterparties/{cp.id}/tax-id", json={"tax_id": "0098765437", "tax_branch_code": None})
    assert ok.status_code == 200, ok.text
    assert ok.json()["tax_id"] == "0098765437"
    bad = client.put(f"/api/v1/counterparties/{cp.id}/tax-id", json={"tax_id": "0098765430"})
    assert (bad.status_code, bad.json()["error"]) == (422, "invalid_tax_id")
    assert client.put(f"/api/v1/counterparties/{UUID(int=9)}/tax-id", json={"tax_id": None}).status_code == 404

    entity = create_legal_entity(session, SYS, name="ООО Демо", tax_id=None, vat_mode="usn")
    legal = client.put(f"/api/v1/legal-entities/{entity.id}/tax-id", json={"tax_id": complete_inn("0012345678")})
    assert legal.status_code == 200, legal.text
    assert legal.json()["tax_id"] == complete_inn("0012345678")
    kpp = client.put(f"/api/v1/legal-entities/{entity.id}/tax-id", json={"tax_id": "0012345673"})
    assert (kpp.status_code, kpp.json()["error"]) == (422, "invalid_tax_branch_code")


def test_api_tax_id_is_humans_only(agent_client, session):
    cp = make_counterparty(session)
    agent = agent_client()
    assert agent.put(f"/api/v1/counterparties/{cp.id}/tax-id", json={"tax_id": None}).status_code == 403


# --- 3. Снимок сторон КП без контактов --------------------------------------------------------

def test_issued_offer_snapshot_has_no_counterparty_contacts(office, reviewer, session, offer_tariffs):
    entity = make_legal_entity(session)
    set_legal_requisites(session, SYS, entity.id, FULL_LEGAL_REQUISITES)
    cp = create_counterparty(session, SYS, name="Клиент Демо", tax_id=None, contact_name="Демо Контактов",
                             phone="+7 000", note="Примечание")
    set_counterparty_requisites(session, SYS, cp.id, {"address": "г. Демо"})
    path = _create_priced_inquiry(office, number="OFF-SNAP", legal_entity_id=entity.id, counterparty_id=cp.id)
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    offer = create_offer(session, OFFICE_ACTOR, UUID(path.rsplit("/", 1)[1]))
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision, price_net=D(offer.snapshot["quote"]["total_min"]),
        vat_rate=D("0.20"), valid_until=date(2026, 12, 31), payment_terms=[{"share": "100", "days": 0}],
    ))
    issued = issue_offer(session, OFFICE_ACTOR, offer.id)
    assert issued.snapshot["parties"]["counterparty"]["requisites"] == {"address": "г. Демо"}
    assert session.get(Counterparty, cp.id).requisites["phone"] == "+7 000"
    assert session.get(LegalEntity, entity.id) is not None
