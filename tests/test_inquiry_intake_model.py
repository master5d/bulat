"""Очередь работы для агента, картинка скана и два действия агента: разметка колонок и строки страницы-скана."""

import base64
from uuid import uuid4

import pytest
from sqlalchemy import func, select, text

from bulat.db.models import Decision, JournalEntry
from bulat.intake.headers import FIELDS
from factories import make_shop
from test_inquiries import create
from test_inquiry_intake import set_mark_counts, upload_project

API = "/api/v1"
WORK = f"{API}/intake-work"
COLUMNS = "inquiry.intake.model_columns"
PAGE = "inquiry.intake.model_page"
IDENTITY = dict(zip(FIELDS, range(len(FIELDS))))
PLATE = ("3", "-10x200", "ГОСТ 19903-2015", "С255", "300", "6", "4,71", "28,26")
CHANNEL = ("4", "Швеллер 16П", "ГОСТ 8240-97", "С255", "2400", "2", "34,08", "68,16")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"


def act(agent, name, payload, **extra):
    return agent.post(f"{API}/agent/actions/{name}", json={"payload": payload, "reason": "Разбор проекта", **extra})


def columns_payload(path, intake, outcome="mapped", mapping=IDENTITY, table="t1"):
    return {"inquiry_id": path.rsplit("/", 1)[1], "revision": intake["revision"], "table": table,
            "outcome": outcome, "mapping": mapping if outcome == "mapped" else None}


def row(source):
    return dict(zip(FIELDS, source))


def page_payload(path, intake, page=2, outcome="rows", tables=None):
    if tables is None:
        tables = [{"mark": "Ф3", "units_ok": True, "rows": [row(PLATE), row(CHANNEL)]}] if outcome == "rows" else []
    return {"inquiry_id": path.rsplit("/", 1)[1], "revision": intake["revision"], "page": page,
            "outcome": outcome, "tables": tables}


def intake_of(client, path):
    response = client.get(f"{path}/intake")
    assert response.status_code == 200, response.text
    return response.json()


def count(session, model, *where):
    return session.scalar(select(func.count()).select_from(model).where(*where))


@pytest.fixture(autouse=True)
def pools(monkeypatch):
    # Очередь отдаёт позиции только тем видам, для которых задан пул; тесты, которым нужна пустая переменная, снимают её сами.
    monkeypatch.setenv("BULAT_LLM_POOL", "text-pool")
    monkeypatch.setenv("BULAT_VISION_POOL", "vision-pool")


@pytest.fixture
def inquiry(client, session):
    make_shop(session)
    return create(client)


@pytest.fixture
def unknown(client, inquiry):
    assert upload_project(client, inquiry, "unknown-headers.pdf").status_code == 201
    return inquiry


@pytest.fixture
def scan(client, inquiry):
    assert upload_project(client, inquiry, "scan-spec.pdf").status_code == 201
    return inquiry


def test_work_queue_gives_unknown_table_to_agent_and_human(client, agent_client, unknown):
    for reader in (agent_client(), client):
        response = reader.get(WORK)
        assert response.status_code == 200, response.text
        body = response.json()
        assert body["pages"] == []
        (item,) = body["columns"]
        assert item["inquiry_id"] == unknown.rsplit("/", 1)[1]
        assert (item["revision"], item["table"]) == (1, "t1")
        assert item["header"][:2] == ["Номер", "Сортамент"]
        assert len(item["rows"]) == 2


def test_model_columns_maps_table_and_is_journaled(client, agent_client, session, unknown):
    agent = agent_client("intake-bot")
    before = intake_of(client, unknown)
    response = act(agent, COLUMNS, columns_payload(unknown, before), propose=False)
    assert response.status_code == 200, response.text
    assert response.json() == {"result": {"revision": before["revision"] + 1}}

    after = intake_of(client, unknown)
    assert after["revision"] == before["revision"] + 1
    (table,) = after["tables"]
    assert (table["kind"], table["mapped_by"]) == ("spec", "model")
    assert any(flag["code"] == "model_mapped" and flag["table"] == "t1" for flag in after["flags"])
    assert client.get(WORK).json()["columns"] == []
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == COLUMNS)).all()
    assert {entry.actor for entry in entries} == {"agent:intake-bot"}
    assert count(session, Decision) == 0


def test_model_columns_payload_without_kind_is_spec(client, agent_client, unknown):
    agent = agent_client()
    before = intake_of(client, unknown)
    payload = columns_payload(unknown, before)

    invalid = act(agent, COLUMNS, {**payload, "kind": "parts"})
    assert (invalid.status_code, invalid.json()["error"]) == (422, "invalid_request")
    assert intake_of(client, unknown) == before

    mapped = act(agent, COLUMNS, payload)
    assert mapped.status_code == 200, mapped.text
    (table,) = intake_of(client, unknown)["tables"]
    assert (table["kind"], table["mapped_by"]) == ("spec", "model")


def test_repeated_columns_answer_is_stale_or_not_pending(client, agent_client, unknown):
    agent = agent_client()
    before = intake_of(client, unknown)
    payload = columns_payload(unknown, before)
    assert act(agent, COLUMNS, payload).status_code == 200
    stale = act(agent, COLUMNS, payload)
    assert (stale.status_code, stale.json()["error"]) == (409, "intake_stale")

    fresh = act(agent, COLUMNS, {**payload, "revision": before["revision"] + 1})
    assert (fresh.status_code, fresh.json()) == (
        422, {"error": "inquiry_invalid", "detail": {"reason": "not_pending"}},
    )


def test_human_edit_during_model_answer_makes_it_stale(client, agent_client, unknown):
    agent = agent_client()
    before = intake_of(client, unknown)
    row_id = before["tables"][0]["rows"][0]["id"]
    edited = client.post(f"{unknown}/intake/edits", json={
        "revision": before["revision"], "ops": [{"op": "exclude", "row": row_id, "excluded": True}],
    })
    assert edited.status_code == 200, edited.text
    after = intake_of(client, unknown)

    response = act(agent, COLUMNS, columns_payload(unknown, before))
    assert (response.status_code, response.json()["error"]) == (409, "intake_stale")
    assert intake_of(client, unknown) == after
    (item,) = client.get(WORK).json()["columns"]
    assert item["revision"] == after["revision"]


def test_columns_payload_with_extra_field_or_foreign_key_is_refused(client, agent_client, unknown):
    agent = agent_client()
    before = intake_of(client, unknown)
    extra = act(agent, COLUMNS, {**columns_payload(unknown, before), "ops": [{"op": "exclude"}]})
    assert (extra.status_code, extra.json()["error"]) == (422, "invalid_request")

    hostile = act(agent, COLUMNS, columns_payload(unknown, before, mapping={**IDENTITY, "accept": 8}))
    assert (hostile.status_code, hostile.json()) == (
        422, {"error": "inquiry_invalid", "detail": {"reason": "bad_mapping"}},
    )
    assert intake_of(client, unknown) == before


@pytest.mark.parametrize("payload", [
    {"outcome": "mapped", "mapping": None},
    {"outcome": "not_spec", "mapping": {"position": 0}},
    {"outcome": "failed", "mapping": {"position": 0}},
])
def test_columns_payload_shape(client, agent_client, unknown, payload):
    before = intake_of(client, unknown)
    base = {k: v for k, v in columns_payload(unknown, before).items() if k not in payload}
    response = act(agent_client(), COLUMNS, {**base, **payload})
    assert (response.status_code, response.json()["error"]) == (422, "invalid_request")
    assert intake_of(client, unknown) == before


@pytest.mark.parametrize("outcome", ["not_spec", "failed"])
def test_columns_other_outcomes_close_the_table(client, agent_client, unknown, outcome):
    before = intake_of(client, unknown)
    response = act(agent_client(), COLUMNS, columns_payload(unknown, before, outcome=outcome))
    assert response.status_code == 200, response.text
    after = intake_of(client, unknown)
    assert after["tables"][0]["model"] == outcome and after["tables"][0]["kind"] == "unknown"
    assert client.get(WORK).json()["columns"] == []


def test_scan_page_is_queued_and_image_is_png(client, agent_client, session, scan):
    agent = agent_client()
    body = agent.get(WORK).json()
    assert body["columns"] == []
    assert body["pages"] == [{"inquiry_id": scan.rsplit("/", 1)[1], "revision": 1, "page": 2}]

    image = agent.get(f"{scan}/intake/pages/2/image")
    assert image.status_code == 200, image.text
    assert set(image.json()) == {"page", "media_type", "data"}
    assert (image.json()["page"], image.json()["media_type"]) == (2, "image/png")
    assert base64.b64decode(image.json()["data"])[:8] == PNG_SIGNATURE
    assert client.get(f"{scan}/intake/pages/2/image").status_code == 200

    for page in (1, 7):
        assert agent.get(f"{scan}/intake/pages/{page}/image").status_code == 404
    other = create(client, number="DEMO-2")
    assert agent.get(f"{other}/intake/pages/2/image").status_code == 404
    assert agent.get(f"{API}/inquiries/{uuid4()}/intake/pages/2/image").status_code == 404


def test_model_page_adds_unconfirmed_table_that_blocks_acceptance(client, agent_client, session, scan):
    agent = agent_client("vision-bot")
    before = intake_of(client, scan)
    assert before["summary"]["unread_pages"] == [2]
    response = act(agent, PAGE, page_payload(scan, before))
    assert response.status_code == 200, response.text
    assert response.json() == {"result": {"revision": before["revision"] + 1}}

    after = intake_of(client, scan)
    assert len(after["tables"]) == len(before["tables"]) + 1
    assert after["summary"]["unread_pages"] == []
    assert after["can_accept"] is False
    assert not any(flag["code"] == "page_unread" for flag in after["flags"])
    vision = [flag for flag in after["flags"] if flag["code"] == "vision_row"]
    assert len(vision) == 2 and all(flag["blocking"] for flag in vision)
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == PAGE)).all()
    assert {entry.actor for entry in entries} == {"agent:vision-bot"}

    ready = set_mark_counts(client, scan, after, 2, 1)
    assert ready["can_accept"] is False
    confirmed = client.post(f"{scan}/intake/edits", json={
        "revision": ready["revision"], "ops": [{"op": "confirm", "table": after["tables"][1]["id"]}],
    })
    assert confirmed.status_code == 200, confirmed.text
    assert confirmed.json()["can_accept"] is True


def test_image_is_gone_after_the_page_is_answered_or_the_intake_cancelled(client, agent_client, scan):
    agent = agent_client()
    before = intake_of(client, scan)
    image = f"{scan}/intake/pages/2/image"
    assert agent.get(image).status_code == 200
    assert act(agent, PAGE, page_payload(scan, before)).status_code == 200
    assert agent.get(image).status_code == 404
    assert agent.get(WORK).json()["pages"] == []

    other = create(client, number="DEMO-3")
    assert upload_project(client, other, "scan-spec.pdf").status_code == 201
    assert agent.get(f"{other}/intake/pages/2/image").status_code == 200
    cancelled = client.post(f"{other}/intake/cancel", json={"revision": intake_of(client, other)["revision"]})
    assert cancelled.status_code == 200
    assert agent.get(f"{other}/intake/pages/2/image").status_code == 404


def test_page_payload_shape_and_rows_are_checked_without_echo(client, agent_client, scan):
    agent = agent_client()
    before = intake_of(client, scan)
    secret = "СЕКРЕТНАЯ-ЯЧЕЙКА"
    for tables in (
        [{"mark": "Ф3", "units_ok": True, "rows": [{"bogus": secret}]}],
        [{"mark": "Ф3", "units_ok": True, "rows": [{"profile": secret * 40}]}],
    ):
        response = act(agent, PAGE, page_payload(scan, before, tables=tables))
        assert (response.status_code, response.json()) == (
            422, {"error": "inquiry_invalid", "detail": {"reason": "bad_rows"}},
        )
        assert secret not in response.text
    for payload in (
        page_payload(scan, before, tables=[]),
        page_payload(scan, before, outcome="empty", tables=[{"mark": None, "units_ok": True, "rows": [row(PLATE)]}]),
        page_payload(scan, before, tables=[{"mark": "Ф3", "units_ok": "yes", "rows": [row(PLATE)]}]),
        page_payload(scan, before, tables=[{"mark": "Ф3", "units_ok": True, "rows": []}]),
        {**page_payload(scan, before), "page": 0},
    ):
        response = act(agent, PAGE, payload)
        assert (response.status_code, response.json()["error"]) == (422, "invalid_request")
    assert intake_of(client, scan) == before


def test_failed_verdicts_are_recorded_and_not_offered_again(client, agent_client, session, unknown):
    session.execute(text("UPDATE inquiry_intakes SET data = jsonb_set(data, '{unread_pages}', '[2]')"))
    session.expire_all()
    agent = agent_client()
    before = intake_of(client, unknown)
    assert len(agent.get(WORK).json()["columns"]) == 1 and len(agent.get(WORK).json()["pages"]) == 1

    first = act(agent, COLUMNS, columns_payload(unknown, before, outcome="failed"))
    assert first.status_code == 200, first.text
    middle = intake_of(client, unknown)
    second = act(agent, PAGE, page_payload(unknown, middle, outcome="failed"))
    assert second.status_code == 200, second.text

    after = intake_of(client, unknown)
    assert after["summary"]["model_failed"] == 2
    assert after["tables"][0]["model"] == "failed"
    assert after["vision"] == {"2": "failed"}
    assert agent.get(WORK).json() == {"columns": [], "pages": []}
    assert any(flag["code"] == "page_unread" for flag in after["flags"])


def test_empty_page_verdict_keeps_page_unread(client, agent_client, scan):
    before = intake_of(client, scan)
    assert act(agent_client(), PAGE, page_payload(scan, before, outcome="empty")).status_code == 200
    after = intake_of(client, scan)
    assert after["vision"] == {"2": "empty"} and after["summary"]["unread_pages"] == [2]
    assert len(after["tables"]) == len(before["tables"])


def test_waiting_model_follows_pool_variables(client, session, unknown, monkeypatch):
    session.execute(text("UPDATE inquiry_intakes SET data = jsonb_set(data, '{unread_pages}', '[2]')"))
    session.expire_all()
    monkeypatch.delenv("BULAT_LLM_POOL", raising=False)
    monkeypatch.delenv("BULAT_VISION_POOL", raising=False)
    summary = intake_of(client, unknown)["summary"]
    assert (summary["waiting_model"], summary["model_failed"]) == (0, 0)
    assert intake_of(client, unknown)["vision"] == {}

    monkeypatch.setenv("BULAT_LLM_POOL", "text-pool")
    assert intake_of(client, unknown)["summary"]["waiting_model"] == 1
    monkeypatch.setenv("BULAT_VISION_POOL", "vision-pool")
    assert intake_of(client, unknown)["summary"]["waiting_model"] == 2
    monkeypatch.delenv("BULAT_LLM_POOL")
    assert intake_of(client, unknown)["summary"]["waiting_model"] == 1

    monkeypatch.setenv("BULAT_LLM_POOL", "text-pool")
    cancelled = client.post(f"{unknown}/intake/cancel", json={"revision": intake_of(client, unknown)["revision"]})
    assert cancelled.status_code == 200
    assert intake_of(client, unknown)["summary"]["waiting_model"] == 0


def _table_and_page(session):
    session.execute(text("UPDATE inquiry_intakes SET data = jsonb_set(data, '{unread_pages}', '[2]')"))
    session.expire_all()


def test_queue_is_empty_without_pools(client, agent_client, session, unknown, monkeypatch):
    _table_and_page(session)
    agent = agent_client()
    body = agent.get(WORK).json()
    assert len(body["columns"]) == 1 and len(body["pages"]) == 1

    monkeypatch.delenv("BULAT_LLM_POOL")
    monkeypatch.delenv("BULAT_VISION_POOL")
    assert agent.get(WORK).json() == {"columns": [], "pages": []}
    monkeypatch.setenv("BULAT_LLM_POOL", "   ")
    monkeypatch.setenv("BULAT_VISION_POOL", " \t")
    assert agent.get(WORK).json() == {"columns": [], "pages": []}


def test_queue_gives_only_the_kind_with_a_pool(client, agent_client, session, unknown, monkeypatch):
    _table_and_page(session)
    agent = agent_client()
    monkeypatch.delenv("BULAT_VISION_POOL")
    body = agent.get(WORK).json()
    assert len(body["columns"]) == 1 and body["pages"] == []

    monkeypatch.setenv("BULAT_VISION_POOL", "vision-pool")
    monkeypatch.delenv("BULAT_LLM_POOL")
    body = agent.get(WORK).json()
    assert body["columns"] == [] and len(body["pages"]) == 1


def test_scans_without_vision_pool_do_not_use_up_the_intake_limit(client, agent_client, inquiry, monkeypatch):
    from bulat.services import inquiry_intake

    monkeypatch.setattr(inquiry_intake, "WORK_INTAKES", 3)
    monkeypatch.delenv("BULAT_VISION_POOL")
    for number in range(3):
        scan = create(client, number=f"DEMO-S{number}")
        assert upload_project(client, scan, "scan-spec.pdf").status_code == 201
    assert upload_project(client, inquiry, "unknown-headers.pdf").status_code == 201
    body = agent_client().get(WORK).json()
    assert body["pages"] == []
    assert [item["inquiry_id"] for item in body["columns"]] == [inquiry.rsplit("/", 1)[1]]


@pytest.mark.parametrize("kind", ["spec", "elements"])
def test_stage_one_waits_for_approval_and_rechecks_revision(client, agent_client, unknown, kind):
    assert client.put(f"{API}/actions/{COLUMNS}/stage", json={"stage": 1}).status_code == 200
    agent = agent_client()
    before = intake_of(client, unknown)
    payload = columns_payload(unknown, before)
    if kind == "elements":
        payload = {**payload, "kind": kind, "mapping": {"mark": 0, "total": 7}}
    proposed = act(agent, COLUMNS, payload)
    assert proposed.status_code == 201, proposed.text
    decision = proposed.json()["decision"]
    assert (decision["action"], decision["status"]) == (COLUMNS, "pending")
    assert intake_of(client, unknown) == before

    approved = client.post(f"{API}/decisions/{decision['id']}/approve", json={})
    assert approved.status_code == 200, approved.text
    assert approved.json()["status"] == "approved"
    (table,) = intake_of(client, unknown)["tables"]
    assert (table["kind"], table["mapped_by"]) == (kind, "model")


def test_stage_one_decision_fails_when_revision_moved(client, agent_client, unknown):
    assert client.put(f"{API}/actions/{COLUMNS}/stage", json={"stage": 1}).status_code == 200
    before = intake_of(client, unknown)
    proposed = act(agent_client(), COLUMNS, columns_payload(unknown, before))
    assert proposed.status_code == 201, proposed.text
    row_id = before["tables"][0]["rows"][0]["id"]
    assert client.post(f"{unknown}/intake/edits", json={
        "revision": before["revision"], "ops": [{"op": "exclude", "row": row_id, "excluded": True}],
    }).status_code == 200
    after = intake_of(client, unknown)

    decided = client.post(f"{API}/decisions/{proposed.json()['decision']['id']}/approve", json={})
    assert decided.status_code == 200, decided.text
    assert (decided.json()["status"], decided.json()["error"]) == ("failed", "intake_stale")
    assert intake_of(client, unknown) == after


@pytest.mark.parametrize("name", [COLUMNS, PAGE])
def test_stage_zero_refuses(client, agent_client, session, inquiry, name):
    project = "unknown-headers.pdf" if name == COLUMNS else "scan-spec.pdf"
    assert upload_project(client, inquiry, project).status_code == 201
    assert client.put(f"{API}/actions/{name}/stage", json={"stage": 0}).status_code == 200
    before = intake_of(client, inquiry)
    payload = columns_payload(inquiry, before) if name == COLUMNS else page_payload(inquiry, before)
    response = act(agent_client(), name, payload)
    assert (response.status_code, response.json()) == (403, {"error": "action_disabled"})
    assert intake_of(client, inquiry) == before
    assert count(session, Decision) == 0


@pytest.mark.parametrize(("closing", "code"), [("outcome", "inquiry_closed"), ("confirmed", "inquiry_not_draft")])
def test_closed_inquiry_leaves_the_queue_and_refuses_answers(client, agent_client, session, unknown, closing, code):
    agent = agent_client()
    before = intake_of(client, unknown)
    assert len(agent.get(WORK).json()["columns"]) == 1
    if closing == "outcome":
        closed = client.post(f"{unknown}/close", json={"outcome": "client_declined", "reason": "Демо-отказ"})
        assert closed.status_code == 200, closed.text
    else:
        session.execute(text("UPDATE inquiries SET status = 'confirmed'"))
        session.expire_all()
    assert agent.get(WORK).json() == {"columns": [], "pages": []}
    response = act(agent, COLUMNS, columns_payload(unknown, before))
    assert (response.status_code, response.json()) == (409, {"error": code})
    assert intake_of(client, unknown)["revision"] == before["revision"]


def test_queue_skips_cancelled_intake_and_lists_oldest_first(client, agent_client, unknown):
    second = create(client, number="DEMO-4")
    assert upload_project(client, second, "unknown-headers.pdf").status_code == 201
    ids = [item["inquiry_id"] for item in agent_client().get(WORK).json()["columns"]]
    assert ids == [unknown.rsplit("/", 1)[1], second.rsplit("/", 1)[1]]
    assert client.post(f"{second}/intake/cancel", json={"revision": 1}).status_code == 200
    assert [item["inquiry_id"] for item in agent_client().get(WORK).json()["columns"]] == ids[:1]


SECRET = "СЕКРЕТ-ИЗ-PDF"


def _secret_page(path, intake):
    return page_payload(path, intake, tables=[
        {"mark": "Ф3", "units_ok": True, "rows": [{**row(PLATE), "profile": SECRET}]},
    ])


def _mcp_text(server, tool, arguments):
    reply = server.handle({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                           "params": {"name": tool, "arguments": arguments}})
    return reply["result"]["content"][0]["text"]


@pytest.mark.parametrize("name", [COLUMNS, PAGE])
def test_stage_one_decision_payload_is_hidden_from_mcp_and_journal(client, agent_client, session, inquiry, name):
    from importlib.metadata import version

    from agent_helpers import ApiTransport
    from bulat.mcp.server import McpServer

    project = "unknown-headers.pdf" if name == COLUMNS else "scan-spec.pdf"
    assert upload_project(client, inquiry, project).status_code == 201
    assert client.put(f"{API}/actions/{name}/stage", json={"stage": 1}).status_code == 200
    intake = intake_of(client, inquiry)
    if name == COLUMNS:
        payload, pointer = columns_payload(inquiry, intake), "table"
    else:
        payload, pointer = _secret_page(inquiry, intake), "page"
    agent = agent_client("stage-one-bot")
    proposed = act(agent, name, payload)
    assert proposed.status_code == 201, proposed.text
    decision_id = proposed.json()["decision"]["id"]

    # HTTP API по-прежнему отдаёт payload целиком — и агенту, и человеку.
    for reader in (agent, client):
        full = reader.get(f"{API}/decisions/{decision_id}").json()["payload"]
        assert "mapping" in full if name == COLUMNS else SECRET in str(full) and "tables" in full
        listed = [item for item in reader.get(f"{API}/decisions").json() if item["id"] == decision_id]
        assert listed[0]["payload"] == full

    server = McpServer(ApiTransport(agent), version("bulat"))
    for tool, args in (("get_decisions", {}), ("get_decision", {"decision_id": decision_id})):
        text_ = _mcp_text(server, tool, args)
        assert SECRET not in text_ and '"mapping"' not in text_ and '"tables"' not in text_
        assert '"inquiry_id"' in text_ and '"outcome"' in text_ and f'"{pointer}"' in text_

    assert client.post(f"{API}/decisions/{decision_id}/reject", json={"note": "Не нужно"}).status_code == 200
    session.expire_all()
    entries = session.scalars(select(JournalEntry)).all()
    assert SECRET not in " ".join(str(entry.before) + str(entry.after) for entry in entries)
    proposes = [entry for entry in entries if entry.action == "decision.propose"]
    assert proposes and all("mapping" not in str(entry.after) and "tables" not in str(entry.after) for entry in proposes)


def test_stage_one_approved_decision_keeps_secret_out_of_journal(client, agent_client, session, scan):
    assert client.put(f"{API}/actions/{PAGE}/stage", json={"stage": 1}).status_code == 200
    proposed = act(agent_client(), PAGE, _secret_page(scan, intake_of(client, scan)))
    assert proposed.status_code == 201, proposed.text
    approved = client.post(f"{API}/decisions/{proposed.json()['decision']['id']}/approve", json={})
    assert approved.status_code == 200 and approved.json()["status"] == "approved"
    session.expire_all()
    entries = session.scalars(select(JournalEntry)).all()
    assert SECRET not in " ".join(str(entry.before) + str(entry.after) for entry in entries)
    assert SECRET in str(intake_of(client, scan)["tables"])


@pytest.mark.parametrize("mutate", [
    lambda p: {**p, "mapping": {**IDENTITY, "accept": 8}},
    lambda p: {**p, "mapping": {k: v for k, v in IDENTITY.items() if k != "profile"}},
    lambda p: {**p, "revision": p["revision"] + 5},
], ids=["accept_key", "missing_required", "stale"])
def test_stage_one_columns_precheck_refuses_like_stage_two(client, agent_client, session, unknown, mutate):
    intake = intake_of(client, unknown)
    payload = mutate(columns_payload(unknown, intake))
    agent = agent_client()
    assert client.put(f"{API}/actions/{COLUMNS}/stage", json={"stage": 1}).status_code == 200
    one = act(agent, COLUMNS, payload)
    assert client.put(f"{API}/actions/{COLUMNS}/stage", json={"stage": 2}).status_code == 200
    two = act(agent, COLUMNS, payload)
    assert (one.status_code, one.json()) == (two.status_code, two.json())
    assert one.status_code in (409, 422)
    assert count(session, Decision) == 0
    assert intake_of(client, unknown) == intake


@pytest.mark.parametrize("kind", ["price", "text_layer", "stale"])
def test_stage_one_page_precheck_refuses_like_stage_two(client, agent_client, session, scan, kind):
    intake = intake_of(client, scan)
    payload = page_payload(scan, intake)
    if kind == "price":
        payload["tables"][0]["rows"][0]["price"] = "1"
    elif kind == "text_layer":
        payload["page"] = 1
    else:
        payload["revision"] += 5
    agent = agent_client()
    assert client.put(f"{API}/actions/{PAGE}/stage", json={"stage": 1}).status_code == 200
    one = act(agent, PAGE, payload)
    assert client.put(f"{API}/actions/{PAGE}/stage", json={"stage": 2}).status_code == 200
    two = act(agent, PAGE, payload)
    assert (one.status_code, one.json()) == (two.status_code, two.json())
    assert one.status_code in (409, 422)
    assert count(session, Decision) == 0
    assert intake_of(client, scan) == intake
