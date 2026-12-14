import json
from hashlib import sha256
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.api.schemas import InquiryIntakeEditView, IntakeMapColumns
from bulat.db.models import Inquiry, InquiryIntake, IntakeHeader, JournalEntry
from bulat.domain import InquiryStatus
from bulat.intake.headers import FIELDS, norm_header
from bulat.intake.pdf_tables import PdfRead, RawTable
from bulat.intake.recognize import build_intake
from bulat.journal import acting
from bulat.services import inquiry_intake as service
from factories import SYS
from test_inquiry_intake import inquiry, set_mark_counts, upload_project


MAPPING = dict(zip(FIELDS, range(len(FIELDS)), strict=True))


def _upload(client, inquiry, name="two-marks.pdf", *, replace=False):
    revision = _state(client, inquiry)["revision"] if replace else None
    response = upload_project(client, inquiry, name, replace=replace, revision=revision)
    assert response.status_code == 201, response.text
    return _state(client, inquiry)


def _state(client, inquiry):
    response = client.get(f"{inquiry}/intake")
    assert response.status_code == 200, response.text
    return response.json()


def _edit(client, inquiry, revision, *ops):
    return client.post(f"{inquiry}/intake/edits", json={"revision": revision, "ops": ops})


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def _set_mark(table, mark, count):
    return {"op": "set_mark", "table": table, "mark": mark, "mark_count": count}


def _set_length(length, row="t1r2"):
    return {"op": "set_fields", "row": row, "fields": {"length": length}}


def _map(mapping=MAPPING, *, remember=False):
    return {"op": "map_columns", "table": "t1", "mapping": mapping, "remember": remember}


def _invalid(response, index, field, reason):
    assert (response.status_code, response.json()) == (422, {
        "error": "inquiry_invalid", "detail": {"op": index, "field": field, "reason": reason},
    })


def test_mark_counts_unlock_intake_and_stale_edit_leaves_it_unchanged(client, session, inquiry):
    before = _upload(client, inquiry)
    after = _ok(_edit(client, inquiry, before["revision"], _set_mark("t1", "Ф1", 2), _set_mark("t2", "Ф2", 3)))
    assert after["summary"]["blocking"] == 0
    assert after["can_accept"] is True
    assert after["revision"] == 2
    assert [table["mark_count"] for table in after["tables"]] == [2, 3]
    assert after.pop("reset_tables") == []
    assert after.pop("remember_skipped") == []
    assert after == _state(client, inquiry)

    stale = _edit(client, inquiry, before["revision"], _set_length("1234"))
    assert (stale.status_code, stale.json()) == (409, {"error": "intake_stale", "detail": {"revision": 2}})
    assert _state(client, inquiry) == after
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "inquiry.intake.edit")).one()
    assert (entry.actor, entry.entity, entry.entity_id) == ("human:test", "inquiry_intakes", after["id"])
    assert (entry.before, entry.after) == ({"revision": 1}, {"revision": 2})


def test_count_edit_uses_recognized_mark_of_narrow_table(client, inquiry):
    before = _upload(client, inquiry, "total-only.pdf")
    after = set_mark_counts(client, inquiry, before, 2)
    table, = after["tables"]
    assert (table["mark"], table["mark_count"]) == ("Ф1", 2)
    assert after["can_accept"] is True
    assert [(flag["code"], flag["row"]) for flag in after["flags"]] == [
        ("weight_derived", "t1r1"), ("weight_derived", "t1r2"),
    ]


def test_invalid_row_length_is_saved_and_fix_removes_flag(client, inquiry):
    before = _upload(client, inquiry)
    after = _ok(_edit(client, inquiry, before["revision"], _set_length("abc")))
    row = after["tables"][0]["rows"][1]
    assert row["fields"]["length"] == "abc"
    assert row["edited"] is True
    assert row["cells"] == before["tables"][0]["rows"][1]["cells"]
    assert {"code": "bad_length", "blocking": True, "row": row["id"], "table": "t1", "page": 1} in after["flags"]

    fixed = _ok(_edit(client, inquiry, after["revision"], _set_length("1450")))
    assert fixed["tables"][0]["rows"][1]["fields"]["length"] == "1450"
    assert "bad_length" not in {flag["code"] for flag in fixed["flags"]}


def test_mapping_remembers_headers_only_when_requested(client, inquiry):
    before = _upload(client, inquiry, "unknown-headers.pdf")
    assert before["tables"][0]["kind"] == "unknown"
    mapped = _ok(_edit(client, inquiry, before["revision"], _map()))
    table, = mapped["tables"]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == ("spec", "human", MAPPING)
    assert table["rows"][1]["fields"]["length"] == "1450"

    next_upload = _upload(client, inquiry, "unknown-headers.pdf", replace=True)
    assert next_upload["tables"][0]["kind"] == "unknown"
    remembered = _ok(_edit(client, inquiry, next_upload["revision"], _map(remember=True)))
    assert remembered["tables"][0]["mapped_by"] == "human"
    assert remembered["remember_skipped"] == []
    next_upload = _upload(client, inquiry, "unknown-headers.pdf", replace=True)
    assert next_upload["tables"][0]["mapped_by"] == "shop"
    assert next_upload["tables"][0]["mapping"] == MAPPING


def test_remembered_pdf_header_is_fingerprinted_in_the_whole_journal(client, session, inquiry):
    original = _upload(client, inquiry, "unknown-headers.pdf")
    table, = original["tables"]
    source_header = table["header"][1]
    normalized = norm_header(source_header)
    fingerprint = sha256(normalized.encode("utf-8")).hexdigest()[:16]

    _ok(_edit(client, inquiry, original["revision"], _map(remember=True)))
    entries = session.scalars(select(JournalEntry)).all()
    for entry in entries:
        record = {field.key: getattr(entry, field.key) for field in JournalEntry.__table__.columns}
        assert normalized not in json.dumps(record, ensure_ascii=False, default=str).casefold()
    learned, = [entry for entry in entries if entry.entity == "intake_headers" and entry.entity_id == fingerprint]
    assert learned.after == {"kind": "spec", "field": "profile", "header_sha": fingerprint}

    changed_mapping = {**MAPPING, "profile": MAPPING["steel"], "steel": MAPPING["profile"]}
    current = _state(client, inquiry)
    _ok(_edit(client, inquiry, current["revision"], _map(changed_mapping, remember=True)))
    [change] = session.scalars(select(JournalEntry).where(
        JournalEntry.entity == "intake_headers", JournalEntry.entity_id == fingerprint, JournalEntry.before.is_not(None),
    )).all()
    assert change.before == {"kind": "spec", "field": "profile", "header_sha": fingerprint}
    assert change.after == {"kind": "spec", "field": "steel", "header_sha": fingerprint}


def test_repeated_mapping_preserves_edits_and_changed_mapping_reports_reset(client, inquiry):
    before = _upload(client, inquiry)
    edited = _ok(_edit(client, inquiry, before["revision"], _set_length("1550")))
    same = _ok(_edit(client, inquiry, edited["revision"], _map(remember=True)))
    table = same["tables"][0]
    assert table["mapped_by"] == "human"
    assert table["rows"] == edited["tables"][0]["rows"]
    assert table["rows"][1]["fields"]["length"] == "1550"
    assert table["rows"][1]["edited"] is True
    assert same["reset_tables"] == []

    mapping = {**MAPPING, "length": MAPPING["quantity"], "quantity": MAPPING["length"]}
    changed = _ok(_edit(client, inquiry, same["revision"], _map(mapping)))
    assert changed["reset_tables"] == ["t1"]
    row = changed["tables"][0]["rows"][1]
    assert row["fields"]["length"] == table["rows"][1]["cells"][MAPPING["quantity"]]
    assert row["edited"] is False
    assert changed["tables"][1] == same["tables"][1]
    assert "reset_tables" not in _state(client, inquiry)


def test_remember_reports_skipped_headers_and_reuses_remaining_headers(client, session, inquiry, monkeypatch):
    repeated = "Документ"
    long = "Я" * 129
    first = ["Номер", "Сортамент", repeated, "Материал", "Размер", "Штук", "Вес 1", "Вес всего"]
    second = [*first[:-1], long]
    part = ["1", "Профиль А", "", "С255", "1450", "4", "2", "8"]
    parsed = PdfRead(2, (), (
        RawTable(1, "Марка А1", ((*first, " ДОКУМЕНТ. "), (*part, ""))),
        RawTable(2, "Марка А2", (tuple(second), tuple(part))),
    ))
    monkeypatch.setattr(service, "read_pdf_guarded", lambda _data, *, seconds, shop_headers, started_at: (
        build_intake(parsed, shop_headers)
    ))
    initial = _upload(client, inquiry)
    assert [table["kind"] for table in initial["tables"]] == ["unknown", "unknown"]
    without_standard = {field: index for field, index in MAPPING.items() if field != "standard"}
    saved = _ok(_edit(client, inquiry, initial["revision"], _map(remember=True),
                      {**_map(without_standard, remember=True), "table": "t2"}))
    assert saved["remember_skipped"] == [
        {"header": repeated, "reason": "duplicate"}, {"header": "Я" * 127 + "…", "reason": "too_long"},
    ]
    assert "remember_skipped" not in _state(client, inquiry)
    assert dict(session.execute(select(IntakeHeader.header, IntakeHeader.field)).all()) == {
        norm_header(header): field for header, field in zip(first, FIELDS, strict=True) if field != "standard"
    }

    reloaded = _upload(client, inquiry, replace=True)
    assert [table["mapped_by"] for table in reloaded["tables"]] == ["shop", "shop"]
    assert [table["mapping"] for table in reloaded["tables"]] == [
        without_standard, {field: index for field, index in without_standard.items() if field != "total"},
    ]


def _use_pdf_headers(monkeypatch, *headers):
    part = ("1", "Профиль А", "", "С255", "1450", "4", "2", "8")
    parsed = PdfRead(1, (), tuple(RawTable(1, "", (tuple(header), part)) for header in headers))
    monkeypatch.setattr(service, "read_pdf_guarded", lambda _data, *, seconds, shop_headers, started_at: (
        build_intake(parsed, shop_headers)
    ))


def test_repeated_remember_keeps_edit_response_small(client, session, inquiry, monkeypatch):
    header = ["Номер", "Сортамент", "Документ", "Материал", "Размер", "Штук", "Вес 1", "A" * 1500]
    _use_pdf_headers(monkeypatch, header)
    before = _upload(client, inquiry)
    operation = _map(remember=True)
    response = _edit(client, inquiry, before["revision"], *[operation] * 200)
    edited = _ok(response)
    expected = [{"header": "A" * 127 + "…", "reason": "too_long"}]
    assert edited["remember_skipped"] == expected
    assert len(response.content) < 4096

    # Сервис проверяем на тысяче операций, HTTP сохраняет установленный лимит 200.
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    result = service.edit_intake(session, SYS, inquiry_id, edited["revision"],
                                 [IntakeMapColumns.model_validate(operation)] * 1000)
    view = InquiryIntakeEditView.model_validate(result)
    assert view.model_dump(mode="json")["remember_skipped"] == expected
    assert len(view.model_dump_json().encode("utf-8")) < 4096


def test_remember_skipped_caps_distinct_normalized_header_and_reason_pairs(client, inquiry, monkeypatch):
    prefix = ["Номер", "Сортамент", "Документ", "Материал", "Размер", "Штук", "Вес 1"]
    headers = [[*prefix, "A" * 128 + str(index)] for index in range(55)]
    same_key = "a" * 128 + "0. "
    headers.extend(([*prefix, same_key], [*prefix, same_key, headers[0][-1]]))
    _use_pdf_headers(monkeypatch, *headers)
    before = _upload(client, inquiry)
    ops = [{**_map(remember=True), "table": table["id"]} for table in before["tables"]]
    edited = _ok(_edit(client, inquiry, before["revision"], *ops, *ops))
    assert edited["remember_skipped"] == [
        *[{"header": "A" * 127 + "…", "reason": "too_long"}] * 50,
        {"header": "…", "reason": "truncated", "count": 6},
    ]


def test_excluding_general_table_removes_double_count_and_can_be_undone(client, inquiry):
    before = _upload(client, inquiry, "general-and-marks.pdf")
    double_count = {"code": "double_count", "blocking": True, "table": "t1", "row": None, "page": 1}
    assert double_count in before["flags"]
    after = _ok(_edit(client, inquiry, before["revision"], _set_mark("t2", "Ф1", 2),
                      {"op": "exclude", "table": "t1", "excluded": True}))
    assert after["tables"][0]["excluded"] is True
    assert after["can_accept"] is True
    assert double_count not in after["flags"]

    included = _ok(_edit(client, inquiry, after["revision"], {"op": "exclude", "table": "t1", "excluded": False}))
    assert double_count in included["flags"]
    assert included["can_accept"] is False


def test_unknown_table_with_marked_specs_requires_a_review_decision(client, inquiry):
    before = _upload(client, inquiry, "continuation-after-own.pdf")
    double_count = {"code": "double_count", "blocking": True, "table": "t3", "row": None, "page": 2}
    assert double_count in before["flags"]
    assert before["can_accept"] is False

    marked = _ok(_edit(client, inquiry, before["revision"], _set_mark("t1", "Ф1", 2), _set_mark("t2", "Ф2", 3)))
    assert marked["summary"]["blocking"] == 1
    assert marked["can_accept"] is False
    mapped = _ok(_edit(client, inquiry, marked["revision"], {**_map(), "table": "t3"}))
    assert mapped["tables"][2]["kind"] == "spec"
    assert double_count in mapped["flags"]
    assert mapped["can_accept"] is False
    resolved = _ok(_edit(client, inquiry, mapped["revision"], _set_mark("t3", "Ф3", 1)))
    assert resolved["flags"] == []
    assert resolved["can_accept"] is True


def test_failed_batch_rolls_back_intake_and_remembered_headers(client, session, inquiry):
    before = _upload(client, inquiry, "unknown-headers.pdf")
    response = _edit(client, inquiry, before["revision"], _map(remember=True), _set_length("1450", "t1r99"))
    _invalid(response, 2, "row", "unknown_row")
    assert _state(client, inquiry) == before
    assert session.scalars(select(IntakeHeader)).all() == []
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == "inquiry.intake.edit")).all() == []


@pytest.mark.parametrize(("op", "field", "reason"), [
    (_set_mark("t0", "Ф1", 2), "table", "unknown_table"),
    (_set_mark("t1", "", 2), "mark", "bad_mark"),
    (_set_mark("t1", "Ф1\n", 2), "mark", "bad_mark"),
    (_set_mark("t1", 7, 2), "mark", "bad_mark"),
    (_set_mark("t1", None, 2), "mark_count", "bad_mark_count"),
    *[({**_set_mark("t1", mark, count), "no_mark": True}, "mark", "bad_mark") for mark, count in (
        ("Ф1", None), (None, 2), ("Ф1", 2), (None, 0), (None, "2"),
    )],
    ({**_set_mark("t1", None, None), "no_mark": "true"}, "no_mark", "bad_mark"),
    *[(_set_mark("t1", "Ф1", count), "mark_count", "bad_mark_count") for count in (0, 100001, True, 1.5, "2")],
    *[(_map(mapping), "mapping", "bad_mapping") for mapping in (
        {"position": 0}, {**MAPPING, "extra": 8}, {**MAPPING, "length": -1}, {**MAPPING, "length": 8},
        {**MAPPING, "length": 0}, {**MAPPING, "length": True}, {**MAPPING, "length": "4"},
        {field: index for field, index in MAPPING.items() if field not in {"total", "weight"}},
    )],
    ({"op": "set_fields", "row": "t1r1", "fields": {"extra": "1"}}, "extra", "unknown_field"),
    (_set_length("1450", "t1r1"), "row", "not_spec"),
])
def test_invalid_operation_returns_numbered_error(client, inquiry, op, field, reason):
    before = _upload(client, inquiry, "unknown-headers.pdf")
    if reason == "unknown_field":
        mapped = _ok(_edit(client, inquiry, before["revision"], _map()))
        before = _state(client, inquiry)
        assert mapped == {**before, "reset_tables": [], "remember_skipped": []}
    _invalid(_edit(client, inquiry, before["revision"], op), 1, field, reason)
    assert _state(client, inquiry) == before


def test_edits_support_nullable_marks_and_use_part_import_name_rules(client, inquiry):
    before = _upload(client, inquiry)
    after = _ok(_edit(client, inquiry, before["revision"], _set_mark("t1", " Ф1 ", 100000)))
    assert (after["tables"][0]["mark"], after["tables"][0]["mark_count"]) == ("Ф1", 100000)
    cleared = _ok(_edit(client, inquiry, after["revision"], _set_mark("t1", None, None)))
    assert (cleared["tables"][0]["mark"], cleared["tables"][0]["mark_count"]) == (None, None)
    assert cleared["tables"][0].get("no_mark", False) is False


def test_set_mark_replaces_unmarked_confirmation_and_requires_a_count(client, inquiry):
    before = _upload(client, inquiry, "total-only.pdf")
    confirmed = _ok(_edit(client, inquiry, before["revision"], {
        **_set_mark("t1", None, None), "no_mark": True,
    }))
    assert confirmed["tables"][0]["no_mark"] is True
    assert confirmed["can_accept"] is True
    assert _state(client, inquiry)["tables"][0]["no_mark"] is True

    marked = _ok(_edit(client, inquiry, confirmed["revision"], _set_mark("t1", "Ф1", None)))
    table, = marked["tables"]
    assert (table["mark"], table["mark_count"], table.get("no_mark", False)) == ("Ф1", None, False)
    assert [flag["code"] for flag in marked["flags"] if flag["blocking"]] == ["mark_count_missing"]
    assert marked["can_accept"] is False

    cleared = _ok(_edit(client, inquiry, marked["revision"], _set_mark("t1", None, None)))
    assert [flag["code"] for flag in cleared["flags"] if flag["blocking"]] == ["mark_missing"]
    assert cleared["can_accept"] is False


@pytest.mark.parametrize("count", [0, 200, 201])
def test_edit_batch_size(client, inquiry, count):
    before = _upload(client, inquiry)
    response = _edit(client, inquiry, before["revision"], *[_set_length("1234")] * count)
    if count == 200:
        assert _ok(response)["revision"] == 2
    else:
        assert response.status_code == 422, response.text
        assert _state(client, inquiry) == before


@pytest.mark.parametrize("status", ["cancelled", "accepted"])
def test_closed_intake_cannot_be_edited(client, inquiry, status):
    before = _upload(client, inquiry)
    if status == "cancelled":
        assert client.post(f"{inquiry}/intake/cancel", json={"revision": before["revision"]}).status_code == 200
    else:
        ready = set_mark_counts(client, inquiry, before, 2, 3)
        response = client.post(f"{inquiry}/intake/accept", json={"revision": ready["revision"], "inquiry_revision": 1})
        assert response.status_code == 200, response.text
    closed = _state(client, inquiry)
    assert closed["status"] == status
    response = _edit(client, inquiry, closed["revision"], _set_length("1234"))
    assert (response.status_code, response.json()) == (409, {"error": "intake_not_open"})
    assert _state(client, inquiry) == closed


@pytest.mark.parametrize("closed", [False, True])
def test_intake_edit_requires_editable_inquiry(client, session, inquiry, closed):
    before = _upload(client, inquiry)
    if closed:
        response = client.post(f"{inquiry}/close", json={"outcome": "client_declined", "reason": "Демо"})
        assert response.status_code == 200, response.text
    else:
        with acting(session, SYS, action="inquiry.update"):
            session.get(Inquiry, UUID(inquiry.rsplit("/", 1)[1])).status = InquiryStatus.CONFIRMED
            session.flush()
        session.commit()
    response = _edit(client, inquiry, before["revision"], _set_length("1234"))
    error = "inquiry_closed" if closed else "inquiry_not_draft"
    assert (response.status_code, response.json()) == (409, {"error": error})
    assert _state(client, inquiry) == before


def test_table_confirmation_skips_excluded_rows_and_vision_edits_require_reconfirmation(client, session, inquiry):
    before = _upload(client, inquiry)
    intake = session.get(InquiryIntake, UUID(before["id"]))
    data = {**intake.data, "tables": [
        {**table, "rows": [{**row, "origin": "vision"} for row in table["rows"]]}
        for table in intake.data["tables"]
    ]}
    with acting(session, SYS, action="inquiry.intake.upload"):
        intake.data = data
        session.flush()
    session.commit()

    confirmed = _ok(_edit(client, inquiry, before["revision"],
                          {"op": "exclude", "row": "t1r1", "excluded": True}, {"op": "confirm", "table": "t1"}))
    first, second = confirmed["tables"][0]["rows"]
    assert (first["excluded"], first["confirmed"], second["confirmed"]) == (True, False, True)
    assert {flag["row"] for flag in confirmed["flags"] if flag["code"] == "vision_row"} == {"t2r1", "t2r2"}

    edited = _ok(_edit(client, inquiry, confirmed["revision"], _set_length("1500")))
    second = edited["tables"][0]["rows"][1]
    assert (second["edited"], second["confirmed"]) == (True, False)
    assert "t1r2" in {flag["row"] for flag in edited["flags"] if flag["code"] == "vision_row" and flag["blocking"]}
    finished = _ok(_edit(client, inquiry, edited["revision"], {"op": "confirm", "row": "t1r2"}))
    assert finished["tables"][0]["rows"][1]["confirmed"] is True


def test_agent_cannot_edit_intake(client, agent_client, inquiry):
    before = _upload(client, inquiry)
    response = _edit(agent_client(), inquiry, before["revision"], _set_length("1234"))
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})
    assert _state(client, inquiry) == before
