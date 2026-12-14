from types import SimpleNamespace
from uuid import uuid4

import pytest
from sqlalchemy import select

from bulat.db.models import JournalEntry
from bulat.errors import NotFound, RequisitesInvalid
from bulat.offers.requisites import (
    COUNTERPARTY_FIELDS,
    LEGAL_FIELDS,
    clean_requisites,
    missing_counterparty,
    missing_legal,
)
from bulat.services.settings import set_counterparty_requisites, set_legal_requisites
from factories import SYS, make_counterparty, make_legal_entity, make_section


FULL_LEGAL_REQUISITES = {
    "address": "101000, г. Демо, ул. Сталеваров, д. 1",
    "bank_name": "Демо-Банк",
    "bank_account": "00702810000000000001",
    "bik": "004525001",
    "signer_name": "Иванов И. И.",
    "signer_title": "Генеральный директор",
}


def test_clean_requisites_valid_trims_and_drops_empty():
    cleaned = clean_requisites(
        {
            "address": "  г. Демо, ул. Примерная, д. 2  ",
            "bank_name": "  Банк  ",
            "bank_account": " 00702810000000000001 ",
            "bik": " 004525001 ",
            "signer_name": "",
            "signer_title": "   ",
        },
        LEGAL_FIELDS,
    )
    assert cleaned == {
        "address": "г. Демо, ул. Примерная, д. 2",
        "bank_name": "Банк",
        "bank_account": "00702810000000000001",
        "bik": "004525001",
    }


def test_clean_requisites_rejects_invalid_values():
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"unknown": "val"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bik": "00452500"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bik": "0045250012"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bik": "00452500a"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bank_account": "0070281000000000000"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bank_account": "007028100000000000012"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"bank_account": "0070281000000000000x"}, LEGAL_FIELDS)
    with pytest.raises(RequisitesInvalid):
        clean_requisites({"address": "а" * 256}, LEGAL_FIELDS)
    assert clean_requisites({"address": "  " + "а" * 255 + "  "}, COUNTERPARTY_FIELDS) == {"address": "а" * 255}


def test_missing_legal_and_counterparty():
    empty_legal = SimpleNamespace(name="ООО Демо", tax_id="0012345673", requisites={})
    assert missing_legal(empty_legal) == list(LEGAL_FIELDS)

    no_identity_legal = SimpleNamespace(name=" ", tax_id="", requisites=dict(FULL_LEGAL_REQUISITES))
    assert missing_legal(no_identity_legal) == ["name"]  # ИНН — предупреждение, не блокер (план 40)

    full_legal = SimpleNamespace(name="ООО Демо", tax_id="0012345673", requisites=dict(FULL_LEGAL_REQUISITES))
    assert missing_legal(full_legal) == []

    empty_cp = SimpleNamespace(name="Клиент Демо", tax_id="0098765437", requisites={})
    assert missing_counterparty(empty_cp) == ["address"]

    full_cp = SimpleNamespace(name="Клиент Демо", tax_id="0098765437", requisites={"address": "г. Демо"})
    assert missing_counterparty(full_cp) == []


def test_put_legal_requisites_saves_lists_erases_and_journals(client, session):
    entity = make_legal_entity(session)
    assert missing_legal(entity) == list(LEGAL_FIELDS)

    put = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json=FULL_LEGAL_REQUISITES)
    assert put.status_code == 200, put.text
    assert put.json()["requisites"] == FULL_LEGAL_REQUISITES

    listed = client.get("/api/v1/legal-entities")
    assert listed.status_code == 200
    row = next(item for item in listed.json() if item["id"] == str(entity.id))
    assert row["requisites"] == FULL_LEGAL_REQUISITES

    session.expire_all()
    assert missing_legal(session.get(type(entity), entity.id)) == []

    entry = session.scalars(
        select(JournalEntry).where(
            JournalEntry.action == "legal_entity.requisites",
            JournalEntry.entity_id == str(entity.id),
        )
    ).one()
    assert entry.actor == "human:test"
    assert entry.after == {"requisites": FULL_LEGAL_REQUISITES}

    updated_payload = {**FULL_LEGAL_REQUISITES, "signer_title": ""}
    erased = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json=updated_payload)
    assert erased.status_code == 200
    assert "signer_title" not in erased.json()["requisites"]
    session.expire_all()
    assert missing_legal(session.get(type(entity), entity.id)) == ["signer_title"]


def test_put_counterparty_requisites_saves_lists_and_journals(client, session):
    counterparty = make_counterparty(session)
    assert missing_counterparty(counterparty) == ["address"]

    put = client.put(
        f"/api/v1/counterparties/{counterparty.id}/requisites",
        json={"address": "  102000, г. Демо, пр. Заводской, д. 5  "},
    )
    assert put.status_code == 200, put.text
    assert put.json()["requisites"] == {"address": "102000, г. Демо, пр. Заводской, д. 5"}

    listed = client.get("/api/v1/counterparties")
    assert listed.status_code == 200
    row = next(item for item in listed.json() if item["id"] == str(counterparty.id))
    assert row["requisites"] == {"address": "102000, г. Демо, пр. Заводской, д. 5"}

    session.expire_all()
    assert missing_counterparty(session.get(type(counterparty), counterparty.id)) == []

    entry = session.scalars(
        select(JournalEntry).where(
            JournalEntry.action == "counterparty.requisites",
            JournalEntry.entity_id == str(counterparty.id),
        )
    ).one()
    assert entry.actor == "human:test"

    erased = client.put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={"address": ""})
    assert erased.status_code == 200
    assert erased.json()["requisites"] == {}


def test_put_requisites_validation_and_not_found(client, session):
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)

    bad_bik = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={"bik": "12345678"})
    assert bad_bik.status_code == 422
    assert bad_bik.json()["error"] == "requisites_invalid"

    unknown_legal = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={"extra": "value"})
    assert unknown_legal.status_code == 422
    assert unknown_legal.json()["error"] == "requisites_invalid"

    unknown_cp = client.put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={"bik": "004525001"})
    assert unknown_cp.status_code == 422
    assert unknown_cp.json()["error"] == "requisites_invalid"

    missing_id = uuid4()
    assert client.put(f"/api/v1/legal-entities/{missing_id}/requisites", json={}).status_code == 404
    assert client.put(f"/api/v1/counterparties/{missing_id}/requisites", json={}).status_code == 404

    with pytest.raises(NotFound):
        set_legal_requisites(session, SYS, missing_id, {})
    with pytest.raises(NotFound):
        set_counterparty_requisites(session, SYS, missing_id, {})


def test_put_requisites_permissions(client_as, agent_client, session):
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)
    section = make_section(session)

    master = client_as("master", login="master-req", section=section)
    assert master.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={}).status_code == 403
    assert master.put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={}).status_code == 403

    agent = agent_client("req-agent")
    assert agent.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={}).status_code == 403
    assert agent.put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={}).status_code == 403

    staff = client_as("staff", login="staff-req")
    assert staff.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={"bik": "004525001"}).status_code == 200
    assert staff.put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={"address": "г. Демо"}).status_code == 200


def test_put_legal_requisites_replaces_entire_dict(client, session):
    entity = make_legal_entity(session)
    full = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json=FULL_LEGAL_REQUISITES)
    assert full.status_code == 200
    assert full.json()["requisites"] == FULL_LEGAL_REQUISITES

    partial = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={"address": "Новый адрес"})
    assert partial.status_code == 200
    assert partial.json()["requisites"] == {"address": "Новый адрес"}

    session.expire_all()
    reloaded = session.get(type(entity), entity.id)
    assert reloaded.requisites == {"address": "Новый адрес"}
    assert missing_legal(reloaded) == ["bank_name", "bank_account", "bik", "signer_name", "signer_title"]

    cleared = client.put(f"/api/v1/legal-entities/{entity.id}/requisites", json={})
    assert cleared.status_code == 200
    assert cleared.json()["requisites"] == {}
    session.expire_all()
    assert missing_legal(session.get(type(entity), entity.id)) == list(LEGAL_FIELDS)
