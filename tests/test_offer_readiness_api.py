import pytest
from sqlalchemy import func, select

from bulat.db.base import Base
from bulat.domain import UserRole
from factories import make_section, make_shop
from test_offer_requisites import FULL_LEGAL_REQUISITES
from test_quote_refs import OPERATION, RATE, SETTINGS, TARIFF


PATH = f"{SETTINGS}/offer-readiness"
SHOP_CODES = ["tariffs_empty", "operations_empty", "material_rules_empty", "legal_entity_none"]


def test_empty_shop_report_is_repeatable_and_does_not_write(client, session):
    make_shop(session)

    def counts():
        return {
            table.name: session.scalar(select(func.count()).select_from(table))
            for table in Base.metadata.sorted_tables
        }

    before = counts()
    first = client.get(PATH)
    second = client.get(PATH)
    assert first.status_code == second.status_code == 200
    report = first.json()
    assert second.json() == report
    assert set(report) == {"ready", "items", "warnings"}
    assert report["warnings"] == []
    assert report["ready"] is False
    assert [item["code"] for item in report["items"]] == SHOP_CODES
    assert [item["where"] for item in report["items"]] == [
        "/settings/tariffs", "/settings/operations", "/settings/material-rules", "/legal-entities",
    ]
    for item in report["items"]:
        assert set(item) == {"code", "scope", "entity_id", "entity_name", "missing", "where", "what"}
        assert item["scope"] == "shop"
        assert item["entity_id"] is None and item["entity_name"] is None
        assert item["missing"] == []
        assert item["what"].strip()
    assert counts() == before


def test_shop_becomes_ready_after_configuration_through_api(client, session):
    make_shop(session)
    assert client.get(PATH).status_code == 200
    tariff = client.post(f"{SETTINGS}/tariffs", json=TARIFF)
    assert tariff.status_code == 201, tariff.text
    operation = client.post(f"{SETTINGS}/operations", json=OPERATION)
    assert operation.status_code == 201, operation.text
    rate = client.post(f"{SETTINGS}/operations/{operation.json()['id']}/rates", json=RATE)
    assert rate.status_code == 201, rate.text
    rules = client.put(f"{SETTINGS}/material-rules", json={"default": {"kerf_mm": 3}})
    assert rules.status_code == 200, rules.text
    legal = client.post("/api/v1/legal-entities", json={
        "name": "ООО Демо-готовность", "tax_id": "0012345673",
        "tax_branch_code": "001601001", "vat_mode": "vat",
    })
    assert legal.status_code == 201, legal.text
    legal_id = legal.json()["id"]
    partial = client.get(PATH)
    assert partial.status_code == 200, partial.text
    assert partial.json() == {"ready": False, "items": [{
        "code": "legal_requisites_incomplete", "scope": "legal_entity",
        "entity_id": legal_id, "entity_name": "ООО Демо-готовность",
        "missing": ["address", "bank_name", "bank_account", "bik", "signer_name", "signer_title"],
        "where": f"/legal-entities/{legal_id}/requisites", "what": "Заполнить реквизиты юрлица",
    }], "warnings": []}
    requisites = client.put(f"/api/v1/legal-entities/{legal_id}/requisites", json=FULL_LEGAL_REQUISITES)
    assert requisites.status_code == 200, requisites.text
    ready = client.get(PATH)
    assert ready.status_code == 200, ready.text
    assert ready.json() == {"ready": True, "items": [], "warnings": []}


@pytest.mark.parametrize("role", [UserRole.OWNER, UserRole.STAFF, UserRole.TECHNOLOGIST])
def test_office_roles_read_report(client_as, session, role):
    make_shop(session)
    client = client_as(role, login=f"readiness-{role.value}")
    response = client.get(PATH)
    assert response.status_code == 200, response.text
    assert [item["code"] for item in response.json()["items"]] == SHOP_CODES


def test_master_cannot_read_report(client_as, session):
    section = make_section(session, "Демо-участок готовности")
    client = client_as(UserRole.MASTER, login="readiness-master", section=section)
    response = client.get(PATH)
    assert response.status_code == 403, response.text


def test_agent_token_reads_report(agent_client, session):
    make_shop(session)
    response = agent_client().get(PATH)
    assert response.status_code == 200, response.text
    assert response.json()["ready"] is False
    assert [item["code"] for item in response.json()["items"]] == SHOP_CODES


@pytest.mark.parametrize("method", ["POST", "PUT"])
def test_report_rejects_writes(client, method):
    response = client.request(method, PATH, json={})
    assert response.status_code == 405, response.text
