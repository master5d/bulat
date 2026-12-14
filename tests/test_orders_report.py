from datetime import date
from decimal import Decimal as D
from uuid import uuid4

from sqlalchemy import select

from bulat.db.models import OrderSection, PieceRate
from bulat.domain import CostKind, CostLine, EntrySource, OrderStatus, PayScheme
from bulat.journal import acting
from bulat.services.orders import OrderSectionInput, create_order, replace_cost_lines, replace_order_sections, set_order_status
from bulat.services.settings import add_coefficients, add_piece_rate, create_counterparty
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from factories import SYS, make_coefficients, make_legal_entity, make_order, make_section, make_worker, make_worked_example


ON = "2026-11-23"
ROW_KEYS = {"id", "number", "title", "status", "client", "price_net", "estimate_total", "fact_total", "forecast_total",
            "margin_estimate", "margin_forecast", "going_negative", "sections", "economics_error",
            "ready_by", "responsible_name", "order_type_name"}


def _report(client, on=ON):
    response = client.get("/api/v1/reports/orders", params={"on": on})
    assert response.status_code == 200, response.text
    return response.json()


def test_orders_report_fields(session, client):
    make_worked_example(session)
    body = _report(client, "2026-11-20")
    assert set(body[0]) == ROW_KEYS
    assert set(body[0]["sections"][0]) == {"section_id", "name", "state", "overspent"}
    assert body[0]["economics_error"] is None
    assert (body[0]["fact_total"], body[0]["forecast_total"], body[0]["margin_forecast"]) == (
        "461200.00", "664200.00", "335800.00")
    assert [section["name"] for section in body[0]["sections"]] == ["ZAG", "SB"]


def test_orders_report_order(session, client):
    make_coefficients(session)
    # Вставка не в порядке ответа: порядок задаёт статус, затем номер.
    closed = make_order(session, "T-3", active=True)
    set_order_status(session, SYS, closed.id, OrderStatus.CLOSED)
    make_order(session, "T-1")
    make_order(session, "T-4", active=True)
    make_order(session, "T-2", active=True)
    body = _report(client)
    assert [r["number"] for r in body] == ["T-2", "T-4", "T-1", "T-3"]
    assert [r["status"] for r in body] == ["active", "active", "draft", "closed"]


def test_orders_report_going_negative_matches_morning(session, client):
    make_coefficients(session)
    make_order(session, "S-1", price_net=D("1000000"), active=True)
    losing = make_order(session, "S-2", price_net=D("1000"), active=True)
    replace_cost_lines(session, SYS, losing.id, [CostLine(CostKind.MATERIALS, D("5000"))])
    body = _report(client)
    morning = client.get("/api/v1/reports/morning", params={"on": ON})
    assert morning.status_code == 200
    tile = morning.json()["tiles"]["going_negative"]
    assert sum(r["going_negative"] for r in body) == tile == 1
    assert [r["number"] for r in body if r["going_negative"]] == ["S-2"]


def test_orders_report_economics_error(session, client):
    make_coefficients(session)
    make_order(session, "R-1", active=True)
    broken = make_order(session, "R-2", active=True)
    section = make_section(session, "Сварка", auto_approve=True)
    worker = make_worker(session, section, PayScheme.PIECE, D("1"))
    rate = add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 1, 1), unit="т", rate=D("1000"))
    replace_order_sections(session, SYS, broken.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, broken.id, section.id, EntrySource.TABLET,
                                                   work_date=date(2026, 11, 10), hours=D("8"), quantity=D("1")))
    # Сдельную ставку снимаем после отметки: экономика встречает сдельную отметку на участке без ставки.
    with acting(session, SYS, action="piece_rate.delete"):
        session.delete(rate)
        session.flush()
    assert session.scalars(select(PieceRate).where(PieceRate.section_id == section.id)).all() == []
    body = _report(client)
    row = next(r for r in body if r["number"] == "R-2")
    assert row | {"economics_error": "no_effective_rate", "fact_total": None, "going_negative": False} == row
    assert (row["estimate_total"], row["forecast_total"], row["margin_estimate"], row["margin_forecast"]) == (
        None, None, None, None)
    assert row["sections"] == [{"section_id": str(section.id), "name": "Сварка", "state": None, "overspent": False}]
    healthy = next(r for r in body if r["number"] == "R-1")
    assert healthy["economics_error"] is None
    assert healthy["margin_forecast"] == "1000000.00"


def test_orders_report_sections_overspent(session, client):
    # Коэффициенты без начислений и накладных: смета и факт участка равны прямой оплате.
    add_coefficients(session, SYS, valid_from=date(2026, 1, 1), payroll_charges=D("0"), overhead=D("0"))
    over = make_section(session, "Резка", auto_approve=True)
    idle = make_section(session, "Окраска", position=2, auto_approve=True)
    worker = make_worker(session, over, PayScheme.HOURLY, D("162.50"))
    order = make_order(session, "O-1")
    replace_order_sections(session, SYS, order.id, [
        OrderSectionInput(over.id, 1, D("10"), D("100")),
        OrderSectionInput(idle.id, 2, D("10"), D("100")),
    ])
    set_order_status(session, SYS, order.id, OrderStatus.ACTIVE)
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, over.id, EntrySource.TABLET,
                                                   work_date=date(2026, 11, 10), hours=D("8")))
    [row] = _report(client)
    first, second = row["sections"]
    assert (first["section_id"], first["state"], first["overspent"]) == (str(over.id), "in_progress", True)
    assert (second["section_id"], second["state"], second["overspent"]) == (str(idle.id), "not_started", False)
    assert row["fact_total"] == "1300.00"


def test_order_sections_tie_by_id(session, client):
    # Схема не запрещает равные позиции (уникальна только пара заказ–участок): ничью решает id строки. Строки идут в
    # базу в порядке section_id, то есть в порядке кучи и индекса заказ–участок, а id у них обратный: без id в
    # сортировке участки шли бы физическим порядком.
    order = make_order(session, "P-1")
    low, high = sorted((make_section(session, "Резка"), make_section(session, "Сборка", position=2)),
                       key=lambda section: section.id)
    first, second = sorted((uuid4(), uuid4()))
    with acting(session, SYS, action="order.sections.replace"):
        session.add_all([
            OrderSection(id=second, order_id=order.id, section_id=low.id, position=1, norm_hours=D("10"),
                         planned_rate=D("100")),
            OrderSection(id=first, order_id=order.id, section_id=high.id, position=1, norm_hours=D("10"),
                         planned_rate=D("100")),
        ])
        session.flush()
    by_id = [str(high.id), str(low.id)]
    # Без коэффициентов экономика заказа падает, и участки строки собирает ветка ошибки.
    [row] = _report(client)
    assert row["economics_error"] == "no_effective_rate"
    assert [section["section_id"] for section in row["sections"]] == by_id
    make_coefficients(session)
    [row] = _report(client)
    assert row["economics_error"] is None
    assert [section["section_id"] for section in row["sections"]] == by_id


def test_orders_report_client_name(session, client):
    make_coefficients(session)
    entity = make_legal_entity(session)
    buyer = create_counterparty(session, SYS, name="ООО Покупатель-Демо", tax_id="0098765437")
    create_order(session, SYS, number="K-1", legal_entity_id=entity.id, counterparty_id=buyer.id, title="Ферма",
                 price_net=D("500000"), vat_rate=D("0.20"), estimate_date=date(2026, 11, 1))
    body = _report(client)
    assert body[0]["client"] == "ООО Покупатель-Демо"
    assert body[0]["title"] == "Ферма"


def test_orders_report_human_only(session, agent_client):
    make_order(session)
    response = agent_client("dispatcher").get("/api/v1/reports/orders", params={"on": ON})
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})


def test_reports_orders_rows_carry_meta(session, client):
    from bulat.services.order_types import add_order_type
    from bulat.services.orders import set_order_meta
    from factories import make_user

    order = make_order(session, "META-1")
    make_order(session, "META-2")
    person = make_user(session, "demo-staff", "staff")
    kind = add_order_type(session, SYS, name="Гибка")
    set_order_meta(session, SYS, order.id, ready_by=date(2026, 12, 11), responsible_user_id=person.id,
                   order_type_id=kind.id)
    assert [(r["ready_by"], r["responsible_name"], r["order_type_name"]) for r in _report(client)] == [
        ("2026-12-11", "demo-staff", "Гибка"), (None, None, None),
    ]
