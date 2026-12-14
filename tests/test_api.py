from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import select

from bulat.api import deps
from bulat.country.ru import complete_inn
from bulat.db.models import JournalEntry
from bulat.domain import EntrySource, PayScheme, OrderStatus, UserRole
from bulat.services.orders import OrderSectionInput, replace_order_sections, set_order_status
from bulat.services.settings import add_coefficients
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from factories import SYS, make_coefficients, make_counterparty, make_legal_entity, make_order, make_section, make_worker, make_worked_example, make_shop


def test_auth_required(anon_client):
    response = anon_client.post("/api/v1/holidays", json={"day": "2026-11-01", "name": "x"})
    assert response.status_code == 401
    assert response.json() == {"error": "auth_required"}


def test_invalid_inn(client, session):
    make_shop(session)
    response = client.post("/api/v1/legal-entities", json={"name": "bad", "tax_id": "0012345674", "tax_branch_code": "001601001", "vat_mode": "vat"})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_tax_id"


def test_sole_trader_via_api(client, session):
    make_shop(session)
    response = client.post(
        "/api/v1/legal-entities",
        json={"name": "ИП Тест", "tax_id": complete_inn("0012345678"), "vat_mode": "usn"},
    )
    assert response.status_code == 201
    assert response.json()["tax_branch_code"] is None
    assert response.json()["vat_mode"] == "usn"


def test_docs_disabled(client):
    assert client.get("/docs").status_code == 404
    assert client.get("/api/v1/openapi.json").status_code == 200


def test_mutations_are_journaled_with_token_actor(client, session):
    response = client.post("/api/v1/holidays", json={"day": "2026-11-01", "name": "x"})
    assert response.status_code == 201
    assert session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first().actor == "human:test"


def test_economics_without_fact(client, session):
    order = make_worked_example(session)
    response = client.get(f"/api/v1/orders/{order.id}/economics", params={"on": "2026-11-01"})
    assert response.json()["fact_total"] is None
    assert response.json()["estimate_total"] == "629000.00"


def test_economics_worked_example(client, session):
    order = make_worked_example(session)
    result = client.get(f"/api/v1/orders/{order.id}/economics", params={"on": "2026-11-20"}).json()
    assert result["fact_total"] == "461200.00"
    assert result["forecast_total"] == "664200.00"


def test_sections_load_endpoint(client, session):
    make_coefficients(session)
    section = make_section(session, people=4, shift_hours=D("8"))
    for number, status in (("A", OrderStatus.ACTIVE), ("B", OrderStatus.ACTIVE), ("D", OrderStatus.DRAFT)):
        order = make_order(session, number)
        replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("160" if number == "A" else "40"), D("400"), planned_start=date(2026, 11, 9 if number == "A" else 12), planned_end=date(2026, 11, 13))])
        if status is OrderStatus.ACTIVE:
            set_order_status(session, SYS, order.id, status)
    result = client.get("/api/v1/sections/load", params={"from": "2026-11-12", "to": "2026-11-12"}).json()[str(section.id)][0]
    assert result["load"] == "1.6250"
    assert result["overloaded"] is True


def test_time_entry_idempotency(client, session):
    make_shop(session)
    add_coefficients(session, SYS, valid_from=date(2026, 1, 1), payroll_charges=D("0.30"), overhead=D("0.50"))
    section = make_section(session, auto_approve=True)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    entry = {"id": str(uuid4()), "worker_id": str(worker.id), "order_id": str(order.id), "section_id": str(section.id), "source": "tablet", "work_date": "2026-11-01", "hours": "8"}
    first = client.post("/api/v1/time-entries", json=entry)
    second = client.post("/api/v1/time-entries", json=entry)
    changed = {**entry, "hours": "7"}
    conflict = client.post("/api/v1/time-entries", json=changed)
    assert first.status_code == 201 and second.status_code == 200 and second.content == first.content
    assert conflict.status_code == 409 and conflict.json()["error"] == "time_entry_conflict"


def test_duplicate_order_number_conflict(client, session):
    make_shop(session)
    entity, counterparty = make_legal_entity(session), make_counterparty(session)
    body = {"number": "DUP", "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "x", "price_net": "1", "vat_rate": "0.2", "estimate_date": "2026-11-01"}
    assert client.post("/api/v1/orders", json=body).status_code == 201
    duplicate = client.post("/api/v1/orders", json=body)
    assert (duplicate.status_code, duplicate.json()) == (409, {"error": "conflict"})
    # После конфликта сессия откатилась: следующий запрос в том же тесте работает.
    assert client.post("/api/v1/orders", json={**body, "number": "DUP-2"}).status_code == 201


def test_data_error_is_invalid_request(client, session):
    # Номер длиннее колонки String(32): база отказывает DataError, клиент получает 422 с машинным кодом, а не 500.
    make_shop(session)
    entity, counterparty = make_legal_entity(session), make_counterparty(session)
    body = {"number": "N" * 33, "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "x", "price_net": "1", "vat_rate": "0.2", "estimate_date": "2026-11-01"}
    response = client.post("/api/v1/orders", json=body)
    assert (response.status_code, response.json()) == (422, {"error": "invalid_request"})


def test_default_session_factory_built_once(monkeypatch):
    # Без фабрики в create_app движок и пул строятся при первом запросе и дальше переиспользуются.
    built = []

    class FakeSession:
        def commit(self):
            pass

        def rollback(self):
            pass

        def close(self):
            pass

    def fake_factory(url):
        built.append(url)
        return FakeSession

    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@localhost/once")
    monkeypatch.setattr(deps, "make_session_factory", fake_factory)
    deps._session_factory.cache_clear()
    try:
        for _ in range(2):
            requests = deps.get_session()
            assert isinstance(next(requests), FakeSession)
            with pytest.raises(StopIteration):
                next(requests)
    finally:
        deps._session_factory.cache_clear()
    assert built == ["postgresql+psycopg://bulat@localhost/once"]




def test_settings_routes(client):
    # Каждый маршрут настроек из таблицы брифа; Numeric-поля — строкой с числом знаков колонки, POST и GET отдают одно и то же.
    shop = client.put("/api/v1/shop", json={"name": "Демо-цех", "timezone": "Europe/Moscow", "unpaid_breaks": [["12:00", "13:00"]]})
    assert (shop.status_code, shop.json()["name"], shop.json()["timezone"]) == (200, "Демо-цех", "Europe/Moscow")
    coefficients = client.post("/api/v1/coefficients", json={"valid_from": "2026-01-01", "payroll_charges": "0.3", "overhead": "0.5"})
    assert (coefficients.status_code, coefficients.json()["payroll_charges"], coefficients.json()["overhead"]) == (201, "0.3000", "0.5000")
    assert client.get("/api/v1/coefficients").json() == [coefficients.json()]
    holiday = client.post("/api/v1/holidays", json={"day": "2026-11-04", "name": "holiday"})
    assert holiday.status_code == 201
    assert client.get("/api/v1/holidays").json() == [holiday.json()]
    # Синтетические ИНН и КПП с 00 — те же, что в фабриках.
    entity = client.post("/api/v1/legal-entities", json={"name": "ООО Демо", "tax_id": "0012345673", "tax_branch_code": "001601001", "vat_mode": "vat"})
    assert (entity.status_code, entity.json()["tax_id"]) == (201, "0012345673")
    counterparty = client.post("/api/v1/counterparties", json={"name": "Клиент Демо", "tax_id": "0098765437"})
    assert (counterparty.status_code, counterparty.json()["tax_id"]) == (201, "0098765437")
    # У контрагента нет режима НДС: поле не выбрасывается молча, а отклоняется.
    with_vat = client.post("/api/v1/counterparties", json={"name": "Клиент 2", "tax_id": "0098765437", "vat_mode": "vat"})
    assert (with_vat.status_code, with_vat.json()["error"]) == (422, "invalid_request")
    section = client.post("/api/v1/sections", json={"name": "Сборка", "position": 1, "people": 4, "shift_hours": "8", "workdays": [0, 1, 2, 3, 4], "auto_approve": True, "planned_rate": "450"})
    assert (section.status_code, section.json()["shift_hours"], section.json()["planned_rate"]) == (201, "8.00", "450.00")
    assert client.get("/api/v1/sections").json() == [section.json()]
    section_id = section.json()["id"]
    piece = client.post(f"/api/v1/sections/{section_id}/piece-rates", json={"valid_from": "2026-01-01", "unit": "т", "rate": "2500"})
    assert (piece.status_code, piece.json()["rate"], piece.json()["section_id"]) == (201, "2500.00", section_id)
    worker = client.post("/api/v1/workers", json={"full_name": "Демов Д.", "personnel_no": "001", "section_id": section_id})
    assert (worker.status_code, worker.json()["personnel_no"]) == (201, "001")
    assert client.get("/api/v1/workers").json() == [worker.json()]
    pay = client.post(f"/api/v1/workers/{worker.json()['id']}/pay-rates", json={"valid_from": "2026-01-01", "scheme": "hourly", "amount": "400"})
    assert (pay.status_code, pay.json()["amount"], pay.json()["scheme"]) == (201, "400.00", "hourly")


def test_order_routes(client, session):
    # Заказ через API: каждый маршрут заказов из таблицы брифа, суммы через q2, доли и ставки — 4 знака, масса — 3.
    make_coefficients(session)
    section = make_section(session, planned_rate=D("450"))
    entity, counterparty = make_legal_entity(session), make_counterparty(session)
    body = {"number": "API-1", "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "Ферма", "price_net": "1000000.005", "vat_rate": "0.2", "estimate_date": "2026-11-01", "mass_t": "12.5005"}
    created = client.post("/api/v1/orders", json=body)
    # Округление на выходе — ROUND_HALF_UP, как и в базе: 1000000.005 → 1000000.01, 12.5005 → 12.501; поэтому POST и GET совпадают.
    assert (created.status_code, created.json()["price_net"], created.json()["vat_rate"], created.json()["mass_t"]) == (201, "1000000.01", "0.2000", "12.501")
    order_id = created.json()["id"]
    assert client.get(f"/api/v1/orders/{order_id}").json() == {
        **created.json(), "inquiry_id": None, "inquiry_metal_mode": None,
    }
    assert client.get("/api/v1/orders").json() == [created.json()]
    plans = client.put(f"/api/v1/orders/{order_id}/sections", json=[{"section_id": str(section.id), "position": 1, "norm_hours": "100", "planned_quantity": "10", "unit": "т", "planned_start": "2026-11-02", "planned_end": "2026-11-13"}])
    # Пустая ставка плана берёт ставку участка (450).
    assert (plans.status_code, [(p["norm_hours"], p["planned_rate"], p["planned_quantity"]) for p in plans.json()]) == (200, [("100.00", "450.00", "10.000")])
    lines = client.put(f"/api/v1/orders/{order_id}/cost-lines", json=[{"kind": "materials", "amount": "300000"}])
    assert (lines.status_code, [(line["kind"], line["amount"]) for line in lines.json()]) == (200, [("materials", "300000.00")])
    stages = client.put(f"/api/v1/orders/{order_id}/payment-stages", json=[{"name": "аванс", "share": "0.3"}, {"name": "остаток", "share": "0.7"}])
    assert (stages.status_code, [stage["share"] for stage in stages.json()]) == (200, ["0.3000", "0.7000"])
    status = client.post(f"/api/v1/orders/{order_id}/status", json={"status": "active"})
    assert (status.status_code, status.json()["status"]) == (200, "active")
    done = client.post(f"/api/v1/orders/{order_id}/sections/{section.id}/complete", json={"completed_at": "2026-11-15T12:00:00+03:00"})
    # Время в JSON — всегда UTC: 12:00 MSK = 09:00 UTC.
    assert (done.status_code, done.json()["completed_at"]) == (200, "2026-11-15T09:00:00+00:00")
    cost = client.post(f"/api/v1/orders/{order_id}/costs", json={"kind": "materials", "amount": "310000", "day": "2026-11-12", "note": "лист"})
    assert (cost.status_code, cost.json()["amount"], cost.json()["day"]) == (201, "310000.00", "2026-11-12")
    missing = client.get(f"/api/v1/orders/{uuid4()}")
    assert (missing.status_code, missing.json()) == (404, {"error": "not_found"})


@pytest.mark.parametrize("case", [
    "cost_zero", "cost_negative", "cost_line_zero", "order_price_zero", "order_vat_one",
    "order_vat_negative", "section_hours_zero", "stage_share_zero", "pay_rate_zero",
])
def test_money_inputs_must_be_positive(case, client, session):
    make_shop(session)
    if case.startswith("cost") or case.startswith("order") or case in {"section_hours_zero", "stage_share_zero"}:
        entity, counterparty = make_legal_entity(session), make_counterparty(session)
        order = make_order(session, number=f"P-{case}")
    if case in {"section_hours_zero", "stage_share_zero", "pay_rate_zero"}:
        section = make_section(session)
    if case == "cost_zero":
        response = client.post(f"/api/v1/orders/{order.id}/costs", json={"kind": "materials", "amount": "0", "day": "2026-11-01"})
    elif case == "cost_negative":
        response = client.post(f"/api/v1/orders/{order.id}/costs", json={"kind": "materials", "amount": "-1", "day": "2026-11-01"})
    elif case == "cost_line_zero":
        response = client.put(f"/api/v1/orders/{order.id}/cost-lines", json=[{"kind": "materials", "amount": "0"}])
    elif case == "order_price_zero":
        response = client.post("/api/v1/orders", json={"number": "P-price", "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "x", "price_net": "0", "vat_rate": "0.2", "estimate_date": "2026-11-01"})
    elif case == "order_vat_one":
        response = client.post("/api/v1/orders", json={"number": "P-vat1", "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "x", "price_net": "1", "vat_rate": "1", "estimate_date": "2026-11-01"})
    elif case == "order_vat_negative":
        response = client.post("/api/v1/orders", json={"number": "P-vatneg", "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id), "title": "x", "price_net": "1", "vat_rate": "-0.1", "estimate_date": "2026-11-01"})
    elif case == "section_hours_zero":
        response = client.put(f"/api/v1/orders/{order.id}/sections", json=[{"section_id": str(section.id), "position": 1, "norm_hours": "0"}])
    elif case == "stage_share_zero":
        response = client.put(f"/api/v1/orders/{order.id}/payment-stages", json=[{"name": "x", "share": "0"}])
    elif case == "pay_rate_zero":
        worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
        response = client.post(f"/api/v1/workers/{worker.id}/pay-rates", json={"valid_from": "2026-01-01", "scheme": "hourly", "amount": "0"})
    else:
        pytest.fail(f"неизвестный случай {case}")
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"


def test_time_entry_approve_and_reject(client, session):
    # Мастер утверждает день участка одним запросом и отклоняет отметку с причиной.
    make_coefficients(session)
    section = make_section(session, auto_approve=False)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    ids = [uuid4(), uuid4()]
    for entry_id, day in zip(ids, ("2026-11-02", "2026-11-03")):
        posted = client.post("/api/v1/time-entries", json={"id": str(entry_id), "worker_id": str(worker.id), "order_id": str(order.id), "section_id": str(section.id), "source": "tablet", "work_date": day, "hours": "8"})
        assert (posted.status_code, posted.json()["status"], posted.json()["hours"]) == (201, "pending", "8.00")
    approved = client.post("/api/v1/time-entries/approve", json={"section_id": str(section.id), "work_date": "2026-11-02"})
    assert (approved.status_code, approved.json()) == (200, {"approved": 1, "skipped_own": 0})
    rejected = client.post(f"/api/v1/time-entries/{ids[1]}/reject", json={"reason": "не тот заказ"})
    assert (rejected.status_code, rejected.json()["id"], rejected.json()["status"]) == (200, str(ids[1]), "rejected")


def test_approve_body_rejects_approver_id(client_as, session):
    # Утверждающий берётся из пользователя токена: поле approver_id в теле не принимается.
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    master = client_as(UserRole.MASTER, login="master", section=section, worker=worker)
    response = master.post("/api/v1/time-entries/approve", json={"approver_id": str(worker.id), "section_id": str(section.id), "work_date": "2026-11-02"})
    assert (response.status_code, response.json()["error"]) == (422, "invalid_request")
    rejected = master.post(f"/api/v1/time-entries/{uuid4()}/reject", json={"approver_id": str(worker.id), "reason": "x"})
    assert (rejected.status_code, rejected.json()["error"]) == (422, "invalid_request")


def test_master_routes(client_as, session):
    # Мастер утверждает день своего участка без своей отметки; чужой участок и своя отметка — 403.
    make_coefficients(session)
    section = make_section(session)
    other_section = make_section(session, "Другой участок")
    master_worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    colleague = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    own = TimeEntryInput(uuid4(), master_worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 2), hours=D("8"))
    submit_time_entry(session, SYS, own)
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), colleague.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 2), hours=D("8")))
    master = client_as(UserRole.MASTER, login="master", section=section, worker=master_worker)
    approved = master.post("/api/v1/time-entries/approve", json={"section_id": str(section.id), "work_date": "2026-11-02"})
    assert (approved.status_code, approved.json()) == (200, {"approved": 1, "skipped_own": 1})
    foreign = master.post("/api/v1/time-entries/approve", json={"section_id": str(other_section.id), "work_date": "2026-11-02"})
    assert (foreign.status_code, foreign.json()) == (403, {"error": "section_forbidden"})
    rejected = master.post(f"/api/v1/time-entries/{own.id}/reject", json={"reason": "своя"})
    assert (rejected.status_code, rejected.json()) == (403, {"error": "self_approval_forbidden"})


def test_unknown_route_has_error_code(client):
    # Ответы маршрутизации Starlette (404, 405) — в том же формате {"error": код}, что и ошибки Булата.
    assert (client.get("/api/v1/nope").status_code, client.get("/api/v1/nope").json()) == (404, {"error": "not_found"})
    assert (client.delete("/api/v1/holidays").status_code, client.delete("/api/v1/holidays").json()) == (405, {"error": "method_not_allowed"})


def test_serve_requires_database_url(monkeypatch, capsys):
    # Без адреса базы сервер не стартует: понятный отказ с кодом 2, а не 500 на каждом запросе.
    import uvicorn

    from bulat.cli import main

    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("server started"))
    assert main(["serve"]) == 2
    assert "BULAT_DATABASE_URL" in capsys.readouterr().err
