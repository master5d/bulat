from pathlib import Path
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.cutting.model import rules_to_json
from bulat.db.models import InquiryIntake, JournalEntry
from bulat.demo.kmd_package import demo_rules
from test_inquiries import TONNAGE, create, state, tariff, update
from test_inquiry_intake import inquiry, set_mark_counts, upload_project
from test_inquiry_metal import RULES, expect, put_metal, upload as upload_parts


def _ready_intake(client, path, name="two-marks.pdf", counts=(2, 3)):
    expect(upload_project(client, path, name), 201)
    return set_mark_counts(client, path, state(client, f"{path}/intake"), *counts)


def _accept(client, path, intake, *, inquiry_revision=None):
    if inquiry_revision is None:
        inquiry_revision = state(client, path)["inquiry"]["revision"]
    return client.post(f"{path}/intake/accept", json={
        "revision": intake["revision"],
        "inquiry_revision": inquiry_revision,
    })


def _reference_parts(client, path):
    name = "two-marks.xlsx"
    content = (Path(__file__).parent / "data" / "intake" / name).read_bytes()
    return client.post(f"{path}/parts-import", files={"file": (name, content)})


@pytest.fixture
def cutting_rules(client, monkeypatch):
    monkeypatch.setattr("bulat.services.inquiry_metal.cutting_budget", lambda: 0)
    expect(client.put(RULES, json=rules_to_json(demo_rules())))


def test_project_and_workbook_produce_the_same_parts_and_quote(client, inquiry, cutting_rules):
    workbook = create(client, number="ДЕМО-XLSX")
    tariff(client, "2026-03-01", "320")
    for path in (workbook, inquiry):
        expect(update(client, path, number=state(client, path)["inquiry"]["number"], positions=[TONNAGE]))
        expect(put_metal(client, path, mode="shop", variant="splice"))
    assert expect(_reference_parts(client, workbook)) == {"parts": 3}
    intake = _ready_intake(client, inquiry)
    assert intake["can_accept"] is True
    assert expect(_accept(client, inquiry, intake)) == {"parts": 3, "elements": 0}
    assert state(client, f"{inquiry}/parts") == state(client, f"{workbook}/parts")
    for path in (workbook, inquiry):
        expect(client.post(f"{path}/cutting-plan"))
    pdf_result, xlsx_result = (state(client, path) for path in (inquiry, workbook))
    assert pdf_result["metal"]["need"] == xlsx_result["metal"]["need"]
    assert pdf_result["metal"]["need"]
    assert pdf_result["quote"] == xlsx_result["quote"]
    assert pdf_result["quote"]["complete"] is True


def test_unmarked_specs_are_blocked_together_and_accept_after_marking(client, inquiry):
    expect(upload_project(client, inquiry, "two-unmarked.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    assert intake["flags"] == [
        {"code": "mark_missing", "blocking": True, "table": "t1", "row": None, "page": 1},
        {"code": "mark_missing", "blocking": True, "table": "t2", "row": None, "page": 2},
    ]
    assert intake["can_accept"] is False
    blocked = _accept(client, inquiry, intake)
    assert (blocked.status_code, blocked.json()) == (409, {"error": "intake_blocked", "detail": {"blocking": 2}})

    ready = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [
            {"op": "set_mark", "table": "t1", "mark": "Ф1", "mark_count": 2},
            {"op": "set_mark", "table": "t2", "mark": "Ф2", "mark_count": 3},
        ],
    }))
    assert ready["flags"] == []
    assert ready["can_accept"] is True
    assert expect(_accept(client, inquiry, ready)) == {"parts": 3, "elements": 0}


def test_single_unmarked_spec_requires_explicit_confirmation_before_acceptance(client, inquiry):
    expect(upload_project(client, inquiry, "two-unmarked.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    single = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": intake["revision"], "ops": [{"op": "exclude", "table": "t2", "excluded": True}],
    }))
    assert single["flags"] == [{"code": "mark_missing", "blocking": True, "table": "t1", "row": None, "page": 1}]
    assert single["can_accept"] is False
    assert expect(_accept(client, inquiry, single), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 1},
    }
    assert state(client, f"{inquiry}/parts") == []

    ready = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": single["revision"],
        "ops": [{"op": "set_mark", "table": "t1", "mark": None, "mark_count": None, "no_mark": True}],
    }))
    assert ready["flags"] == []
    assert ready["can_accept"] is True
    assert expect(_accept(client, inquiry, ready)) == {"parts": 2, "elements": 0}
    parts = state(client, f"{inquiry}/parts")
    assert [(part["quantity"], part["marks"]) for part in parts] == [(1, []), (4, [])]


def test_unmarked_confirmation_does_not_allow_accepting_general_and_marked_specs(client, inquiry):
    expect(upload_project(client, inquiry, "general-and-marks.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    reviewed = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [
            {"op": "set_mark", "table": "t1", "mark": None, "mark_count": None, "no_mark": True},
            {"op": "set_mark", "table": "t2", "mark": "Ф1", "mark_count": 2},
        ],
    }))
    assert reviewed["flags"] == [{"code": "double_count", "blocking": True, "table": "t1", "row": None, "page": 1}]
    assert reviewed["can_accept"] is False
    assert expect(_accept(client, inquiry, reviewed), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 1},
    }


def test_narrow_table_requires_mark_count_and_accepts_with_multiplier(client, inquiry):
    expect(upload_project(client, inquiry, "total-only.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    assert expect(_accept(client, inquiry, intake), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 1},
    }
    assert state(client, f"{inquiry}/intake") == intake
    assert state(client, f"{inquiry}/parts") == []

    ready = set_mark_counts(client, inquiry, intake, 2)
    assert expect(_accept(client, inquiry, ready)) == {"parts": 2, "elements": 0}
    parts = state(client, f"{inquiry}/parts")
    assert [(part["quantity"], part["weight_kg"], part["marks"]) for part in parts] == [
        (2, "254.490", [["Ф1", 2]]), (8, "9.990", [["Ф1", 8]]),
    ]


def test_total_only_table_can_be_reviewed_as_unmarked_without_multiplying(client, inquiry):
    expect(upload_project(client, inquiry, "total-only.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    edit = {"op": "set_mark", "table": "t1", "mark": None, "mark_count": None}
    cleared = expect(client.post(f"{inquiry}/intake/edits", json={"revision": intake["revision"], "ops": [edit]}))
    assert [flag["code"] for flag in cleared["flags"] if flag["blocking"]] == ["mark_missing"]
    assert expect(_accept(client, inquiry, cleared), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 1},
    }
    ready = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": cleared["revision"], "ops": [{**edit, "no_mark": True}],
    }))
    assert expect(_accept(client, inquiry, ready)) == {"parts": 2, "elements": 0}
    parts = state(client, f"{inquiry}/parts")
    assert [(part["quantity"], part["weight_kg"], part["marks"]) for part in parts] == [
        (1, "254.490", []), (4, "9.990", []),
    ]


def test_accept_blocks_unrecognized_grid_after_standalone_spec_until_excluded(client, inquiry):
    expect(upload_project(client, inquiry, "continuation-after-own.pdf"), 201)
    intake = state(client, f"{inquiry}/intake")
    marked = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [
            {"op": "set_mark", "table": "t1", "mark": "Ф1", "mark_count": 2},
            {"op": "set_mark", "table": "t2", "mark": "Ф2", "mark_count": 3},
        ],
    }))
    assert marked["flags"] == [
        {"code": "double_count", "blocking": True, "table": "t3", "row": None, "page": 2},
        {"code": "table_unknown", "blocking": False, "table": "t3", "row": None, "page": 2},
    ]
    assert marked["can_accept"] is False
    assert expect(_accept(client, inquiry, marked), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 1},
    }
    assert state(client, f"{inquiry}/intake")["status"] == "open"
    assert state(client, f"{inquiry}/parts") == []

    ready = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": marked["revision"], "ops": [{"op": "exclude", "table": "t3", "excluded": True}],
    }))
    assert ready["flags"] == []
    assert ready["can_accept"] is True
    assert expect(_accept(client, inquiry, ready)) == {"parts": 3, "elements": 0}

    accepted = state(client, f"{inquiry}/intake")
    assert accepted["result"] == [
        {"position": 1, "rows": ["t1r1"], "pages": [1]},
        {"position": 2, "rows": ["t1r2", "t2r2"], "pages": [1, 2]},
        {"position": 3, "rows": ["t2r1"], "pages": [2]},
    ]


def test_accept_increments_inquiry_revision_and_invalidates_previous_cutting_plan(client, inquiry, cutting_rules):
    expect(update(client, inquiry, positions=[TONNAGE]))
    expect(upload_parts(client, inquiry))
    expect(client.post(f"{inquiry}/cutting-plan"))
    intake = _ready_intake(client, inquiry)
    before = state(client, inquiry)
    assert before["metal"]["plan"]["stale"] is False

    assert expect(_accept(client, inquiry, intake)) == {"parts": 3, "elements": 0}

    after = state(client, inquiry)
    assert after["inquiry"]["revision"] == before["inquiry"]["revision"] + 1
    assert after["metal"]["plan"]["stale"] is True
    assert after["metal"]["need"] == []


def test_blocking_flags_prevent_replacing_existing_parts(client, inquiry):
    expect(_reference_parts(client, inquiry))
    expect(upload_project(client, inquiry), 201)
    intake = state(client, f"{inquiry}/intake")
    parts = state(client, f"{inquiry}/parts")
    before = state(client, inquiry)
    assert intake["summary"]["blocking"] == 2
    assert expect(_accept(client, inquiry, intake), 409) == {
        "error": "intake_blocked", "detail": {"blocking": 2},
    }
    assert state(client, f"{inquiry}/parts") == parts
    assert state(client, f"{inquiry}/intake") == intake
    assert state(client, inquiry) == before


def test_stale_revisions_are_checked_in_order_before_blocking_flags(client, inquiry):
    original = expect(upload_project(client, inquiry), 201)
    before = state(client, f"{inquiry}/intake")
    assert before["id"] == original["intake_id"]
    inquiry_revision = state(client, inquiry)["inquiry"]["revision"]
    expect(update(client, inquiry, title="Новый заголовок"))
    edited = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": before["revision"], "ops": [{"op": "confirm", "row": "t1r1"}],
    }))
    assert edited["summary"]["blocking"] > 0
    current = state(client, f"{inquiry}/intake")

    assert expect(_accept(client, inquiry, before, inquiry_revision=inquiry_revision), 409) == {
        "error": "inquiry_stale", "detail": {"revision": inquiry_revision + 1},
    }
    assert expect(_accept(client, inquiry, before), 409) == {
        "error": "intake_stale", "detail": {"revision": edited["revision"]},
    }
    assert state(client, f"{inquiry}/parts") == []
    assert state(client, f"{inquiry}/intake") == current


def test_accept_preserves_existing_error_for_unknown_mark_and_leaves_intake_open(client, inquiry):
    expect(upload_parts(client, inquiry))
    expect(update(client, inquiry, positions=[{**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["К1"]}]))
    intake = _ready_intake(client, inquiry)
    before = state(client, inquiry)
    parts = state(client, f"{inquiry}/parts")
    workbook_error = expect(_reference_parts(client, inquiry), 422)
    assert workbook_error["error"] == "inquiry_invalid"
    assert workbook_error["detail"]["reason"] == "unknown_mark"

    assert expect(_accept(client, inquiry, intake), 422) == workbook_error
    assert state(client, f"{inquiry}/intake")["status"] == "open"
    assert state(client, f"{inquiry}/parts") == parts
    assert state(client, inquiry) == before


def test_accepted_intake_records_provenance_and_cannot_be_edited_or_deleted(client, session, inquiry):
    intake = _ready_intake(client, inquiry)
    assert expect(_accept(client, inquiry, intake)) == {"parts": 3, "elements": 0}
    accepted = state(client, f"{inquiry}/intake")
    assert accepted["id"] == intake["id"]
    assert accepted["status"] == "accepted"
    assert accepted["can_accept"] is False
    assert accepted["result"] == [
        {"position": 1, "rows": ["t1r1"], "pages": [1]},
        {"position": 2, "rows": ["t1r2", "t2r2"], "pages": [1, 2]},
        {"position": 3, "rows": ["t2r1"], "pages": [2]},
    ]
    assert [row["position"] for row in state(client, f"{inquiry}/parts")] == [
        item["position"] for item in accepted["result"]
    ]
    assert expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": accepted["revision"],
        "ops": [{"op": "set_fields", "row": "t1r1", "fields": {"length": "12000"}}],
    }), 409) == {"error": "intake_not_open"}
    assert expect(client.delete(f"{inquiry}/project-files/{accepted['file']['id']}"), 409) == {
        "error": "intake_accepted",
    }
    assert expect(_accept(client, inquiry, accepted), 409) == {"error": "intake_not_open"}
    assert state(client, f"{inquiry}/intake") == accepted

    stored = session.get(InquiryIntake, UUID(accepted["id"]))
    assert stored.closed_at is not None
    assert stored.closed_by == "human:test"
    entries = session.scalars(select(JournalEntry).where(
        JournalEntry.action.in_(["inquiry.intake.accept", "inquiry.parts.replace"]),
    )).all()
    assert {(entry.action, entry.actor) for entry in entries} == {
        ("inquiry.intake.accept", "human:test"), ("inquiry.parts.replace", "human:test"),
    }


def test_new_project_can_replace_all_parts_without_changing_accepted_intake(client, session, inquiry):
    first = _ready_intake(client, inquiry)
    assert expect(_accept(client, inquiry, first)) == {"parts": 3, "elements": 0}
    previously_accepted = state(client, f"{inquiry}/intake")
    second = _ready_intake(client, inquiry, "bad-total.pdf", (1,))
    assert second["status"] == "open"
    assert second["id"] != first["id"]
    assert second["revision"] > previously_accepted["revision"]
    assert second["can_accept"] is True
    assert any(flag["code"] == "total_mismatch" and not flag["blocking"] for flag in second["flags"])
    assert expect(_accept(client, inquiry, second)) == {"parts": 2, "elements": 0}
    parts = state(client, f"{inquiry}/parts")
    assert [(part["position"], part["quantity"]) for part in parts] == [(1, 1), (2, 4)]
    first_record = session.get(InquiryIntake, UUID(first["id"]))
    assert first_record.status == "accepted"
    assert first_record.data["result"] == previously_accepted["result"]
    assert state(client, f"{inquiry}/intake")["id"] == second["id"]


def test_accept_rejects_an_empty_consolidation(client, inquiry):
    expect(_reference_parts(client, inquiry))
    intake = _ready_intake(client, inquiry)
    empty = expect(client.post(f"{inquiry}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [{"op": "exclude", "table": table["id"], "excluded": True} for table in intake["tables"]],
    }))
    assert empty["can_accept"] is False
    assert empty["summary"]["blocking"] == 0
    parts = state(client, f"{inquiry}/parts")

    assert expect(_accept(client, inquiry, empty), 422) == {"error": "parts_empty"}
    assert state(client, f"{inquiry}/parts") == parts
    assert state(client, f"{inquiry}/intake")["status"] == "open"
