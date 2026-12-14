import json
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.db.models import Decision, Inquiry, JournalEntry, Operation
from bulat.domain import InquiryStatus, UserRole
from bulat.journal import acting
from factories import SYS, make_shop
from test_inquiries import CREATE, PATH, TONNAGE, UPDATE, create, mark_confirmed, state, tariff, update
from test_inquiry_metal import expect, put_metal


ACTION = "inquiry.update"
STAGE = f"/api/v1/actions/{ACTION}/stage"
RUN = f"/api/v1/agent/actions/{ACTION}"


@pytest.fixture
def inquiry(client, session):
    make_shop(session)
    tariff(client, "2026-03-01", "320.00")
    path = create(client)
    response = update(client, path, positions=[TONNAGE])
    assert response.status_code == 200, response.text
    before = state(client, path)
    assert before["quote"]["total_min"] == before["quote"]["total_max"] == "830.00"
    return path, before


def _request(path, *positions, revision):
    return {
        "payload": {
            **UPDATE, "inquiry_id": path.rsplit("/", 1)[1], "revision": revision, "title": "Уточнённая опора",
            "positions": list(positions),
        },
        "reason": "Уточнить массу опоры",
    }


def _decision(agent, body):
    response = agent.post(RUN, json=body)
    assert response.status_code == 201, response.text
    return response.json()["decision"]


def _approve(client, decision):
    response = client.post(f"/api/v1/decisions/{decision['id']}/approve", json={})
    assert response.status_code == 200, response.text
    return response.json()


def _assert_repriced(client, path, before):
    after = state(client, path)
    assert after["inquiry"]["title"] == "Уточнённая опора"
    assert after["positions"][0]["mass_t"] == "3.500"
    assert after["quote"]["total_min"] == after["quote"]["total_max"] == "1162.00"
    assert after["fingerprint"] != before["fingerprint"]


def _update_entries(session, path):
    inquiry_id = path.rsplit("/", 1)[1]
    return session.scalars(select(JournalEntry).where(
        JournalEntry.action == ACTION, JournalEntry.entity_id == inquiry_id,
    )).all()


def test_default_stage_waits_for_human_approval(client, agent_client, inquiry, session):
    path, before = inquiry
    body = _request(path, {**TONNAGE, "mass_t": "3.500"}, revision=before["inquiry"]["revision"])
    body["payload"]["title"] = "  Уточнённая опора  "
    decision = _decision(agent_client("quote-bot"), body)
    assert (decision["status"], decision["action"], decision["proposed_by"]) == (
        "pending", ACTION, "agent:quote-bot",
    )
    assert decision["payload"]["title"] == "Уточнённая опора"
    assert state(client, path) == before

    decided = _approve(client, decision)
    assert (decided["status"], decided["decided_by"]) == ("approved", "human:test")
    _assert_repriced(client, path, before)
    entries = [entry for entry in _update_entries(session, path) if entry.reason == f"decision:{decision['id']}"]
    assert entries and {entry.actor for entry in entries} == {"human:test"}


def test_stale_update_proposal_fails_on_execution(client, agent_client, session):
    make_shop(session)
    path = create(client)
    body = _request(path, TONNAGE, revision=1)
    decision = _decision(agent_client(), body)
    response = client.put(path, json={**UPDATE, "revision": 1, "title": "Правка диспетчера"})
    assert response.status_code == 200, response.text
    before = state(client, path)

    decided = _approve(client, decision)
    assert (decided["status"], decided["error"], decided["result"]) == ("failed", "inquiry_stale", None)
    assert before["inquiry"]["title"] == "Правка диспетчера"
    assert state(client, path) == before


def test_stage_zero_refuses_update(client, agent_client, inquiry):
    path, before = inquiry
    assert client.put(STAGE, json={"stage": 0}).status_code == 200
    body = _request(path, {**TONNAGE, "mass_t": "3.500"}, revision=before["inquiry"]["revision"])
    response = agent_client().post(RUN, json=body)
    assert (response.status_code, response.json()) == (403, {"error": "action_disabled"})
    assert state(client, path) == before
    decisions = client.get("/api/v1/decisions")
    assert decisions.status_code == 200 and decisions.json() == []


@pytest.mark.parametrize(("stage", "propose"), [(0, False), (1, False), (2, False), (2, True)])
def test_missing_inquiry_cannot_be_updated_or_proposed(client, agent_client, inquiry, stage, propose):
    path, before = inquiry
    decisions_before = client.get("/api/v1/decisions")
    assert decisions_before.status_code == 200
    assert client.put(STAGE, json={"stage": stage}).status_code == 200
    body = _request(f"{PATH}/{UUID(int=42)}", TONNAGE, revision=1)
    response = agent_client().post(RUN, json={**body, "propose": propose})
    assert (response.status_code, response.json()) == (404, {"error": "not_found"})
    decisions_after = client.get("/api/v1/decisions")
    assert (decisions_after.status_code, decisions_after.json()) == (200, decisions_before.json())
    assert state(client, path) == before


UNKNOWN_OPERATION = {
    "method": "operations", "title": "Пластина", "quantity": 5,
    "lines": [{"operation_id": str(UUID(int=42)), "program_minutes": "1.50", "program_origin": "expert"}],
}


@pytest.mark.parametrize(("target", "changes", "status", "error", "detail"), [
    ("missing", {"title": "   "}, 422, "inquiry_invalid",
     {"position": None, "line": None, "field": "title", "reason": "empty"}),
    ("missing", {}, 404, "not_found", None),
    ("confirmed", {"positions": [{**TONNAGE, "mass_t": "-1.000"}]}, 409, "inquiry_not_draft", None),
    ("confirmed", {}, 409, "inquiry_not_draft", None),
    ("closed", {"title": "   "}, 422, "inquiry_invalid",
     {"position": None, "line": None, "field": "title", "reason": "empty"}),
    ("closed", {}, 409, "inquiry_closed", None),
    ("missing", {"positions": [UNKNOWN_OPERATION]}, 404, "not_found", None),
    ("confirmed", {"positions": [UNKNOWN_OPERATION]}, 409, "inquiry_not_draft", None),
    ("draft", {"positions": [UNKNOWN_OPERATION]}, 422, "inquiry_invalid",
     {"position": 1, "line": 1, "field": "operation_id", "reason": "unknown_operation"}),
], ids=["bad-header-missing", "valid-missing", "bad-position-confirmed", "valid-confirmed",
        "bad-header-closed", "valid-closed",
        "unknown-operation-missing", "unknown-operation-confirmed", "unknown-operation-draft"])
def test_same_order_of_checks_on_every_path(client, agent_client, inquiry, session, target, changes, status, error,
                                               detail):
    path, initial = inquiry
    agent = agent_client()
    decision = _decision(agent, _request(path, TONNAGE, revision=initial["inquiry"]["revision"]))
    if target == "confirmed":
        mark_confirmed(client, session, path, action=ACTION)
    elif target == "closed":
        closed = client.post(f"{path}/close", json={"outcome": "client_declined", "reason": "Демо"})
        assert closed.status_code == 200, closed.text
    before = state(client, path)
    entries_before = {entry.id for entry in _update_entries(session, path)}
    target_path = f"{PATH}/{UUID(int=42)}" if target == "missing" else path
    body = _request(target_path, TONNAGE, revision=before["inquiry"]["revision"])
    body["payload"].update(changes)
    expected = {"error": error}
    if detail is not None:
        expected["detail"] = detail
    queue_path = "/api/v1/decisions"
    decisions_before = client.get(queue_path)
    assert (decisions_before.status_code, decisions_before.json()) == (200, [decision])

    for stage, propose in ((1, False), (2, False), (2, True), (0, False)):
        assert client.put(STAGE, json={"stage": stage}).status_code == 200
        response = agent.post(RUN, json={**body, "propose": propose})
        assert (response.status_code, response.json()) == (status, expected), (stage, propose)
        decisions = client.get(queue_path)
        assert (decisions.status_code, decisions.json()) == (200, decisions_before.json())
    human_payload = {key: value for key, value in body["payload"].items() if key != "inquiry_id"}
    response = client.put(target_path, json=human_payload)
    assert (response.status_code, response.json()) == (status, expected)

    with acting(session, SYS):
        session.get(Decision, UUID(decision["id"])).payload = body["payload"]
        session.flush()
    session.commit()
    decided = _approve(client, decision)
    assert (decided["status"], decided["error"], decided["result"]) == ("failed", error, None)
    assert state(client, path) == before
    assert {entry.id for entry in _update_entries(session, path)} == entries_before


def test_update_header_is_validated_before_proposal(client, agent_client, inquiry):
    path, before = inquiry
    body = _request(path, TONNAGE, revision=before["inquiry"]["revision"])
    body["payload"]["title"] = "   "
    response = agent_client().post(RUN, json=body)
    assert (response.status_code, response.json()) == (422, {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": "title", "reason": "empty"},
    })
    decisions = client.get("/api/v1/decisions")
    assert (decisions.status_code, decisions.json()) == (200, [])
    assert state(client, path) == before


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("title", "О" * 256, "too_long"),
    ("note", "Демо\x00", "control_character"),
    ("load_factor", "100.0000", "too_large"),
    ("urgency_factor", "1.00001", "precision"),
])
def test_invalid_header_and_factor_same_error_on_every_path(client, agent_client, inquiry, field, value, reason):
    path, before = inquiry
    body = _request(path, TONNAGE, revision=before["inquiry"]["revision"])
    body["payload"][field] = value
    human_payload = {key: value for key, value in body["payload"].items() if key != "inquiry_id"}
    expected = (422, {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": field, "reason": reason},
    })
    human = client.put(path, json=human_payload)
    assert (human.status_code, human.json()) == expected
    agent = agent_client()
    for stage, propose in ((1, False), (2, False), (2, True)):
        assert client.put(STAGE, json={"stage": stage}).status_code == 200
        response = agent.post(RUN, json={**body, "propose": propose})
        assert (response.status_code, response.json()) == expected
    decisions = client.get("/api/v1/decisions")
    assert (decisions.status_code, decisions.json()) == (200, [])
    assert state(client, path) == before


def test_stage_two_updates_with_agent_in_journal(client, agent_client, inquiry, session):
    path, before = inquiry
    assert client.put(STAGE, json={"stage": 2}).status_code == 200
    body = _request(path, {**TONNAGE, "mass_t": "3.500"}, revision=before["inquiry"]["revision"])
    response = agent_client("quote-bot").post(RUN, json=body)
    assert response.status_code == 200, response.text
    assert response.json()["result"]["title"] == body["payload"]["title"]
    _assert_repriced(client, path, before)
    entries = [entry for entry in _update_entries(session, path) if entry.reason == body["reason"]]
    assert entries and {entry.actor for entry in entries} == {"agent:quote-bot"}
    decisions = client.get("/api/v1/decisions")
    assert decisions.status_code == 200 and decisions.json() == []


def test_agent_repeating_metal_settings_does_not_take_over_editorship(
    client, client_as, agent_client, inquiry, session,
):
    path, _ = inquiry
    reviewer = client_as(UserRole.TECHNOLOGIST, login="tech-editor")
    agent = agent_client("metal-bot")
    action = "inquiry.metal.set"
    assert client.put(f"/api/v1/actions/{action}/stage", json={"stage": 2}).status_code == 200
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="0.00"))
    assert client.post(f"{path}/submit").status_code == 200
    assert update(reviewer, path, positions=[{**TONNAGE, "mass_t": "3.500"}]).status_code == 200
    before = state(reviewer, path)
    reason = "Проверить режим металла"
    response = agent.post(f"/api/v1/agent/actions/{action}", json={
        "payload": {"inquiry_id": before["inquiry"]["id"], "mode": "shop", "variant": "no_splice",
                    "revision": before["inquiry"]["revision"], "manual_amount": "0"},
        "reason": reason,
    })
    assert response.status_code == 200, response.text
    repeated = state(reviewer, path)
    assert repeated["fingerprint"] == before["fingerprint"]
    denied = reviewer.post(f"{path}/confirm", json={"fingerprint": repeated["fingerprint"]})
    assert (denied.status_code, denied.json()) == (403, {"error": "self_confirm_forbidden"})
    assert repeated["review"]["last_edited_by"] == "human:tech-editor"
    entry = session.scalar(select(JournalEntry).where(
        JournalEntry.action == action, JournalEntry.entity_id == before["inquiry"]["id"],
        JournalEntry.actor == "agent:metal-bot",
    ))
    assert (entry.actor, entry.reason, entry.before, entry.after) == ("agent:metal-bot", reason, {}, {})


@pytest.mark.parametrize("stale", [False, True])
def test_agent_manual_metal_proposal_obeys_current_revision(client, agent_client, inquiry, stale):
    path, before = inquiry
    payload = {"inquiry_id": before["inquiry"]["id"], "mode": "shop", "variant": "no_splice",
               "revision": before["inquiry"]["revision"], "manual_amount": "1000.00"}
    response = agent_client().post("/api/v1/agent/actions/inquiry.metal.set", json={
        "payload": payload, "reason": "Добавить стоимость металла для демо-заявки",
    })
    decision = expect(response, 201)["decision"]
    assert decision["status"] == "pending" and decision["payload"] == payload
    assert state(client, path) == before
    if stale:
        expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="2000.00"))
        before = state(client, path)
    decided = _approve(client, decision)
    if stale:
        assert (decided["status"], decided["error"]) == ("failed", "inquiry_stale")
        assert state(client, path) == before
    else:
        assert decided["status"] == "approved"
        after = state(client, path)
        assert after["metal"]["manual_amount"] == "1000.00"
        assert after["quote"]["total_min"] == "1830.00"
        assert after["inquiry"]["revision"] == before["inquiry"]["revision"] + 1


@pytest.mark.parametrize("invalidate", ["legacy-negative-mass", "removed-operation"])
def test_bad_positions_fail_on_approval_without_changes(client, agent_client, inquiry, session, invalidate):
    path, before = inquiry
    entries_before = {entry.id for entry in _update_entries(session, path)}
    operation = client.post("/api/v1/settings/operations", json={"name": "Пример операции", "mode": "per_piece"})
    assert operation.status_code == 201, operation.text
    operation_id = operation.json()["id"]
    decision = _decision(agent_client(), _request(path, {**TONNAGE, "mass_t": "3.500"}, {
        "method": "operations", "title": "Пластина", "quantity": 5,
        "lines": [{"operation_id": operation_id, "program_minutes": "1.50", "program_origin": "expert"}],
    }, revision=before["inquiry"]["revision"]))
    assert decision["status"] == "pending"
    assert state(client, path) == before

    if invalidate == "removed-operation":
        with acting(session, SYS):
            session.delete(session.get(Operation, UUID(operation_id)))
            session.flush()
    else:
        # Ранее в очереди могли сохраниться позиции, которые не проходили предметную проверку.
        saved = session.get(Decision, UUID(decision["id"]))
        positions = [saved.payload["positions"][0], {**TONNAGE, "mass_t": "-1.000"}]
        with acting(session, SYS):
            saved.payload = {**saved.payload, "positions": positions}
            session.flush()
    session.commit()

    decided = _approve(client, decision)
    assert (decided["status"], decided["error"], decided["result"]) == ("failed", "inquiry_invalid", None)
    assert state(client, path) == before
    assert {entry.id for entry in _update_entries(session, path)} == entries_before
    persisted = client.get(f"/api/v1/decisions/{decision['id']}")
    assert persisted.status_code == 200 and persisted.json() == decided


def test_stage_two_rejects_bad_position_without_changes(client, agent_client, inquiry):
    path, before = inquiry
    assert client.put(STAGE, json={"stage": 2}).status_code == 200
    body = _request(path, TONNAGE, {**TONNAGE, "mass_t": "-1.000"}, revision=before["inquiry"]["revision"])
    response = agent_client().post(RUN, json=body)
    assert response.status_code == 422, response.text
    assert response.json() == {
        "error": "inquiry_invalid",
        "detail": {"position": 2, "line": None, "field": "mass_t", "reason": "out_of_range"},
    }
    assert state(client, path) == before


@pytest.mark.parametrize(("bad_title", "reason"), [
    ("Опора\x00", "control_character"),
    ("Опора\ud800", "invalid_text"),
], ids=["nul", "lone-surrogate"])
def test_invalid_positions_same_error_on_every_path(client, agent_client, inquiry, bad_title, reason):
    path, before = inquiry
    agent = agent_client()
    positions = [TONNAGE, {**TONNAGE, "title": bad_title}]
    expected = {
        "error": "inquiry_invalid",
        "detail": {"position": 2, "line": None, "field": "title", "reason": reason},
    }
    headers = {"Content-Type": "application/json"}
    revision = before["inquiry"]["revision"]
    human = client.put(path, content=json.dumps({**UPDATE, "revision": revision, "positions": positions}), headers=headers)
    assert (human.status_code, human.json()) == (422, expected)
    decisions_before = client.get("/api/v1/decisions")
    assert decisions_before.status_code == 200
    for stage, propose in ((2, False), (2, True), (1, False), (0, False)):
        assert client.put(STAGE, json={"stage": stage}).status_code == 200
        body = {**_request(path, *positions, revision=revision), "propose": propose}
        response = agent.post(RUN, content=json.dumps(body), headers=headers)
        assert (response.status_code, response.json()) == (422, expected)
        decisions = client.get("/api/v1/decisions")
        assert (decisions.status_code, decisions.json()) == (200, decisions_before.json())
    assert state(client, path) == before
    assert client.put(STAGE, json={"stage": 2}).status_code == 200
    valid_title = "Опора 🛠"
    valid = agent.post(RUN, json=_request(path, {**TONNAGE, "title": valid_title}, revision=revision))
    assert valid.status_code == 200, valid.text
    assert state(client, path)["positions"][0]["title"] == valid_title
    assert client.put(STAGE, json={"stage": 1}).status_code == 200
    literal = _decision(agent, _request(
        path, {**TONNAGE, "title": r"Опора\u0000"}, revision=valid.json()["result"]["revision"],
    ))
    assert literal["status"] == "pending"


@pytest.mark.parametrize(("changes", "detail"), [
    (
        {"other_lines": [{"kind": "logistics", "amount": "1.20", "note": "Упаковка\x00"}]},
        {"position": None, "line": 1, "field": "note", "reason": "control_character"},
    ),
    (
        {"positions": [TONNAGE, {
            "method": "operations", "title": "Пластина", "quantity": 5,
            "lines": [{"operation_id": str(UUID(int=42)), "program_minutes": "1.50", "program_origin": "expert"}],
        }]},
        {"position": 2, "line": 1, "field": "operation_id", "reason": "unknown_operation"},
    ),
])
def test_proposal_checks_other_lines_and_operations(client, agent_client, inquiry, changes, detail):
    path, before = inquiry
    expected = {"error": "inquiry_invalid", "detail": detail}
    human = update(client, path, **changes)
    assert (human.status_code, human.json()) == (422, expected)
    body = _request(path, TONNAGE, revision=before["inquiry"]["revision"])
    body["payload"].update(changes)
    response = agent_client().post(RUN, json=body)
    assert (response.status_code, response.json()) == (422, expected)
    decisions = client.get("/api/v1/decisions")
    assert (decisions.status_code, decisions.json()) == (200, [])
    assert state(client, path) == before


@pytest.mark.parametrize(("changes", "field", "reason"), [
    ({"number": ""}, "number", "empty"),
    ({"client_name": "   "}, "client_name", "empty"),
    ({"title": ""}, "title", "empty"),
    ({"note": "Демо\x00"}, "note", "control_character"),
    ({"title": "Я" * 256}, "title", "too_long"),
])
def test_invalid_create_header_same_error_on_every_path(client, agent_client, session, changes, field, reason):
    make_shop(session)
    agent = agent_client()
    payload = {**CREATE, **changes}
    expected = {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": field, "reason": reason},
    }
    human = client.post(PATH, json=payload)
    assert (human.status_code, human.json()) == (422, expected)
    for stage in (2, 1, 0):
        assert client.put("/api/v1/actions/inquiry.create/stage", json={"stage": stage}).status_code == 200
        response = agent.post("/api/v1/agent/actions/inquiry.create", json={"payload": payload, "reason": "Демо"})
        assert (response.status_code, response.json()) == (422, expected)
    assert state(client, PATH) == []
    decisions = client.get("/api/v1/decisions")
    assert (decisions.status_code, decisions.json()) == (200, [])
