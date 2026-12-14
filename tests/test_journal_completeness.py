"""Полнота журнала (§7.8 п. 5): каждое действие пишет запись с верным актором."""

from collections.abc import Callable
from datetime import date, datetime, timezone
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import ACTIONS
from bulat.cutting.fingerprint import input_fingerprint
from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import JournalEntry
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.domain import AccountKind, EntrySource, MoneyCategory, PayScheme, TaskStatus, UserRole
from bulat.journal import Actor
from bulat.services import decisions as decisions_service
from bulat.services.feedback import create_feedback
from bulat.services import invoices as invoices_service
from bulat.services.users import set_password
from bulat.services.accounts import AllocationInput, allocate_operation, create_account
from bulat.services.materials import compute_cutting_plan, material_rules, order_parts, replace_order_parts, set_material_rules
from bulat.services.orders import OrderSectionInput, replace_order_sections
from bulat.services.time_entries import StaffScope, TimeEntryInput, submit_time_entry
from bulat.services.worker_auth import enroll_tablet
from factories import (
    SYS, make_coefficients, make_counterparty, make_legal_entity, make_order, make_section, make_shop,
    make_tablet_token, make_task, make_worker, make_worker_token,
)
from test_inquiries import CREATE, PATH, TONNAGE, UPDATE
from test_inquiry_intake import set_mark_counts, upload_project
from test_never import NEVER_AGENT, VALID_PAYLOADS, _issued_elba_invoice, _operation, _rule, _shop, _uniq
from test_quote_refs import OPERATION, RATE, SETTINGS, TARIFF


# Открывает клиента пользователя j-<роль>; мастеру сценарий передаёт его участок.
ClientFactory = Callable[..., TestClient]

# Роль сценария — первая подходящая из этого порядка: офис и мастер проверяются там, где действие им открыто.
ROLE_ORDER = (UserRole.STAFF, UserRole.MASTER, UserRole.TECHNOLOGIST, UserRole.OWNER)


def _ok(response, status=200):
    assert response.status_code == status, (response.status_code, response.text)
    return response


def _shop_update(client: ClientFactory, s: Session) -> None:
    _ok(client().put("/api/v1/shop", json={"name": "Тест-цех", "timezone": "Europe/Moscow"}))


def _demo_reset(client, s):
    from bulat.demo.bootstrap import DEMO_SHOP

    http = client()
    _ok(http.put("/api/v1/shop", json={"name": DEMO_SHOP, "timezone": "Europe/Moscow"}))
    with pytest.MonkeyPatch.context() as env:
        env.setenv("BULAT_DEMO", "1")
        env.setenv("BULAT_DEMO_PASSWORD", "synthetic-journal-password")
        env.setenv("BULAT_DEMO_PIN", "593671")
        _ok(http.post("/api/v1/demo/reset"), 202)


def _user_add(client, s):
    http = client()
    login = _uniq("journal-user")
    _ok(http.post("/api/v1/users", json={
        "login": login, "display_name": "Сотрудник демо", "role": "staff", "password": "demo-password-1",
    }), 201)
    return http, login


def _user_passwd(client, s):
    http, login = _user_add(client, s)
    _ok(http.put(f"/api/v1/users/{login}/password", json={"password": "demo-password-2"}))


def _user_deactivate(client, s):
    http, login = _user_add(client, s)
    _ok(http.post(f"/api/v1/users/{login}/deactivate"))


def _user_unlock(client, s):
    http, login = _user_add(client, s)
    for _ in range(5):
        _ok(http.post("/api/v1/auth/login", json={"login": login, "password": "wrong-password"}), 401)
    response = _ok(http.post(f"/api/v1/users/{login}/unlock"))
    assert response.json()["locked"] is False


def _auth_password(client, s):
    http = client()
    login = _ok(http.get("/api/v1/auth/me")).json()["login"]
    set_password(s, SYS, login, "demo-password-1")
    # Пароль выдан до нового входа: прежний токен отозван административной сменой.
    response = _ok(http.post("/api/v1/auth/login", json={"login": login, "password": "demo-password-1"}))
    http.headers["Authorization"] = f"Bearer {response.json()['token']}"
    _ok(http.put("/api/v1/auth/password", json={
        "current_password": "demo-password-1", "new_password": "demo-password-2",
    }), 204)


def _shop_started_on(client, s):
    _shop(s)
    _ok(client().put("/api/v1/shop/started-on", json={"started_on": "2026-11-01"}))


def _shop_decision_ttl(client, s):
    _shop(s)
    _ok(client().put("/api/v1/shop/decision-ttl", json={"days": 14}))


def _shop_material_rules(client, s):
    _shop(s)
    _ok(client().put("/api/v1/settings/material-rules", json={"default": {"kerf_mm": 3}, "rules": []}))


def _holiday_add(client, s):
    _shop(s)
    _ok(client().post("/api/v1/holidays", json={"day": "2026-11-04", "name": "Праздник"}), 201)


def _coefficients_add(client, s):
    _shop(s)
    _ok(client().post("/api/v1/coefficients", json={"valid_from": "2026-11-01", "payroll_charges": "0.30",
                                                    "overhead": "0.50"}), 201)


def _legal_entity_create(client, s):
    _shop(s)
    _ok(client().post("/api/v1/legal-entities", json={"name": "ООО Демо", "tax_id": "0012345673",
                                                      "tax_branch_code": "001601001", "vat_mode": "vat"}), 201)


def _legal_entity_requisites(client, s):
    _shop(s)
    entity = make_legal_entity(s)
    _ok(client().put(f"/api/v1/legal-entities/{entity.id}/requisites", json={"bik": "004525001"}))


def _legal_entity_tax_id(client, s):
    _shop(s)
    entity = make_legal_entity(s)
    _ok(client().put(f"/api/v1/legal-entities/{entity.id}/tax-id", json={"tax_id": "0012345673",
                                                                         "tax_branch_code": "001601002"}))


def _section_create(client, s):
    _shop(s)
    _ok(client().post("/api/v1/sections", json={"name": _uniq("Уч"), "position": 1, "people": 2,
                                                "shift_hours": "8", "planned_rate": "450"}), 201)


def _section_update(client, s):
    section = make_section(s, _uniq("Уч"))
    _ok(client().put(f"/api/v1/sections/{section.id}", json={"name": _uniq("Уч"), "position": 2, "people": 3,
                                                             "shift_hours": "8", "planned_rate": "500"}))


def _account_create(client, s):
    _shop(s)
    _ok(client().post("/api/v1/accounts", json={"name": "Касса Демо", "kind": "cash"}), 201)


def _worker_create(client, s):
    section = make_section(s, _uniq("Уч"))
    _ok(client().post("/api/v1/workers", json={"full_name": "Тестовый работник", "personnel_no": _uniq("T"),
                                               "section_id": str(section.id)}), 201)


def _pay_rate_add(client, s):
    worker = make_worker(s, make_section(s, _uniq("Уч")), PayScheme.HOURLY, D("400"))
    _ok(client().post(f"/api/v1/workers/{worker.id}/pay-rates",
                      json={"valid_from": "2026-11-01", "scheme": "hourly", "amount": "500"}), 201)


def _piece_rate_add(client, s):
    section = make_section(s, _uniq("Уч"))
    _ok(client().post(f"/api/v1/sections/{section.id}/piece-rates",
                      json={"valid_from": "2026-11-01", "unit": "т", "rate": "2500"}), 201)


def _action_set_stage(client, s):
    _ok(client().put("/api/v1/actions/operation.allocate/stage", json={"stage": 2}))


def _counterparty_create(client, s):
    _shop(s)
    _ok(client().post("/api/v1/counterparties", json={"name": "Клиент Демо", "tax_id": "0098765437"}), 201)


def _counterparty_requisites(client, s):
    _shop(s)
    counterparty = make_counterparty(s)
    _ok(client().put(f"/api/v1/counterparties/{counterparty.id}/requisites", json={"address": "г. Демо"}))


def _counterparty_tax_id(client, s):
    _shop(s)
    counterparty = make_counterparty(s)
    _ok(client().put(f"/api/v1/counterparties/{counterparty.id}/tax-id", json={"tax_id": None}))


def _order_create(client, s):
    _shop(s)
    entity, counterparty = make_legal_entity(s), make_counterparty(s)
    _ok(client().post("/api/v1/orders", json={
        "number": _uniq("J"), "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id),
        "title": "Заказ", "price_net": "1000", "vat_rate": "0.20", "estimate_date": "2026-11-01",
    }), 201)


def _order(s, **kw):
    _shop(s)
    return make_order(s, number=_uniq("J"), **kw)


def _order_meta(client, s):
    order = _order(s)
    _ok(client().patch(f"/api/v1/orders/{order.id}/meta", json={"ready_by": "2027-02-11"}))


def _order_type_add(client, s):
    _ok(client().post("/api/v1/order-types", json={"name": "Сборка"}), 201)


def _change_type(client, s, **changes):
    from bulat.services.order_types import add_order_type
    row = add_order_type(s, SYS, name="Сборка")
    _ok(client().patch(f"/api/v1/order-types/{row.id}", json=changes))


def _order_status(client, s):
    order = _order(s)
    _ok(client().post(f"/api/v1/orders/{order.id}/status", json={"status": "active"}))


def _order_sections_replace(client, s):
    order, section = _order(s), make_section(s, _uniq("Уч"))
    _ok(client().put(f"/api/v1/orders/{order.id}/sections",
                     json=[{"section_id": str(section.id), "position": 1, "norm_hours": "100"}]))


def _order_section_complete(client, s):
    order, section = _order(s, active=True), make_section(s, _uniq("Уч"))
    replace_order_sections(s, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    _ok(client().post(f"/api/v1/orders/{order.id}/sections/{section.id}/complete",
                      json={"completed_at": "2026-11-15T12:00:00+03:00"}))


def _order_cost_lines_replace(client, s):
    order = _order(s)
    _ok(client().put(f"/api/v1/orders/{order.id}/cost-lines", json=[{"kind": "materials", "amount": "300000"}]))


def _order_parts_replace(client, s):
    order = _order(s)
    demo_xlsx = build_package()[FILES["parts"]]
    _ok(client().post(
        f"/api/v1/orders/{order.id}/parts-import",
        files={"file": (FILES["parts"], demo_xlsx, "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet")},
    ))


def _small_parts():
    return [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, D("92.00"))]


def _order_cutting_compute(client, s):
    order = _order(s)
    set_material_rules(s, SYS, rules_to_json(demo_rules()))
    replace_order_parts(s, SYS, order.id, _small_parts())
    _ok(client().post(f"/api/v1/orders/{order.id}/cutting-plan"))


def _order_cutting_apply(client, s):
    order = _order(s)
    set_material_rules(s, SYS, rules_to_json(demo_rules()))
    replace_order_parts(s, SYS, order.id, _small_parts())
    plan = compute_cutting_plan(s, SYS, order.id, budget_seconds=0)
    _ok(client().post(
        f"/api/v1/orders/{order.id}/cutting-plan/apply",
        json={"variant": "no_splice", "fingerprint": plan.fingerprint},
    ))


def _cutting_apply_payload(s):
    order = _order(s)
    set_material_rules(s, SYS, rules_to_json(demo_rules()))
    parts = _small_parts()
    replace_order_parts(s, SYS, order.id, parts)
    fp = input_fingerprint(order_parts(s, order.id), material_rules(s))
    return {"order_id": str(order.id), "variant": "no_splice", "fingerprint": fp, "max_cost": "50000.00"}


def _intake_inquiry(s, project):
    from io import BytesIO

    from bulat.services.inquiry_intake import upload_project as upload_service
    from test_inquiry_intake import project_pdf
    from test_never import _draft_inquiry

    inquiry = _draft_inquiry(s)
    content = project_pdf(project)
    upload_service(s, SYS, inquiry.id, BytesIO(content), project, max_bytes=len(content) + 1, replace=False)
    return str(inquiry.id)


def _intake_model_columns_payload(s):
    from test_inquiry_intake_model import IDENTITY

    return {"inquiry_id": _intake_inquiry(s, "unknown-headers.pdf"), "revision": 1, "table": "t1",
            "outcome": "mapped", "mapping": IDENTITY}


def _intake_model_page_payload(s):
    from test_inquiry_intake_model import PLATE, row

    return {"inquiry_id": _intake_inquiry(s, "scan-spec.pdf"), "revision": 1, "page": 2, "outcome": "rows",
            "tables": [{"mark": "Ф3", "units_ok": True, "rows": [row(PLATE)]}]}


def _plan_day_payload(s):
    section = make_section(s, _uniq("Уч"))
    worker = make_worker(s, section, PayScheme.HOURLY, D("400"))
    return {"date": "2026-11-12", "items": [{"worker_id": str(worker.id), "section_id": str(section.id), "order_id": None,
            "text": "Собрать раму", "norm_hours": "2.00", "rationale": "остаток нормы", "text_source": "template"}]}


AGENT_PAYLOADS = {
    "task.plan_day": _plan_day_payload,
    **{name: payload for name, payload in VALID_PAYLOADS.items() if ACTIONS[name].agent},
    "order.cutting.apply": _cutting_apply_payload,
    "inquiry.intake.model_columns": _intake_model_columns_payload,
    "inquiry.intake.model_page": _intake_model_page_payload,
}


def _order_payment_stages_replace(client, s):
    order = _order(s)
    _ok(client().put(f"/api/v1/orders/{order.id}/payment-stages", json=[{"name": "Аванс", "share": "1"}]))


def _order_cost_add(client, s):
    order = _order(s)
    _ok(client().post(f"/api/v1/orders/{order.id}/costs",
                      json={"kind": "materials", "amount": "1000", "day": "2026-11-12"}), 201)


def _statement_import(client, s):
    _shop(s)
    account = create_account(s, SYS, name=_uniq("Касса"), kind=AccountKind.CASH)
    _ok(client().post(f"/api/v1/accounts/{account.id}/statements", json={
        "period_start": "2026-11-01", "period_end": "2026-11-30",
        "operations": [{"day": "2026-11-02", "direction": "out", "amount": "10.00", "external_id": _uniq("op")}],
    }), 201)


def _operation_allocate(client, s):
    operation = _operation(s)
    _ok(client().put(f"/api/v1/operations/{operation.id}/allocation", json=[{"amount": "10.00", "category": "rent"}]))


def _operation_unallocate(client, s):
    operation = _operation(s)
    allocate_operation(s, SYS, operation.id, [AllocationInput(D("10.00"), MoneyCategory.RENT)])
    _ok(client().delete(f"/api/v1/operations/{operation.id}/allocation"), 204)


def _allocation_run(client, s):
    _shop(s)
    _ok(client().post("/api/v1/allocation/run"))


def _allocation_rule_create(client, s):
    _shop(s)
    _ok(client().post("/api/v1/allocation-rules", json={"name": "аренда", "category": "rent",
                                                        "purpose_contains": "аренда"}), 201)


def _allocation_rule_deactivate(client, s):
    _shop(s)
    rule = _rule(s)
    _ok(client().post(f"/api/v1/allocation-rules/{rule.id}/deactivate"))


def _allocation_rule_move(client, s):
    _shop(s)
    first, second = _rule(s), _rule(s)
    _ok(client().post(f"/api/v1/allocation-rules/{first.id}/move", json={"position": second.position}))


def _invoice_create(client, s):
    order = _order(s)
    _ok(client().post(f"/api/v1/orders/{order.id}/invoices", json={"amount": "1000.00", "issued_on": "2026-11-02"}),
        201)


def _draft_invoice(s):
    return invoices_service.create_invoice(s, SYS, _order(s).id, amount=D("1000.00"), issued_on=date(2026, 11, 2))


def _invoice_issue(client, s):
    invoice = _draft_invoice(s)
    _ok(client().post(f"/api/v1/invoices/{invoice.id}/issue"))


def _invoice_cancel(client, s):
    invoice = _draft_invoice(s)
    _ok(client().post(f"/api/v1/invoices/{invoice.id}/cancel"))


def _invoice_export(client, s):
    payload = _issued_elba_invoice(s)
    _ok(client().post(f"/api/v1/invoices/{payload['invoice_id']}/export"))


def _invoice_act_create(client, s):
    payload = _issued_elba_invoice(s)
    _ok(client().post(f"/api/v1/invoices/{payload['invoice_id']}/act"))


def _invoice_upd_create(client, s):
    payload = _issued_elba_invoice(s)
    _ok(client().post(f"/api/v1/invoices/{payload['invoice_id']}/upd"))


def _reminder_send(client, s):
    invoice = invoices_service.issue_invoice(s, SYS, _draft_invoice(s).id)
    _ok(client().post(f"/api/v1/invoices/{invoice.id}/reminders", json={"subject": "Напоминание", "body": "Текст"}),
        201)


def _floor(s):
    # Участок мастера, работник участка и активный заказ: отметки ставятся и утверждаются в своём участке.
    make_coefficients(s)
    section = make_section(s, _uniq("Уч"))
    worker = make_worker(s, section, PayScheme.HOURLY, D("400"))
    order = _order(s, active=True)
    return section, worker, order


def _entry(s, section, worker, order):
    entry = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 2),
                           hours=D("8"))
    submit_time_entry(s, SYS, entry)
    return entry


def _time_entry_submit(client, s):
    section, worker, order = _floor(s)
    _ok(client(section=section).post("/api/v1/time-entries", json={
        "id": str(uuid4()), "worker_id": str(worker.id), "order_id": str(order.id), "section_id": str(section.id),
        "source": "tablet", "work_date": "2026-11-02", "hours": "8",
    }), 201)


def _time_entry_approve(client, s):
    section, worker, order = _floor(s)
    _entry(s, section, worker, order)
    response = _ok(client(section=section).post("/api/v1/time-entries/approve",
                                                json={"section_id": str(section.id), "work_date": "2026-11-02"}))
    assert response.json()["approved"] == 1


def _time_entry_reject(client, s):
    section, worker, order = _floor(s)
    entry = _entry(s, section, worker, order)
    _ok(client(section=section).post(f"/api/v1/time-entries/{entry.id}/reject", json={"reason": "не тот заказ"}))


def _feedback_body(app="office"):
    return {"id": str(uuid4()), "kind": "idea", "text": "Вымышленный отзыв для журнала", "screen": "/orders",
            "app": app}


def _feedback_create(client, s):
    _ok(client().post("/api/v1/feedback", json=_feedback_body()), 201)


def _feedback_status(client, s):
    body = _feedback_body()
    create_feedback(s, SYS, id=UUID(body["id"]), kind="idea", text=body["text"], screen="/orders", app="office",
                    author_kind="human", author="journal-author", role="staff", version="unknown")
    s.commit()
    _ok(client().put(f"/api/v1/feedback/{body['id']}/status", json={"status": "done", "note": "Сделано"}))


JOURNAL_PNG = b"\x89PNG\r\n\x1a\n" + bytes(16)


def _feedback_file_add(client, s):
    http = client()
    body = _feedback_body()
    _ok(http.post("/api/v1/feedback", json=body), 201)
    _ok(http.post(f"/api/v1/feedback/{body['id']}/files", data={"id": str(uuid4())},
                  files={"file": ("kadr.png", JOURNAL_PNG, "image/png")}), 201)


def _material_line_add(client, s):
    order = _order(s)
    http = client()
    line = _ok(http.post(
        f"/api/v1/orders/{order.id}/material-lines",
        json={"material_name": "Лист 10", "unit": "kg", "need": "100"},
    ), 201).json()
    return http, line["id"]


def _material_line_update(client, s):
    http, line_id = _material_line_add(client, s)
    _ok(http.patch(f"/api/v1/material-lines/{line_id}", json={"need": "120"}))


def _material_line_remove(client, s):
    http, line_id = _material_line_add(client, s)
    _ok(http.delete(f"/api/v1/material-lines/{line_id}"), 204)


def _material_issue(client, s):
    http, line_id = _material_line_add(client, s)
    _ok(http.post(f"/api/v1/material-lines/{line_id}/issue", json={"qty": "50", "moved_on": "2026-12-07"}), 201)
    return http, line_id


def _material_use(client, s):
    http, line_id = _material_issue(client, s)
    _ok(http.post(f"/api/v1/material-lines/{line_id}/use", json={"qty": "20", "moved_on": "2026-12-07"}), 201)


def _material_return(client, s):
    http, line_id = _material_issue(client, s)
    _ok(http.post(f"/api/v1/material-lines/{line_id}/return", json={"qty": "5", "moved_on": "2026-12-07"}), 201)


def _proposed_invoice(s):
    payload = EXECUTORS["invoice.create"].payload.model_validate(VALID_PAYLOADS["invoice.create"](s))
    decision = decisions_service.propose(s, Actor("agent", "dispatcher"), "invoice.create", payload,
                                         reason="предложение агента", source_doc=None, now=datetime.now(timezone.utc))
    s.commit()
    return decision


def _decision_approve(client, s):
    decision = _proposed_invoice(s)
    assert _ok(client().post(f"/api/v1/decisions/{decision.id}/approve", json={})).json()["status"] == "approved"


def _decision_reject(client, s):
    decision = _proposed_invoice(s)
    _ok(client().post(f"/api/v1/decisions/{decision.id}/reject", json={"note": "не тот заказ"}))


def _worker_badge_issue(client, s):
    section = make_section(s, _uniq("Уч"))
    worker = make_worker(s, section, PayScheme.HOURLY, D("400"))
    _ok(client(section=section).post(f"/api/v1/workers/{worker.id}/badge"), 201)


def _worker_pin_set(client, s):
    section = make_section(s, _uniq("Уч"))
    worker = make_worker(s, section, PayScheme.HOURLY, D("400"))
    _ok(client(section=section).put(f"/api/v1/workers/{worker.id}/pin", json={"pin": "4826"}))


def _tablet_enroll(client, s):
    section = make_section(s, _uniq("Уч"))
    _ok(client(section=section).post("/api/v1/tablets", json={"section_id": str(section.id), "label": "Планшет"}), 201)


def _tablet_revoke(client, s):
    section = make_section(s, _uniq("Уч"))
    _, tablet = enroll_tablet(s, SYS, scope=StaffScope(UserRole.OWNER, None, None), section_id=section.id,
                              label="Планшет", now=datetime.now(timezone.utc))
    _ok(client(section=section).post(f"/api/v1/tablets/{tablet.id}/revoke"))


def _tariff_add(client, s):
    _ok(client().post(f"{SETTINGS}/tariffs", json=TARIFF), 201)


def _operation_create(client, s):
    _ok(client().post(f"{SETTINGS}/operations", json=OPERATION), 201)


def _operation_rate_add(client, s):
    owner = client()
    operation = _ok(owner.post(f"{SETTINGS}/operations", json=OPERATION), 201).json()
    _ok(owner.post(f"{SETTINGS}/operations/{operation['id']}/rates", json=RATE), 201)


def _shop_load_factor(client, s):
    _shop(s)
    _ok(client().put(f"{SETTINGS}/load-factor", json={"load_factor": "1.0375"}))


def _shop_metal_markup(client, s):
    _shop(s)
    _ok(client().put(f"{SETTINGS}/metal-markup", json={"metal_markup": "0.05"}))


def _inquiry_create(client, s):
    _shop(s)
    _ok(client().post(PATH, json=CREATE), 201)


def _inquiry_update(client, s):
    _shop(s)
    http = client()
    inquiry = _ok(http.post(PATH, json=CREATE), 201).json()
    _ok(http.put(f"{PATH}/{inquiry['id']}", json={
        **UPDATE, "title": "Уточнённая опора", "positions": [TONNAGE], "revision": inquiry["revision"],
    }))


def _inquiry_parts_replace(client, s):
    from bulat.services.materials import parts_template_xlsx

    _shop(s)
    http = client()
    inquiry_id = _ok(http.post(PATH, json=CREATE), 201).json()["id"]
    _ok(http.post(f"{PATH}/{inquiry_id}/parts-import", files={"file": ("parts.xlsx", parts_template_xlsx())}))


def _inquiry_metal_set(client, s):
    payload = VALID_PAYLOADS["inquiry.metal.set"](s)
    inquiry_id = payload.pop("inquiry_id")
    _ok(client().put(f"{PATH}/{inquiry_id}/metal", json=payload))


def _inquiry_metal_compute(client, s):
    payload = VALID_PAYLOADS["inquiry.metal.compute"](s)
    _ok(client().post(f"{PATH}/{payload['inquiry_id']}/cutting-plan"))


def _review_path(s):
    return f"{PATH}/{VALID_PAYLOADS['inquiry.submit'](s)['inquiry_id']}"


def _inquiry_submit(client, s):
    path = _review_path(s)
    _ok(client().post(f"{path}/submit"))


def _inquiry_confirm(client, s):
    path = _review_path(s)
    http = client()
    _ok(http.post(f"{path}/submit"))
    fingerprint = _ok(http.get(path)).json()["fingerprint"]
    _ok(http.post(f"{path}/confirm", json={"fingerprint": fingerprint}))


def _inquiry_return(client, s):
    path = _review_path(s)
    http = client()
    _ok(http.post(f"{path}/submit"))
    _ok(http.post(f"{path}/return", json={"note": "Уточнить расчёт"}))


def _confirmed_review_path(s):
    from uuid import UUID

    from bulat.services.inquiries import inquiry_state
    from bulat.services.inquiry_review import confirm_inquiry, submit_inquiry

    path = _review_path(s)
    inquiry_id = UUID(path.rsplit("/", 1)[1])
    submit_inquiry(s, SYS, inquiry_id)
    snapshot = inquiry_state(s, inquiry_id)
    # Подтверждает не автор правки: заявку правил SYS.
    confirm_inquiry(s, Actor("system", "test-reviewer"), inquiry_id, fingerprint=snapshot["fingerprint"])
    return path, snapshot


def _inquiry_reopen(client, s):
    path, _ = _confirmed_review_path(s)
    _ok(client().post(f"{path}/reopen"))


def _inquiry_create_order(client, s):
    path, before = _confirmed_review_path(s)
    payload = VALID_PAYLOADS["order.create"](s)
    _ok(client().post(f"{path}/order", json={
        **{key: payload[key] for key in ("number", "legal_entity_id", "counterparty_id", "vat_rate")},
        "price_net": before["quote"]["total_min"],
    }), 201)


def _inquiry_close(client, s):
    path = _review_path(s)
    _ok(client().post(f"{path}/close", json={"outcome": "client_declined", "reason": "Демо-отказ"}))


def _confirmed_offer_inquiry(s):
    from uuid import UUID

    from bulat.api.schemas import InquiryUpdate
    from bulat.services.inquiries import inquiry_state, update_inquiry
    from bulat.services.inquiry_review import confirm_inquiry, submit_inquiry
    from bulat.services.settings import set_counterparty_requisites, set_legal_requisites
    from test_offer_requisites import FULL_LEGAL_REQUISITES

    path = _review_path(s)
    inquiry_id = UUID(path.rsplit("/", 1)[1])
    entity = make_legal_entity(s)
    set_legal_requisites(s, SYS, entity.id, FULL_LEGAL_REQUISITES)
    counterparty = make_counterparty(s)
    set_counterparty_requisites(s, SYS, counterparty.id, {"address": "г. Демо"})
    state_before = inquiry_state(s, inquiry_id)
    update_inquiry(s, SYS, inquiry_id, InquiryUpdate(
        **{
            **UPDATE,
            "legal_entity_id": entity.id,
            "counterparty_id": counterparty.id,
            "positions": [TONNAGE],
            "revision": state_before["inquiry"]["revision"],
        }
    ))
    submit_inquiry(s, SYS, inquiry_id)
    snapshot = inquiry_state(s, inquiry_id)
    confirm_inquiry(s, Actor("system", "test-reviewer"), inquiry_id, fingerprint=snapshot["fingerprint"])
    return inquiry_id, snapshot


def _offer_create(client, s):
    inquiry_id, _ = _confirmed_offer_inquiry(s)
    _ok(client().post(f"/api/v1/inquiries/{inquiry_id}/offers", json={"vat_rate": "0.20"}), 201)


def _offer_update(client, s):
    inquiry_id, snapshot = _confirmed_offer_inquiry(s)
    http = client()
    offer = _ok(http.post(f"/api/v1/inquiries/{inquiry_id}/offers", json={"vat_rate": "0.20"}), 201).json()
    _ok(http.put(f"/api/v1/offers/{offer['id']}", json={
        "revision": offer["revision"],
        "price_net": snapshot["quote"]["total_min"],
        "note": "Уточнение",
    }))


def _offer_issue(client, s):
    inquiry_id, snapshot = _confirmed_offer_inquiry(s)
    http = client()
    offer = _ok(http.post(f"/api/v1/inquiries/{inquiry_id}/offers", json={"vat_rate": "0.20"}), 201).json()
    _ok(http.put(f"/api/v1/offers/{offer['id']}", json={
        "revision": offer["revision"],
        "price_net": snapshot["quote"]["total_min"],
        "valid_until": "2026-12-31",
        "payment_terms": [{"share": "100", "days": 0}],
    }))
    _ok(http.post(f"/api/v1/offers/{offer['id']}/issue"))


def _offer_outcome(client, s, action, **kwargs):
    from test_never import _issued_offer
    http = client()
    offer = _issued_offer(s)
    _ok(http.post(f"/api/v1/offers/{offer.id}/{action}", json=kwargs), 201 if action == "accept" else 200)


def _offer_send(client, s):
    _offer_outcome(client, s, "send", note="Отправлено письмом")


def _offer_accept(client, s):
    _offer_outcome(client, s, "accept", number="J-ACCEPT")


def _offer_decline(client, s):
    _offer_outcome(client, s, "decline", reason="Условия не подошли")


def _upload_inquiry_project(client, s):
    _shop(s)
    office = client()
    inquiry = _ok(office.post(PATH, json=CREATE), 201).json()
    path = f"{PATH}/{inquiry['id']}"
    return office, path, _ok(upload_project(office, path), 201).json()


def _inquiry_intake_edit(client, s):
    office, path, _ = _upload_inquiry_project(client, s)
    intake = _ok(office.get(f"{path}/intake")).json()
    _ok(office.post(f"{path}/intake/edits", json={
        "revision": intake["revision"],
        "ops": [{"op": "set_mark", "table": "t1", "mark": "Ф1", "mark_count": 2}],
    }))


def _inquiry_intake_cancel(client, s):
    office, path, _ = _upload_inquiry_project(client, s)
    intake = _ok(office.get(f"{path}/intake")).json()
    _ok(office.post(f"{path}/intake/cancel", json={"revision": intake["revision"]}))


def _inquiry_intake_accept(client, s):
    office, path, _ = _upload_inquiry_project(client, s)
    intake = _ok(office.get(f"{path}/intake")).json()
    ready = set_mark_counts(office, path, intake, 2, 3)
    revision = _ok(office.get(path)).json()["inquiry"]["revision"]
    _ok(office.post(f"{path}/intake/accept", json={
        "revision": ready["revision"], "inquiry_revision": revision,
    }))


def _inquiry_intake_file_delete(client, s):
    office, path, ids = _upload_inquiry_project(client, s)
    _ok(office.delete(f"{path}/project-files/{ids['file_id']}"), 204)


def _task_setup(s):
    section = make_section(s, _uniq("Уч"))
    return section, make_worker(s, section, PayScheme.HOURLY, D("400"))


def _task_create(client, s):
    section, worker = _task_setup(s)
    _ok(client().post("/api/v1/tasks", json={
        "id": str(uuid4()), "section_id": str(section.id), "worker_id": str(worker.id),
        "task_date": "2026-11-12", "text": "Демо-задание",
    }), 201)


def _task_for_action(s, status=TaskStatus.ISSUED):
    section, worker = _task_setup(s)
    return make_task(s, worker, section, task_date=date(2026, 11, 12), status=status)


def _task_update(client, s):
    task = _task_for_action(s)
    _ok(client().patch(f"/api/v1/tasks/{task.id}", json={"text": "Правка"}))


def _task_issue(client, s):
    task = _task_for_action(s, TaskStatus.DRAFT)
    _ok(client().post("/api/v1/tasks/issue", json={"ids": [str(task.id)]}))


def _task_carry(client, s):
    task = _task_for_action(s)
    _ok(client().post(f"/api/v1/tasks/{task.id}/carry", json={
        "id": str(uuid4()), "task_date": "2026-11-13",
    }), 201)


def _task_cancel(client, s):
    task = _task_for_action(s)
    _ok(client().post(f"/api/v1/tasks/{task.id}/cancel"))


def _task_unblock(client, s):
    task = _task_for_action(s, TaskStatus.BLOCKED)
    _ok(client().post(f"/api/v1/tasks/{task.id}/unblock"))


def _task_accept(client, s):
    task = _task_for_action(s, TaskStatus.SUBMITTED)
    _ok(client().post(f"/api/v1/tasks/{task.id}/accept"))


def _task_return(client, s):
    task = _task_for_action(s, TaskStatus.SUBMITTED)
    _ok(client().post(f"/api/v1/tasks/{task.id}/return", json={"note": "Доработать"}))


def _block_reason_create(client, s):
    _ok(client().post("/api/v1/block-reasons", json={"code": "demo", "name": "Демо"}), 201)


def _block_reason_update(client, s):
    http = client()
    reason = _ok(http.get("/api/v1/block-reasons")).json()[0]
    _ok(http.patch(f"/api/v1/block-reasons/{reason['id']}", json={"active": False}))


SCENARIOS: dict[str, Callable[[ClientFactory, Session], None]] = {
    "task.create": _task_create,
    "task.update": _task_update,
    "task.issue": _task_issue,
    "task.carry": _task_carry,
    "task.cancel": _task_cancel,
    "task.unblock": _task_unblock,
    "task.accept": _task_accept,
    "task.return": _task_return,
    "block_reason.create": _block_reason_create,
    "block_reason.update": _block_reason_update,
    "demo.reset": _demo_reset,
    "auth.password": _auth_password,
    "user.add": _user_add,
    "user.passwd": _user_passwd,
    "user.deactivate": _user_deactivate,
    "user.unlock": _user_unlock,
    "inquiry.create": _inquiry_create,
    "inquiry.update": _inquiry_update,
    "inquiry.parts.replace": _inquiry_parts_replace,
    "inquiry.metal.set": _inquiry_metal_set,
    "inquiry.metal.compute": _inquiry_metal_compute,
    "inquiry.submit": _inquiry_submit,
    "inquiry.confirm": _inquiry_confirm,
    "inquiry.return": _inquiry_return,
    "inquiry.reopen": _inquiry_reopen,
    "inquiry.create_order": _inquiry_create_order,
    "inquiry.close": _inquiry_close,
    "offer.create": _offer_create,
    "offer.update": _offer_update,
    "offer.issue": _offer_issue,
    "offer.send": _offer_send,
    "offer.accept": _offer_accept,
    "offer.decline": _offer_decline,
    "inquiry.intake.upload": _upload_inquiry_project,
    "inquiry.intake.edit": _inquiry_intake_edit,
    "inquiry.intake.accept": _inquiry_intake_accept,
    "inquiry.intake.cancel": _inquiry_intake_cancel,
    "inquiry.intake.file_delete": _inquiry_intake_file_delete,
    "shop.update": _shop_update,
    "shop.started_on": _shop_started_on,
    "shop.decision_ttl": _shop_decision_ttl,
    "shop.material_rules": _shop_material_rules,
    "tariff.add": _tariff_add,
    "operation.create": _operation_create,
    "operation_rate.add": _operation_rate_add,
    "shop.load_factor": _shop_load_factor,
    "shop.metal_markup": _shop_metal_markup,
    "holiday.add": _holiday_add,
    "coefficients.add": _coefficients_add,
    "legal_entity.create": _legal_entity_create,
    "legal_entity.requisites": _legal_entity_requisites,
    "legal_entity.tax_id": _legal_entity_tax_id,
    "section.create": _section_create,
    "section.update": _section_update,
    "account.create": _account_create,
    "worker.create": _worker_create,
    "pay_rate.add": _pay_rate_add,
    "piece_rate.add": _piece_rate_add,
    "action.set_stage": _action_set_stage,
    "counterparty.create": _counterparty_create,
    "counterparty.requisites": _counterparty_requisites,
    "counterparty.tax_id": _counterparty_tax_id,
    "order.create": _order_create,
    "order.meta": _order_meta,
    "order_type.add": _order_type_add,
    "order_type.rename": lambda client, s: _change_type(client, s, name="Гибка"),
    "order_type.archive": lambda client, s: _change_type(client, s, archived=True),
    "order.status": _order_status,
    "order.sections.replace": _order_sections_replace,
    "order.section.complete": _order_section_complete,
    "order.cost_lines.replace": _order_cost_lines_replace,
    "order.parts.replace": _order_parts_replace,
    "order.cutting.compute": _order_cutting_compute,
    "order.cutting.apply": _order_cutting_apply,
    "order.payment_stages.replace": _order_payment_stages_replace,
    "order.cost.add": _order_cost_add,
    "statement.import": _statement_import,
    "operation.allocate": _operation_allocate,
    "operation.unallocate": _operation_unallocate,
    "allocation.run": _allocation_run,
    "allocation_rule.create": _allocation_rule_create,
    "allocation_rule.deactivate": _allocation_rule_deactivate,
    "allocation_rule.move": _allocation_rule_move,
    "invoice.create": _invoice_create,
    "invoice.issue": _invoice_issue,
    "invoice.cancel": _invoice_cancel,
    "invoice.export": _invoice_export,
    "invoice.act.create": _invoice_act_create,
    "invoice.upd.create": _invoice_upd_create,
    "reminder.send": _reminder_send,
    "time_entry.submit": _time_entry_submit,
    "time_entry.approve": _time_entry_approve,
    "time_entry.reject": _time_entry_reject,
    "decision.approve": _decision_approve,
    "decision.reject": _decision_reject,
    "worker.badge.issue": _worker_badge_issue,
    "worker.pin.set": _worker_pin_set,
    "tablet.enroll": _tablet_enroll,
    "tablet.revoke": _tablet_revoke,
    "feedback.create": _feedback_create,
    "feedback.status": _feedback_status,
    "feedback.file_add": _feedback_file_add,
    "material_line.add": _material_line_add,
    "material_line.update": _material_line_update,
    "material_line.remove": _material_line_remove,
    "material.issue": _material_issue,
    "material.use": _material_use,
    "material.return": _material_return,
}


def _entries(session, name):
    session.expire_all()
    return session.scalars(select(JournalEntry).where(JournalEntry.action == name)).all()


def test_order_type_journal_omits_normalized_name(client, session):
    row = _ok(client.post("/api/v1/order-types", json={"name": "Сборка"}), 201).json()
    _ok(client.patch(f"/api/v1/order-types/{row['id']}", json={"name": "Гибка"}))

    added, = _entries(session, "order_type.add")
    renamed, = _entries(session, "order_type.rename")
    assert added.after["name"] == "Сборка"
    assert "normalized_name" not in added.after
    assert renamed.before == {"name": "Сборка"}
    assert renamed.after == {"name": "Гибка"}


# Ответы модели по разбору проекта идут только путём агента: сценария человека у них нет, их журнал проверяет
# test_every_agent_action_journaled.
AGENT_ONLY = {"inquiry.intake.model_columns", "inquiry.intake.model_page", "task.plan_day"}
# Действия только устройств (рабочий, планшет): маршрута человека у них нет, журнал проверяет
# test_every_device_action_journaled.
DEVICE_ONLY = {"feedback.submit", "feedback.file_submit", "task.start", "task.submit", "task.block"}


def test_scenarios_cover_registry():
    assert set(SCENARIOS) | AGENT_ONLY | DEVICE_ONLY == set(ACTIONS)
    assert not set(SCENARIOS) & AGENT_ONLY
    assert not set(SCENARIOS) & DEVICE_ONLY
    assert not DEVICE_ONLY & set(EXECUTORS)
    assert AGENT_ONLY <= set(EXECUTORS)
    assert set(AGENT_PAYLOADS) == set(EXECUTORS)


def test_every_device_action_journaled(_clients, session):
    section = make_section(session, _uniq("Уч"))
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    phone = _clients(make_worker_token(session, worker))
    _ok(phone.post("/api/v1/worker/feedback", json=_feedback_body("worker")), 201)
    tablet = _clients(make_tablet_token(session, section))
    _ok(tablet.post("/api/v1/worker/feedback", json=_feedback_body("worker")), 201)
    body = _feedback_body("worker")
    _ok(tablet.post("/api/v1/worker/feedback", json=body), 201)
    _ok(tablet.post(f"/api/v1/worker/feedback/{body['id']}/files", data={"id": str(uuid4())},
                    files={"file": ("kadr.png", JOURNAL_PNG, "image/png")}), 201)
    actors = {entry.actor for entry in _entries(session, "feedback.submit")}
    assert f"worker:{worker.personnel_no}" in actors
    assert any(actor.startswith("tablet:") for actor in actors), actors
    assert any(entry.actor.startswith("tablet:") for entry in _entries(session, "feedback.file_submit"))

    make_shop(session)
    make_coefficients(session)
    task = make_task(session, worker, section, task_date=date(2026, 11, 12))
    path = f"/api/v1/worker/tasks/{task.id}"
    _ok(phone.post(f"{path}/start", json={"at": "2026-11-12T08:00:00+00:00"}), 201)
    _ok(phone.post(f"{path}/submit", json={"entry_id": str(uuid4()), "ended_at": "2026-11-12T09:00:00+00:00"}), 201)
    task = make_task(session, worker, section, task_date=date(2026, 11, 12), position=2)
    reasons = _ok(tablet.get("/api/v1/worker/block-reasons")).json()
    reason_id = next(r["id"] for r in reasons if r["code"] == "no_parts")
    _ok(tablet.post(f"/api/v1/worker/tasks/{task.id}/block", json={
        "worker_id": str(worker.id), "reason_id": reason_id, "at": "2026-11-12T09:00:00+00:00",
    }), 201)
    for action in ("task.start", "task.submit"):
        assert [e.actor for e in _entries(session, action)] == [f"worker:{worker.personnel_no}"]
    blocked, = _entries(session, "task.block")
    assert blocked.actor.startswith("tablet:")


@pytest.mark.parametrize("name", sorted(set(ACTIONS) - AGENT_ONLY - DEVICE_ONLY))
def test_every_action_journaled_by_human(name, client_as, session):
    role = next(role for role in ROLE_ORDER if role in ACTIONS[name].roles)
    login = f"j-{role.value}"
    SCENARIOS[name](lambda section=None: client_as(role, login=login, section=section), session)
    actors = {entry.actor for entry in _entries(session, name)}
    assert f"human:{login}" in actors, (name, actors)


@pytest.mark.parametrize("name", sorted(EXECUTORS))
def test_every_agent_action_journaled(name, client, agent_client, session):
    payload = AGENT_PAYLOADS[name](session)
    if not ACTIONS[name].never:
        _ok(client.put(f"/api/v1/actions/{name}/stage", json={"stage": 2}))
    agent = agent_client("journal-bot")
    response = agent.post(f"/api/v1/agent/actions/{name}", json={"payload": payload, "reason": "по выписке"})
    if not ACTIONS[name].never:
        _ok(response)
        # Исполнитель плана дня пишет в журнал через task.create (черновики заданий), своей записи у него нет.
        journaled = "task.create" if name == "task.plan_day" else name
        assert "agent:journal-bot" in {entry.actor for entry in _entries(session, journaled)}, name
        return
    assert name in NEVER_AGENT
    decision_id = _ok(response, 201).json()["decision"]["id"]
    proposed = [entry for entry in _entries(session, "decision.propose") if entry.entity_id == decision_id]
    assert [entry.actor for entry in proposed] == ["agent:journal-bot"]
    assert _ok(client.post(f"/api/v1/decisions/{decision_id}/approve", json={})).json()["status"] == "approved"
    done = [entry for entry in _entries(session, name) if entry.reason == f"decision:{decision_id}"]
    assert done, name
    assert {entry.actor for entry in done} == {"human:test"}
