"""Тесты учёта материала по заказу: модель, миграция, сервис, API, конкурентность, роли и журнал (план 51)."""

import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, contextmanager
from datetime import date, datetime, timezone
from decimal import Decimal as D
from pathlib import Path
from threading import Barrier, Event, Lock
from uuid import UUID, uuid4
from zoneinfo import ZoneInfo

import pytest
from alembic import command
from alembic.config import Config
from psycopg.types.datetime import TimestamptzBinaryLoader, TimestamptzLoader
from sqlalchemy import create_engine, event, func, inspect, select, text
from sqlalchemy.exc import IntegrityError

from bulat.db.models import Inquiry, JournalEntry, Order, OrderMaterialLine, OrderMaterialMovement
from bulat.db.session import BulatSession
from bulat.domain import InquiryOutcome, InquiryStatus, MaterialSource, MaterialUnit, MetalMode, MovementKind, OrderStatus, UserRole
from bulat.errors import (
    BulatError,
    MaterialLineHasMovements,
    MaterialQtyInvalid,
    MaterialReturnExceedsOnHand,
    MaterialUnitLocked,
    MaterialUseExceedsOnHand,
    OrderClosed,
)
from bulat.journal import Actor, acting
from bulat.services import material_ledger as service
from bulat.services.inquiries import create_inquiry
from bulat.services.orders import set_order_status
from factories import SYS, make_order, make_section, make_shop


def _ledger_order(session, number="ML-1", *, active=True):
    make_shop(session)
    return make_order(session, number=number, active=active)


def _journal_actions(session, action):
    session.expire_all()
    return session.scalars(
        select(JournalEntry).where(JournalEntry.action == action).order_by(JournalEntry.id.asc())
    ).all()


def test_totals_computed_from_movements_and_missing_formula(session):
    order = _ledger_order(session, "ML-TOTALS")
    line_short = service.add_line(
        session, SYS, order.id, material_name="Лист 10 Ст3сп", unit=MaterialUnit.KG, need=D("110.000"),
    )
    line_covered = service.add_line(
        session, SYS, order.id, material_name="Швеллер 12П", unit=MaterialUnit.M, need=D("80.000"),
    )
    for line in (line_short, line_covered):
        service.record_movement(session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("100"), moved_on=date(2026, 12, 1))
        service.record_movement(session, SYS, line.id, kind=MovementKind.USE, qty=D("40"), moved_on=date(2026, 12, 2))
        service.record_movement(session, SYS, line.id, kind=MovementKind.RETURN, qty=D("10"), moved_on=date(2026, 12, 3))

    short_totals = service.line_totals(session, line_short.id)
    assert short_totals == service.LineTotals(
        issued=D("100.000"),
        used=D("40.000"),
        returned=D("10.000"),
        on_hand=D("50.000"),
        missing=D("20.000"),
    )
    covered_totals = service.line_totals(session, line_covered.id)
    assert covered_totals.on_hand == D("50.000")
    assert covered_totals.missing == D("0.000")

    rows = service.order_material(session, order.id)
    assert [(row_line.position, row_totals) for row_line, row_totals, _ in rows] == [
        (1, short_totals),
        (2, covered_totals),
    ]
    assert [m.kind for m in rows[0][2]] == [MovementKind.ISSUE, MovementKind.USE, MovementKind.RETURN]


def test_use_and_return_limits_exact_and_exceeding(client, session):
    order = _ledger_order(session, "ML-LIMIT")
    session.commit()

    created = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Труба 60x40", "unit": "m", "need": "20.000"},
    )
    assert created.status_code == 201, created.text
    line_id = created.json()["id"]

    assert client.post(
        f"/api/v1/material-lines/{line_id}/issue",
        json={"qty": "10.000", "moved_on": "2026-12-01"},
    ).status_code == 201

    over_use = client.post(
        f"/api/v1/material-lines/{line_id}/use",
        json={"qty": "10.001", "moved_on": "2026-12-02"},
    )
    assert (over_use.status_code, over_use.json()) == (
        409,
        {"error": "material_use_exceeds_on_hand", "detail": {"on_hand": "10.000", "requested": "10.001"}},
    )

    exact_use = client.post(
        f"/api/v1/material-lines/{line_id}/use",
        json={"qty": "10.000", "moved_on": "2026-12-02"},
    )
    assert exact_use.status_code == 201, exact_use.text

    # Выдадим ещё 6.000 для проверки возврата.
    assert client.post(
        f"/api/v1/material-lines/{line_id}/issue",
        json={"qty": "6.000", "moved_on": "2026-12-03"},
    ).status_code == 201

    over_ret = client.post(
        f"/api/v1/material-lines/{line_id}/return",
        json={"qty": "6.001", "moved_on": "2026-12-04"},
    )
    assert (over_ret.status_code, over_ret.json()) == (
        409,
        {"error": "material_return_exceeds_on_hand", "detail": {"on_hand": "6.000", "requested": "6.001"}},
    )

    exact_ret = client.post(
        f"/api/v1/material-lines/{line_id}/return",
        json={"qty": "6.000", "moved_on": "2026-12-04"},
    )
    assert exact_ret.status_code == 201, exact_ret.text
    assert client.get(f"/api/v1/orders/{order.id}/material").json()["lines"][0]["on_hand"] == "0.000"


def test_qty_precision_and_bounds(client, session):
    order = _ledger_order(session, "ML-QTY")
    line = service.add_line(
        session, SYS, order.id, material_name="Полоса 50x5", unit=MaterialUnit.KG, need=D("0"),
    )
    session.commit()

    for bad_qty in ("0", "-1", "-0.001", "0.0001", "1.2345", "100000000000"):
        resp = client.post(
            f"/api/v1/material-lines/{line.id}/issue",
            json={"qty": bad_qty, "moved_on": "2026-12-05"},
        )
        assert (resp.status_code, resp.json()["error"]) == (422, "material_qty_invalid"), (bad_qty, resp.json())

        with pytest.raises(MaterialQtyInvalid):
            service.record_movement(
                session, SYS, line.id, kind=MovementKind.ISSUE, qty=D(bad_qty), moved_on=date(2026, 12, 5),
            )

    for bad_need in ("-0.001", "1.2345", "100000000000"):
        resp = client.post(
            f"/api/v1/orders/{order.id}/material-lines",
            json={"material_name": "Плохая потребность", "unit": "kg", "need": bad_need},
        )
        assert (resp.status_code, resp.json()["error"]) == (422, "material_qty_invalid"), (bad_need, resp.json())

    min_resp = client.post(
        f"/api/v1/material-lines/{line.id}/issue",
        json={"qty": "0.001", "moved_on": "2026-12-05"},
    )
    assert min_resp.status_code == 201, min_resp.text
    assert min_resp.json()["qty"] == "0.001"

    max_line = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Большая строка", "unit": "kg", "need": "99999999999.999"},
    )
    assert max_line.status_code == 201, max_line.text
    assert max_line.json()["need"] == "99999999999.999"

    max_issue = client.post(
        f"/api/v1/material-lines/{max_line.json()['id']}/issue",
        json={"qty": "99999999999.999", "moved_on": "2026-12-05"},
    )
    assert max_issue.status_code == 201, max_issue.text
    assert max_issue.json()["qty"] == "99999999999.999"


def test_kg_and_m_lines_kept_separate_with_no_summary_field(client, session):
    order = _ledger_order(session, "ML-UNITS")
    kg_line = service.add_line(session, SYS, order.id, material_name="Лист 8", unit=MaterialUnit.KG, need=D("50"))
    m_line = service.add_line(session, SYS, order.id, material_name="Уголок 50x5", unit=MaterialUnit.M, need=D("30"))
    service.record_movement(session, SYS, kg_line.id, kind=MovementKind.ISSUE, qty=D("20"), moved_on=date(2026, 12, 2))
    service.record_movement(session, SYS, m_line.id, kind=MovementKind.ISSUE, qty=D("12"), moved_on=date(2026, 12, 1))
    session.commit()

    resp = client.get(f"/api/v1/orders/{order.id}/material")
    assert resp.status_code == 200, resp.text
    body = resp.json()
    assert set(body) == {"order_id", "lines"}
    assert body["order_id"] == str(order.id)
    assert [(row["position"], row["unit"], row["issued"], row["missing"]) for row in body["lines"]] == [
        (1, "kg", "20.000", "30.000"),
        (2, "m", "12.000", "18.000"),
    ]


def test_remove_line_and_unit_lock_rules(client, session):
    order = _ledger_order(session, "ML-LOCK")
    session.commit()

    first = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Балка 20Б1", "unit": "m", "need": "18.5", "note": "Исходная"},
    )
    assert first.status_code == 201, first.text
    first_id = first.json()["id"]

    # Без движений единица меняется и строка удаляется.
    patched_unit = client.patch(f"/api/v1/material-lines/{first_id}", json={"unit": "kg", "need": "250.000"})
    assert patched_unit.status_code == 200, patched_unit.text
    assert patched_unit.json()["unit"] == "kg"
    assert patched_unit.json()["note"] == "Исходная"

    assert client.delete(f"/api/v1/material-lines/{first_id}").status_code == 204
    assert client.get(f"/api/v1/orders/{order.id}/material-lines").json() == []

    second = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Швеллер 16П", "unit": "m", "need": "12", "note": "Нарезать"},
    ).json()
    second_id = second["id"]
    assert client.post(
        f"/api/v1/material-lines/{second_id}/issue",
        json={"qty": "5", "moved_on": "2026-12-06"},
    ).status_code == 201

    locked = client.patch(f"/api/v1/material-lines/{second_id}", json={"unit": "kg"})
    assert (locked.status_code, locked.json()) == (409, {"error": "material_unit_locked"})

    # Правка других полей (и повтор прежней единицы) проходит; note: null очищает примечание.
    ok_patch = client.patch(
        f"/api/v1/material-lines/{second_id}",
        json={"unit": "m", "need": "14", "note": None, "source": "client"},
    )
    assert ok_patch.status_code == 200, ok_patch.text
    assert ok_patch.json()["need"] == "14.000"
    assert ok_patch.json()["note"] is None
    assert ok_patch.json()["source"] == "client"

    delete_locked = client.delete(f"/api/v1/material-lines/{second_id}")
    assert (delete_locked.status_code, delete_locked.json()) == (409, {"error": "material_line_has_movements"})


def test_closed_order_blocks_mutations_except_return_and_allow_closed(client, session):
    order = _ledger_order(session, "ML-CLOSED")
    line_with_stock = service.add_line(
        session, SYS, order.id, material_name="Лист 6", unit=MaterialUnit.KG, need=D("50"),
    )
    empty_line = service.add_line(
        session, SYS, order.id, material_name="Круг 20", unit=MaterialUnit.M, need=D("10"),
    )
    service.record_movement(session, SYS, line_with_stock.id, kind=MovementKind.ISSUE, qty=D("20"), moved_on=date(2026, 12, 1))
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()

    # Через API allow_closed недоступен.
    forbidden_param = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Лист 8", "unit": "kg", "need": "1", "allow_closed": True},
    )
    assert forbidden_param.status_code == 422
    assert forbidden_param.json()["error"] == "invalid_request"

    for resp in (
        client.post(f"/api/v1/orders/{order.id}/material-lines", json={"material_name": "Лист 8", "unit": "kg", "need": "1"}),
        client.patch(f"/api/v1/material-lines/{line_with_stock.id}", json={"need": "60"}),
        client.delete(f"/api/v1/material-lines/{empty_line.id}"),
        client.post(f"/api/v1/material-lines/{line_with_stock.id}/issue", json={"qty": "5", "moved_on": "2026-12-02"}),
        client.post(f"/api/v1/material-lines/{line_with_stock.id}/use", json={"qty": "5", "moved_on": "2026-12-02"}),
    ):
        assert (resp.status_code, resp.json()) == (422, {"error": "order_closed"})

    # Возврат по закрытому заказу проходит.
    ret = client.post(
        f"/api/v1/material-lines/{line_with_stock.id}/return",
        json={"qty": "5", "moved_on": "2026-12-02", "note": "Остаток после сдачи"},
    )
    assert ret.status_code == 201, ret.text
    assert service.line_totals(session, line_with_stock.id).on_hand == D("15.000")

    # В сервисе allow_closed=True пропускает все операции для импорта плана 52.
    added = service.add_line(
        session, SYS, order.id, material_name="Полоса 40x4", unit=MaterialUnit.M, need=D("5"), allow_closed=True,
    )
    service.update_line(session, SYS, added.id, {"need": D("6")}, allow_closed=True)
    service.record_movement(
        session, SYS, added.id, kind=MovementKind.ISSUE, qty=D("6"), moved_on=date(2026, 12, 3), allow_closed=True,
    )
    service.record_movement(
        session, SYS, added.id, kind=MovementKind.USE, qty=D("4"), moved_on=date(2026, 12, 3), allow_closed=True,
    )
    assert service.line_totals(session, added.id).on_hand == D("2.000")
    service.remove_line(session, SYS, empty_line.id, allow_closed=True)


def test_default_source_from_inquiry_and_explicit_override(client, session):
    direct = _ledger_order(session, "ML-SRC-DIRECT")
    cust_order = _ledger_order(session, "ML-SRC-CUST")
    shop_order = _ledger_order(session, "ML-SRC-SHOP")

    inq_cust = create_inquiry(
        session, SYS, number="INQ-ML-C", inquiry_date=date(2026, 12, 1), client_name="Демо", title="Опора",
    )
    inq_shop = create_inquiry(
        session, SYS, number="INQ-ML-S", inquiry_date=date(2026, 12, 1), client_name="Демо", title="Ферма",
    )
    with acting(session, SYS, action="test"):
        inq_cust.metal_mode = MetalMode.CUSTOMER
        inq_cust.snapshot = {"quote": {}}
        inq_cust.outcome = InquiryOutcome.ORDER
        inq_cust.outcome_at = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        inq_cust.order_id = cust_order.id

        inq_shop.metal_mode = MetalMode.SHOP
        inq_shop.snapshot = {"quote": {}}
        inq_shop.outcome = InquiryOutcome.ORDER
        inq_shop.outcome_at = datetime(2026, 12, 1, 12, tzinfo=timezone.utc)
        inq_shop.order_id = shop_order.id
        session.flush()
    session.commit()

    assert service.default_source(session, direct.id) is MaterialSource.STOCK
    assert service.default_source(session, cust_order.id) is MaterialSource.CLIENT
    assert service.default_source(session, shop_order.id) is MaterialSource.STOCK

    cust_default = client.post(
        f"/api/v1/orders/{cust_order.id}/material-lines",
        json={"material_name": "Лист заказчика", "unit": "kg", "need": "100"},
    )
    assert cust_default.status_code == 201 and cust_default.json()["source"] == "client"

    cust_override = client.post(
        f"/api/v1/orders/{cust_order.id}/material-lines",
        json={"material_name": "Электроды", "unit": "kg", "need": "5", "source": "stock"},
    )
    assert cust_override.status_code == 201 and cust_override.json()["source"] == "stock"

    shop_override = client.post(
        f"/api/v1/orders/{shop_order.id}/material-lines",
        json={"material_name": "Фланец заказчика", "unit": "kg", "need": "20", "source": "client"},
    )
    assert shop_override.status_code == 201 and shop_override.json()["source"] == "client"


def test_http_flow_and_movements_are_immutable(client, session):
    order = _ledger_order(session, "ML-HTTP")
    session.commit()

    created = client.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Труба 100x100", "unit": "m", "need": "30.500", "note": "Стойки"},
    )
    assert created.status_code == 201, created.text
    line = created.json()
    assert set(line) == {"id", "order_id", "position", "material_name", "unit", "source", "need", "note"}
    assert line["position"] == 1
    assert line["need"] == "30.500"

    lines_only = client.get(f"/api/v1/orders/{order.id}/material-lines")
    assert lines_only.status_code == 200
    assert lines_only.json() == [line]

    issued = client.post(
        f"/api/v1/material-lines/{line['id']}/issue",
        json={"qty": "25.000", "moved_on": "2026-12-02", "note": "Со склада"},
    )
    assert issued.status_code == 201, issued.text
    used = client.post(
        f"/api/v1/material-lines/{line['id']}/use",
        json={"qty": "15.250", "moved_on": "2026-12-03"},
    )
    assert used.status_code == 201, used.text
    returned = client.post(
        f"/api/v1/material-lines/{line['id']}/return",
        json={"qty": "2.750", "moved_on": "2026-12-04", "note": "Обрезки"},
    )
    assert returned.status_code == 201, returned.text

    # Движения не правятся и не удаляются по HTTP.
    mov_id = issued.json()["id"]
    for resp in (
        client.patch(f"/api/v1/material-movements/{mov_id}", json={"qty": "10"}),
        client.delete(f"/api/v1/material-movements/{mov_id}"),
        client.patch(f"/api/v1/material-lines/{line['id']}/movements/{mov_id}", json={"qty": "10"}),
        client.delete(f"/api/v1/material-lines/{line['id']}/movements/{mov_id}"),
    ):
        assert resp.status_code in {404, 405}

    card = client.get(f"/api/v1/orders/{order.id}/material")
    assert card.status_code == 200, card.text
    data = card.json()
    assert data["order_id"] == str(order.id)
    assert len(data["lines"]) == 1
    row = data["lines"][0]
    assert set(row) == {
        "id", "order_id", "position", "material_name", "unit", "source", "need", "note",
        "issued", "used", "returned", "on_hand", "missing", "movements",
    }
    assert (row["issued"], row["used"], row["returned"], row["on_hand"], row["missing"]) == (
        "25.000", "15.250", "2.750", "7.000", "8.250",
    )
    assert [m["id"] for m in row["movements"]] == [issued.json()["id"], used.json()["id"], returned.json()["id"]]
    assert set(row["movements"][0]) == {"id", "line_id", "kind", "qty", "moved_on", "note", "created_at"}


def test_concurrent_use_prevents_negative_on_hand(pg_server):
    pg_server.psql("CREATE DATABASE bulat_material_ledger_race;")
    url = pg_server.get_uri("bulat_material_ledger_race").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url, connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=20000"})
    try:
        with BulatSession(engine) as setup:
            make_shop(setup)
            order = make_order(setup, number="ML-RACE", active=True)
            line = service.add_line(
                setup, SYS, order.id, material_name="Балка 25Б1", unit=MaterialUnit.KG, need=D("10.000"),
            )
            service.record_movement(
                setup, SYS, line.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=date(2026, 12, 1),
            )
            line_id = line.id
            setup.commit()

        start = Barrier(2)

        def consume(n):
            with BulatSession(engine) as concurrent:
                start.wait(timeout=10)
                try:
                    service.record_movement(
                        concurrent,
                        Actor("human", f"race-{n}"),
                        line_id,
                        kind=MovementKind.USE,
                        qty=D("6.000"),
                        moved_on=date(2026, 12, 2),
                    )
                    concurrent.commit()
                    return "ok"
                except BulatError as exc:
                    concurrent.rollback()
                    return exc.code

        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(pool.map(consume, (1, 2)))
        assert sorted(results) == ["material_use_exceeds_on_hand", "ok"]

        with BulatSession(engine) as check:
            totals = service.line_totals(check, line_id)
            assert totals.used == D("6.000")
            assert totals.on_hand == D("4.000")
    finally:
        engine.dispose()


def test_roles_and_journal_entries(client_as, agent_client, session):
    order = _ledger_order(session, "ML-ROLES")
    section = make_section(session, "Участок МЛ")
    session.commit()

    staff = client_as(UserRole.STAFF, login="ml-staff")
    tech = client_as(UserRole.TECHNOLOGIST, login="ml-tech")
    master = client_as(UserRole.MASTER, login="ml-master", section=section)
    agent = agent_client("ml-agent")

    line_staff = staff.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Лист 12", "unit": "kg", "need": "100"},
    )
    assert line_staff.status_code == 201, line_staff.text
    line_id = line_staff.json()["id"]

    line_tech = tech.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Труба 40x40", "unit": "m", "need": "20"},
    )
    assert line_tech.status_code == 201, line_tech.text

    assert master.get(f"/api/v1/orders/{order.id}/material").status_code == 403
    assert master.get(f"/api/v1/orders/{order.id}/material-lines").status_code == 403
    assert (
        master.post(
            f"/api/v1/orders/{order.id}/material-lines",
            json={"material_name": "Запрещено", "unit": "kg", "need": "1"},
        ).status_code
        == 403
    )
    assert (
        master.post(f"/api/v1/material-lines/{line_id}/issue", json={"qty": "1", "moved_on": "2026-12-01"}).status_code
        == 403
    )

    assert agent.get(f"/api/v1/orders/{order.id}/material").status_code == 403
    assert (
        agent.post(
            f"/api/v1/orders/{order.id}/material-lines",
            json={"material_name": "Агент", "unit": "kg", "need": "1"},
        ).status_code
        == 403
    )

    assert staff.post(
        f"/api/v1/material-lines/{line_id}/issue",
        json={"qty": "10", "moved_on": "2026-12-01"},
    ).status_code == 201
    assert tech.post(
        f"/api/v1/material-lines/{line_id}/use",
        json={"qty": "4", "moved_on": "2026-12-02"},
    ).status_code == 201
    assert staff.post(
        f"/api/v1/material-lines/{line_id}/return",
        json={"qty": "1", "moved_on": "2026-12-03"},
    ).status_code == 201

    assert [e.actor for e in _journal_actions(session, "material_line.add")] == ["human:ml-staff", "human:ml-tech"]
    assert [e.actor for e in _journal_actions(session, "material.issue")] == ["human:ml-staff"]
    assert [e.actor for e in _journal_actions(session, "material.use")] == ["human:ml-tech"]
    assert [e.actor for e in _journal_actions(session, "material.return")] == ["human:ml-staff"]


def test_migration_0021_roundtrip_and_constraints(pg_server, session):
    order = _ledger_order(session, "ML-CONSTR")

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, SYS):
                session.add(row)
                session.flush()

    rejected(
        OrderMaterialLine(
            order_id=order.id,
            position=1,
            material_name="Отрицательный",
            unit=MaterialUnit.KG,
            source=MaterialSource.STOCK,
            need=D("-0.001"),
        )
    )
    with acting(session, SYS):
        line = OrderMaterialLine(
            order_id=order.id,
            position=1,
            material_name="Норма",
            unit=MaterialUnit.KG,
            source=MaterialSource.STOCK,
            need=D("10.000"),
        )
        session.add(line)
        session.flush()

    rejected(
        OrderMaterialLine(
            order_id=order.id,
            position=1,
            material_name="Дубль позиции",
            unit=MaterialUnit.KG,
            source=MaterialSource.STOCK,
            need=D("5.000"),
        )
    )
    rejected(
        OrderMaterialMovement(
            line_id=line.id,
            kind=MovementKind.ISSUE,
            qty=D("0"),
            moved_on=date(2026, 12, 1),
        )
    )

    for bad_sql, params in (
        (
            "INSERT INTO order_material_lines (id, order_id, position, material_name, unit, source, need) "
            "VALUES (:id, :order_id, 2, 'Плохой', 't', 'stock', 1)",
            {"id": uuid4(), "order_id": order.id},
        ),
        (
            "INSERT INTO order_material_lines (id, order_id, position, material_name, unit, source, need) "
            "VALUES (:id, :order_id, 2, 'Плохой', 'kg', 'vendor', 1)",
            {"id": uuid4(), "order_id": order.id},
        ),
        (
            "INSERT INTO order_material_movements (id, line_id, kind, qty, moved_on) "
            "VALUES (:id, :line_id, 'adjust', 1, '2026-12-01')",
            {"id": uuid4(), "line_id": line.id},
        ),
    ):
        with pytest.raises(IntegrityError):
            with session.begin_nested():
                session.execute(text(bad_sql), params)

    # Проверка roundtrip миграции 0023 на чистой базе.
    pg_server.psql("CREATE DATABASE bulat_mig23;")
    url = pg_server.get_uri("bulat_mig23").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    try:
        command.upgrade(config, "0022")
        with engine.begin() as conn:
            assert not {"order_material_lines", "order_material_movements"} & set(inspect(conn).get_table_names())
            le_id, cp_id, ord_id = uuid4(), uuid4(), uuid4()
            conn.execute(text("INSERT INTO legal_entities (id, name, vat_mode) VALUES (:id, 'ООО Демо', 'vat')"), {"id": le_id})
            conn.execute(text("INSERT INTO counterparties (id, name) VALUES (:id, 'Клиент Демо')"), {"id": cp_id})
            conn.execute(
                text(
                    "INSERT INTO orders (id, number, legal_entity_id, counterparty_id, title, price_net, vat_rate, status, estimate_date) "
                    "VALUES (:id, 'M21', :le, :cp, 'Каркас', 1000.00, 0.20, 'draft', '2026-12-01')"
                ),
                {"id": ord_id, "le": le_id, "cp": cp_id},
            )

        command.upgrade(config, "0023")
        with engine.connect() as conn:
            insp = inspect(conn)
            assert {"order_material_lines", "order_material_movements"} <= set(insp.get_table_names())
            assert "ix_order_material_movements_line_id_moved_on_created_at" in {
                idx["name"] for idx in insp.get_indexes("order_material_movements")
            }

        command.downgrade(config, "0022")
        with engine.connect() as conn:
            insp = inspect(conn)
            assert not {"order_material_lines", "order_material_movements"} & set(insp.get_table_names())
            assert conn.execute(text("SELECT number FROM orders")).scalar_one() == "M21"

        command.upgrade(config, "0023")
        with engine.connect() as conn:
            assert {"order_material_lines", "order_material_movements"} <= set(inspect(conn).get_table_names())
    finally:
        engine.dispose()


@contextmanager
def _isolated_engine(pg_server, db_name: str):
    pg_server.psql(f"CREATE DATABASE {db_name};")
    url = pg_server.get_uri(db_name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url, connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=20000"})
    try:
        yield engine
    finally:
        engine.dispose()


def _fold_movements(need: D, movements) -> service.LineTotals:
    issued = sum((m.qty for m in movements if m.kind is MovementKind.ISSUE), D("0.000")).quantize(D("0.001"))
    used = sum((m.qty for m in movements if m.kind is MovementKind.USE), D("0.000")).quantize(D("0.001"))
    returned = sum((m.qty for m in movements if m.kind is MovementKind.RETURN), D("0.000")).quantize(D("0.001"))
    on_hand = (issued - used - returned).quantize(D("0.001"))
    missing = max(D("0.000"), (need - issued + returned).quantize(D("0.001")))
    return service.LineTotals(issued=issued, used=used, returned=returned, on_hand=on_hand, missing=missing)


def _count_text_occurrences(value, target: str) -> int:
    if value == target:
        return 1
    if isinstance(value, (list, tuple)):
        return sum(_count_text_occurrences(item, target) for item in value)
    if isinstance(value, dict):
        return sum(_count_text_occurrences(item, target) for item in value.values())
    return 0


def _expected_movement_ids(*movements):
    # Equal registration timestamps are ordered by UUID, including on coarse system clocks.
    def sort_key(movement):
        return movement.moved_on, movement.created_at.astimezone(timezone.utc), movement.id

    return [m.id for m in sorted(movements, key=sort_key)]


def test_order_material_single_snapshot_and_empty_lines(client, session, pg_server):
    order = _ledger_order(session, "ML-SNAPSHOT")
    kg_note = "Примечание строки кг: сталь 09Г2С, партия А-17"
    empty_note = "Примечание пустой строки м"
    m_note = "Примечание строки м: хлысты по 12 м"
    mov_note = "Примечание движения: резка в цех 1"
    mov_note_2 = "Примечание второго движения: раскрой листа"
    m_mov_note = "Примечание движения швеллера: выдача на участок"
    kg_line = service.add_line(
        session, SYS, order.id, material_name="Лист 10", unit=MaterialUnit.KG, need=D("120.500"), note=kg_note,
    )
    empty_m_line = service.add_line(
        session, SYS, order.id, material_name="Полоса 40x4", unit=MaterialUnit.M, need=D("30.000"), note=empty_note,
    )
    m_line = service.add_line(
        session, SYS, order.id, material_name="Швеллер 16П", unit=MaterialUnit.M, need=D("40.000"), note=m_note,
    )
    kg_m1 = service.record_movement(
        session, SYS, kg_line.id, kind=MovementKind.ISSUE, qty=D("80.000"), moved_on=date(2026, 12, 1), note=mov_note,
    )
    kg_m2 = service.record_movement(
        session, SYS, kg_line.id, kind=MovementKind.USE, qty=D("25.125"), moved_on=date(2026, 12, 2), note=mov_note_2,
    )
    kg_m3 = service.record_movement(session, SYS, kg_line.id, kind=MovementKind.ISSUE, qty=D("20.000"), moved_on=date(2026, 12, 2))
    kg_m4 = service.record_movement(session, SYS, kg_line.id, kind=MovementKind.RETURN, qty=D("4.500"), moved_on=date(2026, 12, 3))
    kg_m5 = service.record_movement(session, SYS, kg_line.id, kind=MovementKind.USE, qty=D("10.375"), moved_on=date(2026, 12, 3))
    m_m1 = service.record_movement(
        session, SYS, m_line.id, kind=MovementKind.ISSUE, qty=D("50.000"), moved_on=date(2026, 12, 1), note=m_mov_note,
    )
    m_m2 = service.record_movement(session, SYS, m_line.id, kind=MovementKind.USE, qty=D("12.000"), moved_on=date(2026, 12, 2))
    m_m3 = service.record_movement(session, SYS, m_line.id, kind=MovementKind.RETURN, qty=D("5.000"), moved_on=date(2026, 12, 3))
    session.commit()

    ledger_queries: list[tuple[str, object]] = []

    def capture(_conn, _cursor, statement, parameters, *_args):
        if "order_material_lines" in statement or "order_material_movements" in statement:
            ledger_queries.append((statement, parameters))

    conn = session.connection()
    event.listen(conn, "before_cursor_execute", capture)
    try:
        rows = service.order_material(session, order.id)
    finally:
        event.remove(conn, "before_cursor_execute", capture)

    assert len(ledger_queries) == 1, ledger_queries
    all_raw_rows = []
    with conn.connection.cursor() as raw_cur:
        for stmt, params in ledger_queries:
            upper_stmt = stmt.upper()
            assert "SUM(" not in upper_stmt
            assert "GROUP BY" not in upper_stmt
            assert "IN (" not in upper_stmt
            param_values = list(params.values()) if isinstance(params, dict) else list(params)
            assert param_values == [order.id], params
            raw_cur.execute(stmt, params)
            all_raw_rows.extend(raw_cur.fetchall())

    # По всем перехваченным запросам поля строк и движений (включая note) читаются из БД ровно по одному разу на сущность.
    for text_value in (kg_note, empty_note, m_note, "Лист 10", "Полоса 40x4", "Швеллер 16П", mov_note, mov_note_2, m_mov_note):
        assert _count_text_occurrences(all_raw_rows, text_value) == 1, (text_value, all_raw_rows)

    assert [line.id for line, _, _ in rows] == [kg_line.id, empty_m_line.id, m_line.id]
    assert [line.note for line, _, _ in rows] == [kg_note, empty_note, m_note]
    kg_notes = {m.id: m.note for m in rows[0][2]}
    assert kg_notes[kg_m1.id] == mov_note
    assert kg_notes[kg_m2.id] == mov_note_2
    assert rows[2][2][0].note == m_mov_note
    assert [m.id for m in rows[0][2]] == _expected_movement_ids(kg_m1, kg_m2, kg_m3, kg_m4, kg_m5)
    assert [m.id for m in rows[2][2]] == [m_m1.id, m_m2.id, m_m3.id]
    assert rows[1][2] == []
    assert rows[1][1] == service.LineTotals(
        issued=D("0.000"), used=D("0.000"), returned=D("0.000"), on_hand=D("0.000"), missing=D("30.000"),
    )
    for line, totals, movements in rows:
        assert totals == _fold_movements(line.need, movements)
        assert session.get(OrderMaterialLine, line.id) is line
        for movement in movements:
            assert inspect(movement).session is session
            assert session.get(OrderMaterialMovement, movement.id) is movement
    session.refresh(rows[0][2][0])

    # Заказ без движений выполняет тот же один запрос по order_id и возвращает пустой список движений.
    empty_order = make_order(session, number="ML-NO-MOV", active=True)
    service.add_line(session, SYS, empty_order.id, material_name="Полоса 20x4", unit=MaterialUnit.M, need=D("5.000"))
    session.commit()
    empty_queries: list[str] = []

    def capture_empty(_conn, _cursor, statement, *_args):
        if "order_material_lines" in statement or "order_material_movements" in statement:
            empty_queries.append(statement)

    empty_conn = session.connection()
    event.listen(empty_conn, "before_cursor_execute", capture_empty)
    try:
        empty_rows = service.order_material(session, empty_order.id)
    finally:
        event.remove(empty_conn, "before_cursor_execute", capture_empty)
    assert len(empty_queries) == 1
    assert len(empty_rows) == 1 and empty_rows[0][2] == []

    card = client.get(f"/api/v1/orders/{order.id}/material")
    assert card.status_code == 200, card.text
    assert [item["note"] for item in card.json()["lines"]] == [kg_note, empty_note, m_note]
    assert card.json()["lines"][0]["movements"][0]["note"] == mov_note
    assert card.json()["lines"][2]["movements"][0]["note"] == m_mov_note
    for item in card.json()["lines"]:
        mov_totals = _fold_movements(
            D(item["need"]),
            [type("M", (), {"kind": MovementKind(m["kind"]), "qty": D(m["qty"])})() for m in item["movements"]],
        )
        assert (D(item["issued"]), D(item["used"]), D(item["returned"]), D(item["on_hand"]), D(item["missing"])) == (
            mov_totals.issued, mov_totals.used, mov_totals.returned, mov_totals.on_hand, mov_totals.missing,
        )

    # Параллельная правка потребности и запись движения между чтениями: карточка видит единый свежий снимок.
    with _isolated_engine(pg_server, "bulat_ml_snapshot") as engine:
        with BulatSession(engine) as setup:
            make_shop(setup)
            iso_order = make_order(setup, number="ML-ISO-SNAP", active=True)
            iso_line = service.add_line(
                setup, SYS, iso_order.id, material_name="Лист 8", unit=MaterialUnit.KG, need=D("50.000"), note="Старая заметка",
            )
            service.record_movement(
                setup, SYS, iso_line.id, kind=MovementKind.ISSUE, qty=D("30.000"), moved_on=date(2026, 12, 1), note="Выдача 1",
            )
            iso_order_id, iso_line_id = iso_order.id, iso_line.id
            setup.commit()

        with BulatSession(engine) as reader, BulatSession(engine) as writer:
            cached = service.list_lines(reader, iso_order_id)
            assert cached[0].need == D("50.000")
            assert cached[0].note == "Старая заметка"
            existing_mov = reader.scalars(
                select(OrderMaterialMovement).where(OrderMaterialMovement.line_id == iso_line_id)
            ).one()

            service.update_line(writer, SYS, iso_line_id, {"need": D("70.000"), "note": "Новая заметка"})
            use_mov = service.record_movement(
                writer, SYS, iso_line_id, kind=MovementKind.USE, qty=D("12.000"), moved_on=date(2026, 12, 2), note="Новое движение",
            )
            use_mov_id = use_mov.id
            writer.commit()

            # Если чтение пойдёт двумя запросами в READ COMMITTED, конкурентная правка need + вставка движения разорвёт снимок.
            reader_conn = reader.connection()
            iso_queries: list[str] = []

            def inject_on_second_query(_c, _cur, statement, *_a):
                if "order_material_lines" in statement or "order_material_movements" in statement:
                    iso_queries.append(statement)
                    if len(iso_queries) == 2:
                        with BulatSession(engine) as concurrent_writer:
                            service.update_line(concurrent_writer, SYS, iso_line_id, {"need": D("95.000")})
                            service.record_movement(
                                concurrent_writer,
                                SYS,
                                iso_line_id,
                                kind=MovementKind.USE,
                                qty=D("5.000"),
                                moved_on=date(2026, 12, 3),
                            )
                            concurrent_writer.commit()

            event.listen(reader_conn, "before_cursor_execute", inject_on_second_query)
            try:
                rows = service.order_material(reader, iso_order_id)
            finally:
                event.remove(reader_conn, "before_cursor_execute", inject_on_second_query)

            assert len(iso_queries) == 1
            assert not reader.dirty
            assert len(rows) == 1
            line, totals, movements = rows[0]
            assert line.need == D("70.000")
            assert line.note == "Новая заметка"
            assert len(movements) == 2
            assert movements[0] is existing_mov
            assert movements[1].id == use_mov_id
            assert movements[1].note == "Новое движение"
            for movement in movements:
                assert inspect(movement).session is reader
                assert reader.get(OrderMaterialMovement, movement.id) is movement
            reader.refresh(movements[1])
            assert totals == _fold_movements(line.need, movements)
            reader.commit()


@pytest.mark.skipif(os.name != "posix", reason="встроенный Windows PostgreSQL не поддерживает America/New_York")
def test_order_material_preserves_sql_order_across_dst_overlap(pg_server):
    # При переводе часов назад 2026-11-01 в America/New_York 01:50-04:00 (05:50Z) на 20 мин раньше 01:10-05:00 (06:10Z).
    # Старший UUID дан более раннему движению, чтобы tie-breaker по id не скрыл ошибку сортировки.
    earlier_id = UUID("ffffffff-ffff-4fff-8fff-ffffffffffff")
    later_id = UUID("00000000-0000-4000-8000-000000000001")
    tie_id = UUID("00000000-0000-4000-8000-000000000002")
    dst_day = date(2026, 11, 1)
    t_earlier = datetime(2026, 11, 1, 5, 50, tzinfo=timezone.utc)
    t_later = datetime(2026, 11, 1, 6, 10, tzinfo=timezone.utc)

    with _isolated_engine(pg_server, "bulat_ml_dst_order") as engine:
        with BulatSession(engine) as setup:
            make_shop(setup)
            order = make_order(setup, number="ML-DST", active=True)
            line = service.add_line(setup, SYS, order.id, material_name="Лист 10", unit=MaterialUnit.KG, need=D("100.000"))
            with acting(setup, SYS, action="test"):
                setup.add_all([
                    OrderMaterialMovement(
                        id=earlier_id,
                        line_id=line.id,
                        kind=MovementKind.ISSUE,
                        qty=D("60.000"),
                        moved_on=dst_day,
                        note="До перевода часов",
                        created_at=t_earlier,
                    ),
                    OrderMaterialMovement(
                        id=later_id,
                        line_id=line.id,
                        kind=MovementKind.USE,
                        qty=D("15.000"),
                        moved_on=dst_day,
                        note="После перевода часов",
                        created_at=t_later,
                    ),
                    OrderMaterialMovement(
                        id=tie_id,
                        line_id=line.id,
                        kind=MovementKind.USE,
                        qty=D("5.000"),
                        moved_on=dst_day,
                        note="Равное время, больший id",
                        created_at=t_later,
                    ),
                ])
                setup.flush()
            order_id = order.id
            setup.commit()

        # 1) На уровне сеанса PostgreSQL с TIME ZONE 'America/New_York'.
        with BulatSession(engine) as tz_session:
            tz_session.execute(text("SET LOCAL TIME ZONE 'America/New_York'"))
            tz_rows = service.order_material(tz_session, order_id)
            assert [m.id for m in tz_rows[0][2]] == [earlier_id, later_id, tie_id]
            assert tz_rows[0][1] == _fold_movements(tz_rows[0][0].need, tz_rows[0][2])

        # 2) Оба datetime с общим объектом ZoneInfo('America/New_York'): в Python 01:10 < 01:50 (PEP 495),
        # поэтому повторная сортировка в Python по created_at ломает хронологический порядок SQL.
        ny_tz = ZoneInfo("America/New_York")
        assert t_later.astimezone(ny_tz) < t_earlier.astimezone(ny_tz)

        class _NYTimestamptzTextLoader(TimestamptzLoader):
            def load(self, data):
                value = super().load(data)
                return value.astimezone(ny_tz) if value is not None else None

        class _NYTimestamptzBinaryLoader(TimestamptzBinaryLoader):
            def load(self, data):
                value = super().load(data)
                return value.astimezone(ny_tz) if value is not None else None

        with BulatSession(engine) as ny_session:
            raw_conn = ny_session.connection().connection.driver_connection
            raw_conn.adapters.register_loader("timestamptz", _NYTimestamptzTextLoader)
            raw_conn.adapters.register_loader("timestamptz", _NYTimestamptzBinaryLoader)
            ny_rows = service.order_material(ny_session, order_id)
            movements = ny_rows[0][2]
            assert [m.id for m in movements] == [earlier_id, later_id, tie_id]
            assert movements[0].created_at.tzinfo is ny_tz
            assert movements[1].created_at.tzinfo is ny_tz
            assert ny_session.get(OrderMaterialMovement, earlier_id) is movements[0]
            assert ny_rows[0][1] == _fold_movements(ny_rows[0][0].need, movements)


def test_closed_order_in_other_session_rejected_without_leaving_session(pg_server):
    with _isolated_engine(pg_server, "bulat_ml_stale_close") as engine:
        with BulatSession(engine) as setup:
            make_shop(setup)
            order = make_order(setup, number="ML-STALE-CLOSE", active=True)
            line = service.add_line(setup, SYS, order.id, material_name="Лист 12", unit=MaterialUnit.KG, need=D("40.000"))
            empty_line = service.add_line(setup, SYS, order.id, material_name="Полоса 30x4", unit=MaterialUnit.M, need=D("10.000"))
            service.record_movement(setup, SYS, line.id, kind=MovementKind.ISSUE, qty=D("15.000"), moved_on=date(2026, 12, 1))
            order_id, line_id, empty_line_id = order.id, line.id, empty_line.id
            setup.commit()

        with ExitStack() as stack:
            svc_sessions = [stack.enter_context(BulatSession(engine)) for _ in range(6)]
            kept_refs = []
            for s in svc_sessions:
                cached = s.get(Order, order_id)
                assert cached is not None and cached.status is OrderStatus.ACTIVE
                lines = service.list_lines(s, order_id)
                assert len(lines) == 2
                kept_refs.append((cached, lines))

            with BulatSession(engine) as closer:
                set_order_status(closer, SYS, order_id, OrderStatus.CLOSED)
                closer.commit()

            svc_add, svc_update, svc_remove, svc_issue, svc_use, svc_return = svc_sessions
            for s, action in (
                (svc_add, lambda: service.add_line(svc_add, SYS, order_id, material_name="Уголок", unit=MaterialUnit.M, need=D("5"))),
                (svc_update, lambda: service.update_line(svc_update, SYS, line_id, {"need": D("50")})),
                (svc_remove, lambda: service.remove_line(svc_remove, SYS, empty_line_id)),
                (
                    svc_issue,
                    lambda: service.record_movement(
                        svc_issue, SYS, line_id, kind=MovementKind.ISSUE, qty=D("5"), moved_on=date(2026, 12, 2),
                    ),
                ),
                (
                    svc_use,
                    lambda: service.record_movement(
                        svc_use, SYS, line_id, kind=MovementKind.USE, qty=D("5"), moved_on=date(2026, 12, 2),
                    ),
                ),
            ):
                with pytest.raises(OrderClosed):
                    action()
                s.rollback()

            ret = service.record_movement(
                svc_return, SYS, line_id, kind=MovementKind.RETURN, qty=D("3.000"), moved_on=date(2026, 12, 2),
            )
            assert ret.qty == D("3.000")
            svc_return.commit()

        with BulatSession(engine) as check:
            totals = service.line_totals(check, line_id)
            assert totals.issued == D("15.000")
            assert totals.used == D("0.000")
            assert totals.returned == D("3.000")
            assert totals.on_hand == D("12.000")


def test_concurrent_close_and_use_serialized(pg_server):
    with _isolated_engine(pg_server, "bulat_ml_close_race") as engine:
        with BulatSession(engine) as setup:
            make_shop(setup)
            order = make_order(setup, number="ML-CLOSE-RACE", active=True)
            line = service.add_line(setup, SYS, order.id, material_name="Балка 20Б1", unit=MaterialUnit.KG, need=D("10.000"))
            service.record_movement(setup, SYS, line.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=date(2026, 12, 1))
            order_id, line_id = order.id, line.id
            setup.commit()

            # make_order(active=True) already journaled the transition to ACTIVE.
            before_race = setup.scalar(select(func.max(JournalEntry.id)))

        start = Barrier(2)
        race_events: list[str] = []
        race_lock = Lock()

        def record_event(name: str) -> None:
            with race_lock:
                race_events.append(name)

        def close_task():
            with BulatSession(engine) as s:
                assert s.get(Order, order_id).status is OrderStatus.ACTIVE
                conn = s.connection()

                def after_sql(_c, _cur, stmt, *_a):
                    if "UPDATE orders" in stmt:
                        record_event("close_update_done")

                event.listen(conn, "after_cursor_execute", after_sql)
                try:
                    start.wait(timeout=10)
                    set_order_status(s, SYS, order_id, OrderStatus.CLOSED)
                    s.commit()
                    record_event("close_committed")
                finally:
                    event.remove(conn, "after_cursor_execute", after_sql)
                return "closed"

        def use_task():
            with BulatSession(engine) as s:
                assert s.get(Order, order_id).status is OrderStatus.ACTIVE
                conn = s.connection()

                def after_sql(_c, _cur, stmt, *_a):
                    if "INSERT INTO order_material_movements" in stmt:
                        record_event("use_inserted")

                event.listen(conn, "after_cursor_execute", after_sql)
                try:
                    start.wait(timeout=10)
                    try:
                        service.record_movement(
                            s, SYS, line_id, kind=MovementKind.USE, qty=D("4.000"), moved_on=date(2026, 12, 2),
                        )
                        s.commit()
                        record_event("use_committed")
                        return "ok"
                    except OrderClosed:
                        s.rollback()
                        return "order_closed"
                finally:
                    event.remove(conn, "after_cursor_execute", after_sql)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_close = pool.submit(close_task)
            f_use = pool.submit(use_task)
            close_res = f_close.result(timeout=20)
            use_res = f_use.result(timeout=20)

        assert close_res == "closed"
        assert use_res in {"ok", "order_closed"}

        with BulatSession(engine) as check:
            assert check.get(Order, order_id).status is OrderStatus.CLOSED
            totals = service.line_totals(check, line_id)
            journal = check.scalars(
                select(JournalEntry)
                .where(JournalEntry.id > before_race, JournalEntry.action.in_(["order.status", "material.use"]))
                .order_by(JournalEntry.id.asc())
            ).all()
            if use_res == "order_closed":
                assert totals.used == D("0.000")
                assert totals.on_hand == D("10.000")
                assert [e.action for e in journal] == ["order.status"]
            else:
                assert totals.used == D("4.000")
                assert totals.on_hand == D("6.000")
                assert sorted(e.action for e in journal) == ["material.use", "order.status"]
                assert race_events.index("use_inserted") < race_events.index("close_update_done")

        # Детерминированная проверка 1: use, захвативший заказ первым, завершается до закрытия,
        # а UPDATE заказа в set_order_status ждёт блокировку заказа.
        with BulatSession(engine) as setup2:
            order2 = make_order(setup2, number="ML-CLOSE-RACE-2", active=True)
            line2 = service.add_line(setup2, SYS, order2.id, material_name="Лист 6", unit=MaterialUnit.KG, need=D("10.000"))
            service.record_movement(setup2, SYS, line2.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=date(2026, 12, 1))
            order2_id, line2_id = order2.id, line2.id
            setup2.commit()

        use_holds_order_lock = Event()
        close_about_to_update = Event()
        timeline2: list[str] = []

        def close_task2():
            assert use_holds_order_lock.wait(timeout=10)
            with BulatSession(engine) as s:
                conn = s.connection()

                def before_sql(_c, _cur, stmt, *_a):
                    if "UPDATE orders" in stmt:
                        with race_lock:
                            timeline2.append("close_update_entered")
                        close_about_to_update.set()

                def after_sql(_c, _cur, stmt, *_a):
                    if "UPDATE orders" in stmt:
                        with race_lock:
                            timeline2.append("close_update_done")

                event.listen(conn, "before_cursor_execute", before_sql)
                event.listen(conn, "after_cursor_execute", after_sql)
                try:
                    set_order_status(s, SYS, order2_id, OrderStatus.CLOSED)
                    s.commit()
                finally:
                    event.remove(conn, "before_cursor_execute", before_sql)
                    event.remove(conn, "after_cursor_execute", after_sql)
                return "closed"

        def use_task2():
            with BulatSession(engine) as s:
                conn = s.connection()

                def before_sql(_c, _cur, stmt, *_a):
                    if "INSERT INTO order_material_movements" in stmt:
                        use_holds_order_lock.set()
                        assert close_about_to_update.wait(timeout=10)

                def after_sql(_c, _cur, stmt, *_a):
                    if "INSERT INTO order_material_movements" in stmt:
                        with race_lock:
                            timeline2.append("use_inserted")

                event.listen(conn, "before_cursor_execute", before_sql)
                event.listen(conn, "after_cursor_execute", after_sql)
                try:
                    service.record_movement(
                        s, SYS, line2_id, kind=MovementKind.USE, qty=D("3.000"), moved_on=date(2026, 12, 2),
                    )
                    s.commit()
                finally:
                    event.remove(conn, "before_cursor_execute", before_sql)
                    event.remove(conn, "after_cursor_execute", after_sql)
                return "ok"

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_use2 = pool.submit(use_task2)
            f_close2 = pool.submit(close_task2)
            assert f_use2.result(timeout=20) == "ok"
            assert f_close2.result(timeout=20) == "closed"

        assert timeline2 == ["close_update_entered", "use_inserted", "close_update_done"]

        with BulatSession(engine) as check2:
            assert check2.get(Order, order2_id).status is OrderStatus.CLOSED
            assert service.line_totals(check2, line2_id).used == D("3.000")

        # Детерминированная проверка 2: закрытие уже захватило UPDATE orders, use с ранее кэшированным ACTIVE отказывает OrderClosed.
        with BulatSession(engine) as setup3:
            order3 = make_order(setup3, number="ML-CLOSE-RACE-3", active=True)
            line3 = service.add_line(setup3, SYS, order3.id, material_name="Лист 4", unit=MaterialUnit.KG, need=D("10.000"))
            service.record_movement(setup3, SYS, line3.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=date(2026, 12, 1))
            order3_id, line3_id = order3.id, line3.id
            setup3.commit()

        close_locked_order = Event()
        use_entering_order_lock = Event()

        def close_task3():
            with BulatSession(engine) as s:
                set_order_status(s, SYS, order3_id, OrderStatus.CLOSED)
                close_locked_order.set()
                assert use_entering_order_lock.wait(timeout=10)
                s.commit()
                return "closed"

        def use_task3():
            with BulatSession(engine) as s:
                cached = s.get(Order, order3_id)
                assert cached is not None and cached.status is OrderStatus.ACTIVE
                conn = s.connection()

                def before_sql(_c, _cur, stmt, *_a):
                    if "FROM orders" in stmt and "FOR UPDATE" in stmt:
                        use_entering_order_lock.set()

                event.listen(conn, "before_cursor_execute", before_sql)
                try:
                    assert close_locked_order.wait(timeout=10)
                    try:
                        service.record_movement(
                            s, SYS, line3_id, kind=MovementKind.USE, qty=D("2.000"), moved_on=date(2026, 12, 2),
                        )
                        s.commit()
                        return "ok"
                    except OrderClosed:
                        s.rollback()
                        return "order_closed"
                finally:
                    event.remove(conn, "before_cursor_execute", before_sql)

        with ThreadPoolExecutor(max_workers=2) as pool:
            f_close3 = pool.submit(close_task3)
            f_use3 = pool.submit(use_task3)
            assert f_close3.result(timeout=20) == "closed"
            assert f_use3.result(timeout=20) == "order_closed"

        with BulatSession(engine) as check3:
            assert check3.get(Order, order3_id).status is OrderStatus.CLOSED
            assert service.line_totals(check3, line3_id).used == D("0.000")


def test_order_material_orders_movements_by_moved_on_before_registration_time(client, session, pg_server):
    # Порядок задаёт дата движения, а не время записи: движение, внесённое позже, но с более ранней датой, идёт раньше.
    order = _ledger_order(session, "ML-ORDER-MOVED-ON")
    line = service.add_line(session, SYS, order.id, material_name="Круг 20", unit=MaterialUnit.KG, need=D("100.000"))
    late_date_first = service.record_movement(
        session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=date(2026, 12, 5),
    )
    early_date_second = service.record_movement(
        session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("20.000"), moved_on=date(2026, 12, 1),
    )
    late_date_third = service.record_movement(
        session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("30.000"), moved_on=date(2026, 12, 5),
    )
    session.commit()

    rows = service.order_material(session, order.id)

    assert [m.id for m in rows[0][2]] == [early_date_second.id, *_expected_movement_ids(late_date_first, late_date_third)]
