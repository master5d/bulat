import asyncio
import json
import re
from functools import partial
from hashlib import sha256
from pathlib import Path
from time import monotonic
from uuid import UUID

import pytest
from sqlalchemy import event, select, text

from bulat.db.models import Inquiry, IntakeHeader, JournalEntry
from bulat.domain import InquiryStatus
from bulat.journal import acting
from factories import SYS, make_shop
from test_inquiries import create, state
from test_inquiry_metal import upload as upload_parts


def project_pdf(name="two-marks.pdf"):
    return (Path(__file__).parent / "data" / "intake" / name).read_bytes()


def upload_project(client, path, name="two-marks.pdf", *, content=None, replace=False, revision=None):
    fields = {"replace": "true"} if replace else {}
    if revision is not None:
        fields["revision"] = str(revision)
    return client.post(
        f"{path}/project-files",
        files={"file": (name, project_pdf(name) if content is None else content, "application/pdf")},
        data=fields,
    )


def set_mark_counts(client, path, intake, *counts):
    response = client.post(f"{path}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [
            {"op": "set_mark", "table": table["id"], "mark": table["mark"], "mark_count": count}
            for table, count in zip(intake["tables"], counts, strict=True)
        ],
    })
    assert response.status_code == 200, response.text
    return response.json()


@pytest.fixture
def inquiry(client, session):
    make_shop(session)
    return create(client)


def test_upload_and_read_project(client, session, inquiry):
    assert client.get(f"{inquiry}/intake").status_code == 404
    before = state(client, inquiry)
    response = upload_project(client, inquiry)
    assert response.status_code == 201, response.text
    assert set(response.json()) == {"file_id", "intake_id"}
    ids = response.json()
    pdf = project_pdf()

    response = client.get(f"{inquiry}/intake")
    assert response.status_code == 200, response.text
    intake = response.json()
    assert intake["id"] == ids["intake_id"]
    assert intake["status"] == "open"
    assert intake["revision"] == 1
    assert intake["file"] == {"id": ids["file_id"], "name": "two-marks.pdf", "size": len(pdf), "pages": 2}
    assert intake["summary"] == {
        "pages": 2, "unread_pages": [], "tables": 2, "unknown_tables": 0,
        "rows": 4, "flagged_rows": 0, "blocking": 2, "waiting_model": 0, "model_failed": 0,
        "skipped_no_volume": 0, "step_unit": None, "step_extent_mm": None,
    }
    assert intake["vision"] == {}
    assert [table["mark"] for table in intake["tables"]] == ["Ф1", "Ф2"]
    assert [flag["code"] for flag in intake["flags"] if flag["blocking"]] == ["mark_count_missing"] * 2
    assert intake["can_accept"] is False
    assert intake["result"] is None
    assert state(client, inquiry) == before

    response = client.get(f"{inquiry}/project-files/{ids['file_id']}")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/pdf"
    assert response.headers["content-disposition"].split(";")[0] == "inline"
    assert response.content == pdf
    stored_hash = session.scalar(
        text("SELECT sha256 FROM inquiry_files WHERE id = :id"), {"id": UUID(ids["file_id"])},
    )
    assert stored_hash == sha256(pdf).hexdigest()


def test_upload_assigns_marks_to_side_by_side_tables_with_aligned_titles(client, inquiry):
    response = upload_project(client, inquiry, "side-by-side.pdf")
    assert response.status_code == 201, response.text

    intake = state(client, f"{inquiry}/intake")
    assert [(table["page"], table["title"], table["mark"]) for table in intake["tables"]] == [
        (1, "Спецификация стали", "Ф1"), (1, "Марка Ф2", "Ф2"),
    ]
    assert [(flag["code"], flag["table"]) for flag in intake["flags"]] == [
        ("mark_count_missing", "t1"), ("mark_count_missing", "t2"),
    ]


def test_upload_keeps_entire_title_and_mark_of_narrow_table(client, inquiry):
    response = upload_project(client, inquiry, "total-only.pdf")
    assert response.status_code == 201, response.text

    intake = state(client, f"{inquiry}/intake")
    table, = intake["tables"]
    assert (table["title"], table["mark"], table["mark_count"]) == ("Спецификация стали. Марка Ф1", "Ф1", None)
    assert [flag["code"] for flag in intake["flags"] if flag["blocking"]] == ["mark_count_missing"]
    assert table.get("no_mark", False) is False
    assert intake["can_accept"] is False


def test_replace_keeps_old_file_and_cancels_old_intake(client, session, inquiry):
    first = upload_project(client, inquiry)
    assert first.status_code == 201, first.text
    first_ids = first.json()
    duplicate = upload_project(client, inquiry)
    assert (duplicate.status_code, duplicate.json()) == (409, {"error": "intake_open"})

    revision = state(client, f"{inquiry}/intake")["revision"]
    invalid = upload_project(client, inquiry, "encrypted.pdf", replace=True, revision=revision)
    assert invalid.status_code == 422
    still_open = client.get(f"{inquiry}/intake").json()
    assert (still_open["id"], still_open["status"]) == (first_ids["intake_id"], "open")

    replacement = upload_project(client, inquiry, "scan-page.pdf", replace=True, revision=revision)
    assert replacement.status_code == 201, replacement.text
    latest = client.get(f"{inquiry}/intake").json()
    assert latest["id"] == replacement.json()["intake_id"] != first_ids["intake_id"]
    assert latest["status"] == "open"
    assert latest["revision"] == still_open["revision"] + 1
    assert latest["summary"]["unread_pages"] == [2]
    edited = client.post(f"{inquiry}/intake/edits", json={
        "revision": latest["revision"],
        "ops": [{"op": "exclude", "table": "t1", "excluded": True}],
    })
    assert edited.status_code == 200, edited.text
    assert (edited.json()["id"], edited.json()["revision"]) == (latest["id"], latest["revision"] + 1)
    assert session.execute(
        text("SELECT status, closed_by, revision FROM inquiry_intakes WHERE id = :id"),
        {"id": UUID(first_ids["intake_id"])},
    ).one() == ("cancelled", "human:test", 1)
    assert client.get(f"{inquiry}/project-files/{first_ids['file_id']}").content == project_pdf()
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 2
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes WHERE status = 'open'")) == 1


def test_stale_cancel_and_replace_cannot_close_another_users_edited_intake(client, session, inquiry):
    assert upload_project(client, inquiry).status_code == 201
    original = state(client, f"{inquiry}/intake")
    revision = original["revision"]
    assert upload_project(client, inquiry, "scan-page.pdf", replace=True, revision=revision).status_code == 201
    latest = state(client, f"{inquiry}/intake")
    changed = client.post(f"{inquiry}/intake/edits", json={
        "revision": latest["revision"],
        "ops": [{"op": "set_fields", "row": "t1r1", "fields": {"length": "1550"}}],
    })
    assert changed.status_code == 200, changed.text
    edited = state(client, f"{inquiry}/intake")
    assert edited["status"] == "open"
    assert edited["tables"][0]["rows"][0]["fields"]["length"] == "1550"
    expected = {"error": "intake_stale", "detail": {"revision": edited["revision"]}}

    cancelled = client.post(f"{inquiry}/intake/cancel", json={"revision": revision})
    assert (cancelled.status_code, cancelled.json()) == (409, expected)
    for stale in (None, revision):
        replaced = upload_project(client, inquiry, replace=True, revision=stale)
        assert (replaced.status_code, replaced.json()) == (409, expected)
    assert state(client, f"{inquiry}/intake") == edited
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 2


def test_upload_revisions_survive_file_deletion_without_reading_journal(client, session, inquiry):
    connection = session.connection()
    statements = []

    def capture_sql(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(connection, "before_cursor_execute", capture_sql)
    try:
        assert upload_project(client, inquiry).status_code == 201
        first = client.get(f"{inquiry}/intake").json()
        assert upload_project(client, inquiry, replace=True, revision=first["revision"]).status_code == 201
        replacement = client.get(f"{inquiry}/intake").json()
        endpoint = f"{inquiry}/intake/edits"
        op = {"op": "set_fields", "row": "t1r1", "fields": {"length": "1550"}}
        edited = client.post(endpoint, json={"revision": replacement["revision"], "ops": [op]})
        assert edited.status_code == 200, edited.text
        old_revision = edited.json()["revision"]
        for intake in (first, replacement):
            assert client.delete(f"{inquiry}/project-files/{intake['file']['id']}").status_code == 204
        assert client.get(f"{inquiry}/intake").status_code == 404
        assert upload_project(client, inquiry).status_code == 201
        latest = client.get(f"{inquiry}/intake").json()
    finally:
        event.remove(connection, "before_cursor_execute", capture_sql)

    assert any(re.search(r"\bINSERT\s+INTO\s+journal\b", sql, re.IGNORECASE) for sql in statements)
    assert not [sql for sql in statements if re.search(r'\b(?:FROM|JOIN)\s+"?journal\b', sql, re.IGNORECASE)]
    assert [first["revision"], replacement["revision"], old_revision, latest["revision"]] == [1, 2, 3, 4]
    stale = client.post(endpoint, json={"revision": old_revision, "ops": [op]})
    assert (stale.status_code, stale.json()) == (409, {"error": "intake_stale", "detail": {"revision": 4}})
    assert client.get(f"{inquiry}/intake").json() == latest


@pytest.mark.parametrize("previous_end", ["replace", "cancel", "accept", "delete"])
def test_new_project_rejects_edits_from_previous_pdf(client, inquiry, previous_end):
    uploaded = upload_project(client, inquiry)
    assert uploaded.status_code == 201, uploaded.text
    original = client.get(f"{inquiry}/intake").json()
    endpoint = f"{inquiry}/intake/edits"
    op = {"op": "set_fields", "row": "t1r1", "fields": {"length": "1550"}}
    assert original["tables"][0]["rows"][0]["id"] == op["row"]
    edited = client.post(endpoint, json={"revision": original["revision"], "ops": [op]})
    assert edited.status_code == 200, edited.text
    previous_revision = edited.json()["revision"]

    if previous_end == "cancel":
        assert client.post(f"{inquiry}/intake/cancel", json={"revision": previous_revision}).status_code == 200
    elif previous_end == "accept":
        ready = set_mark_counts(client, inquiry, edited.json(), 2, 3)
        previous_revision = ready["revision"]
        accepted = client.post(f"{inquiry}/intake/accept", json={
            "revision": previous_revision, "inquiry_revision": 1,
        })
        assert accepted.status_code == 200, accepted.text
    elif previous_end == "delete":
        assert client.delete(f"{inquiry}/project-files/{original['file']['id']}").status_code == 204

    uploaded = upload_project(
        client, inquiry, "general-and-marks.pdf", replace=previous_end == "replace", revision=previous_revision,
    )
    assert uploaded.status_code == 201, uploaded.text
    latest = client.get(f"{inquiry}/intake").json()
    assert latest["id"] != original["id"]
    assert latest["tables"][0]["rows"][0]["id"] == op["row"]
    for stale_revision in (original["revision"], previous_revision):
        rejected = client.post(endpoint, json={"revision": stale_revision, "ops": [op]})
        assert (rejected.status_code, rejected.json()) == (
            409, {"error": "intake_stale", "detail": {"revision": previous_revision + 1}},
        )
        assert client.get(f"{inquiry}/intake").json() == latest
    assert latest["revision"] == previous_revision + 1


@pytest.mark.parametrize(("name", "reason"), [("encrypted.pdf", "encrypted"), ("two-marks.txt", "not_pdf")])
def test_invalid_project_leaves_no_file_or_intake(client, session, inquiry, name, reason):
    response = upload_project(client, inquiry, name, content=project_pdf("encrypted.pdf"))
    assert (response.status_code, response.json()) == (
        422, {"error": "project_file_invalid", "detail": {"reason": reason}},
    )
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0


def test_project_result_limit_leaves_no_file_or_intake(client, session, inquiry, monkeypatch):
    monkeypatch.setenv("BULAT_PROJECT_RESULT_MAX_BYTES", "1")

    response = upload_project(client, inquiry)

    assert (response.status_code, response.json()) == (
        422, {"error": "project_file_invalid", "detail": {"reason": "too_large"}},
    )
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0
    assert session.scalar(select(JournalEntry.id).where(JournalEntry.action == "inquiry.intake.upload")) is None


def test_project_timeout_interrupts_build_without_writing(client, session, inquiry, monkeypatch, tmp_path):
    from bulat.intake import guarded
    from test_intake_guarded import _slow_build

    seconds = 3
    marker = tmp_path / "build-started"
    monkeypatch.setenv("BULAT_PROJECT_PARSE_SECONDS", str(seconds))
    monkeypatch.setattr(guarded, "build_intake", partial(_slow_build, marker=marker, delay=seconds + 3), raising=False)

    start = monotonic()
    response = upload_project(client, inquiry)

    assert marker.exists(), response.text
    assert monotonic() - start < seconds + 2
    assert (response.status_code, response.json()) == (
        422, {"error": "project_file_invalid", "detail": {"reason": "timeout"}},
    )
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0
    assert session.scalar(select(JournalEntry.id).where(JournalEntry.action == "inquiry.intake.upload")) is None


def test_project_timeout_includes_reading_shop_headers(client, session, inquiry, monkeypatch):
    from bulat.intake import guarded
    from bulat.services import inquiry_intake

    seconds = 10
    elapsed = 0
    execute = session.execute
    run_parser = guarded._run_parser
    parser_calls = []

    def execute_with_slow_headers(statement, *args, **kwargs):
        nonlocal elapsed
        result = execute(statement, *args, **kwargs)
        if [column["entity"] for column in getattr(statement, "column_descriptions", [])] == [IntakeHeader] * 2:
            elapsed += seconds
        return result

    def record_parser(*args, **kwargs):
        parser_calls.append(True)
        return run_parser(*args, **kwargs)

    def clock():
        return monotonic() + elapsed

    monkeypatch.setenv("BULAT_PROJECT_PARSE_SECONDS", str(seconds))
    monkeypatch.setattr(session, "execute", execute_with_slow_headers)
    monkeypatch.setattr(inquiry_intake, "monotonic", clock)
    monkeypatch.setattr(guarded, "monotonic", clock)
    monkeypatch.setattr(guarded, "_run_parser", record_parser)

    response = upload_project(client, inquiry)

    assert elapsed == seconds
    assert (response.status_code, response.json()) == (
        422, {"error": "project_file_invalid", "detail": {"reason": "timeout"}},
    )
    assert parser_calls == []
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0
    assert session.scalar(select(JournalEntry.id).where(JournalEntry.action == "inquiry.intake.upload")) is None


@pytest.mark.parametrize("limit", ["BULAT_PROJECT_PAGE_CHARS", "BULAT_PROJECT_PAGE_OBJECTS"])
def test_project_page_limit_leaves_no_file_or_intake(client, session, inquiry, monkeypatch, limit):
    monkeypatch.setenv(limit, "1")
    response = upload_project(client, inquiry)
    assert (response.status_code, response.json()) == (
        422, {"error": "project_file_invalid", "detail": {"reason": "too_large"}},
    )
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0


def test_project_upload_limit(client, inquiry, monkeypatch):
    from bulat.api.routers import inquiry_intake

    content = project_pdf()
    monkeypatch.delenv("BULAT_PROJECT_MAX_BYTES", raising=False)
    monkeypatch.setattr(inquiry_intake, "MAX_PROJECT_BYTES", len(content) - 1)
    response = upload_project(client, inquiry, content=content)
    assert (response.status_code, response.json()) == (
        413, {"error": "file_too_large", "detail": {"max_bytes": len(content) - 1}},
    )
    monkeypatch.setenv("BULAT_PROJECT_MAX_BYTES", str(len(content)))
    assert upload_project(client, inquiry, content=content).status_code == 201


@pytest.mark.parametrize("status", list(InquiryStatus))
def test_project_upload_matches_parts_import_statuses(client, session, inquiry, status):
    with acting(session, SYS, action="inquiry.update"):
        session.get(Inquiry, UUID(inquiry.rsplit("/", 1)[1])).status = status
        session.flush()
    session.commit()
    parts = upload_parts(client, inquiry)
    project = upload_project(client, inquiry)
    if status in (InquiryStatus.DRAFT, InquiryStatus.REVIEW):
        assert parts.status_code == 200, parts.text
        assert project.status_code == 201, project.text
    else:
        assert (parts.status_code, parts.json()) == (409, {"error": "inquiry_not_draft"})
        assert (project.status_code, project.json()) == (parts.status_code, parts.json())


def test_project_upload_matches_parts_import_on_closed_inquiry(client, inquiry):
    assert client.post(f"{inquiry}/close", json={"outcome": "client_declined", "reason": "Демо"}).status_code == 200
    parts = upload_parts(client, inquiry)
    project = upload_project(client, inquiry)
    assert (parts.status_code, parts.json()) == (409, {"error": "inquiry_closed"})
    assert (project.status_code, project.json()) == (parts.status_code, parts.json())


@pytest.mark.parametrize("content_length", [None, b"1000000", b"invalid", b"-1"])
def test_project_upload_rejects_invalid_length_before_reading_body(client, inquiry, monkeypatch, content_length):
    monkeypatch.setenv("BULAT_PROJECT_MAX_BYTES", "100")
    monkeypatch.setenv("BULAT_STEP_MAX_BYTES", "100")
    headers = [(b"content-type", b"multipart/form-data; boundary=test")]
    if content_length is not None:
        headers.append((b"content-length", content_length))
    messages = []

    async def receive():
        pytest.fail("Запрос отклонён слишком поздно: приложение читает тело")

    async def send(message):
        messages.append(message)

    asyncio.run(client.app(
        {
            "type": "http", "method": "POST", "path": f"{inquiry}/project-files", "headers": headers,
            "query_string": b"", "http_version": "1.1",
        },
        receive, send,
    ))
    assert messages[0]["status"] == 413
    assert json.loads(messages[1]["body"]) == {"error": "file_too_large", "detail": {"max_bytes": 100}}


def test_cancel_keeps_file_and_refuses_repeated_cancel(client, inquiry):
    uploaded = upload_project(client, inquiry)
    assert uploaded.status_code == 201, uploaded.text
    ids = uploaded.json()
    body = {"revision": state(client, f"{inquiry}/intake")["revision"]}
    response = client.post(f"{inquiry}/intake/cancel", json=body)
    assert response.status_code == 200, response.text
    assert response.json()["status"] == "cancelled"
    saved = client.get(f"{inquiry}/intake").json()
    assert (saved["status"], saved["can_accept"]) == ("cancelled", False)
    repeated = client.post(f"{inquiry}/intake/cancel", json=body)
    assert (repeated.status_code, repeated.json()) == (409, {"error": "intake_not_open"})
    replacement = upload_project(client, inquiry, replace=True, revision=body["revision"])
    assert (replacement.status_code, replacement.json()) == (409, {"error": "intake_not_open"})
    assert state(client, f"{inquiry}/intake") == saved
    assert client.get(f"{inquiry}/project-files/{ids['file_id']}").content == project_pdf()


def test_delete_cancels_open_intake_before_cascade(client, session, inquiry, monkeypatch):
    uploaded = upload_project(client, inquiry)
    assert uploaded.status_code == 201, uploaded.text
    ids = uploaded.json()
    url = f"{inquiry}/project-files/{ids['file_id']}"
    # GET и DELETE исходного файла не требуют Content-Length и не используют предел загрузки.
    monkeypatch.setenv("BULAT_PROJECT_MAX_BYTES", "1")
    response = client.get(url)
    assert response.status_code == 200 and response.content == project_pdf()
    assert client.delete(url).status_code == 204
    assert client.get(url).status_code == 404
    assert client.get(f"{inquiry}/intake").status_code == 404
    assert session.scalar(text("SELECT count(*) FROM inquiry_files")) == 0
    assert session.scalar(text("SELECT count(*) FROM inquiry_intakes")) == 0
    entry = session.scalars(select(JournalEntry).where(
        JournalEntry.action == "inquiry.intake.file_delete", JournalEntry.entity_id == ids["intake_id"],
    )).one()
    assert (entry.before["status"], entry.after["status"]) == ("open", "cancelled")
    assert entry.after["closed_by"] == "human:test"


def test_accepted_project_cannot_be_deleted_or_cancelled(client, inquiry):
    uploaded = upload_project(client, inquiry)
    assert uploaded.status_code == 201, uploaded.text
    ids = uploaded.json()
    intake = set_mark_counts(client, inquiry, state(client, f"{inquiry}/intake"), 2, 3)
    accepted = client.post(f"{inquiry}/intake/accept", json={"revision": intake["revision"], "inquiry_revision": 1})
    assert accepted.status_code == 200, accepted.text

    url = f"{inquiry}/project-files/{ids['file_id']}"
    response = client.delete(url)
    assert (response.status_code, response.json()) == (409, {"error": "intake_accepted"})
    assert client.get(url).content == project_pdf()
    cancelled = client.post(f"{inquiry}/intake/cancel", json={"revision": intake["revision"]})
    assert (cancelled.status_code, cancelled.json()) == (409, {"error": "intake_not_open"})
    assert client.get(f"{inquiry}/intake").json()["status"] == "accepted"


def test_project_file_is_scoped_to_its_inquiry(client, inquiry):
    another = create(client, number="DEMO-2")
    uploaded = upload_project(client, inquiry)
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["file_id"]
    wrong_url = f"{another}/project-files/{file_id}"
    for response in (client.get(wrong_url), client.delete(wrong_url), client.get(f"{another}/intake")):
        assert (response.status_code, response.json()) == (404, {"error": "not_found"})
    assert client.get(f"{inquiry}/project-files/{file_id}").status_code == 200


def test_project_upload_journal_is_bounded(client, session, inquiry):
    response = upload_project(client, inquiry, "𐐀" * 251 + ".pdf", content=project_pdf())
    assert response.status_code == 201, response.text
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "inquiry.intake.upload")).all()
    assert {entry.entity for entry in entries} == {"inquiry_files", "inquiry_intakes"}
    for entry in entries:
        payload = json.dumps({
            "actor": entry.actor, "action": entry.action, "entity": entry.entity, "entity_id": entry.entity_id,
            "before": entry.before, "after": entry.after, "reason": entry.reason, "source_doc": entry.source_doc,
        })
        assert "content" not in entry.after and "data" not in entry.after
        assert len(payload.encode("utf-8")) <= 2048
