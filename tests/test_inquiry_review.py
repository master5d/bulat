from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.cutting.model import rules_to_json
from bulat.db.models import Inquiry, InquiryPart, JournalEntry
from bulat.demo.kmd_package import demo_rules
from bulat.domain import InquiryOutcome, InquiryStatus, UserRole
from bulat.journal import acting
from factories import SYS
from test_inquiries import PATH, TONNAGE, create, shop, state, tariff, update
from test_inquiry_metal import MARKUP, RULES, expect, need_workbook_rows, put_metal, upload


def submit(client, path):
    return expect(client.post(f"{path}/submit"))


def confirm(client, path, before):
    return expect(client.post(f"{path}/confirm", json={"fingerprint": before["fingerprint"]}))


def expected_snapshot(card):
    return {
        **{key: value for key, value in card.items() if key != "marks"},
        "inquiry": {
            key: value for key, value in card["inquiry"].items() if key not in {"revision", "metal_manual_amount"}
        },
    }


@pytest.fixture
def office(client_as):
    return client_as(UserRole.STAFF, login="review-office")


@pytest.fixture
def reviewer(client_as):
    return client_as(UserRole.TECHNOLOGIST, login="review-tech")


@pytest.fixture
def priced(client, office, shop):
    tariff(client, "2026-03-01", "100.00")
    path = create(office)
    expect(update(office, path, positions=[TONNAGE]))
    expect(put_metal(office, path, mode="shop", variant="no_splice", manual_amount="0"))
    return path


@pytest.fixture
def with_metal(client, office, priced, monkeypatch):
    monkeypatch.setattr("bulat.services.inquiry_metal.cutting_budget", lambda: 0)
    expect(client.put(RULES, json=rules_to_json(demo_rules())))
    expect(upload(office, priced))
    expect(office.post(f"{priced}/cutting-plan"))
    assert state(office, priced)["quote"]["complete"] is True
    return priced


def test_manual_metal_is_required_for_review_and_included_in_snapshot(client, office, reviewer, session, shop):
    tariff(client, "2026-03-01", "100.00")
    path = create(office)
    expect(update(office, path, positions=[TONNAGE], load_factor="1"))
    assert expect(office.post(f"{path}/submit"), 422)["error"] == "inquiry_incomplete"
    assert state(office, path)["status"] == "draft"

    expect(put_metal(office, path, mode="shop", variant="no_splice", manual_amount="1000.00"))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    row = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]), populate_existing=True)
    assert row.snapshot["quote"]["total_min"] == "1250.00"
    assert row.snapshot["metal"]["manual_amount"] == "1000.00"


def test_legacy_tonnage_snapshot_keeps_quote_and_fingerprint(client, office, session, shop):
    tariff(client, "2026-03-01", "100.00")
    path = create(office)
    expect(update(office, path, positions=[TONNAGE], load_factor="1"))
    before = state(office, path)
    snapshot = expected_snapshot(before)
    snapshot["fingerprint"] = "9fb6fbe4fa7321772ba8bb80f94a3f7d7e713ebb6407908ef105df9d5f6a8f69"
    snapshot["metal"] = {key: value for key, value in before["metal"].items() if key != "manual_amount"}
    snapshot["quote"] = {**before["quote"], "metal": [], "complete": True}
    inquiry = session.get(Inquiry, UUID(before["inquiry"]["id"]), populate_existing=True)
    with acting(session, SYS, action="inquiry.confirm"):
        inquiry.status = InquiryStatus.CONFIRMED
        inquiry.confirmed_by = "human:review-tech"
        inquiry.confirmed_at = datetime.now(timezone.utc)
        inquiry.confirmed_fingerprint = snapshot["fingerprint"]
        inquiry.snapshot = snapshot
        session.flush()
    session.commit()

    confirmed = state(office, path)
    assert confirmed["references_changed"] is False
    assert confirmed["fingerprint"] == snapshot["fingerprint"]
    assert confirmed["quote"] == snapshot["quote"]
    assert confirmed["metal"]["manual_amount"] is None
    assert state(office, f"{path}/metal") == confirmed["metal"]
    assert "manual_amount" not in inquiry.snapshot["metal"]


def test_review_confirmation_freezes_full_state(client, office, reviewer, session, with_metal):
    path = with_metal
    revision = state(office, path)["inquiry"]["revision"]
    submitted = submit(office, path)
    assert (submitted["status"], submitted["revision"]) == ("review", revision)
    before = state(reviewer, path)
    assert before["marks"]
    assert before["status"] == "review"
    assert before["review"]["submitted_by"] == before["review"]["last_edited_by"] == "human:review-office"
    assert datetime.fromisoformat(before["review"]["submitted_at"]).utcoffset() is not None

    confirmed = confirm(reviewer, path, before)
    assert (confirmed["status"], confirmed["revision"]) == ("confirmed", revision)
    current = state(office, path)
    assert "marks" not in current
    assert current["status"] == current["inquiry"]["status"] == "confirmed"
    assert current["review"]["confirmed_by"] == "human:review-tech"
    assert datetime.fromisoformat(current["review"]["confirmed_at"]) >= datetime.fromisoformat(
        before["review"]["submitted_at"],
    )
    assert current["references_changed"] is False
    for key in ("positions", "other_lines", "quote", "fingerprint", "references", "metal", "unassigned_marks"):
        assert current[key] == before[key]
    row = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]), populate_existing=True)
    assert row.snapshot == expected_snapshot(before)
    assert row.confirmed_fingerprint == before["fingerprint"]
    [summary] = state(client, PATH)
    assert (summary["status"], summary["outcome"], summary["references_changed"]) == ("confirmed", None, False)
    assert summary["total_max"] == before["quote"]["total_max"]
    entries = session.execute(select(JournalEntry.action, JournalEntry.actor).where(
        JournalEntry.entity_id == str(row.id),
        JournalEntry.action.in_(["inquiry.submit", "inquiry.confirm"]),
    )).all()
    assert set(entries) == {("inquiry.submit", "human:review-office"), ("inquiry.confirm", "human:review-tech")}


def test_snapshot_keeps_position_facts(office, reviewer, session, with_metal):
    path = with_metal
    position = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["ФС1"]}
    expect(update(office, path, positions=[position]))
    submit(office, path)
    before = state(reviewer, path)
    facts = before["position_facts"]
    assert len(facts) == 1 and facts[0]["marks"] == 1 and facts[0]["pieces"] > 0
    confirm(reviewer, path, before)
    assert state(office, path)["position_facts"] == facts
    expect(upload(office, path), 409)

    inquiry_id = UUID(before["inquiry"]["id"])
    assert session.get(Inquiry, inquiry_id, populate_existing=True).snapshot["position_facts"] == facts
    part = next(
        part for part in session.scalars(select(InquiryPart).where(InquiryPart.inquiry_id == inquiry_id))
        if any(mark == "ФС1" for mark, _ in part.marks)
    )
    with acting(session, SYS, action="inquiry.parts.replace"):
        part.weight_kg += Decimal("100")
        session.flush()
    session.commit()
    after = state(office, path)
    assert after["references_changed"] is True
    assert after["fingerprint"] == before["fingerprint"]
    assert after["position_facts"] == facts


def test_old_snapshot_without_facts_reads_null(office, reviewer, session, priced):
    submit(office, priced)
    before = state(office, priced)
    confirm(reviewer, priced, before)
    row = session.get(Inquiry, UUID(before["inquiry"]["id"]), populate_existing=True)
    snapshot = {key: value for key, value in row.snapshot.items() if key != "position_facts"}
    with acting(session, SYS, action="inquiry.update"):
        row.snapshot = snapshot
        session.flush()
    session.commit()

    assert "position_facts" not in row.snapshot
    after = state(office, priced)
    assert after["position_facts"] is None
    assert after["fingerprint"] == before["fingerprint"]


@pytest.mark.parametrize("missing", ["empty", "no_tariff", "metal_not_computed", "stale_plan"])
def test_submit_requires_complete_quote(client, office, shop, monkeypatch, missing):
    path = create(office)
    if missing == "no_tariff":
        expect(update(office, path, positions=[TONNAGE]))
    elif missing != "empty":
        expect(upload(office, path))
        if missing == "stale_plan":
            monkeypatch.setattr("bulat.services.inquiry_metal.cutting_budget", lambda: 0)
            expect(client.put(RULES, json=rules_to_json(demo_rules())))
            expect(office.post(f"{path}/cutting-plan"))
            rules = rules_to_json(demo_rules())
            rules["default"]["flat_allowance"] = "0.18"
            expect(client.put(RULES, json=rules))
    before = state(office, path)
    if missing != "empty":
        assert before["quote"]["complete"] is False
    assert expect(office.post(f"{path}/submit"), 422)["error"] == "inquiry_incomplete"
    assert state(office, path) == before


def test_cannot_confirm_after_removing_all_positions(office, reviewer, priced):
    submit(office, priced)
    expect(update(office, priced))
    empty = state(reviewer, priced)
    response = reviewer.post(f"{priced}/confirm", json={"fingerprint": empty["fingerprint"]})
    assert expect(response, 422)["error"] == "inquiry_incomplete"
    assert state(office, priced) == empty


def test_repeated_update_keeps_reviewer_as_editor(office, reviewer, priced, session):
    submit(office, priced)
    positions = [{**TONNAGE, "mass_t": "3.000"}]
    expect(update(reviewer, priced, positions=positions))
    before = state(reviewer, priced)
    expect(update(office, priced, positions=positions))
    repeated = state(reviewer, priced)
    assert repeated["fingerprint"] == before["fingerprint"]
    response = reviewer.post(f"{priced}/confirm", json={"fingerprint": repeated["fingerprint"]})
    assert expect(response, 403)["error"] == "self_confirm_forbidden"
    assert repeated["review"]["last_edited_by"] == "human:review-tech"
    writes = session.scalars(select(JournalEntry).where(
        JournalEntry.entity_id == before["inquiry"]["id"], JournalEntry.action == "inquiry.update",
    ).order_by(JournalEntry.id)).all()
    assert [entry.actor for entry in writes] == ["human:review-office", "human:review-tech", "human:review-office"]
    assert writes[-1].before == writes[-1].after == {}

    expect(update(office, priced, positions=[{**TONNAGE, "mass_t": "4.000"}]))
    changed = state(reviewer, priced)
    assert changed["fingerprint"] != before["fingerprint"]
    assert changed["review"]["last_edited_by"] == "human:review-office"
    confirm(reviewer, priced, changed)


def test_repeated_parts_upload_keeps_reviewer_as_editor(office, reviewer, with_metal, session):
    path = with_metal
    submit(office, path)
    expect(update(reviewer, path, positions=[{**TONNAGE, "mass_t": "3.000"}]))
    before = state(reviewer, path)
    last_entry = session.scalar(select(JournalEntry.id).order_by(JournalEntry.id.desc()).limit(1))
    expect(upload(office, path))
    repeated = state(reviewer, path)
    assert repeated["fingerprint"] == before["fingerprint"]
    response = reviewer.post(f"{path}/confirm", json={"fingerprint": repeated["fingerprint"]})
    assert expect(response, 403)["error"] == "self_confirm_forbidden"
    assert repeated["review"]["last_edited_by"] == "human:review-tech"
    writes = session.scalars(select(JournalEntry).where(JournalEntry.id > last_entry)).all()
    assert {(entry.action, entry.actor) for entry in writes} == {("inquiry.parts.replace", "human:review-office")}


def test_stale_fingerprint_rejects_confirmation_after_renaming(office, reviewer, priced):
    submit(office, priced)
    before = state(reviewer, priced)
    expect(update(office, priced, title="Демо-опора, уточнение", positions=[TONNAGE]))
    after = state(reviewer, priced)
    assert after["quote"] == before["quote"]
    response = reviewer.post(f"{priced}/confirm", json={"fingerprint": before["fingerprint"]})
    assert expect(response, 409)["error"] == "inquiry_fingerprint_mismatch"
    assert after["fingerprint"] != before["fingerprint"]
    assert state(office, priced) == after
    confirm(reviewer, priced, after)


@pytest.mark.parametrize("confirmer", ["other", "owner", "owner_self"])
def test_last_editor_and_owner_exception(client, client_as, office, reviewer, priced, confirmer):
    submit(office, priced)
    editor = client if confirmer == "owner_self" else reviewer
    expected_editor = "human:test" if confirmer == "owner_self" else "human:review-tech"
    expect(update(editor, priced, positions=[{**TONNAGE, "mass_t": "3.000"}]))
    before = state(editor, priced)
    assert before["status"] == "review"
    assert before["review"]["last_edited_by"] == expected_editor
    if confirmer != "owner_self":
        denied = reviewer.post(f"{priced}/confirm", json={"fingerprint": before["fingerprint"]})
        assert expect(denied, 403)["error"] == "self_confirm_forbidden"
        assert state(reviewer, priced) == before
    approver = client_as(UserRole.TECHNOLOGIST, login="review-other") if confirmer == "other" else client
    assert confirm(approver, priced, before)["status"] == "confirmed"


def test_confirm_checks_current_fingerprint_and_completeness(office, reviewer, priced):
    submit(office, priced)
    before = state(office, priced)
    expect(update(office, priced, positions=[{**TONNAGE, "mass_t": "3.000"}]))
    response = reviewer.post(f"{priced}/confirm", json={"fingerprint": before["fingerprint"]})
    assert expect(response, 409)["error"] == "inquiry_fingerprint_mismatch"
    assert state(office, priced)["status"] == "review"

    expect(update(office, priced, positions=[{**TONNAGE, "class_name": "Класс Д"}]))
    incomplete = state(office, priced)
    response = reviewer.post(f"{priced}/confirm", json={"fingerprint": incomplete["fingerprint"]})
    assert expect(response, 422)["error"] == "inquiry_incomplete"
    assert state(office, priced) == incomplete


def test_return_requires_reviewer_and_nonempty_note(office, reviewer, priced):
    submit(office, priced)
    before = state(office, priced)
    for action, body in (("confirm", {"fingerprint": before["fingerprint"]}), ("return", {"note": "Нужна сверка"})):
        assert expect(office.post(f"{priced}/{action}", json=body), 403)["error"] == "role_forbidden"
    for note in ("", " \t "):
        response = reviewer.post(f"{priced}/return", json={"note": note})
        assert expect(response, 422)["error"] == "inquiry_invalid"
    assert state(office, priced) == before
    assert expect(reviewer.post(f"{priced}/return", json={"note": "Нужна сверка"}))["status"] == "draft"
    assert state(office, priced)["review"]["review_note"] == "Нужна сверка"


def test_resubmission_clears_return_note_and_keeps_journal(office, reviewer, priced, session):
    submit(office, priced)
    before = state(office, priced)
    note = "Нужна сверка"
    expect(reviewer.post(f"{priced}/return", json={"note": note}))
    returned = state(office, priced)
    assert returned["status"] == "draft"
    assert returned["review"] == {**before["review"], "review_note": note}

    assert submit(reviewer, priced)["status"] == "review"
    resubmitted = state(office, priced)["review"]
    assert resubmitted["review_note"] is None
    assert resubmitted["submitted_by"] == "human:review-tech"
    assert datetime.fromisoformat(resubmitted["submitted_at"]) >= datetime.fromisoformat(
        before["review"]["submitted_at"],
    )
    history = session.execute(select(JournalEntry.action, JournalEntry.after).where(
        JournalEntry.entity_id == before["inquiry"]["id"],
        JournalEntry.action.in_(["inquiry.submit", "inquiry.return"]),
    ).order_by(JournalEntry.id)).all()
    first_submit, returned_entry, second_submit = history
    assert first_submit.action == second_submit.action == "inquiry.submit"
    assert first_submit.after["submitted_by"] == "human:review-office"
    assert returned_entry.action == "inquiry.return"
    assert returned_entry.after["review_note"] == note
    assert second_submit.after["review_note"] is None


def test_transition_status_guards(office, reviewer, priced):
    for action, body in (("confirm", {"fingerprint": "stale"}), ("return", {"note": "Нужна сверка"})):
        response = reviewer.post(f"{priced}/{action}", json=body)
        assert expect(response, 409)["error"] == "inquiry_not_in_review"
    assert expect(office.post(f"{priced}/reopen"), 409)["error"] == "inquiry_not_confirmed"
    submit(office, priced)
    assert expect(office.post(f"{priced}/submit"), 409)["error"] == "inquiry_not_draft"


def test_confirmed_edits_require_reopen(office, reviewer, session, with_metal):
    path = with_metal
    submit(office, path)
    confirm(reviewer, path, state(office, path))
    edits = (
        lambda: update(office, path, positions=[TONNAGE]),
        lambda: upload(office, path),
        lambda: put_metal(office, path, mode="customer", variant="splice"),
        lambda: office.post(f"{path}/cutting-plan"),
    )
    for edit in edits:
        assert expect(edit(), 409)["error"] == "inquiry_not_draft"
    assert expect(office.post(f"{path}/reopen"))["status"] == "draft"
    entry = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]), populate_existing=True)
    assert entry.snapshot is None and entry.confirmed_fingerprint is None
    assert entry.confirmed_by is None and entry.confirmed_at is None
    assert state(office, path)["references_changed"] is False
    for edit in edits:
        expect(edit())


def test_reopen_clears_review_metadata_on_legacy_confirmation(office, reviewer, priced, session):
    submit(office, priced)
    before = state(office, priced)
    confirm(reviewer, priced, before)
    row = session.get(Inquiry, UUID(before["inquiry"]["id"]), populate_existing=True)
    note = "Замечание прошлого круга"
    # До исправления повторная отправка оставляла замечание и в подтверждённой заявке.
    with acting(session, SYS, action="inquiry.update"):
        row.review_note = note
        session.flush()
    session.commit()
    confirmed = state(office, priced)["review"]
    assert confirmed["review_note"] == note
    assert confirmed["submitted_by"] == before["review"]["submitted_by"]
    assert confirmed["submitted_at"] == before["review"]["submitted_at"]

    expect(office.post(f"{priced}/reopen"))
    reopened = state(office, priced)
    assert reopened["status"] == "draft"
    review = reopened["review"]
    assert review["submitted_by"] is review["submitted_at"] is review["review_note"] is None
    assert review["last_edited_by"] == confirmed["last_edited_by"]
    confirmation = session.scalar(select(JournalEntry.after).where(
        JournalEntry.entity_id == before["inquiry"]["id"], JournalEntry.action == "inquiry.confirm",
    ))
    assert confirmation["confirmed_by"] == "human:review-tech"
    assert confirmation["confirmed_fingerprint"] == before["fingerprint"]


@pytest.mark.parametrize("change", ["tariff", "rules", "markup"])
def test_reference_drift_preserves_confirmed_quote(client, office, reviewer, with_metal, change):
    path = with_metal
    submit(office, path)
    confirm(reviewer, path, state(office, path))
    before = state(office, path)
    workbook_before = need_workbook_rows(office, path)
    if change == "tariff":
        tariff(client, "2026-03-16", "900.00")
        assert state(office, path)["references_changed"] is False
        tariff(client, "2026-03-15", "125.00")
    elif change == "rules":
        rules = rules_to_json(demo_rules())
        rules["default"]["flat_allowance"] = "0.18"
        expect(client.put(RULES, json=rules))
    else:
        expect(client.put(MARKUP, json={"metal_markup": "0.10"}))
    after = state(office, path)
    assert after == {**before, "references_changed": True}
    [row] = state(office, PATH)
    assert row["status"] == "confirmed"
    assert row["references_changed"] is True
    assert row["total_min"] == before["quote"]["total_min"]
    assert state(office, f"{path}/metal") == before["metal"]
    assert need_workbook_rows(office, path) == workbook_before


@pytest.mark.parametrize("mode, references_changed", [("customer", False), ("shop", True)])
def test_markup_drift_depends_on_metal_mode(client, office, reviewer, with_metal, mode, references_changed):
    path = with_metal
    expect(put_metal(office, path, mode=mode, variant="no_splice"))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    before = state(office, path)
    expect(client.put(MARKUP, json={"metal_markup": "0.10"}))
    assert state(office, path) == {**before, "references_changed": references_changed}
    [entry] = state(office, PATH)
    assert entry["references_changed"] is references_changed


def test_recorded_outcome_preserves_snapshot_and_blocks_reopen(client, office, reviewer, session, priced):
    submit(office, priced)
    confirm(reviewer, priced, state(office, priced))
    before = state(office, priced)
    row = session.get(Inquiry, UUID(priced.rsplit("/", 1)[1]))
    with acting(session, SYS, action="inquiry.update"):
        row.outcome = InquiryOutcome.CLIENT_DECLINED
        row.outcome_at = datetime(2026, 3, 17, tzinfo=timezone.utc)
        session.flush()
    session.commit()

    tariff(client, "2026-03-15", "125.00")
    after = state(office, priced)
    assert after["inquiry"]["outcome"] == "client_declined"
    assert after["quote"] == before["quote"]
    assert after["references_changed"] is True
    [summary] = state(office, PATH)
    assert summary["outcome"] == "client_declined"
    assert expect(office.post(f"{priced}/reopen"), 409)["error"] == "inquiry_closed"


@pytest.mark.parametrize(("status", "outcome"), [("draft", "client_declined"), ("review", "shop_declined")])
def test_unconfirmed_outcome_freezes_quote_and_metal(client, office, session, with_metal, status, outcome):
    path = with_metal
    if status == "review":
        submit(office, path)
    before = state(office, path)
    assert before["marks"]
    workbook_before = need_workbook_rows(office, path)
    expect(office.post(f"{path}/close", json={"outcome": outcome, "reason": "Демо-отказ"}))
    row = session.get(Inquiry, UUID(before["inquiry"]["id"]), populate_existing=True)
    assert row.snapshot == expected_snapshot(before)
    assert row.confirmed_by is row.confirmed_at is row.confirmed_fingerprint is None
    closed = state(office, path)
    assert "marks" not in closed
    assert closed["status"] == status
    assert closed["inquiry"]["outcome"] == outcome
    assert closed["inquiry"]["outcome_reason"] == "Демо-отказ"
    assert closed["position_facts"] == before["position_facts"]
    [summary_before] = state(office, PATH)
    assert summary_before["references_changed"] is closed["references_changed"] is False
    rules = rules_to_json(demo_rules())
    rules["default"]["flat_allowance"] = "0.18"
    tariff(client, "2026-03-15", "125.00")
    expect(client.put(RULES, json=rules))
    expect(client.put(MARKUP, json={"metal_markup": "0.10"}))
    assert state(office, path) == {**closed, "references_changed": True}
    assert state(office, PATH) == [{**summary_before, "references_changed": True}]
    assert state(office, f"{path}/metal") == before["metal"]
    assert need_workbook_rows(office, path) == workbook_before


def test_agent_submit_stages(client, agent_client, office, session, priced):
    agent = agent_client()
    name = "inquiry.submit"
    url = f"/api/v1/agent/actions/{name}"
    payload = {"payload": {"inquiry_id": priced.rsplit("/", 1)[1]}, "reason": "Предрасчёт готов"}
    pending = expect(agent.post(url, json=payload), 201)["decision"]
    assert (pending["action"], pending["status"], pending["proposed_by"]) == (name, "pending", "agent:tester")
    assert state(office, priced)["status"] == "draft"
    expect(client.put(f"/api/v1/actions/{name}/stage", json={"stage": 2}))
    expect(agent.post(url, json=payload))
    after = state(office, priced)
    assert after["status"] == "review"
    assert after["review"]["submitted_by"] == "agent:tester"
    assert session.scalar(select(JournalEntry.actor).where(JournalEntry.action == name)) == "agent:tester"
