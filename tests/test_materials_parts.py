from decimal import Decimal as D
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook
import pytest
from sqlalchemy import select

from bulat.cutting.model import PartLine
from bulat.db.models import JournalEntry, OrderPart
from bulat.domain import OrderStatus, UserRole
from bulat.errors import EmptyParts, OrderClosed
from bulat.imports.parts_table import parse_parts_table
from bulat.demo.kmd_package import FILES, build_package, part_rows
from bulat.services.materials import order_parts, replace_order_parts
from bulat.services.orders import set_order_status
from factories import SYS, make_order, make_section


def _body(response):
    return response.status_code, response.json()


def _make_parts_xlsx(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append([
        "Позиция",
        "Профиль",
        "ГОСТ профиля",
        "Марка стали",
        "Длина, мм",
        "Кол-во",
        "Масса детали, кг",
        "Масса всех, кг",
        "Отправочные марки",
    ])
    for row in rows:
        sheet.append(row)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()


def test_import_and_read_demo_parts_matches_part_rows(client, session):
    order = make_order(session)
    demo_xlsx = build_package()[FILES["parts"]]

    response = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": (FILES["parts"], demo_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert response.status_code == 200
    assert response.json() == {"parts": 17}

    listed = client.get(f"/api/v1/orders/{order.id}/parts")
    assert listed.status_code == 200
    items = listed.json()
    expected = part_rows()
    assert len(items) == len(expected) == 17

    for item, row in zip(items, expected):
        assert item["position"] == row.position
        assert item["profile"] == row.profile
        assert item["standard"] == row.gost
        assert item["steel"] == row.steel
        assert item["length_mm"] == row.length_mm
        assert item["quantity"] == row.quantity
        assert isinstance(item["weight_kg"], str)
        assert D(item["weight_kg"]) == row.weight_kg
        assert [tuple(m) for m in item["marks"]] == list(row.marks)

    db_parts = order_parts(session, order.id)
    assert len(db_parts) == 17
    for part, row in zip(db_parts, expected):
        assert part == PartLine(
            position=row.position,
            profile=row.profile,
            standard=row.gost,
            steel=row.steel,
            length_mm=row.length_mm,
            quantity=row.quantity,
            weight_kg=row.weight_kg,
            marks=row.marks,
        )

    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.parts.replace")).all()
    assert len(entries) == 17
    assert all(
        entry.actor == "human:test"
        and entry.action == "order.parts.replace"
        and entry.entity == "order_parts"
        and entry.before is None
        and entry.after["order_id"] == str(order.id)
        for entry in entries
    )
    by_pos = sorted(entries, key=lambda entry: entry.after["position"])
    assert [entry.after["position"] for entry in by_pos] == [row.position for row in expected]
    assert [entry.after["quantity"] for entry in by_pos] == [row.quantity for row in expected]


def test_reimport_replaces_existing_parts(client, session):
    order = make_order(session)
    demo_xlsx = build_package()[FILES["parts"]]
    first = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": (FILES["parts"], demo_xlsx, "application/octet-stream")},
    )
    assert first.status_code == 200
    assert first.json() == {"parts": 17}

    replacement = _make_parts_xlsx([
        [2, "I30Б1", "ГОСТ Р 57837-2017", "С355", 6000, 3, 197.4, 592.2, "К1 (3)"],
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 4500, 2, 82.8, 165.6, "П1 (2)"],
    ])
    second = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("parts.xlsx", replacement, "application/octet-stream")},
    )
    assert second.status_code == 200
    assert second.json() == {"parts": 2}

    listed = client.get(f"/api/v1/orders/{order.id}/parts").json()
    assert [item["position"] for item in listed] == [1, 2]
    assert [item["profile"] for item in listed] == ["Швеллер 20П", "I30Б1"]
    assert len(session.scalars(select(OrderPart).where(OrderPart.order_id == order.id)).all()) == 2


def test_invalid_row_returns_422_and_preserves_existing_parts(client, session):
    order = make_order(session)
    initial = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
    ])
    assert client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("parts.xlsx", initial, "application/octet-stream")},
    ).status_code == 200
    session.commit()

    bad_xlsx = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
        [2, "I30Б1", "ГОСТ Р 57837-2017", "С355", -100, 1, 50.0, 50.0, "К1 (1)"],
    ])
    rejected = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("bad.xlsx", bad_xlsx, "application/octet-stream")},
    )
    assert rejected.status_code == 422
    assert rejected.json() == {
        "error": "parts_import_error",
        "detail": {"rows": [{"row": 3, "code": "bad_length"}]},
    }
    remaining = client.get(f"/api/v1/orders/{order.id}/parts").json()
    assert len(remaining) == 1
    assert remaining[0]["profile"] == "Швеллер 20П"


def test_empty_parts_returns_422_and_preserves_existing(client, session):
    order = make_order(session)
    initial = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
    ])
    assert client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("parts.xlsx", initial, "application/octet-stream")},
    ).status_code == 200
    session.commit()

    empty_xlsx = _make_parts_xlsx([])
    rejected = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("empty.xlsx", empty_xlsx, "application/octet-stream")},
    )
    assert (rejected.status_code, rejected.json()) == (422, {"error": "parts_empty"})
    assert len(order_parts(session, order.id)) == 1

    with pytest.raises(EmptyParts):
        replace_order_parts(session, SYS, order.id, [])


def test_parts_import_over_5mb_returns_413(client, session):
    order = make_order(session)
    session.commit()
    response = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("big.xlsx", b"\0" * (5 * 1024 * 1024 + 1), "application/octet-stream")},
    )
    assert (response.status_code, response.json()) == (
        413,
        {"error": "file_too_large", "detail": {"max_bytes": 5 * 1024 * 1024}},
    )
    assert session.scalars(select(OrderPart).where(OrderPart.order_id == order.id)).all() == []


def test_closed_order_rejects_parts_import(client, session):
    order = make_order(session, active=True)
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()

    valid_xlsx = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
    ])
    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/parts-import",
            files={"file": ("parts.xlsx", valid_xlsx, "application/octet-stream")},
        )
    ) == (422, {"error": "order_closed"})

    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/parts-import",
            files={"file": ("bad.txt", b"not an xlsx", "text/plain")},
        )
    ) == (422, {"error": "order_closed"})

    with pytest.raises(OrderClosed):
        replace_order_parts(
            session,
            SYS,
            order.id,
            [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.0"), (("П1", 2),))],
        )


def test_parts_permissions_and_not_found(client, client_as, agent_client, anon_client, session):
    section = make_section(session)
    order = make_order(session)
    session.commit()

    staff = client_as(UserRole.STAFF, login="staff-parts")
    master = client_as(UserRole.MASTER, login="master-parts", section=section)
    agent = agent_client("parts-bot")

    valid_xlsx = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, 92.0, 184.0, "П1 (2)"],
    ])
    upload = {"file": ("parts.xlsx", valid_xlsx, "application/octet-stream")}

    assert anon_client.post(f"/api/v1/orders/{order.id}/parts-import", files=upload).status_code == 401
    assert anon_client.get(f"/api/v1/orders/{order.id}/parts").status_code == 401

    assert _body(agent.post(f"/api/v1/orders/{order.id}/parts-import", files=upload)) == (403, {"error": "humans_only"})
    assert _body(agent.get(f"/api/v1/orders/{order.id}/parts")) == (403, {"error": "humans_only"})

    assert _body(master.post(f"/api/v1/orders/{order.id}/parts-import", files=upload)) == (403, {"error": "role_forbidden"})
    assert _body(master.get(f"/api/v1/orders/{order.id}/parts")) == (403, {"error": "role_forbidden"})

    assert staff.post(f"/api/v1/orders/{order.id}/parts-import", files=upload).status_code == 200
    assert len(staff.get(f"/api/v1/orders/{order.id}/parts").json()) == 1

    missing_id = uuid4()
    assert _body(client.post(f"/api/v1/orders/{missing_id}/parts-import", files=upload)) == (404, {"error": "not_found"})
    assert _body(client.get(f"/api/v1/orders/{missing_id}/parts")) == (404, {"error": "not_found"})


def test_parts_template_is_open_and_parses_cleanly(anon_client, client, session):
    response = anon_client.get("/api/v1/templates/parts.xlsx")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert response.headers["content-disposition"] == 'attachment; filename="parts.xlsx"'

    parsed = parse_parts_table(response.content, "parts.xlsx")
    assert len(parsed) == 1
    assert parsed[0].weight_kg == part_rows()[0].weight_kg

    order = make_order(session)
    uploaded = client.post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": ("parts.xlsx", response.content, "application/octet-stream")},
    )
    assert _body(uploaded) == (200, {"parts": 1})

    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.parts.replace")).one()
    assert entry.actor == "human:test"
    assert entry.action == "order.parts.replace"
    assert entry.entity == "order_parts"
    assert entry.after["order_id"] == str(order.id)
    assert entry.after["quantity"] == parsed[0].quantity
