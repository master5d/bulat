import json
from datetime import UTC, date, datetime
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.api.schemas import InquiryUpdate
from bulat.cutting.model import PartLine
from bulat.db.models import Inquiry, JournalEntry, Operation, OperationRate
from bulat.domain import InquiryStatus, UserRole
from bulat.errors import InquiryInvalid
from bulat.journal import acting
from bulat.quoting import MetalInput, MetalMode, price_inquiry, quote_to_json
from bulat.quoting.model import InquiryInput, OperationMode, other_lines_from_json, positions_from_json
from bulat.services.inquiries import create_inquiry, update_inquiry
from bulat.services.inquiry_metal import replace_inquiry_parts
from bulat.services.quote_refs import references_on, set_load_factor_default
from factories import SYS, make_section, make_shop


PATH = "/api/v1/inquiries"
CREATE = {
    "number": "DEMO-1", "inquiry_date": "2026-03-15",
    "client_name": "Демо-клиент", "title": "Опора",
}
UPDATE = {**CREATE, "load_factor": "1.0375", "urgency_factor": 1, "positions": [], "other_lines": []}
TONNAGE = {
    "method": "tonnage", "title": "Опора", "product_type": "Опоры",
    "class_name": "Класс А", "mass_t": "2.500", "mass_source": "manual",
}


def create(client, **values):
    response = client.post(PATH, json={**CREATE, **values})
    assert response.status_code == 201, response.text
    return f"{PATH}/{response.json()['id']}"


def update(client, path, **values):
    if "revision" not in values:
        values["revision"] = state(client, path)["inquiry"]["revision"]
    return client.put(path, json={**UPDATE, **values})


def state(client, path):
    response = client.get(path)
    assert response.status_code == 200, response.text
    return response.json()


def tariff(client, valid_from, price):
    response = client.post("/api/v1/settings/tariffs", json={
        "product_type": TONNAGE["product_type"], "class_name": TONNAGE["class_name"],
        "valid_from": valid_from, "price_per_t": price,
    })
    assert response.status_code == 201, response.text


@pytest.fixture
def shop(session):
    return make_shop(session)


def test_create_defaults_and_empty_quote(client, session, shop):
    set_load_factor_default(session, SYS, Decimal("1.0375"))
    result = state(client, create(client))
    assert Decimal(result["inquiry"]["load_factor"]) == Decimal("1.0375")
    assert Decimal(result["inquiry"]["urgency_factor"]) == 1
    assert result["positions"] == result["other_lines"] == []
    assert result["marks"] == []
    quote = result["quote"]
    assert quote["total_min"] == quote["total_max"] == "0.00"
    assert quote["complete"] is True


def test_put_with_current_revision_bumps_it(client, shop):
    path = create(client)
    assert state(client, path)["inquiry"]["revision"] == 1
    response = client.put(path, json={**UPDATE, "revision": 1, "title": "Новая опора"})
    assert response.status_code == 200, response.text
    assert response.json()["revision"] == 2
    assert client.get(PATH).json()[0]["revision"] == 2


@pytest.mark.parametrize("changes", [{"positions": [TONNAGE]}, {"load_factor": "100.0000"}])
def test_put_with_stale_revision_is_rejected(client, session, shop, changes):
    path = create(client)
    first = client.put(path, json={**UPDATE, "revision": 1, "title": "Первая правка"})
    assert first.status_code == 200, first.text
    before = state(client, path)
    entries = session.scalars(select(JournalEntry.id).where(JournalEntry.action == "inquiry.update")).all()
    second = client.put(path, json={**UPDATE, "revision": 1, **changes})
    assert (second.status_code, second.json()) == (409, {"error": "inquiry_stale", "detail": {"revision": 2}})
    assert before["inquiry"]["title"] == "Первая правка"
    assert state(client, path) == before
    assert session.scalars(select(JournalEntry.id).where(JournalEntry.action == "inquiry.update")).all() == entries


def test_put_without_revision_is_invalid(client, shop):
    path = create(client)
    response = client.put(path, json=UPDATE)
    assert (response.status_code, response.json()) == (422, {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": "revision", "reason": "required"},
    })


def test_unchanged_put_keeps_revision(client, shop):
    path = create(client)
    body = {**UPDATE, "revision": 1, "title": "Новая опора"}
    first = client.put(path, json=body)
    assert first.status_code == 200, first.text
    repeat = client.put(path, json={**body, "revision": 2})
    assert repeat.status_code == 200, repeat.text
    assert repeat.json()["revision"] == first.json()["revision"] == 2


def test_card_carries_position_facts(client, shop):
    path = create(client)
    assert state(client, path)["position_facts"] == []
    response = update(client, path, positions=[TONNAGE])
    assert response.status_code == 200, response.text
    assert state(client, path)["position_facts"] == [
        {"index": 1, "mass_t": "2.500", "marks": None, "pieces": None, "pieces_per_t": None,
         "mark_mass_min_t": None, "mark_mass_max_t": None},
    ]


def test_card_lists_masses_and_piece_counts_for_all_marks(client, session, shop):
    path = create(client)
    inquiry_id = UUID(path.rsplit("/", 1)[1])
    replace_inquiry_parts(session, SYS, inquiry_id, [
        PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 8_400, 3, Decimal("173.80"),
                 (("ОП2", 2), ("ОП1", 1))),
        PartLine(2, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 5_950, 2, Decimal("123.11"),
                 (("ОП1", 2),)),
    ])
    session.commit()
    position = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["ОП1"]}
    response = update(client, path, positions=[position])
    assert response.status_code == 200, response.text

    card = state(client, path)
    assert card["marks"] == [
        {"mark": "ОП1", "mass_t": "0.420", "pieces": 3},
        {"mark": "ОП2", "mass_t": "0.348", "pieces": 2},
    ]
    assert card["unassigned_marks"] == [{"mark": "ОП2", "mass_t": "0.348"}]


def test_create_records_the_creator_as_editor(client_as, session, shop):
    reviewer = client_as(UserRole.TECHNOLOGIST, login="creator-tech")
    path = create(reviewer)
    result = state(reviewer, path)
    assert result["review"]["last_edited_by"] == "human:creator-tech"
    entry = session.scalar(select(JournalEntry).where(
        JournalEntry.action == "inquiry.create", JournalEntry.entity_id == result["inquiry"]["id"],
    ))
    assert entry.after["last_edited_by"] == entry.actor == "human:creator-tech"


@pytest.mark.parametrize("field", ["title", "client_name", "note", "number"])
def test_create_header_rejects_lone_surrogate(client, session, shop, field):
    payload = {**CREATE, field: "Демо\ud800"}
    response = client.post(PATH, content=json.dumps(payload), headers={"Content-Type": "application/json"})
    assert response.status_code == 422, response.text
    assert response.json() == {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": field, "reason": "invalid_text"},
    }
    assert session.scalars(select(Inquiry)).all() == []


def test_create_service_rejects_lone_surrogate(session, shop):
    with pytest.raises(InquiryInvalid) as error:
        create_inquiry(
            session, SYS, number=CREATE["number"], inquiry_date=date.fromisoformat(CREATE["inquiry_date"]),
            client_name=CREATE["client_name"], title="Демо\ud800",
        )
    assert error.value.detail == {"position": None, "line": None, "field": "title", "reason": "invalid_text"}
    assert session.scalars(select(Inquiry)).all() == []


def test_closed_inquiry_rejects_update_before_resolving_marks(client, shop):
    path = create(client)
    assert client.post(f"{path}/close", json={"outcome": "client_declined", "reason": "Демо"}).status_code == 200
    before = state(client, path)
    response = update(client, path, positions=[
        {**TONNAGE, "mass_t": None, "mass_source": "parts", "marks": ["Демо-марка"]},
    ])
    assert (response.status_code, response.json()) == (409, {"error": "inquiry_closed"})
    assert state(client, path) == before


@pytest.mark.parametrize("field", ["number", "client_name", "title"])
@pytest.mark.parametrize("value", ["", "   "])
def test_empty_headers_rejected_without_writes(client, session, shop, field, value):
    session.commit()  # Откат неверного запроса не должен удалять настройки тестового цеха.
    expected = {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": field, "reason": "empty"},
    }
    response = client.post(PATH, json={**CREATE, field: value})
    assert (response.status_code, response.json()) == (422, expected)
    assert session.scalars(select(Inquiry)).all() == []

    path = create(client)
    before = state(client, path)
    response = update(client, path, **{field: value})
    assert (response.status_code, response.json()) == (422, expected)
    assert state(client, path) == before


def test_headers_are_stripped_before_storage(client, session, shop):
    names = {"number": "DEMO-2", "client_name": "Демо цех", "title": "Демо опора"}
    path = create(client, **{field: f"  {value}  " for field, value in names.items()})
    assert {field: state(client, path)["inquiry"][field] for field in names} == names

    updated = {"number": "DEMO-3", "client_name": "Демо цех Б", "title": "Опора Б"}
    response = update(client, path, **{field: f"  {value}  " for field, value in updated.items()})
    assert response.status_code == 200, response.text
    row = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]), populate_existing=True)
    assert {field: getattr(row, field) for field in updated} == updated


def test_padded_class_finds_tariff(client, shop):
    from test_inquiry_metal import expect, put_metal

    tariff(client, "2026-03-01", "320")
    path = create(client)
    response = update(client, path, positions=[{**TONNAGE, "class_name": "Класс А "}])
    assert response.status_code == 200, response.text
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="0"))
    result = state(client, path)
    assert result["positions"][0]["class_name"] == "Класс А"
    assert result["quote"]["complete"] is True
    assert result["quote"]["total_min"] == "830.00"


def test_update_mixed_positions(client, session, shop):
    from test_inquiry_metal import expect, put_metal

    tariff(client, "2026-03-01", "320")
    operation = client.post("/api/v1/settings/operations", json={"name": "Гибка", "mode": "per_piece"})
    assert operation.status_code == 201, operation.text
    operation_id = operation.json()["id"]
    rate = client.post(f"/api/v1/settings/operations/{operation_id}/rates", json={
        "valid_from": "2026-03-02", "hour_price": "180", "default_minutes": "4",
    })
    assert rate.status_code == 201, rate.text
    positions = [TONNAGE, {
        "method": "operations", "title": "Пластина", "quantity": 5,
        "lines": [{"operation_id": operation_id, "program_minutes": "1.5", "program_origin": "expert"}],
    }]
    other_lines = [{"kind": "logistics", "note": "Упаковка", "amount": "12.25"}]
    path = create(client, note="Черновая заметка")
    response = update(client, path, positions=positions, other_lines=other_lines, title="Новая опора")
    assert response.status_code == 200, response.text
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="1000.00"))
    result = state(client, path)
    day = date.fromisoformat(CREATE["inquiry_date"])
    metal = MetalInput(MetalMode.SHOP, "no_splice", Decimal(0), None, 0, Decimal(0), None, None,
                       has_parts=False, manual_amount=Decimal("1000.00"))
    expected = InquiryInput(day, Decimal("1.0375"), Decimal(1),
                            positions_from_json(positions), other_lines_from_json(other_lines), metal=metal)
    assert result["quote"] == quote_to_json(price_inquiry(expected, references_on(session, day)))
    assert result["inquiry"]["title"] == "Новая опора"
    assert result["inquiry"]["note"] is None
    assert str(operation_id) in result["references"]["operations"]


@pytest.mark.parametrize("bad_mass", ["-1", "NaN", "Infinity"])
def test_invalid_second_position_keeps_previous_state(client, session, shop, bad_mass):
    path = create(client)
    assert update(client, path, positions=[TONNAGE]).status_code == 200
    before = state(client, path)
    result = update(client, path, title="Другая опора", positions=[TONNAGE, {**TONNAGE, "mass_t": bad_mass}])
    assert result.status_code == 422, result.text
    assert result.json()["error"] == "inquiry_invalid"
    assert result.json()["detail"]["position"] == 2
    session.expire_all()
    record = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]))
    assert record.positions == before["positions"]
    assert record.title == before["inquiry"]["title"]
    assert state(client, path) == before


def test_nul_in_second_position_keeps_previous_state(client, session, shop):
    path = create(client)
    assert update(client, path, positions=[TONNAGE]).status_code == 200
    before = state(client, path)

    response = update(client, path, positions=[TONNAGE, {**TONNAGE, "title": "Опора\x00"}])
    assert response.status_code == 422, response.text
    assert response.json() == {
        "error": "inquiry_invalid",
        "detail": {"position": 2, "line": None, "field": "title", "reason": "control_character"},
    }
    session.expire_all()
    record = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]))
    assert record.positions == before["positions"]
    assert state(client, path) == before

    assert update(client, path, positions=[{**TONNAGE, "title": "Новая опора"}]).status_code == 200
    assert state(client, path)["positions"][0]["title"] == "Новая опора"


def test_put_keeps_multiline_note(client, session, shop):
    path = create(client)
    note = "Доставка\nУпаковка\r\n\tПоддоны"
    other_lines = [{"kind": "logistics", "amount": "1.20", "note": note}]
    body = {**UPDATE, "revision": 1, "other_lines": other_lines, "note": note}
    response = client.put(path, json=body)
    assert response.status_code == 200, response.text
    assert state(client, path)["other_lines"] == other_lines

    reply_due = "2026-03-20"
    response = client.put(path, json={**body, "revision": response.json()["revision"], "reply_due": reply_due})
    assert response.status_code == 200, response.text
    session.expire_all()
    card = state(client, path)
    assert card["inquiry"]["reply_due"] == reply_due
    assert card["inquiry"]["revision"] == 3
    assert card["inquiry"]["note"] == note
    assert card["other_lines"] == other_lines
    row, = state(client, PATH)
    assert row["total_max"] == card["quote"]["total_max"] == "1.20"


@pytest.mark.parametrize(
    ("positions", "other_lines", "detail"),
    [
        (
            [{**TONNAGE, "title": "Я" * 256}],
            [],
            {"position": 1, "line": None, "field": "title", "reason": "too_long"},
        ),
        (
            [],
            [{"kind": "logistics", "amount": "1.20", "note": "Доставка\x1b"}],
            {"position": None, "line": 1, "field": "note", "reason": "control_character"},
        ),
    ],
    ids=["title-too-long", "note-control-character"],
)
def test_reads_validate_stored_text(client, session, shop, positions, other_lines, detail):
    path = create(client)
    with acting(session, SYS, action="inquiry.update"):
        record = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]))
        record.positions = positions
        record.other_lines = other_lines
        session.flush()
    session.commit()

    for route in (path, PATH):
        response = client.get(route)
        assert response.status_code == 422, response.text
        assert response.json() == {"error": "inquiry_invalid", "detail": detail}


def test_missing_alt_tariff_is_reported(client, shop):
    tariff(client, "2026-03-01", "320")
    path = create(client)
    assert update(client, path, positions=[{**TONNAGE, "alt_class_name": "Класс Б"}]).status_code == 200

    quote = state(client, path)["quote"]
    line, = quote["positions"][0]["lines"]
    assert line["missing"] == "no_tariff"
    assert line["amount_min"] == line["amount_max"] == "0.00"
    assert quote["complete"] is False
    row, = state(client, PATH)
    assert row["id"] == path.rsplit("/", 1)[1]
    assert row["complete"] is False


def test_references_and_fingerprint_follow_inquiry_date(client, shop):
    from test_inquiry_metal import expect, put_metal

    path = create(client)
    tariff(client, "2026-03-01", "320")
    assert update(client, path, positions=[TONNAGE]).status_code == 200
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="0"))
    initial = state(client, path)
    assert initial["quote"]["complete"] is True
    tariff(client, "2026-03-16", "990")
    assert state(client, path)["fingerprint"] == initial["fingerprint"]
    tariff(client, "2026-03-15", "360")
    repriced = state(client, path)
    assert repriced["fingerprint"] != initial["fingerprint"]
    assert repriced["quote"]["total_min"] == "933.75"
    assert update(client, path, inquiry_date="2026-02-28", positions=[TONNAGE]).status_code == 200
    quote = state(client, path)["quote"]
    assert quote["complete"] is False
    assert quote["positions"][0]["lines"][0]["missing"] == "no_tariff"


def mark_confirmed(client, session, path, action="inquiry.update"):
    """Переводит заявку в confirmed напрямую в базе; снимок — её текущее состояние."""
    snapshot = state(client, path)
    with acting(session, SYS, action=action):
        inquiry = session.get(Inquiry, UUID(path.rsplit("/", 1)[1]))
        inquiry.status = InquiryStatus.CONFIRMED
        inquiry.confirmed_by = "human:test-reviewer"
        inquiry.confirmed_at = datetime.now(UTC)
        inquiry.confirmed_fingerprint = snapshot["fingerprint"]
        inquiry.snapshot = snapshot
        session.flush()
    session.commit()


def test_confirmed_inquiry_cannot_be_updated(client, session, shop):
    path = create(client)
    mark_confirmed(client, session, path)
    response = update(client, path)
    assert response.status_code == 409
    assert response.json() == {"error": "inquiry_not_draft"}


def test_office_routes_and_journal(client_as, session, shop):
    staff = client_as(UserRole.STAFF, login="inquiry-staff")
    master = client_as(UserRole.MASTER, login="inquiry-master", section=make_section(session))
    path = create(staff)
    edit = update(staff, path, title="Опора испытательная")
    assert edit.status_code == 200
    assert edit.json()["last_edited_by"] == "human:inquiry-staff"
    assert staff.get(path).status_code == 200
    assert staff.get(PATH).status_code == 200
    for response in (
        master.post(PATH, json=CREATE), master.get(PATH), master.get(path),
        update(master, path, revision=edit.json()["revision"]),
    ):
        assert response.status_code == 403
        assert response.json() == {"error": "role_forbidden"}
    entries = session.scalars(select(JournalEntry).where(
        JournalEntry.action.in_(["inquiry.create", "inquiry.update"]),
    )).all()
    assert {(entry.action, entry.actor) for entry in entries} == {
        ("inquiry.create", "human:inquiry-staff"), ("inquiry.update", "human:inquiry-staff"),
    }


def test_list_sorted_with_live_totals(client, shop):
    create(client, inquiry_date="2026-01-01")
    newer = create(client, number="DEMO-2")
    assert update(client, newer, number="DEMO-2", positions=[TONNAGE]).status_code == 200
    response = client.get(PATH)
    assert response.status_code == 200
    rows = response.json()
    assert [(row["number"], row["total_min"], row["total_max"], row["complete"]) for row in rows] == [
        ("DEMO-2", "0.00", "0.00", False),
        ("DEMO-1", "0.00", "0.00", True),
    ]
    tariff(client, "2026-03-01", "320")
    repriced = client.get(PATH).json()[0]
    assert (repriced["total_min"], repriced["total_max"], repriced["complete"]) == ("830.00", "830.00", False)
    response = client.put(f"{newer}/metal", json={
        "mode": "shop", "variant": "no_splice", "revision": repriced["revision"], "manual_amount": "1000.00",
    })
    assert response.status_code == 200, response.text
    priced = state(client, PATH)[0]
    assert (priced["total_min"], priced["total_max"], priced["complete"]) == ("1830.00", "1830.00", True)
    assert priced["metal_manual_amount"] == "1000.00"


def test_list_shows_draft_without_previous_submission_after_reopen(client, shop):
    from test_inquiry_metal import expect, put_metal

    tariff(client, "2026-03-01", "320")
    path = create(client)
    assert update(client, path, positions=[TONNAGE]).status_code == 200
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="0"))
    response = client.post(f"{path}/submit")
    assert response.status_code == 200, response.text
    checked = state(client, path)
    response = client.post(f"{path}/confirm", json={"fingerprint": checked["fingerprint"]})
    assert response.status_code == 200, response.text
    [confirmed] = state(client, PATH)
    assert confirmed["status"] == "confirmed"
    assert confirmed["submitted_by"] == "human:test"
    assert confirmed["submitted_at"] == checked["review"]["submitted_at"] is not None

    response = client.post(f"{path}/reopen")
    assert response.status_code == 200, response.text
    [reopened] = state(client, PATH)
    assert reopened["id"] == confirmed["id"]
    assert reopened["status"] == "draft"
    assert reopened["submitted_by"] is reopened["submitted_at"] is reopened["review_note"] is None


def test_list_survives_max_total(client, session, shop):
    with acting(session, SYS, action="operation.create"):
        operation = Operation(name="Гибка", mode=OperationMode.PER_PIECE, position=1)
        session.add(operation)
        session.flush()
    with acting(session, SYS, action="operation_rate.add"):
        session.add(OperationRate(
            operation_id=operation.id, valid_from=date(2026, 3, 1),
            hour_price=Decimal("9999999999.99"), default_minutes=Decimal("100000"),
        ))
        session.flush()
    session.commit()
    line = {
        "operation_id": str(operation.id), "program_minutes": "100000", "program_origin": "program",
        "setup_minutes": "100000", "setup_origin": "program",
    }
    position = {
        "method": "operations", "title": "Пластина", "quantity": 100000,
        "lines": [line] * 200, "fixture_amount": "999999999.99",
    }
    path = create(client)
    response = update(client, path, positions=[position] * 200, load_factor="99.9999", urgency_factor="99.9999")
    assert response.status_code == 200, response.text

    quote = state(client, path)["quote"]
    assert quote["complete"] is True
    assert len(Decimal(quote["total_max"]).as_tuple().digits) > 28
    row, = state(client, PATH)
    assert row["id"] == path.rsplit("/", 1)[1]
    for field in ("total_min", "total_max", "complete"):
        assert row[field] == quote[field]


@pytest.mark.parametrize("field", ["load_factor", "urgency_factor"])
@pytest.mark.parametrize("bad_literal", ['1.0375', '"NaN"', '"Infinity"', '"100.0000"', '"99.99991"'])
def test_invalid_factor_literals_rejected_before_write(client, shop, field, bad_literal):
    path = create(client)
    before = state(client, path)
    body = json.dumps({**UPDATE, "revision": 1, "title": "Новая опора", field: "__FACTOR__"})
    body = body.replace('"__FACTOR__"', bad_literal)
    response = client.put(path, content=body, headers={"Content-Type": "application/json"})
    assert response.status_code == 422, response.text
    assert state(client, path) == before


@pytest.mark.parametrize(("changes", "position", "field", "reason"), [
    ({"title": "О" * 256}, None, "title", "too_long"),
    ({"urgency_factor": "100.0000"}, None, "urgency_factor", "too_large"),
    ({"load_factor": 1.25}, None, "load_factor", "decimal_as_string_required"),
    ({"positions": [{**TONNAGE, "mass_t": "-1"}]}, 1, "mass_t", "out_of_range"),
])
def test_one_error_shape(client, shop, changes, position, field, reason):
    path = create(client)
    before = state(client, path)
    response = update(client, path, **changes)
    assert (response.status_code, response.json()) == (422, {
        "error": "inquiry_invalid",
        "detail": {"position": position, "line": None, "field": field, "reason": reason},
    })
    assert state(client, path) == before


def test_inquiry_update_schema_leaves_content_to_core():
    data = InquiryUpdate.model_validate({**UPDATE, "revision": 1, "title": "   ", "load_factor": "100.0000"})
    assert data.title == "   "
    assert data.load_factor == Decimal("100.0000")


def test_accepts_exact_factor_and_string_limits(client, shop):
    path = create(client, number="D" * 32, client_name="К" * 255, title="О" * 255)
    response = update(client, path, load_factor="99.999900", urgency_factor="0.000100",
                      number="D" * 32, client_name="К" * 255, title="О" * 255)
    assert response.status_code == 200, response.text
    result = state(client, path)["inquiry"]
    assert Decimal(result["load_factor"]) == Decimal("99.9999")
    assert Decimal(result["urgency_factor"]) == Decimal("0.0001")


@pytest.mark.parametrize(("field", "length"), [("number", 33), ("client_name", 256), ("title", 256)])
def test_rejects_overlong_header(client, shop, field, length):
    path = create(client)
    before = state(client, path)
    assert client.post(PATH, json={**CREATE, field: "Д" * length}).status_code == 422
    assert update(client, path, **{field: "Д" * length}).status_code == 422
    assert state(client, path) == before


@pytest.mark.parametrize(("field", "value"), [
    ("load_factor", Decimal("100.0000")),
    ("urgency_factor", Decimal("0.00001")),
    ("load_factor", Decimal("NaN")),
    ("urgency_factor", Decimal("Infinity")),
    ("number", "Д" * 33),
])
def test_update_service_validates_header_and_factors(client, session, shop, field, value):
    path = create(client)
    before = state(client, path)
    data = InquiryUpdate.model_construct(**{
        **UPDATE, "revision": before["inquiry"]["revision"], "inquiry_date": date.fromisoformat(CREATE["inquiry_date"]),
        "load_factor": Decimal("1"), "urgency_factor": Decimal("1"), field: value,
    })
    with pytest.raises(InquiryInvalid) as error:
        update_inquiry(session, SYS, UUID(before["inquiry"]["id"]), data)
    assert error.value.detail["field"] == field
    assert state(client, path) == before


def test_create_service_checks_length_before_db():
    with pytest.raises(InquiryInvalid) as error:
        create_inquiry(None, SYS, **{
            **CREATE, "inquiry_date": date.fromisoformat(CREATE["inquiry_date"]), "title": "О" * 256,
        })
    assert error.value.detail["field"] == "title"


def test_unknown_operation_has_position_and_line_without_writing(client, shop):
    path = create(client)
    assert update(client, path, positions=[TONNAGE]).status_code == 200
    before = state(client, path)
    operations = {
        "method": "operations", "title": "Пластина", "quantity": 5,
        "lines": [{"operation_id": str(UUID(int=42)), "program_minutes": "1.5", "program_origin": "expert"}],
    }
    response = update(client, path, positions=[TONNAGE, operations])
    assert response.status_code == 422
    assert response.json() == {
        "error": "inquiry_invalid",
        "detail": {"position": 2, "line": 1, "field": "operation_id", "reason": "unknown_operation"},
    }
    assert state(client, path) == before


def test_duplicate_number_and_missing_links(client, shop):
    path = create(client)
    other = create(client, number="DEMO-2")
    for response in (client.post(PATH, json=CREATE), update(client, other)):
        assert response.status_code == 409
        assert response.json() == {"error": "duplicate_inquiry_number"}
    missing = str(UUID(int=42))
    for field in ("counterparty_id", "legal_entity_id"):
        for response in (client.post(PATH, json={**CREATE, "number": "DEMO-3", field: missing}),
                         update(client, path, **{field: missing})):
            assert response.status_code == 404
            assert response.json() == {"error": "not_found"}
