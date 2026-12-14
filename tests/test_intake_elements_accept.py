import json
from hashlib import sha256
from uuid import UUID

from sqlalchemy import select

from bulat.cutting.model import rules_to_json
from bulat.db.models import Inquiry, JournalEntry
from bulat.demo.kmd_package import demo_rules
from bulat.intake.pdf_tables import PdfRead, RawTable
from bulat.intake.recognize import build_intake
from test_inquiries import TONNAGE, state, update
from test_inquiry_intake import inquiry, set_mark_counts, upload_project
from test_inquiry_intake_accept import _accept, _reference_parts
from test_inquiry_intake_model import PAGE, PLATE, act, page_payload, row
from test_inquiry_metal import RULES, expect, upload as upload_parts


def _project(client, path, name):
    expect(upload_project(client, path, name), 201)
    return state(client, f"{path}/intake")


def _edit(client, path, intake, op, status=200):
    return expect(client.post(f"{path}/intake/edits", json={"revision": intake["revision"], "ops": [op]}), status)


def _ready_km(client, path):
    intake = _project(client, path, "km-elements.pdf")
    return _edit(client, path, intake, {"op": "exclude", "row": "t1r8", "excluded": True})


def accept_km(client, path) -> dict:
    return expect(_accept(client, path, _ready_km(client, path)))


def _stored_elements(session, path):
    return session.scalar(select(Inquiry.elements).where(Inquiry.id == UUID(path.rsplit("/", 1)[1])))


def test_km_accept_writes_elements_and_drops_parts_and_plan(client, session, inquiry, monkeypatch):
    monkeypatch.setattr("bulat.services.inquiry_metal.cutting_budget", lambda: 0)
    expect(client.put(RULES, json=rules_to_json(demo_rules())))
    expect(upload_parts(client, inquiry))
    expect(client.post(f"{inquiry}/cutting-plan"))
    before = state(client, inquiry)
    assert before["metal"]["parts"] > 0 and before["metal"]["plan"] is not None

    assert accept_km(client, inquiry) == {"parts": 0, "elements": 7}
    after = state(client, inquiry)
    assert after["metal"]["parts"] == 0 and after["metal"]["plan"] is None
    assert after["inquiry"]["revision"] == before["inquiry"]["revision"] + 1
    assert "elements" not in after["inquiry"]
    elements = _stored_elements(session, inquiry)
    assert len(elements) == 7
    assert elements[0] == {
        "mark": "К1", "profile": "Гн.□150×6", "steel": "С245", "total_kg": "515",
        "source": {"table": "t1", "row": "t1r1", "page": 1},
    }
    assert session.scalar(select(JournalEntry.actor).where(
        JournalEntry.entity == "inquiries", JournalEntry.entity_id == after["inquiry"]["id"],
        JournalEntry.action == "inquiry.intake.accept",
    )) == "human:test"
    accepted = state(client, f"{inquiry}/intake")
    assert accepted["status"] == "accepted"
    assert accepted["result"][0] == {"position": 1, "rows": ["t1r1"], "pages": [1]}


def test_row_r_blocks_until_weight_entered(client, session, inquiry):
    intake = _project(client, inquiry, "km-elements.pdf")
    assert intake["can_accept"] is False
    assert [(f["code"], f["row"]) for f in intake["flags"] if f["blocking"]] == [("weight_missing", "t1r8")]
    ready = _edit(client, inquiry, intake, {"op": "set_fields", "row": "t1r8", "fields": {"total": "500"}})
    assert ready["can_accept"] is True
    assert expect(_accept(client, inquiry, ready)) == {"parts": 0, "elements": 8}
    last = _stored_elements(session, inquiry)[-1]
    assert (last["mark"], last["total_kg"]) == ("Р", "500")


def test_spec_accept_clears_elements(client, session, inquiry):
    assert accept_km(client, inquiry)["elements"] == 7
    intake = _project(client, inquiry, "two-marks.pdf")
    ready = set_mark_counts(client, inquiry, intake, 2, 3)
    assert expect(_accept(client, inquiry, ready)) == {"parts": 3, "elements": 0}
    assert _stored_elements(session, inquiry) == []


def test_xlsx_parts_clear_elements(client, session, inquiry):
    assert accept_km(client, inquiry)["elements"] == 7
    previous = state(client, inquiry)["inquiry"]["revision"]
    assert expect(upload_parts(client, inquiry))["parts"] > 0
    assert _stored_elements(session, inquiry) == []
    assert state(client, inquiry)["inquiry"]["revision"] == previous + 1


def test_unknown_table_mapped_as_elements_by_owner(client, inquiry):
    intake = _project(client, inquiry, "unknown-headers.pdf")
    fields = {"op": "set_fields", "row": "t1r1", "fields": {"length": "100"}}
    assert _edit(client, inquiry, intake, fields, 422)["detail"]["reason"] == "not_spec"
    mapping = {"mark": 0, "profile": 1, "steel": 3}
    op = {"op": "map_columns", "kind": "elements", "table": "t1", "remember": False, "mapping": mapping}
    assert _edit(client, inquiry, intake, op, 422)["detail"]["reason"] == "bad_mapping"
    ready = _edit(client, inquiry, intake, {**op, "mapping": {**mapping, "total": 7}})
    assert ready["tables"][0]["kind"] == "elements"
    assert _edit(client, inquiry, ready, fields, 422)["detail"]["reason"] == "unknown_field"
    mark = {"op": "set_mark", "table": "t1", "mark": "К1", "mark_count": 1}
    assert _edit(client, inquiry, ready, mark, 422)["detail"]["reason"] == "not_spec"


def test_scan_remapped_to_elements_requires_confirmation(client, agent_client, inquiry):
    intake = _project(client, inquiry, "scan-spec.pdf")
    payload = page_payload(inquiry, intake, tables=[{"mark": "Ф7", "units_ok": False, "rows": [row(PLATE)]}])
    expect(act(agent_client(), PAGE, payload))
    intake = state(client, f"{inquiry}/intake")
    intake = _edit(client, inquiry, intake, {"op": "exclude", "table": "t1", "excluded": True})
    intake = _edit(client, inquiry, intake, {
        "op": "map_columns", "kind": "elements", "table": "t2",
        "mapping": {"mark": 0, "total": 7}, "remember": False,
    })
    assert {(f["code"], f["row"]) for f in intake["flags"] if f["blocking"]} == {
        ("vision_row", "t2r1"), ("unit_suspect", None),
    }
    assert not intake["can_accept"]
    assert expect(_accept(client, inquiry, intake), 409)["error"] == "intake_blocked"
    ready = _edit(client, inquiry, intake, {"op": "confirm", "row": "t2r1"})
    assert ready["can_accept"]
    assert expect(_accept(client, inquiry, ready)) == {"parts": 0, "elements": 1}


def test_remember_elements_preserves_spec_unit_weight(client, inquiry):
    intake = _project(client, inquiry, "two-marks.pdf")
    original = intake["tables"][0]
    assert original["rows"][1]["fields"]["weight"] == "9.99"
    edited = _edit(client, inquiry, intake, {
        "op": "map_columns", "table": "t1", "kind": "elements", "remember": True,
        "mapping": {"mark": 0, "total": 6, "weight": 7},
    })
    assert edited["tables"][0]["kind"] == "elements"
    expect(upload_project(client, inquiry, "two-marks.pdf", replace=True, revision=edited["revision"]), 201)
    reloaded = state(client, f"{inquiry}/intake")["tables"][0]
    assert reloaded["kind"] == "spec"
    assert reloaded["mapping"] == original["mapping"]
    assert reloaded["rows"][1]["fields"]["weight"] == "9.99"


def test_remember_spec_preserves_element_mapping(client, inquiry):
    intake = _project(client, inquiry, "two-marks.pdf")
    # «Поз.» встречается и в ведомости КМ, где эта колонка не содержит массы.
    mapping = {**intake["tables"][0]["mapping"], "position": 6, "weight": 0}
    edited = _edit(client, inquiry, intake, {
        "op": "map_columns", "table": "t1", "kind": "spec", "remember": True, "mapping": mapping,
    })
    expect(upload_project(client, inquiry, "km-elements.pdf", replace=True, revision=edited["revision"]), 201)
    table, = state(client, f"{inquiry}/intake")["tables"]
    assert table["kind"] == "elements"
    assert table["mapping"] == {"mark": 0, "profile": 3, "steel": 4, "total": 5}


def test_remember_elements_reuses_unknown_headers(client, inquiry):
    intake = _project(client, inquiry, "unknown-headers.pdf")
    mapping = {"mark": 0, "total": 7}
    edited = _edit(client, inquiry, intake, {
        "op": "map_columns", "table": "t1", "kind": "elements", "remember": True, "mapping": mapping,
    })
    expect(upload_project(client, inquiry, "unknown-headers.pdf", replace=True, revision=edited["revision"]), 201)
    table = state(client, f"{inquiry}/intake")["tables"][0]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == ("elements", "shop", mapping)


def test_remember_elements_distinguishes_weight_unit_suffix(client, inquiry, monkeypatch):
    header = ("Марка элемента", "Вес", "Вес кг")
    read = PdfRead(1, (), (RawTable(1, "", (header, ("Ф8", "45", "90"))),))
    monkeypatch.setattr(
        "bulat.services.inquiry_intake.read_pdf_guarded",
        lambda content, *, shop_headers, **kwargs: build_intake(read, shop_headers),
    )
    intake = _project(client, inquiry, "unknown-headers.pdf")
    mapping = {"mark": 0, "weight": 1, "total": 2}
    edited = _edit(client, inquiry, intake, {
        "op": "map_columns", "table": "t1", "kind": "elements", "remember": True, "mapping": mapping,
    })
    assert edited["remember_skipped"] == []
    expect(upload_project(client, inquiry, "unknown-headers.pdf", replace=True, revision=edited["revision"]), 201)
    table, = state(client, f"{inquiry}/intake")["tables"]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == ("elements", "shop", mapping)


def test_unmapped_total_in_tonnes_blocks_accept(client, inquiry, monkeypatch):
    header = ("Марка элемента", "Количество", "Вес элемента", "Общий вес [т]")
    read = PdfRead(1, (), (RawTable(1, "", (header, ("Л9", "2", "7", "14"))),))
    monkeypatch.setattr(
        "bulat.services.inquiry_intake.read_pdf_guarded",
        lambda content, *, shop_headers, **kwargs: build_intake(read, shop_headers),
    )
    intake = _project(client, inquiry, "unknown-headers.pdf")
    edited = _edit(client, inquiry, intake, {
        "op": "map_columns", "kind": "elements", "table": "t1", "remember": False,
        "mapping": {"mark": 0, "quantity": 1, "weight": 2},
    })
    assert [f["code"] for f in edited["flags"] if f["blocking"]] == ["unit_suspect"]
    assert edited["can_accept"] is False
    assert expect(_accept(client, inquiry, edited), 409)["error"] == "intake_blocked"


def test_remembered_header_journal_distinguishes_kinds(client, session, inquiry):
    intake = _project(client, inquiry, "unknown-headers.pdf")
    assert intake["tables"][0]["header"][1] == "Сортамент"
    spec = {"position": 0, "profile": 1, "steel": 3, "length": 4, "quantity": 5, "total": 7}
    elements = {"mark": 0, "profile": 1, "total": 7}
    for kind, mapping in (("spec", spec), ("elements", elements), ("elements", {"mark": 0, "steel": 1, "total": 7})):
        intake = _edit(client, inquiry, intake, {
            "op": "map_columns", "table": "t1", "kind": kind, "remember": True, "mapping": mapping,
        })

    header_sha = sha256("сортамент".encode("utf-8")).hexdigest()[:16]
    entries = session.scalars(select(JournalEntry).order_by(JournalEntry.id)).all()
    for entry in entries:
        record = {column.key: getattr(entry, column.key) for column in JournalEntry.__table__.columns}
        assert "сортамент" not in json.dumps(record, ensure_ascii=False, default=str).casefold()
    spec_insert, elements_insert, elements_update = [
        entry for entry in entries if entry.entity == "intake_headers" and entry.after["header_sha"] == header_sha
    ]
    assert spec_insert.entity_id == header_sha
    assert elements_insert.entity_id == elements_update.entity_id != spec_insert.entity_id
    assert spec_insert.before is None and elements_insert.before is None
    assert spec_insert.after == {"kind": "spec", "field": "profile", "header_sha": header_sha}
    assert elements_insert.after == elements_update.before == {"kind": "elements", "field": "profile", "header_sha": header_sha}
    assert elements_update.after == {"kind": "elements", "field": "steel", "header_sha": header_sha}


def test_accept_elements_refused_on_unknown_position_mark(client, session, inquiry):
    expect(_reference_parts(client, inquiry))
    position = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["Ф1"]}
    expect(update(client, inquiry, positions=[position]))
    parts = state(client, f"{inquiry}/parts")
    ready = _ready_km(client, inquiry)
    assert ready["can_accept"] is True
    before = state(client, f"{inquiry}/intake")
    assert before["status"] == "open"
    error = expect(_accept(client, inquiry, ready), 422)
    assert error["detail"] == {"field": "marks", "reason": "unknown_mark", "position": 1, "line": None}
    assert state(client, f"{inquiry}/intake") == before
    assert state(client, f"{inquiry}/parts") == parts
    assert _stored_elements(session, inquiry) == []


def test_mixed_kinds_refuses_accept(client, inquiry):
    intake = _project(client, inquiry, "two-marks.pdf")
    marked = set_mark_counts(client, inquiry, intake, 2, 3)
    mixed = _edit(client, inquiry, marked, {
        "op": "map_columns", "table": "t2", "kind": "elements", "remember": False,
        "mapping": {"mark": 0, "profile": 1, "steel": 3, "total": 7},
    })
    assert [flag["code"] for flag in mixed["flags"] if flag["blocking"]] == ["mixed_kinds"]
    assert mixed["can_accept"] is False
    assert expect(_accept(client, inquiry, mixed), 409) == {"error": "intake_blocked", "detail": {"blocking": 1}}
