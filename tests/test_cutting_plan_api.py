from decimal import Decimal as D
from io import BytesIO
from uuid import uuid4

from openpyxl import Workbook
import pytest
from sqlalchemy import func, select

from bulat.cutting.fingerprint import input_fingerprint
from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import JournalEntry, OrderCuttingPlan
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.domain import OrderStatus, UserRole
from bulat.services.materials import cutting_budget, material_rules, order_parts, replace_order_parts, set_material_rules
from bulat.services.orders import set_order_status
from factories import SYS, make_order, make_section, make_shop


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


def _import_demo_parts(client, order_id) -> None:
    demo_xlsx = build_package()[FILES["parts"]]
    response = client.post(
        f"/api/v1/orders/{order_id}/parts-import",
        files={"file": (FILES["parts"], demo_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    )
    assert response.status_code == 200


def test_cutting_budget_from_env(monkeypatch):
    monkeypatch.delenv("BULAT_CUTTING_BUDGET_SECONDS", raising=False)
    assert cutting_budget() == 20.0

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "")
    assert cutting_budget() == 20.0

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    assert cutting_budget() == 1.0

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "2.5")
    assert cutting_budget() == 2.5

    for bad in ("abc", "0", "-3", "nan", "inf", "-inf"):
        monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", bad)
        assert cutting_budget() == 20.0


def test_empty_order_state_and_no_parts_errors(client, session):
    order = make_order(session)
    session.commit()

    state = client.get(f"/api/v1/orders/{order.id}/cutting-plan")
    assert _body(state) == (
        200,
        {
            "parts": 0,
            "fingerprint": None,
            "summary": [],
            "plan": None,
            "applied": None,
            "manual_materials": False,
            "proposed": False,
        },
    )

    assert _body(client.post(f"/api/v1/orders/{order.id}/cutting-plan")) == (409, {"error": "order_has_no_parts"})
    assert _body(client.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")) == (
        409,
        {"error": "order_has_no_parts"},
    )
    assert session.get(OrderCuttingPlan, order.id) is None


def test_compute_cutting_plan_on_demo_package_and_journal(client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    assert client.put("/api/v1/settings/material-rules", json=rules_to_json(demo_rules())).status_code == 200
    _import_demo_parts(client, order.id)

    before_compute = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert before_compute["parts"] == 17
    assert before_compute["plan"] is None
    assert before_compute["applied"] is None
    assert len(before_compute["summary"]) > 0

    response = client.post(f"/api/v1/orders/{order.id}/cutting-plan")
    assert response.status_code == 200
    state = response.json()

    expected_fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
    assert state["parts"] == 17
    assert state["fingerprint"] == expected_fp
    assert state["applied"] is None
    assert state["manual_materials"] is False
    assert state["proposed"] is False
    assert state["plan"] is not None
    assert state["plan"]["fingerprint"] == expected_fp
    assert isinstance(state["plan"]["computed_at"], str)
    assert state["plan"]["stale"] is False
    assert state["plan"]["data"]["recommended"] == "splice"
    assert state["summary"] == state["plan"]["data"]["summary"]

    stored = session.get(OrderCuttingPlan, order.id)
    assert stored is not None
    assert stored.fingerprint == expected_fp
    assert stored.data == state["plan"]["data"]

    fetched = client.get(f"/api/v1/orders/{order.id}/cutting-plan")
    assert fetched.status_code == 200
    assert fetched.json() == state

    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.cutting.compute")).all()
    assert len(entries) == 1
    assert entries[0].actor == "human:test"
    assert entries[0].entity == "order_cutting_plans"
    assert entries[0].entity_id == str(order.id)


def test_stale_on_rule_or_parts_change_and_fresh_on_identical_reimport(client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    rules_payload = rules_to_json(demo_rules())
    assert client.put("/api/v1/settings/material-rules", json=rules_payload).status_code == 200
    _import_demo_parts(client, order.id)

    computed = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    fp1 = computed["fingerprint"]
    assert computed["plan"]["stale"] is False

    # Правка правила → план устарел, применение со старым отпечатком даёт 409 cutting_plan_stale.
    changed_rules = {**rules_payload, "default": {**rules_payload["default"], "kerf_mm": 5}}
    assert client.put("/api/v1/settings/material-rules", json=changed_rules).status_code == 200
    after_rule = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert after_rule["plan"]["stale"] is True
    assert after_rule["fingerprint"] != fp1
    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/cutting-plan/apply",
            json={"variant": "splice", "fingerprint": fp1},
        )
    ) == (409, {"error": "cutting_plan_stale"})

    # Возврат прежних правил и повторная загрузка той же ведомости → план снова свежий.
    assert client.put("/api/v1/settings/material-rules", json=rules_payload).status_code == 200
    _import_demo_parts(client, order.id)
    reimported_same = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert reimported_same["plan"]["stale"] is False
    assert reimported_same["fingerprint"] == fp1

    # Загрузка изменённой ведомости → план устарел, применение старого отпечатка — cutting_plan_stale.
    modified_xlsx = _make_parts_xlsx([
        [1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 6000, 4, 110.4, 441.6, "П1 (4)"],
    ])
    assert (
        client.post(
            f"/api/v1/orders/{order.id}/parts-import",
            files={"file": ("parts.xlsx", modified_xlsx, "application/octet-stream")},
        ).status_code
        == 200
    )
    after_parts = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert after_parts["plan"]["stale"] is True
    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/cutting-plan/apply",
            json={"variant": "splice", "fingerprint": fp1},
        )
    ) == (409, {"error": "cutting_plan_stale"})


def test_preview_computes_saves_reuses_fresh_and_preserves_applied(client, agent_client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    assert client.put("/api/v1/settings/material-rules", json=rules_to_json(demo_rules())).status_code == 200
    _import_demo_parts(client, order.id)
    session.commit()

    agent = agent_client("dispatcher")
    journal_before = session.scalar(select(func.count()).select_from(JournalEntry))

    # 1. Без сохранённого плана preview считает, сохраняет и пишет в журнал от лица читателя (агента).
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")
    assert preview.status_code == 200
    preview_body = preview.json()
    assert set(preview_body) == {"fingerprint", "data", "stored"}
    assert preview_body["stored"] is True
    assert preview_body["data"]["recommended"] == "splice"

    state = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert state["plan"] is not None
    assert state["plan"]["fingerprint"] == preview_body["fingerprint"]
    assert state["plan"]["data"] == preview_body["data"]
    assert state["plan"]["stale"] is False
    first_computed_at = state["plan"]["computed_at"]

    compute_entries = session.scalars(
        select(JournalEntry).where(
            JournalEntry.action == "order.cutting.compute",
            JournalEntry.entity_id == str(order.id),
        )
    ).all()
    assert len(compute_entries) == 1
    assert compute_entries[0].actor == "agent:dispatcher"
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == journal_before + 1

    # 2. При свежем сохранённом плане расчёт не вызывается, запись в журнал не добавляется, computed_at прежний.
    def _must_not_run(*args, **kwargs):
        raise AssertionError("plan_cutting should not be called for fresh stored plan")

    journal_after_first = session.scalar(select(func.count()).select_from(JournalEntry))
    with monkeypatch.context() as m:
        m.setattr("bulat.services.materials.plan_cutting", _must_not_run)
        cached = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")
    assert cached.status_code == 200
    assert cached.json() == preview_body
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == journal_after_first
    assert client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["plan"]["computed_at"] == first_computed_at

    # 3. При устаревшем плане preview заменяет план, но сохраняет applied_* применённого варианта.
    assert client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "splice", "fingerprint": preview_body["fingerprint"]},
    ).status_code == 200
    applied_before = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["applied"]
    assert applied_before is not None

    rules_payload = rules_to_json(demo_rules())
    rules_payload["default"]["kerf_mm"] = 5
    set_material_rules(session, SYS, rules_payload)
    session.commit()
    assert client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["plan"]["stale"] is True

    repreview = client.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")
    assert repreview.status_code == 200
    repreview_body = repreview.json()
    assert repreview_body["stored"] is True
    assert repreview_body["fingerprint"] != preview_body["fingerprint"]

    state_after = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert state_after["plan"]["fingerprint"] == repreview_body["fingerprint"]
    assert state_after["plan"]["stale"] is False
    assert state_after["applied"] == applied_before

    compute_entries_after = session.scalars(
        select(JournalEntry)
        .where(JournalEntry.action == "order.cutting.compute", JournalEntry.entity_id == str(order.id))
        .order_by(JournalEntry.id.asc())
    ).all()
    assert [entry.actor for entry in compute_entries_after] == ["agent:dispatcher", "human:test"]


def test_preview_commits_via_get_session_and_visible_in_new_session(pg_server, monkeypatch):
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from fastapi.testclient import TestClient
    from sqlalchemy import create_engine
    from bulat.api import create_app, deps
    from bulat.db.session import BulatSession
    from factories import make_agent_token

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    pg_server.psql("CREATE DATABASE bulat_preview_commit;")
    database_url = pg_server.get_uri("bulat_preview_commit").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    deps._session_factory.cache_clear()
    engine = create_engine(database_url)
    try:
        with BulatSession(bind=engine) as s:
            make_shop(s)
            set_material_rules(s, SYS, rules_to_json(demo_rules()))
            order = make_order(s, number="COMMIT-PREV-1")
            replace_order_parts(
                s,
                SYS,
                order.id,
                [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))],
            )
            token = make_agent_token(s, "preview-bot")
            order_id = order.id
            s.commit()

        with TestClient(create_app()) as http:
            http.headers["Authorization"] = f"Bearer {token}"
            preview = http.get(f"/api/v1/orders/{order_id}/cutting-plan/preview")
            assert preview.status_code == 200
            fp = preview.json()["fingerprint"]

            second_get = http.get(f"/api/v1/orders/{order_id}/cutting-plan")
            assert second_get.status_code == 200
            assert second_get.json()["plan"]["fingerprint"] == fp
            assert second_get.json()["plan"]["stale"] is False

        with BulatSession(bind=engine) as verify_session:
            stored = verify_session.get(OrderCuttingPlan, order_id)
            assert stored is not None
            assert stored.fingerprint == fp
            entries = verify_session.scalars(
                select(JournalEntry).where(
                    JournalEntry.action == "order.cutting.compute",
                    JournalEntry.entity_id == str(order_id),
                )
            ).all()
            assert [entry.actor for entry in entries] == ["agent:preview-bot"]
    finally:
        deps._session_factory.cache_clear()
        engine.dispose()


def test_cutting_plan_permissions_and_not_found(client, client_as, agent_client, anon_client, session):
    make_shop(session)
    section = make_section(session)
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    parts = [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))]
    replace_order_parts(session, SYS, order.id, parts)
    fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
    session.commit()

    staff = client_as(UserRole.STAFF, login="staff-cutting")
    master = client_as(UserRole.MASTER, login="master-cutting", section=section)
    agent = agent_client("cutting-bot")

    apply_body = {"variant": "no_splice", "fingerprint": fp}

    # Аноним — 401.
    assert anon_client.get(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 401
    assert anon_client.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").status_code == 401
    assert anon_client.post(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 401
    assert anon_client.post(f"/api/v1/orders/{order.id}/cutting-plan/apply", json=apply_body).status_code == 401

    # Мастер — 403 role_forbidden на всё.
    assert _body(master.get(f"/api/v1/orders/{order.id}/cutting-plan")) == (403, {"error": "role_forbidden"})
    assert _body(master.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")) == (403, {"error": "role_forbidden"})
    assert _body(master.post(f"/api/v1/orders/{order.id}/cutting-plan")) == (403, {"error": "role_forbidden"})
    assert _body(master.post(f"/api/v1/orders/{order.id}/cutting-plan/apply", json=apply_body)) == (
        403,
        {"error": "role_forbidden"},
    )

    # Агент — читает state и preview, но не вызывает человеческие POST.
    assert agent.get(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 200
    assert agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").status_code == 200
    assert _body(agent.post(f"/api/v1/orders/{order.id}/cutting-plan")) == (403, {"error": "humans_only"})
    assert _body(agent.post(f"/api/v1/orders/{order.id}/cutting-plan/apply", json=apply_body)) == (
        403,
        {"error": "humans_only"},
    )

    # Офис (staff) — читает, считает и применяет.
    assert staff.get(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 200
    assert staff.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").status_code == 200
    assert staff.post(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 200
    assert staff.post(f"/api/v1/orders/{order.id}/cutting-plan/apply", json=apply_body).status_code == 200

    # Несуществующий заказ — 404.
    missing = uuid4()
    assert _body(client.get(f"/api/v1/orders/{missing}/cutting-plan")) == (404, {"error": "not_found"})
    assert _body(client.get(f"/api/v1/orders/{missing}/cutting-plan/preview")) == (404, {"error": "not_found"})
    assert _body(client.post(f"/api/v1/orders/{missing}/cutting-plan")) == (404, {"error": "not_found"})
    assert _body(client.post(f"/api/v1/orders/{missing}/cutting-plan/apply", json=apply_body)) == (
        404,
        {"error": "not_found"},
    )


def test_closed_order_rejects_compute_and_preview_but_allows_read(client, session, monkeypatch):
    order = make_order(session, active=True)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))])
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()

    def _must_not_run(*args, **kwargs):
        raise AssertionError("plan_cutting should not be called on closed order")

    with monkeypatch.context() as m:
        m.setattr("bulat.services.materials.plan_cutting", _must_not_run)
        assert _body(client.post(f"/api/v1/orders/{order.id}/cutting-plan")) == (422, {"error": "order_closed"})
        assert client.get(f"/api/v1/orders/{order.id}/cutting-plan").status_code == 200
        assert _body(client.get(f"/api/v1/orders/{order.id}/cutting-plan/preview")) == (422, {"error": "order_closed"})
