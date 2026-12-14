from decimal import Decimal as D

import pytest
from sqlalchemy import select

from bulat.cutting.model import Rules, rules_to_json
from bulat.db.models import JournalEntry, ShopSettings
from bulat.demo.kmd_package import demo_rules
from bulat.domain import UserRole
from bulat.errors import MaterialRulesInvalid
from bulat.services.materials import material_rules, set_material_rules
from factories import SYS, make_section, make_shop


def test_default_material_rules_for_new_shop(client, session):
    make_shop(session)
    assert material_rules(session) == Rules()

    response = client.get("/api/v1/settings/material-rules")
    assert response.status_code == 200
    assert response.json() == rules_to_json(Rules())


def test_owner_updates_material_rules_and_journals(client, session):
    make_shop(session)
    payload = rules_to_json(demo_rules())

    updated = client.put("/api/v1/settings/material-rules", json=payload)
    assert updated.status_code == 200
    assert updated.json() == payload
    assert material_rules(session) == demo_rules()

    fetched = client.get("/api/v1/settings/material-rules")
    assert fetched.status_code == 200
    assert fetched.json() == payload

    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "shop.material_rules")).all()
    assert len(entries) == 1
    assert entries[0].actor == "human:test"
    assert entries[0].after == {"material_rules": payload}


def _body(response):
    return response.status_code, response.json()


def test_staff_reads_but_cannot_modify_material_rules(client_as, agent_client, anon_client, session):
    make_shop(session)
    section = make_section(session)
    session.commit()

    staff = client_as(UserRole.STAFF, login="staff-rules")
    master = client_as(UserRole.MASTER, login="master-rules", section=section)
    agent = agent_client("rules-bot")

    assert staff.get("/api/v1/settings/material-rules").status_code == 200
    assert _body(staff.put("/api/v1/settings/material-rules", json={"default": {"kerf_mm": 3}})) == (
        403,
        {"error": "role_forbidden"},
    )

    assert _body(master.get("/api/v1/settings/material-rules")) == (403, {"error": "role_forbidden"})
    assert _body(master.put("/api/v1/settings/material-rules", json={})) == (403, {"error": "role_forbidden"})

    assert _body(agent.get("/api/v1/settings/material-rules")) == (403, {"error": "humans_only"})
    assert _body(agent.put("/api/v1/settings/material-rules", json={})) == (403, {"error": "humans_only"})

    assert anon_client.get("/api/v1/settings/material-rules").status_code == 401
    assert anon_client.put("/api/v1/settings/material-rules", json={}).status_code == 401


@pytest.mark.parametrize("bad_payload", [
    {"default": {"kerf_mm": -1}},
    {"default": {"stock_lengths_mm": [-12000]}},
    {"default": {"unknown_field": 1}},
    {"unknown_top_level": {}},
    {"default": {"stock_lengths_mm": [12000], "end_trim_mm": 12000}},
    {"default": {"max_splices": 2}},
    {"rules": [{"group": "I30Б1"}, {"group": "I30Б1"}]},
])
def test_invalid_material_rules_rejected_and_previous_kept(client, session, bad_payload):
    make_shop(session)
    initial = {"default": {"kerf_mm": 4, "price_per_tonne": "91000"}, "rules": []}
    assert client.put("/api/v1/settings/material-rules", json=initial).status_code == 200
    session.commit()

    before = session.get(ShopSettings, 1).material_rules
    response = client.put("/api/v1/settings/material-rules", json=bad_payload)
    assert _body(response) == (422, {"error": "material_rules_invalid"})

    session.expire_all()
    assert session.get(ShopSettings, 1).material_rules == before
    assert material_rules(session).default.kerf_mm == 4
    assert material_rules(session).default.price_per_tonne == D("91000")


@pytest.mark.parametrize("non_object_payload", [["not", "an", "object"], "just-a-string", 123])
def test_non_object_material_rules_rejected_and_previous_kept(client, session, non_object_payload):
    make_shop(session)
    initial = {"default": {"kerf_mm": 4, "price_per_tonne": "91000"}, "rules": []}
    assert client.put("/api/v1/settings/material-rules", json=initial).status_code == 200
    session.commit()

    before = session.get(ShopSettings, 1).material_rules
    response = client.put("/api/v1/settings/material-rules", json=non_object_payload)
    assert response.status_code == 422

    session.expire_all()
    assert session.get(ShopSettings, 1).material_rules == before


def test_service_invalid_material_rules_raises_material_rules_invalid(session):
    make_shop(session)
    for bad in ({"default": {"kerf_mm": -1}}, {"default": {"unknown_field": 1}}):
        with pytest.raises(MaterialRulesInvalid) as exc:
            set_material_rules(session, SYS, bad)
        assert exc.value.code == "material_rules_invalid"
        assert exc.value.http_status == 422
    assert material_rules(session) == Rules()


def test_set_material_rules_rejects_twins(session):
    make_shop(session)
    good = {"default": {"kerf_mm": 4}, "rules": [{"group": "Лист 10", "steel": "С255", "kerf_mm": 1}]}
    set_material_rules(session, SYS, good)
    before = session.get(ShopSettings, 1).material_rules
    twins = {
        "default": {},
        "rules": [
            {"group": "Лист 10", "steel": "С255", "kerf_mm": 1},
            {"group": "Лист 10", "steel": "C255", "kerf_mm": 2},
        ],
    }

    with pytest.raises(MaterialRulesInvalid) as exc:
        set_material_rules(session, SYS, twins)
    assert exc.value.code == "material_rules_invalid"
    assert exc.value.http_status == 422
    session.expire_all()
    assert session.get(ShopSettings, 1).material_rules == before
