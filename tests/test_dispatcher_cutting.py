import io
from decimal import Decimal as D

from sqlalchemy import func, select

from bulat.cutting.fingerprint import input_fingerprint
from bulat.cutting.model import PartLine, Rule, Rules, rules_to_json
from bulat.db.models import Decision, OrderCostLine, OrderCuttingPlan
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.dispatcher import cutting
from bulat.dispatcher.outcomes import CUTTING_KNOWN
from bulat.dispatcher.runner import DispatcherContext
from bulat.dispatcher.templates import rub
from bulat.domain import CostKind, CostLine, CostSource, OrderStatus
from bulat.imports.parts_table import parse_parts_table
from bulat.services.materials import (
    material_rules,
    order_parts,
    replace_order_parts,
    set_material_rules,
)
from bulat.services.orders import replace_cost_lines, set_order_status
from agent_helpers import ApiTransport, RecordingTransport
from factories import SYS, make_order, make_shop

MANUAL_MATERIALS_WARNING = "в смете есть материалы, внесённые вручную, — проверьте, не посчитан ли металл дважды"


def _demo_parts() -> list[PartLine]:
    return parse_parts_table(build_package()[FILES["parts"]], FILES["parts"])


def _small_parts() -> list[PartLine]:
    return [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))]


def _splice_parts() -> list[PartLine]:
    return [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 7000, 3, D("128.80"))]


def _ctx(agent):
    return DispatcherContext(
        api=RecordingTransport(ApiTransport(agent)),
        model=None,
        today=__import__("datetime").date(2026, 11, 23),
        stderr=io.StringIO(),
    )


def _set_stage(client, action, stage):
    assert client.put(f"/api/v1/actions/{action}/stage", json={"stage": stage}).status_code == 200


def _pending(client):
    response = client.get("/api/v1/decisions", params={"status": "pending"})
    assert response.status_code == 200
    return response.json()


def _decisions(session):
    return session.scalar(select(func.count()).select_from(Decision))


def _setup_order(
    session,
    *,
    number="Д-001",
    parts=None,
    rules: Rules | None = None,
    status: OrderStatus = OrderStatus.DRAFT,
    manual_materials: bool = False,
):
    make_shop(session)
    if rules is not None:
        set_material_rules(session, SYS, rules_to_json(rules))
    order = make_order(session, number=number)
    if parts:
        replace_order_parts(session, SYS, order.id, parts)
    if manual_materials:
        replace_cost_lines(session, SYS, order.id, [CostLine(CostKind.MATERIALS, D("50000.00"))])
    if status is not OrderStatus.DRAFT:
        set_order_status(session, SYS, order.id, OrderStatus.ACTIVE)
        if status is OrderStatus.CLOSED:
            set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    return order


def test_cutting_known_outcomes_set():
    assert CUTTING_KNOWN == frozenset({
        "proposed",
        "applied",
        "already_proposed",
        "already_applied",
        "no_parts",
        "not_draft",
        "uncuttable",
        "no_prices",
        "disabled",
    })


def test_cutting_stage1_proposes_and_second_run_already_proposed(session, client, agent_client):
    order = _setup_order(session, parts=_splice_parts(), rules=demo_rules())
    agent = agent_client("dispatcher")
    preview = agent.get(f"/api/v1/orders/{order.id}/cutting-plan/preview").json()
    fp = preview["fingerprint"]
    data = preview["data"]
    recommended = data["recommended"]
    by_key = {item["key"]: item for item in data["variants"]}
    rec_cost = by_key[recommended]["cost"]

    first = cutting.run(_ctx(agent))
    assert first.outcomes == {"proposed": 1}
    assert first.errors == 0
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []
    stored_plan = session.get(OrderCuttingPlan, order.id)
    assert stored_plan is not None
    assert stored_plan.fingerprint == fp
    assert stored_plan.applied_variant is None

    (decision,) = _pending(client)
    assert decision["action"] == "order.cutting.apply"
    assert decision["source_doc"] == f"cutting_plan:{order.id}:{fp}"
    assert decision["payload"] == {
        "order_id": str(order.id),
        "variant": recommended,
        "fingerprint": fp,
        "max_cost": rec_cost,
    }
    reason = decision["reason"]
    assert "\n" not in reason
    assert len(reason) <= 500
    assert f"{rub(D(by_key['no_splice']['cost']))} руб." in reason
    assert f"{rub(D(by_key['splice']['cost']))} руб." in reason
    assert f"{rub(D(data['flat']['cost']))} руб." in reason
    assert MANUAL_MATERIALS_WARNING not in reason

    second = cutting.run(_ctx(agent))
    assert second.outcomes == {"already_proposed": 1}
    assert second.errors == 0
    assert _decisions(session) == 1


def test_cutting_demo_package_proposes_single_line_reason(session, client, agent_client, monkeypatch):
    monkeypatch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "1")
    order = _setup_order(session, parts=_demo_parts(), rules=demo_rules())
    agent = agent_client("dispatcher")

    first = cutting.run(_ctx(agent))
    assert first.outcomes == {"proposed": 1}
    assert first.errors == 0
    (decision,) = _pending(client)
    fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
    assert decision["source_doc"] == f"cutting_plan:{order.id}:{fp}"
    reason = decision["reason"]
    assert "\n" not in reason
    assert len(reason) <= 500
    assert "без стыков:" in reason
    assert "со стыками:" in reason
    assert "плоская оценка" in reason
    assert f"{rub(D(decision['payload']['max_cost']))} руб." in reason

    second = cutting.run(_ctx(agent))
    assert second.outcomes == {"already_proposed": 1}
    assert _decisions(session) == 1


def test_cutting_rejected_silent_then_new_proposal_after_rule_change(session, client, agent_client):
    order = _setup_order(session, parts=_small_parts(), rules=demo_rules())
    agent = agent_client("dispatcher")

    assert cutting.run(_ctx(agent)).outcomes == {"proposed": 1}
    (first_decision,) = _pending(client)
    assert client.post(
        f"/api/v1/decisions/{first_decision['id']}/reject",
        json={"note": "пока не нужно"},
    ).status_code == 200

    # Пока детали и правила прежние — следующий прогон молчит.
    silent = cutting.run(_ctx(agent))
    assert silent.outcomes == {"already_proposed": 1}
    assert silent.errors == 0
    assert _decisions(session) == 1

    # После правки правила меняется отпечаток — появляется новое предложение.
    new_rules = rules_to_json(demo_rules())
    new_rules["default"]["kerf_mm"] = 5
    assert client.put("/api/v1/settings/material-rules", json=new_rules).status_code == 200

    reproposed = cutting.run(_ctx(agent))
    assert reproposed.outcomes == {"proposed": 1}
    assert reproposed.errors == 0
    assert _decisions(session) == 2
    (second_decision,) = _pending(client)
    new_fp = input_fingerprint(order_parts(session, order.id), material_rules(session))
    assert second_decision["source_doc"] == f"cutting_plan:{order.id}:{new_fp}"


def test_cutting_approve_creates_cost_line_and_next_run_already_applied(session, client, agent_client):
    order = _setup_order(session, parts=_splice_parts(), rules=demo_rules())
    agent = agent_client("dispatcher")

    assert cutting.run(_ctx(agent)).outcomes == {"proposed": 1}
    (decision,) = _pending(client)
    max_cost = D(decision["payload"]["max_cost"])

    approved = client.post(f"/api/v1/decisions/{decision['id']}/approve", json={"note": "применить"})
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved"

    session.expire_all()
    lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert len(lines) == 1
    assert lines[0].kind is CostKind.MATERIALS
    assert lines[0].source is CostSource.CUTTING
    assert lines[0].amount == max_cost
    assert lines[0].note == "Раскрой: со стыками"

    after = cutting.run(_ctx(agent))
    assert after.outcomes == {"already_applied": 1}
    assert after.errors == 0


def test_cutting_stage2_applies_immediately(session, client, agent_client):
    order = _setup_order(session, parts=_small_parts(), rules=demo_rules())
    _set_stage(client, "order.cutting.apply", 2)
    agent = agent_client("dispatcher")

    result = cutting.run(_ctx(agent))
    assert result.outcomes == {"applied": 1}
    assert result.errors == 0
    assert _decisions(session) == 0

    lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert len(lines) == 1
    assert lines[0].kind is CostKind.MATERIALS
    assert lines[0].source is CostSource.CUTTING

    again = cutting.run(_ctx(agent))
    assert again.outcomes == {"already_applied": 1}
    assert again.errors == 0


def test_cutting_stage0_disabled(session, client, agent_client):
    order = _setup_order(session, parts=_small_parts(), rules=demo_rules())
    _set_stage(client, "order.cutting.apply", 0)

    result = cutting.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"disabled": 1}
    assert result.errors == 0
    assert _decisions(session) == 0
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []


def test_cutting_non_draft_orders_skipped_without_cutting_reads(session, agent_client):
    active = _setup_order(session, number="Д-АКТ", parts=_small_parts(), rules=demo_rules(), status=OrderStatus.ACTIVE)
    closed = _setup_order(session, number="Д-ЗАК", parts=_small_parts(), rules=demo_rules(), status=OrderStatus.CLOSED)

    ctx = _ctx(agent_client("dispatcher"))
    result = cutting.run(ctx)
    assert result.outcomes == {"not_draft": 2}
    assert result.errors == 0
    assert _decisions(session) == 0
    for order_id in (active.id, closed.id):
        assert [call for call in ctx.api.calls if str(order_id) in call[1]] == []


def test_cutting_no_parts_skipped_without_preview(session, agent_client):
    order = _setup_order(session, parts=[], rules=demo_rules())
    ctx = _ctx(agent_client("dispatcher"))

    result = cutting.run(ctx)
    assert result.outcomes == {"no_parts": 1}
    assert result.errors == 0
    assert _decisions(session) == 0
    assert [call for call in ctx.api.calls if call[1] == f"/orders/{order.id}/cutting-plan/preview"] == []


def test_cutting_already_applied_by_human_skipped(session, client, agent_client):
    order = _setup_order(session, parts=_small_parts(), rules=demo_rules())
    computed = client.post(f"/api/v1/orders/{order.id}/cutting-plan").json()
    assert client.post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": computed["fingerprint"]},
    ).status_code == 200

    result = cutting.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"already_applied": 1}
    assert result.errors == 0
    assert _decisions(session) == 0


def test_cutting_no_prices_returns_no_prices(session, agent_client):
    _setup_order(session, parts=_small_parts(), rules=Rules())

    result = cutting.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"no_prices": 1}
    assert result.errors == 0
    assert _decisions(session) == 0


def test_cutting_uncuttable_returns_uncuttable(session, agent_client):
    no_splice_rules = Rules(
        default=Rule(stock_lengths_mm=(12000,), max_splices=0, price_per_tonne=D("90000")),
        flat_allowance=D("0.03"),
    )
    long_parts = [PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12300, 1, D("254.49"))]
    _setup_order(session, parts=long_parts, rules=no_splice_rules)

    result = cutting.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"uncuttable": 1}
    assert result.errors == 0
    assert _decisions(session) == 0


def test_cutting_manual_materials_warning_in_reason(session, client, agent_client):
    _setup_order(session, parts=_small_parts(), rules=demo_rules(), manual_materials=True)

    result = cutting.run(_ctx(agent_client("dispatcher")))
    assert result.outcomes == {"proposed": 1}
    assert result.errors == 0
    (decision,) = _pending(client)
    assert MANUAL_MATERIALS_WARNING in decision["reason"]
    assert "\n" not in decision["reason"]
    assert len(decision["reason"]) <= 500


class _CuttingActionTransport(ApiTransport):
    def __init__(self, client, answer):
        super().__init__(client)
        self.answer = answer

    def request(self, method, path, *, params=None, body=None):
        if (method, path) == ("POST", "/agent/actions/order.cutting.apply"):
            return self.answer
        return super().request(method, path, params=params, body=body)


def test_cutting_action_error_counted(session, agent_client):
    _setup_order(session, parts=_small_parts(), rules=demo_rules())
    ctx = DispatcherContext(
        api=_CuttingActionTransport(agent_client("dispatcher"), (409, {"error": "cutting_plan_stale"})),
        model=None,
        today=__import__("datetime").date(2026, 11, 23),
        stderr=io.StringIO(),
    )
    result = cutting.run(ctx)
    assert result.outcomes == {"cutting_plan_stale": 1}
    assert result.errors == 1
    assert "dispatcher: cutting: cutting_plan_stale" in ctx.stderr.getvalue().splitlines()
