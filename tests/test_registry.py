import re
from pathlib import Path
from uuid import uuid4

from fastapi.routing import APIRoute, iter_route_contexts
from sqlalchemy import select, text

import bulat
from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import ACTIONS, AGENT_READABLE, ANY_HUMAN, FLOOR, JOURNAL_ONLY, OFFICE, OWNER, REVIEWERS
from bulat.db.models import JournalEntry, ShopSettings
from bulat.domain import EntrySource, UserRole
from bulat.services.autonomy import effective_stage
from factories import make_order, make_section, make_shop


PREFIX = "/api/v1"
MUTATING = {"POST", "PUT", "DELETE", "PATCH"}
MUTATING_EXEMPT = {"/api/v1/auth/login", "/api/v1/auth/logout", "/api/v1/agent/actions/{name}",
                   "/api/v1/worker/sign-in", "/api/v1/worker/tablet/pin"}
GET_EXEMPT = {"/api/v1/templates/estimate.xlsx", "/api/v1/templates/parts.xlsx", "/api/v1/health"}
INTAKE_ACTIONS = {
    "inquiry.intake.upload": "Загрузка проекта заявки",
    "inquiry.intake.edit": "Сверка разбора проекта",
    "inquiry.intake.accept": "Приём ведомости из проекта",
    "inquiry.intake.cancel": "Отмена разбора проекта",
    "inquiry.intake.file_delete": "Удаление файла проекта",
}
# Ответы модели по разбору проекта: действия только агента (маршрута человека нет), по умолчанию исполняются сразу.
INTAKE_MODEL_ACTIONS = {
    "inquiry.intake.model_columns": "Разметка колонок разбора моделью",
    "inquiry.intake.model_page": "Строки страницы-скана от модели",
}

NEVER_SIX = {"order.create", "order.payment_stages.replace", "worker.create", "pay_rate.add", "piece_rate.add",
             "action.set_stage", "invoice.act.create", "invoice.upd.create"}
AGENT_ACTIONS = {
    "operation.allocate", "operation.unallocate", "allocation.run", "allocation_rule.create",
    "allocation_rule.deactivate", "allocation_rule.move", "invoice.create", "invoice.issue", "invoice.cancel",
    "order.create", "order.payment_stages.replace", "order.cutting.apply", "pay_rate.add", "piece_rate.add",
    "action.set_stage", "reminder.send", "invoice.export", "invoice.act.create", "invoice.upd.create",
    "inquiry.create", "inquiry.update",
    "inquiry.metal.set", "inquiry.metal.compute", "inquiry.submit", "task.plan_day",
    "inquiry.intake.model_columns", "inquiry.intake.model_page",
    "offer.create", "offer.update",
}
MEDIUM_NINE = {
    "operation.allocate", "operation.unallocate", "allocation.run", "allocation_rule.create",
    "allocation_rule.deactivate", "allocation_rule.move", "invoice.create", "statement.import", "reminder.send",
    "invoice.export", "order.cutting.apply",
}


def _marks(dependant, attr):
    found = []
    for dependency in dependant.dependencies:
        call = dependency.call
        if call is not None and hasattr(call, attr):
            found.append(getattr(call, attr))
        found.extend(_marks(dependency, attr))
    return found


def _body(response):
    return response.status_code, response.json()


def test_registry_shape():
    assert len(ACTIONS) == 116
    assert not set(ACTIONS) & JOURNAL_ONLY
    assert len(JOURNAL_ONLY) == 16
    assert "crm.import" in JOURNAL_ONLY
    for key, spec in ACTIONS.items():
        assert spec.name == key
        assert spec.risk in {"low", "medium", "high"}
        assert spec.roles


def test_work_task_actions():
    for prefix, actions, roles in (
        ("task", ("create", "update", "issue", "carry", "cancel", "unblock", "accept", "return"), ANY_HUMAN),
        ("task", ("start", "submit", "block"), FLOOR),
        ("block_reason", ("create", "update"), OWNER),
    ):
        for action in actions:
            spec = ACTIONS[f"{prefix}.{action}"]
            assert (spec.roles, spec.risk, spec.agent) == (roles, "low", False)


def test_demo_reset_action():
    spec = ACTIONS["demo.reset"]
    assert (spec.roles, spec.agent, spec.risk) == (OWNER, False, "high")
    assert spec.name not in EXECUTORS


def test_user_management_actions():
    for name in ("user.add", "user.passwd", "user.deactivate", "user.unlock"):
        spec = ACTIONS[name]
        assert (spec.roles, spec.risk, spec.agent, spec.never, spec.default_stage) == (
            OWNER, "low", False, None, 1,
        )
        assert name not in JOURNAL_ONLY
        assert name not in EXECUTORS


def test_own_password_action():
    spec = ACTIONS["auth.password"]
    assert (spec.roles, spec.risk, spec.agent, spec.never, spec.default_stage) == (
        ANY_HUMAN, "low", False, None, 1,
    )
    assert spec.name not in JOURNAL_ONLY
    assert spec.name not in EXECUTORS


def test_feedback_actions():
    # Отзывы (план 42): не действия агента, пути отзывов агенту и MCP не видны.
    expected = {
        "feedback.create": ("Отзыв", ANY_HUMAN),
        "feedback.submit": ("Отзыв с устройства", ACTIONS["time_entry.submit"].roles),
        "feedback.status": ("Статус отзыва", OWNER),
        "feedback.file_add": ("Вложение к отзыву", ANY_HUMAN),
        "feedback.file_submit": ("Вложение к отзыву с устройства", ACTIONS["time_entry.submit"].roles),
    }
    for name, (title, roles) in expected.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.agent, spec.never, spec.default_stage) == (
            title, roles, "low", False, None, 1,
        )
        assert name not in EXECUTORS
    assert not {path for path in AGENT_READABLE if "feedback" in path}


def test_quote_reference_actions():
    titles = {
        "tariff.add": "Тариф за тонну",
        "operation.create": "Операция",
        "operation_rate.add": "Цена часа операции",
        "shop.load_factor": "Коэффициент загрузки по умолчанию",
        "shop.metal_markup": "Наценка на металл",
    }
    for name, title in titles.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.agent) == (title, OWNER, False)
    assert {"/settings/tariffs", "/settings/operations", "/settings/load-factor",
            "/settings/metal-markup"} <= AGENT_READABLE


def test_offer_readiness_is_agent_readable():
    assert "/settings/offer-readiness" in AGENT_READABLE


def test_inquiry_actions():
    actions = {
        "inquiry.create": ("Заявка", True),
        "inquiry.update": ("Правка заявки", True),
        "inquiry.parts.replace": ("Ведомость деталей заявки", False),
        "inquiry.metal.set": ("Режим и ручная сумма металла заявки", True),
        "inquiry.metal.compute": ("Расчёт раскроя заявки", True),
    }
    for name, (title, agent) in actions.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.agent, spec.never) == (title, OFFICE, "low", agent, None)
    assert {"/inquiries", "/inquiries/{inquiry_id}", "/inquiries/{inquiry_id}/parts",
            "/inquiries/{inquiry_id}/metal"} <= AGENT_READABLE
    assert "/inquiries/{inquiry_id}/metal-need.xlsx" not in AGENT_READABLE
    for name in ("inquiry.update", "inquiry.metal.set"):
        schema = EXECUTORS[name].payload.model_json_schema()
        assert "revision" in schema["required"]
        revision = schema["properties"]["revision"]
        assert (revision["type"], revision["minimum"]) == ("integer", 1)
    metal_schema = EXECUTORS["inquiry.metal.set"].payload.model_json_schema()
    assert "manual_amount" in metal_schema["required"]
    manual_amount = metal_schema["properties"]["manual_amount"]
    assert "default" not in manual_amount
    assert {choice["type"] for choice in manual_amount["anyOf"]} == {"string", "integer", "null"}


def test_inquiry_intake_actions():
    assert {name for name in ACTIONS if name.startswith("inquiry.intake.")} == set(INTAKE_ACTIONS) | set(
        INTAKE_MODEL_ACTIONS)
    for name, title in INTAKE_ACTIONS.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.agent) == (title, OFFICE, False)
        assert name not in EXECUTORS


def test_inquiry_intake_model_actions():
    for name, title in INTAKE_MODEL_ACTIONS.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.never) == (title, OFFICE, "low", None)
        assert spec.agent is True
        assert spec.default_stage == 2
        assert name in EXECUTORS
    assert {spec.default_stage for name, spec in ACTIONS.items() if name not in INTAKE_MODEL_ACTIONS} == {1}
    assert {"/intake-work", "/inquiries/{inquiry_id}/intake/pages/{page}/image"} <= AGENT_READABLE


def test_mcp_hidden():
    from bulat.autonomy.registry import MCP_HIDDEN
    from bulat.mcp.server import ACT_TOOLS, READ_TOOLS, act_tool_name

    assert MCP_HIDDEN == {
        "/intake-work", "/inquiries/{inquiry_id}/intake/pages/{page}/image", "/order-types", "/day-plan/input",
        *INTAKE_MODEL_ACTIONS,
    }
    hidden_tools = {act_tool_name(name) for name in INTAKE_MODEL_ACTIONS}
    assert hidden_tools == {"act_inquiry_intake_model_columns", "act_inquiry_intake_model_page"}
    assert not hidden_tools & set(ACT_TOOLS)
    assert {tool.path for tool in READ_TOOLS.values()} == AGENT_READABLE - MCP_HIDDEN


def test_inquiry_intake_revision_request_schema(client):
    schema = client.app.openapi()
    paths = schema["paths"]
    models = schema["components"]["schemas"]
    base = f"{PREFIX}/inquiries/{{inquiry_id}}"

    cancel = paths[f"{base}/intake/cancel"]["post"]["requestBody"]
    assert cancel["required"] is True
    cancel_model = models[cancel["content"]["application/json"]["schema"]["$ref"].rsplit("/", 1)[-1]]
    assert cancel_model["required"] == ["revision"]
    assert cancel_model["properties"]["revision"]["type"] == "integer"

    upload = paths[f"{base}/project-files"]["post"]["requestBody"]["content"]["multipart/form-data"]["schema"]
    upload_model = models[upload["$ref"].rsplit("/", 1)[-1]]
    assert upload_model["required"] == ["file"]
    assert {variant["type"] for variant in upload_model["properties"]["revision"]["anyOf"]} == {"integer", "null"}


def test_technologist_office_and_reviewer_roles():
    assert OFFICE == frozenset({UserRole.OWNER, UserRole.STAFF, UserRole.TECHNOLOGIST})
    assert REVIEWERS == frozenset({UserRole.OWNER, UserRole.TECHNOLOGIST})
    for spec in ACTIONS.values():
        if UserRole.STAFF in spec.roles:
            assert UserRole.TECHNOLOGIST in spec.roles, spec.name


def test_inquiry_review_actions():
    expected = {
        "inquiry.submit": ("Отправка заявки на проверку", OFFICE, "low", True),
        "inquiry.confirm": ("Подтверждение предрасчёта", REVIEWERS, "high", False),
        "inquiry.return": ("Возврат предрасчёта", REVIEWERS, "low", False),
        "inquiry.reopen": ("Переоткрытие заявки", OFFICE, "low", False),
    }
    for name, contract in expected.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.agent) == contract
        assert spec.never is None


def test_never_classes_exact():
    assert {n: a.never for n, a in ACTIONS.items() if a.never} == {
        "order.create": 3, "order.payment_stages.replace": 3, "worker.create": 4, "pay_rate.add": 4,
        "piece_rate.add": 4, "action.set_stage": 7, "invoice.act.create": 2, "invoice.upd.create": 2,
        "inquiry.create_order": 3, "offer.issue": 3, "offer.send": 3, "offer.accept": 3, "offer.decline": 3,
    }


def test_inquiry_outcome_actions():
    for name, title, risk in (
        ("inquiry.create_order", "Заказ из заявки", "high"),
        ("inquiry.close", "Исход заявки", "low"),
    ):
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.agent) == (title, OFFICE, risk, False)


def test_offer_actions():
    expected = {
        "offer.create": ("Черновик КП", OFFICE, "low", True, None),
        "offer.update": ("Правка черновика КП", OFFICE, "low", True, None),
        "offer.issue": ("Выпуск КП", OFFICE, "high", False, 3),
        "offer.send": ("Отправка КП", OFFICE, "high", False, 3),
        "offer.accept": ("Принятие КП", OFFICE, "high", False, 3),
        "offer.decline": ("Отказ от КП", OFFICE, "high", False, 3),
    }
    for name, contract in expected.items():
        spec = ACTIONS[name]
        assert (spec.title, spec.roles, spec.risk, spec.agent, spec.never) == contract
        assert spec.default_stage == 1


def test_agent_actions_exact():
    agent = {n for n, a in ACTIONS.items() if a.agent}
    assert agent == AGENT_ACTIONS == set(EXECUTORS)
    assert "worker.create" not in agent


def test_risk_levels():
    assert {n for n, a in ACTIONS.items() if a.risk == "high"} == NEVER_SIX | {
        "demo.reset", "invoice.issue", "invoice.cancel", "worker.badge.issue", "worker.pin.set", "tablet.enroll", "inquiry.confirm",
        "inquiry.create_order", "offer.issue", "offer.send", "offer.accept", "offer.decline",
    }
    assert {n for n, a in ACTIONS.items() if a.risk == "medium"} == MEDIUM_NINE


def test_every_action_literal_in_src_is_registered():
    # Имя действия журнала — с хотя бы одной точкой: argparse action="store_true" в cli.py — не действие (R8).
    acting_name = re.compile(r'action="([a-z_]+(?:\.[a-z_]+)+)"')
    route_name = re.compile(r'human_action\("([a-z_.]+)"\)')
    found = set()
    for path in Path(bulat.__file__).parent.rglob("*.py"):
        source = path.read_text(encoding="utf-8")
        found |= set(acting_name.findall(source)) | set(route_name.findall(source))
    assert found
    assert found <= set(ACTIONS) | JOURNAL_ONLY, sorted(found - set(ACTIONS) - JOURNAL_ONLY)


def test_route_completeness(client):
    # FastAPI 0.162 держит подключённые роутеры как _IncludedRouter: APIRoute с префиксом видны только через
    # iter_route_contexts. Голый обход app.routes их не находит, и тест прошёл бы вхолостую.
    routes = [route for route in iter_route_contexts(client.app.routes) if isinstance(route.original_route, APIRoute)]
    assert len(routes) > 40
    used = set()
    for route in routes:
        actions = _marks(route.dependant, "__bulat_action__")
        readers = _marks(route.dependant, "__bulat_reader__")
        if route.methods & MUTATING:
            used.update(actions)
            if route.path in MUTATING_EXEMPT:
                continue
            if route.path == PREFIX + "/order-types/{type_id}" and route.methods == {"PATCH"}:
                assert sorted(actions) == ["order_type.archive", "order_type.rename"]
            else:
                assert len(actions) == 1, (route.path, route.methods, actions)
            assert set(actions) <= ACTIONS.keys(), (route.path, actions)
        if "GET" in route.methods:
            if route.path in GET_EXEMPT:
                continue
            assert len(readers) == 1, (route.path, readers)
            assert route.path.startswith(PREFIX), route.path
            assert readers[0] is (route.path[len(PREFIX):] in AGENT_READABLE), route.path
    # Ответы модели по разбору проекта идут только путём агента: маршрута человека у них нет.
    assert used | set(INTAKE_MODEL_ACTIONS) | {"task.plan_day"} == set(ACTIONS)
    assert not used & set(INTAKE_MODEL_ACTIONS)


def test_estimate_import_roles_equal():
    assert ACTIONS["order.sections.replace"].roles == ACTIONS["order.cost_lines.replace"].roles


def test_role_forbidden(client_as, session):
    section = make_section(session)
    order = make_order(session)
    staff = client_as("staff", login="staff-1")
    master = client_as("master", login="master-1", section=section)
    owner = client_as("owner", login="owner-1")
    worker = {"full_name": "Тестовый работник", "personnel_no": "T-ROLE-1", "section_id": str(section.id)}
    assert _body(staff.post("/api/v1/workers", json=worker)) == (403, {"error": "role_forbidden"})
    order_body = {"number": "T-ROLE", "legal_entity_id": str(order.legal_entity_id),
                  "counterparty_id": str(order.counterparty_id),
                  "title": "Заказ", "price_net": "1000", "vat_rate": "0.20"}
    assert _body(master.post("/api/v1/orders", json=order_body)) == (403, {"error": "role_forbidden"})
    entry = {"id": str(uuid4()), "worker_id": str(uuid4()), "order_id": str(order.id), "section_id": str(section.id),
             "source": EntrySource.TABLET.value, "work_date": "2026-11-02", "hours": "8"}
    assert _body(staff.post("/api/v1/time-entries", json=entry)) == (403, {"error": "role_forbidden"})
    assert owner.post("/api/v1/workers", json=worker).status_code == 201


def test_agent_token_on_human_route_403(agent_client):
    agent = agent_client()
    humans_only = (403, {"error": "humans_only"})
    assert _body(agent.post("/api/v1/orders", json={})) == humans_only
    assert _body(agent.put("/api/v1/actions/operation.allocate/stage", json={"stage": 2})) == humans_only
    assert _body(agent.post("/api/v1/holidays", json={"day": "2026-11-04", "name": "Праздник"})) == humans_only


def test_agent_reads_only_agent_readable(agent_client):
    agent = agent_client()
    assert agent.get("/api/v1/orders").status_code == 200
    for path in ("/api/v1/workers", "/api/v1/sections/load?from=2026-11-02", "/api/v1/coefficients"):
        assert _body(agent.get(path)) == (403, {"error": "humans_only"}), path


def test_requisites_actions():
    for name in ("legal_entity.requisites", "counterparty.requisites", "legal_entity.tax_id", "counterparty.tax_id"):
        spec = ACTIONS[name]
        assert (spec.roles, spec.risk, spec.agent, spec.never) == (OFFICE, "low", False, None)


def test_list_actions_default_stage_1(client):
    response = client.get("/api/v1/actions")
    assert response.status_code == 200
    rows = {row["name"]: row for row in response.json()}
    assert len(response.json()) == 116
    for name in ("user.add", "user.passwd", "user.deactivate", "user.unlock", "auth.password"):
        assert rows[name]["stage"] is None
        assert rows[name]["agent"] is False
    assert all(rows[name]["stage"] is None for name in INTAKE_ACTIONS)
    assert all(rows[name]["stage"] == 2 for name in INTAKE_MODEL_ACTIONS)
    assert {row["stage"] for row in rows.values() if row["agent"] and row["name"] not in INTAKE_MODEL_ACTIONS} == {1}
    assert rows["inquiry.submit"]["stage"] == 1
    assert all(rows[name]["stage"] is None for name in ("inquiry.confirm", "inquiry.return", "inquiry.reopen"))
    assert rows["inquiry.create_order"]["stage"] is None
    assert rows["inquiry.close"]["stage"] is None
    assert rows["offer.create"]["stage"] == 1
    assert rows["offer.update"]["stage"] == 1
    assert rows["offer.issue"]["stage"] is None
    assert all(rows[name]["stage"] is None for name in ("offer.send", "offer.accept", "offer.decline"))
    assert rows["operation.allocate"]["stage"] == 1
    assert rows["order.cutting.apply"]["stage"] == 1
    assert rows["order.cutting.compute"]["stage"] is None
    assert rows["invoice.export"]["stage"] == 1
    assert rows["invoice.act.create"]["stage"] == 1
    assert rows["invoice.upd.create"]["stage"] == 1
    assert rows["section.create"]["stage"] is None


def test_list_actions_clamps_forged_stage(client, session):
    session.execute(text("INSERT INTO action_stages (action, stage, updated_at) VALUES ('order.create', 2, now())"))
    rows = {row["name"]: row for row in client.get("/api/v1/actions").json()}
    assert rows["order.create"]["stage"] == 1
    assert effective_stage(session, "order.create") == 1


def test_set_stage_owner_and_journal(client, client_as, session):
    response = client.put("/api/v1/actions/operation.allocate/stage", json={"stage": 2})
    assert _body(response) == (200, {"name": "operation.allocate", "stage": 2})
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "action.set_stage")).one()
    assert entry.actor == "human:test"
    staff = client_as("staff", login="staff-1")
    assert _body(staff.put("/api/v1/actions/operation.allocate/stage", json={"stage": 1})) == (
        403, {"error": "role_forbidden"})


def test_set_stage_rejects(client):
    put = lambda name, body: client.put(f"/api/v1/actions/{name}/stage", json=body)
    assert _body(put("order.create", {"stage": 2})) == (422, {"error": "never_above_stage_1"})
    assert put("order.create", {"stage": 0}).status_code == 200
    assert _body(put("section.create", {"stage": 1})) == (422, {"error": "action_not_for_agents"})
    assert _body(put("no.such", {"stage": 1})) == (404, {"error": "unknown_action"})
    response = put("operation.allocate", {"stage": 3})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"


def test_decision_ttl_route(client, client_as, session):
    make_shop(session)
    response = client.put("/api/v1/shop/decision-ttl", json={"days": 14})
    assert _body(response) == (200, {"days": 14})
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == "shop.decision_ttl")).one()
    for days in (0, 366):
        response = client.put("/api/v1/shop/decision-ttl", json={"days": days})
        assert response.status_code == 422
        assert response.json()["error"] == "invalid_request"
    staff = client_as("staff", login="staff-1")
    assert _body(staff.put("/api/v1/shop/decision-ttl", json={"days": 20})) == (403, {"error": "role_forbidden"})
    shop = client.put("/api/v1/shop", json={"name": "Тест-цех", "timezone": "Europe/Moscow"})
    assert shop.status_code == 200
    session.expire_all()
    assert session.get(ShopSettings, 1).decision_ttl_days == 14


def test_order_meta_actions():
    for key, title in {
        "order.meta": "Срок, ответственный и тип заказа", "order_type.add": "Тип заказа",
        "order_type.rename": "Правка типа заказа", "order_type.archive": "Архивация типа заказа",
    }.items():
        spec = ACTIONS[key]
        assert (spec.title, spec.roles, spec.risk, spec.agent) == (title, OFFICE, "low", False)
