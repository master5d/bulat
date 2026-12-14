from datetime import datetime, timedelta, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from bulat.cutting.fingerprint import input_fingerprint
from bulat.cutting.model import PartLine, Rule, Rules, rules_to_json
from bulat.db.models import JournalEntry, OrderCostLine, OrderCuttingPlan
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.domain import CostKind, CostLine, CostSource, OrderStatus
from bulat.errors import BulatError, CuttingCostChanged, OrderClosed
from bulat.imports.parts_table import parse_parts_table
from bulat.journal import Actor
from bulat.services import decisions as decisions_service
from bulat.services.materials import (
    apply_cutting_variant,
    compute_cutting_plan,
    cutting_state,
    material_rules,
    order_parts,
    replace_order_parts,
    set_material_rules,
)
from bulat.services.orders import replace_cost_lines, set_order_status
from factories import SYS, make_order, make_shop


def _body(response):
    return response.status_code, response.json()


def _demo_parts() -> list[PartLine]:
    return parse_parts_table(build_package()[FILES["parts"]], FILES["parts"])


def _small_parts() -> list[PartLine]:
    return [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))]


def _variant_cost(data: dict, key: str) -> str:
    return next(v["cost"] for v in data["variants"] if v["key"] == key)


def test_apply_replaces_cutting_line_and_preserves_manual_materials(client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, _demo_parts())
    replace_cost_lines(
        session,
        SYS,
        order.id,
        [CostLine(CostKind.MATERIALS, D("50000.00")), CostLine(CostKind.LOGISTICS, D("15000.00"))],
    )
    computed = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    fp = computed["fingerprint"]
    no_splice_cost = _variant_cost(computed["plan"]["data"], "no_splice")
    splice_cost = _variant_cost(computed["plan"]["data"], "splice")

    first = client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": fp},
    )
    assert _body(first) == (
        200,
        {
            "amount": no_splice_cost,
            "variant": "no_splice",
            "fingerprint": fp,
            "manual_materials": True,
        },
    )

    lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    cutting_lines = [row for row in lines if row.source is CostSource.CUTTING]
    manual_lines = [row for row in lines if row.source is CostSource.MANUAL]
    assert len(cutting_lines) == 1
    assert (cutting_lines[0].kind, cutting_lines[0].amount, cutting_lines[0].note) == (
        CostKind.MATERIALS,
        D(no_splice_cost),
        "Раскрой: без стыков",
    )
    assert sorted((row.kind, row.amount) for row in manual_lines) == [
        (CostKind.LOGISTICS, D("15000.00")),
        (CostKind.MATERIALS, D("50000.00")),
    ]

    # Повторное применение другого варианта заменяет строку cutting, не добавляя вторую.
    second = client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "splice", "fingerprint": fp},
    )
    assert _body(second) == (
        200,
        {
            "amount": splice_cost,
            "variant": "splice",
            "fingerprint": fp,
            "manual_materials": True,
        },
    )
    session.expire_all()
    lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    cutting_lines = [row for row in lines if row.source is CostSource.CUTTING]
    assert len(cutting_lines) == 1
    assert (cutting_lines[0].kind, cutting_lines[0].amount, cutting_lines[0].note) == (
        CostKind.MATERIALS,
        D(splice_cost),
        "Раскрой: со стыками",
    )
    assert len([row for row in lines if row.source is CostSource.MANUAL]) == 2

    state = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert state["manual_materials"] is True
    assert state["applied"]["variant"] == "splice"
    assert state["applied"]["fingerprint"] == fp
    assert state["applied"]["amount"] == splice_cost
    assert isinstance(state["applied"]["at"], str)

    compute_journal = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.cutting.compute")).all()
    apply_journal = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.cutting.apply")).all()
    assert compute_journal
    assert apply_journal
    assert all(entry.actor == "human:test" for entry in apply_journal)


def test_recompute_preserves_applied(client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, _small_parts())

    first = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    fp1 = first["fingerprint"]
    assert client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": fp1},
    ).status_code == 200
    applied_before = client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["applied"]

    new_rules = rules_to_json(demo_rules())
    new_rules["default"]["kerf_mm"] = 5
    set_material_rules(session, SYS, new_rules)

    recomputed = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert recomputed["plan"]["fingerprint"] != fp1
    assert recomputed["plan"]["stale"] is False
    assert recomputed["applied"] == applied_before


def test_apply_rejects_uncuttable_incomplete_missing_unknown_closed_and_max_cost(client, session):
    # Без сохранённого плана — cutting_plan_missing.
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, _small_parts())
    fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
    session.commit()

    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/cutting-plan/apply",
            json={"variant": "no_splice", "fingerprint": fp},
        )
    ) == (409, {"error": "cutting_plan_missing"})

    # Неизвестный variant — 422.
    bad_variant = client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "other", "fingerprint": fp},
    )
    assert bad_variant.status_code == 422
    assert bad_variant.json()["error"] == "invalid_request"
    with pytest.raises(BulatError) as exc:
        apply_cutting_variant(session, SYS, order.id, variant="other", fingerprint=fp)
    assert (exc.value.code, exc.value.http_status) == ("invalid_request", 422)

    # Вариант с «не раскраивается» — cutting_variant_uncuttable.
    uncut_order = make_order(session, number="UNCUT-1")
    no_splice_rules = Rules(
        default=Rule(stock_lengths_mm=(12000,), max_splices=0, price_per_tonne=D("90000")),
        flat_allowance=D("0.03"),
    )
    set_material_rules(session, SYS, rules_to_json(no_splice_rules))
    long_parts = [PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12300, 1, D("254.49"))]
    replace_order_parts(session, SYS, uncut_order.id, long_parts)
    uncut_plan = compute_cutting_plan(session, SYS, uncut_order.id, budget_seconds=0)
    session.commit()
    assert _body(
        client.post(
            f"/api/v1/orders/{uncut_order.id}/cutting-plan/apply",
            json={"variant": "no_splice", "fingerprint": uncut_plan.fingerprint},
        )
    ) == (409, {"error": "cutting_variant_uncuttable"})

    # Правила без цен — cutting_cost_incomplete.
    free_order = make_order(session, number="FREE-1")
    set_material_rules(session, SYS, rules_to_json(Rules()))
    replace_order_parts(session, SYS, free_order.id, _small_parts())
    free_plan = compute_cutting_plan(session, SYS, free_order.id, budget_seconds=0)
    session.commit()
    assert _body(
        client.post(
            f"/api/v1/orders/{free_order.id}/cutting-plan/apply",
            json={"variant": "no_splice", "fingerprint": free_plan.fingerprint},
        )
    ) == (409, {"error": "cutting_cost_incomplete"})

    # max_cost меньше стоимости в прямом вызове сервиса — cutting_cost_changed.
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    plan = compute_cutting_plan(session, SYS, order.id, budget_seconds=0)
    with pytest.raises(CuttingCostChanged):
        apply_cutting_variant(
            session,
            SYS,
            order.id,
            variant="no_splice",
            fingerprint=plan.fingerprint,
            max_cost=D("1.00"),
        )

    # Закрытый заказ — order_closed.
    set_order_status(session, SYS, order.id, OrderStatus.ACTIVE)
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    assert _body(
        client.post(
            f"/api/v1/orders/{order.id}/cutting-plan/apply",
            json={"variant": "no_splice", "fingerprint": plan.fingerprint},
        )
    ) == (422, {"error": "order_closed"})
    with pytest.raises(OrderClosed):
        apply_cutting_variant(session, SYS, order.id, variant="no_splice", fingerprint=plan.fingerprint)


def test_executor_computes_saves_and_applies_from_preview(client, agent_client, session, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, _demo_parts())
    session.commit()

    agent = agent_client("dispatcher")
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").json()
    assert preview["stored"] is True
    fp = preview["fingerprint"]
    variant = preview["data"]["recommended"]
    assert variant == "splice"
    expected_cost = _variant_cost(preview["data"], variant)

    stored_after_preview = session.get(OrderCuttingPlan, order.id)
    assert stored_after_preview is not None
    assert stored_after_preview.fingerprint == fp
    assert stored_after_preview.applied_variant is None

    proposed = agent.post(
        "/api/v1/agent/actions/order.cutting.apply",
        json={
            "payload": {
                "order_id": str(order.id),
                "variant": variant,
                "fingerprint": fp,
                "max_cost": expected_cost,
            },
            "reason": "рекомендуемый раскрой",
            "source_doc": f"cutting_plan:{order.id}:{fp}",
        },
    )
    assert proposed.status_code == 201
    decision_id = proposed.json()["decision"]["id"]
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []
    assert client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["proposed"] is True

    # При одобрении пересчёт не вызывается: применяется сохранённый при preview план.
    def _must_not_run(*args, **kwargs):
        raise AssertionError("plan_cutting should not be called when approving stored preview plan")

    with monkeypatch.context() as m:
        m.setattr("bulat.services.materials.plan_cutting", _must_not_run)
        approved = client.post(f"/api/v1/decisions/{decision_id}/approve", json={"note": "принять"})
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved"
    assert body["result"]["variant"] == "splice"
    assert body["result"]["fingerprint"] == fp
    assert D(body["result"]["amount"]) == D(expected_cost)

    session.expire_all()
    stored_plan = session.get(OrderCuttingPlan, order.id)
    assert stored_plan is not None
    assert stored_plan.fingerprint == fp
    assert stored_plan.applied_variant == "splice"
    assert stored_plan.applied_fingerprint == fp
    assert stored_plan.applied_amount == D(expected_cost)

    cost_lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert len(cost_lines) == 1
    assert (cost_lines[0].kind, cost_lines[0].source, cost_lines[0].amount, cost_lines[0].note) == (
        CostKind.MATERIALS,
        CostSource.CUTTING,
        D(expected_cost),
        "Раскрой: со стыками",
    )

    compute_entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.cutting.compute")).all()
    apply_entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "order.cutting.apply")).all()
    assert [entry.actor for entry in compute_entries] == ["agent:dispatcher"]
    assert apply_entries
    assert any(entry.reason == f"decision:{decision_id}" for entry in apply_entries)


def test_executor_recomputes_when_stored_plan_replaced_and_reverted(client, agent_client, session):
    order = make_order(session)
    rules_payload = rules_to_json(demo_rules())
    set_material_rules(session, SYS, rules_payload)
    replace_order_parts(session, SYS, order.id, _small_parts())
    session.commit()

    agent = agent_client("dispatcher")
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").json()
    fp1 = preview["fingerprint"]
    expected_cost = _variant_cost(preview["data"], "no_splice")

    proposed = agent.post(
        "/api/v1/agent/actions/order.cutting.apply",
        json={
            "payload": {
                "order_id": str(order.id),
                "variant": "no_splice",
                "fingerprint": fp1,
                "max_cost": expected_cost,
            },
            "reason": "предложение по раскрою",
            "source_doc": f"cutting_plan:{order.id}:{fp1}",
        },
    )
    assert proposed.status_code == 201
    decision_id = proposed.json()["decision"]["id"]

    # Человек изменил правила и пересчитал план, а затем вернул прежние правила.
    changed_rules = {**rules_payload, "default": {**rules_payload["default"], "kerf_mm": 5}}
    assert client.put("/api/v1/settings/material-rules", json=changed_rules).status_code == 200
    recomputed = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert recomputed["fingerprint"] != fp1
    assert client.put("/api/v1/settings/material-rules", json=rules_payload).status_code == 200

    approved = client.post(f"/api/v1/decisions/{decision_id}/approve", json={})
    assert approved.status_code == 200
    body = approved.json()
    assert body["status"] == "approved"
    assert body["result"]["fingerprint"] == fp1
    assert D(body["result"]["amount"]) <= D(expected_cost)
    session.expire_all()
    stored_plan = session.get(OrderCuttingPlan, order.id)
    assert stored_plan is not None
    assert stored_plan.fingerprint == fp1
    assert stored_plan.applied_variant == "no_splice"


def test_executor_stale_decision_fails_and_leaves_estimate_untouched(client, agent_client, session):
    order = make_order(session)
    rules_payload = rules_to_json(demo_rules())
    set_material_rules(session, SYS, rules_payload)
    replace_order_parts(session, SYS, order.id, _small_parts())
    session.commit()

    agent = agent_client("dispatcher")
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").json()
    fp1 = preview["fingerprint"]
    cost1 = _variant_cost(preview["data"], "no_splice")

    proposed = agent.post(
        "/api/v1/agent/actions/order.cutting.apply",
        json={
            "payload": {
                "order_id": str(order.id),
                "variant": "no_splice",
                "fingerprint": fp1,
                "max_cost": cost1,
            },
            "reason": "предложение по раскрою",
            "source_doc": f"cutting_plan:{order.id}:{fp1}",
        },
    )
    assert proposed.status_code == 201
    decision_id = proposed.json()["decision"]["id"]

    # Изменили правило до одобрения решения.
    changed_rules = {**rules_payload, "default": {**rules_payload["default"], "kerf_mm": 5}}
    assert client.put("/api/v1/settings/material-rules", json=changed_rules).status_code == 200

    approved = client.post(f"/api/v1/decisions/{decision_id}/approve", json={})
    assert approved.status_code == 200
    assert (approved.json()["status"], approved.json()["error"]) == ("failed", "cutting_plan_stale")
    session.expire_all()
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []
    stored_plan = session.get(OrderCuttingPlan, order.id)
    assert stored_plan is not None
    assert stored_plan.fingerprint == fp1
    assert stored_plan.applied_variant is None


def test_executor_max_cost_exceeded_fails_and_leaves_estimate_untouched(client, agent_client, session):
    order = make_order(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    replace_order_parts(session, SYS, order.id, _small_parts())
    session.commit()

    agent = agent_client("dispatcher")
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").json()
    fp = preview["fingerprint"]
    real_cost = D(_variant_cost(preview["data"], "no_splice"))

    proposed = agent.post(
        "/api/v1/agent/actions/order.cutting.apply",
        json={
            "payload": {
                "order_id": str(order.id),
                "variant": "no_splice",
                "fingerprint": fp,
                "max_cost": str(real_cost - D("0.01")),
            },
            "reason": "предложение со старой ценой",
            "source_doc": f"cutting_plan:{order.id}:{fp}",
        },
    )
    assert proposed.status_code == 201
    decision_id = proposed.json()["decision"]["id"]

    approved = client.post(f"/api/v1/decisions/{decision_id}/approve", json={})
    assert approved.status_code == 200
    assert (approved.json()["status"], approved.json()["error"]) == ("failed", "cutting_cost_changed")
    session.expire_all()
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []
    stored_plan = session.get(OrderCuttingPlan, order.id)
    assert stored_plan is not None
    assert stored_plan.fingerprint == fp
    assert stored_plan.applied_variant is None
    assert client.get(f"/api/v1/orders/{order.id}/cutting-plan").json()["proposed"] is False


def test_proposed_flag_across_decision_statuses(client, agent_client, session):
    make_shop(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    parts = _small_parts()
    agent = agent_client("dispatcher")

    def _new_order(suffix: str):
        order = make_order(session, number=f"PROP-{suffix}")
        replace_order_parts(session, SYS, order.id, parts)
        session.commit()
        return order

    def _propose_for(order, *, max_cost: str = "50000.00", now: datetime | None = None) -> str:
        from bulat.autonomy.executors import EXECUTORS

        fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
        payload = EXECUTORS["order.cutting.apply"].payload.model_validate({
            "order_id": str(order.id),
            "variant": "no_splice",
            "fingerprint": fp,
            "max_cost": max_cost,
        })
        decision = decisions_service.propose(
            session,
            Actor("agent", "dispatcher"),
            "order.cutting.apply",
            payload,
            reason="раскрой",
            source_doc=f"cutting_plan:{order.id}:{fp}",
            now=now or datetime.now(timezone.utc),
        )
        session.commit()
        return str(decision.id)

    # pending -> proposed True; rejected -> proposed True.
    order_pending_reject = _new_order("1")
    assert cutting_state(session, order_pending_reject.id)["proposed"] is False
    fp_1 = input_fingerprint(order_parts(session, order_pending_reject.id), material_rules(session))
    dec_1 = agent.post(
        "/api/v1/agent/actions/order.cutting.apply",
        json={
            "payload": {
                "order_id": str(order_pending_reject.id),
                "variant": "no_splice",
                "fingerprint": fp_1,
                "max_cost": "50000.00",
            },
            "reason": "раскрой",
            "source_doc": f"cutting_plan:{order_pending_reject.id}:{fp_1}",
        },
    ).json()["decision"]["id"]
    assert client.get(f"/api/v1/orders/{order_pending_reject.id}/cutting-plan").json()["proposed"] is True
    assert client.post(f"/api/v1/decisions/{dec_1}/reject", json={"note": "не нужно"}).status_code == 200
    assert client.get(f"/api/v1/orders/{order_pending_reject.id}/cutting-plan").json()["proposed"] is True

    # failed -> proposed False.
    order_failed = _new_order("2")
    dec_2 = _propose_for(order_failed, max_cost="0.01")
    assert client.get(f"/api/v1/orders/{order_failed.id}/cutting-plan").json()["proposed"] is True
    assert client.post(f"/api/v1/decisions/{dec_2}/approve", json={}).json()["status"] == "failed"
    assert client.get(f"/api/v1/orders/{order_failed.id}/cutting-plan").json()["proposed"] is False

    # expired -> proposed True.
    order_expired = _new_order("3")
    _propose_for(order_expired, now=datetime.now(timezone.utc) - timedelta(days=40))
    assert decisions_service.expire_overdue(session, datetime.now(timezone.utc)) == 1
    session.commit()
    assert cutting_state(session, order_expired.id)["proposed"] is True

    # approved -> proposed True.
    order_approved = _new_order("4")
    dec_4 = _propose_for(order_approved)
    assert client.post(f"/api/v1/decisions/{dec_4}/approve", json={}).json()["status"] == "approved"
    assert cutting_state(session, order_approved.id)["proposed"] is True


def test_proposed_flag_matches_payload_regardless_of_source_doc(client, session):
    from bulat.autonomy.executors import EXECUTORS

    make_shop(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    parts = _small_parts()

    def _new_order(suffix: str):
        order = make_order(session, number=f"PROP-SRC-{suffix}")
        replace_order_parts(session, SYS, order.id, parts)
        session.commit()
        return order

    def _propose_raw(order, *, fp: str, source_doc: str | None, max_cost: str = "50000.00"):
        payload = EXECUTORS["order.cutting.apply"].payload.model_validate({
            "order_id": str(order.id),
            "variant": "no_splice",
            "fingerprint": fp,
            "max_cost": max_cost,
        })
        decision = decisions_service.propose(
            session,
            Actor("agent", "dispatcher"),
            "order.cutting.apply",
            payload,
            reason="раскрой",
            source_doc=source_doc,
            now=datetime.now(timezone.utc),
        )
        session.commit()
        return decision

    # Без source_doc -> proposed True.
    order_no_doc = _new_order("1")
    fp1 = input_fingerprint(order_parts(session, order_no_doc.id), material_rules(session))
    _propose_raw(order_no_doc, fp=fp1, source_doc=None)
    assert cutting_state(session, order_no_doc.id)["proposed"] is True

    # Произвольный source_doc -> proposed True.
    order_custom_doc = _new_order("2")
    fp2 = input_fingerprint(order_parts(session, order_custom_doc.id), material_rules(session))
    _propose_raw(order_custom_doc, fp=fp2, source_doc="custom:arbitrary:doc")
    assert cutting_state(session, order_custom_doc.id)["proposed"] is True

    # Другой fingerprint (даже с source_doc под текущий fp) -> proposed False.
    order_other_fp = _new_order("3")
    fp3 = input_fingerprint(order_parts(session, order_other_fp.id), material_rules(session))
    _propose_raw(order_other_fp, fp="0" * 64, source_doc=f"cutting_plan:{order_other_fp.id}:{fp3}")
    assert cutting_state(session, order_other_fp.id)["proposed"] is False

    # Статус failed (даже без source_doc / с произвольным source_doc) -> proposed False.
    order_failed = _new_order("4")
    fp4 = input_fingerprint(order_parts(session, order_failed.id), material_rules(session))
    dec_failed = _propose_raw(order_failed, fp=fp4, source_doc=None, max_cost="0.01")
    assert client.post(f"/api/v1/decisions/{dec_failed.id}/approve", json={}).json()["status"] == "failed"
    assert cutting_state(session, order_failed.id)["proposed"] is False


def test_concurrent_apply_serializes_and_leaves_one_cutting_line(pg_server, monkeypatch):
    import threading
    import time as clock
    from pathlib import Path
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine
    from bulat.db.session import BulatSession

    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "0")
    pg_server.psql("CREATE DATABASE bulat_cutting_race;")
    database_url = pg_server.get_uri("bulat_cutting_race").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")

    engine_a = create_engine(database_url)
    engine_b = create_engine(database_url)
    try:
        with BulatSession(bind=engine_a) as s:
            make_shop(s)
            set_material_rules(s, SYS, rules_to_json(demo_rules()))
            order = make_order(s, number="RACE-CUT-1")
            replace_order_parts(s, SYS, order.id, _small_parts())
            fp = input_fingerprint(order_parts(s, order.id), material_rules(s))
            order_id = order.id
            s.commit()

        a_applied, release = threading.Event(), threading.Event()
        outcomes: dict[str, object] = {}

        def run_a():
            with BulatSession(bind=engine_a) as s:
                try:
                    outcomes["a"] = apply_cutting_variant(
                        s,
                        SYS,
                        order_id,
                        variant="no_splice",
                        fingerprint=fp,
                        compute_if_missing=True,
                    )
                    a_applied.set()
                    release.wait(timeout=10)
                    s.commit()
                except Exception as exc:  # noqa: BLE001
                    outcomes["a"] = exc
                    a_applied.set()

        def run_b():
            with BulatSession(bind=engine_b) as s:
                try:
                    outcomes["b"] = apply_cutting_variant(
                        s,
                        SYS,
                        order_id,
                        variant="splice",
                        fingerprint=fp,
                        compute_if_missing=True,
                    )
                    s.commit()
                except Exception as exc:  # noqa: BLE001
                    outcomes["b"] = exc

        thread_a = threading.Thread(target=run_a)
        thread_a.start()
        assert a_applied.wait(timeout=10)
        thread_b = threading.Thread(target=run_b)
        thread_b.start()
        clock.sleep(0.3)
        release.set()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)
        assert not thread_a.is_alive() and not thread_b.is_alive()

        assert isinstance(outcomes["a"], dict), outcomes["a"]
        assert isinstance(outcomes["b"], dict), outcomes["b"]

        with BulatSession(bind=engine_a) as s:
            cutting_lines = s.scalars(
                select(OrderCostLine).where(
                    OrderCostLine.order_id == order_id,
                    OrderCostLine.source == CostSource.CUTTING,
                )
            ).all()
            assert len(cutting_lines) == 1
            assert cutting_lines[0].note == "Раскрой: со стыками"
            plan = s.get(OrderCuttingPlan, order_id)
            assert plan is not None
            assert plan.applied_variant == "splice"
    finally:
        engine_a.dispose()
        engine_b.dispose()
