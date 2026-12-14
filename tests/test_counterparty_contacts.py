"""План 40, задача 3: контактное лицо, телефон и примечание контрагента — необязательные поля в реквизитах."""

from datetime import date
from decimal import Decimal as D
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.db.models import Counterparty, JournalEntry
from bulat.domain import OfferStatus
from bulat.errors import RequisitesInvalid
from bulat.offers.requisites import COUNTERPARTY_CONTACT_FIELDS, COUNTERPARTY_FIELDS, missing_counterparty
from bulat.services.offers import OfferUpdate, create_offer, issue_offer, update_offer
from bulat.services.settings import create_counterparty, set_counterparty_requisites
from factories import SYS, make_counterparty, make_shop
from test_inquiries import state
from test_inquiry_review import confirm, submit
from test_offers import (  # noqa: F401 — фикстуры КП
    OFFICE_ACTOR,
    _create_priced_inquiry,
    counterparty,
    legal_entity,
    offer_tariffs,
    office,
    reviewer,
)

CONTACTS = {"contact_name": "Демо Контактов", "phone": "+7 (000) 000-00-00 доб. 1", "note": "Звонить после обеда"}


def _journal(session, counterparty_id, action):
    return session.scalars(
        select(JournalEntry).where(JournalEntry.action == action, JournalEntry.entity_id == str(counterparty_id))
    ).all()


def test_contact_fields_are_optional_and_not_required_for_offer():
    assert COUNTERPARTY_CONTACT_FIELDS == ("contact_name", "phone", "note")
    assert not set(COUNTERPARTY_CONTACT_FIELDS) & set(COUNTERPARTY_FIELDS)


def test_create_counterparty_with_contacts_in_one_call(session):
    make_shop(session)
    cp = create_counterparty(
        session, SYS, name="Клиент Демо", tax_id=None,
        contact_name="  Демо Контактов ", phone=" +7 000 ", note="",
    )
    session.expire_all()
    stored = session.get(Counterparty, cp.id)
    assert stored.requisites == {"contact_name": "Демо Контактов", "phone": "+7 000"}
    entries = _journal(session, cp.id, "counterparty.create")
    assert len(entries) == 1 and entries[0].after["requisites"] == stored.requisites


def test_create_counterparty_rejects_too_long_contacts_before_writing(session):
    make_shop(session)
    with pytest.raises(RequisitesInvalid) as exc:
        create_counterparty(session, SYS, name="Клиент Демо", phone="1" * 256)
    assert exc.value.detail == {"field": "phone", "reason": "too_long"}
    assert session.scalars(select(Counterparty)).all() == []


def test_set_requisites_saves_reads_and_clears_contacts(session):
    cp = make_counterparty(session)
    set_counterparty_requisites(session, SYS, cp.id, {"address": "г. Демо", **CONTACTS})
    session.expire_all()
    assert session.get(Counterparty, cp.id).requisites == {"address": "г. Демо", **CONTACTS}
    # Поле, не названное в запросе, остаётся; пустая строка стирает.
    set_counterparty_requisites(session, SYS, cp.id, {"phone": "", "note": "  "})
    session.expire_all()
    assert session.get(Counterparty, cp.id).requisites == {"address": "г. Демо", "contact_name": "Демо Контактов"}
    assert len(_journal(session, cp.id, "counterparty.requisites")) == 2


@pytest.mark.parametrize(("field", "limit"), [("contact_name", 255), ("phone", 255), ("note", 2000)])
def test_contact_length_limits(session, field, limit):
    cp = make_counterparty(session)
    set_counterparty_requisites(session, SYS, cp.id, {field: "я" * limit})
    with pytest.raises(RequisitesInvalid) as exc:
        set_counterparty_requisites(session, SYS, cp.id, {field: "я" * (limit + 1)})
    assert exc.value.detail == {"field": field, "reason": "too_long"}
    session.expire_all()
    assert session.get(Counterparty, cp.id).requisites == {field: "я" * limit}


def test_phone_is_free_text(session):
    cp = make_counterparty(session)
    set_counterparty_requisites(session, SYS, cp.id, {"phone": "звонить секретарю, 8-000-000"})
    assert cp.requisites["phone"] == "звонить секретарю, 8-000-000"


def test_contacts_do_not_count_as_missing():
    from types import SimpleNamespace

    assert missing_counterparty(SimpleNamespace(name="Клиент Демо", tax_id=None, requisites={"address": "г. Демо"})) == []
    assert missing_counterparty(SimpleNamespace(name="Клиент Демо", tax_id=None, requisites=dict(CONTACTS))) == ["address"]


def test_api_put_and_list_contacts(client, session):
    cp = make_counterparty(session)
    put = client.put(f"/api/v1/counterparties/{cp.id}/requisites", json={"address": "г. Демо", **CONTACTS})
    assert put.status_code == 200, put.text
    assert put.json()["requisites"] == {"address": "г. Демо", **CONTACTS}
    # Форма адреса в КП шлёт только адрес — контакты не стираются.
    only_address = client.put(f"/api/v1/counterparties/{cp.id}/requisites", json={"address": "г. Демо, д. 2"})
    assert only_address.json()["requisites"] == {"address": "г. Демо, д. 2", **CONTACTS}
    row = next(item for item in client.get("/api/v1/counterparties").json() if item["id"] == str(cp.id))
    assert row["requisites"]["phone"] == CONTACTS["phone"]
    too_long = client.put(f"/api/v1/counterparties/{cp.id}/requisites", json={"note": "я" * 2001})
    assert too_long.status_code == 422
    assert too_long.json()["error"] == "requisites_invalid"


def test_api_create_counterparty_with_contacts(client, session):
    make_shop(session)
    created = client.post("/api/v1/counterparties", json={"name": "Клиент Демо", "phone": "+7 000", "contact_name": "Демо"})
    assert created.status_code == 201, created.text
    assert created.json()["requisites"] == {"contact_name": "Демо", "phone": "+7 000"}


def test_offer_issues_without_contacts(office, reviewer, session, offer_tariffs, legal_entity, counterparty):
    assert not set(COUNTERPARTY_CONTACT_FIELDS) & set(counterparty.requisites)
    path = _create_priced_inquiry(office, number="OFF-CONTACTS", legal_entity_id=legal_entity.id, counterparty_id=counterparty.id)
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    offer = create_offer(session, OFFICE_ACTOR, UUID(path.rsplit("/", 1)[1]))
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision, price_net=D(offer.snapshot["quote"]["total_min"]),
        vat_rate=D("0.20"), valid_until=date(2026, 12, 31), payment_terms=[{"share": "100", "days": 0}],
    ))
    assert issue_offer(session, OFFICE_ACTOR, offer.id).status is OfferStatus.ISSUED
