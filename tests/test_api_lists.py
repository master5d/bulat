from datetime import date
from decimal import Decimal as D
from uuid import uuid4

from bulat.db.models import OrderSection, PaymentStage, Section
from bulat.domain import CostKind, CostLine, PayScheme
from bulat.journal import acting
from bulat.services.accounts import import_statement
from bulat.services.orders import replace_cost_lines
from bulat.services.settings import add_pay_rate, add_piece_rate, create_counterparty, create_legal_entity
from factories import (
    SYS, make_bank_account, make_legal_entity, make_order, make_section, make_shop, make_worked_example, make_worker,
)

PREFIX = "/api/v1"


def _body(response):
    return response.status_code, response.json()


def test_list_legal_entities(client, session):
    make_shop(session)
    create_legal_entity(session, SYS, name="ООО Альфа-Демо", tax_id="0012345673", tax_branch_code="001601001", vat_mode="vat")
    create_legal_entity(session, SYS, name="ИП Демо", tax_id="001234567887", vat_mode="vat")
    response = client.get(f"{PREFIX}/legal-entities")
    assert response.status_code == 200
    body = response.json()
    assert [r["name"] for r in body] == ["ИП Демо", "ООО Альфа-Демо"]
    assert set(body[0]) == {"id", "name", "tax_id", "tax_branch_code", "vat_mode", "archived_at", "requisites"}
    assert body[0]["requisites"] == {}


def test_list_counterparties(client, session):
    make_shop(session)
    create_counterparty(session, SYS, name="ООО Альфа-Демо", tax_id="0098765437")
    create_counterparty(session, SYS, name="ИП Демо", tax_id="001234567887")
    response = client.get(f"{PREFIX}/counterparties")
    assert response.status_code == 200
    body = response.json()
    assert [r["name"] for r in body] == ["ИП Демо", "ООО Альфа-Демо"]
    assert all("tax_id" in r and "requisites" in r for r in body)
    assert body[0]["tax_id"] == "001234567887"
    assert body[0]["requisites"] == {}


def test_list_statements_by_account(client, session):
    entity = make_legal_entity(session)
    account = make_bank_account(session, entity)
    other = make_bank_account(session, entity, number="00702810000000000002")
    import_statement(session, SYS, account.id, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), operations=[])
    import_statement(session, SYS, account.id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30), operations=[],
                     source_doc="выписка-00-11")
    import_statement(session, SYS, other.id, period_start=date(2026, 12, 1), period_end=date(2026, 12, 31), operations=[])
    response = client.get(f"{PREFIX}/accounts/{account.id}/statements")
    assert response.status_code == 200
    body = response.json()
    assert len(body) == 2
    assert body[0]["period_start"] == "2026-11-01"
    assert body[0]["source_doc"] == "выписка-00-11"
    assert set(body[0]) == {"id", "account_id", "period_start", "period_end", "source_doc", "created_at"}
    assert {r["account_id"] for r in body} == {str(account.id)}


def test_list_piece_rates(client, session):
    section = make_section(session)
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 10, 1), unit="т", rate=D("5000"))
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 11, 1), unit="т", rate=D("5500"))
    response = client.get(f"{PREFIX}/sections/{section.id}/piece-rates")
    assert response.status_code == 200
    body = response.json()
    assert [r["valid_from"] for r in body] == ["2026-11-01", "2026-10-01"]
    assert body[0] == {"id": body[0]["id"], "valid_from": "2026-11-01", "unit": "т", "rate": "5500.00"}


def test_list_pay_rates(client, session):
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.PIECE, D("1"), valid_from=date(2026, 10, 1))
    add_pay_rate(session, SYS, worker_id=worker.id, valid_from=date(2026, 11, 1), scheme=PayScheme.HOURLY, amount=D("450"))
    response = client.get(f"{PREFIX}/workers/{worker.id}/pay-rates")
    assert response.status_code == 200
    body = response.json()
    assert [r["valid_from"] for r in body] == ["2026-11-01", "2026-10-01"]
    assert body[0]["scheme"] == "hourly"
    assert set(body[0]) == {"id", "valid_from", "scheme", "amount"}


def test_list_order_sections(client, session):
    order = make_worked_example(session)
    path = f"{PREFIX}/orders/{order.id}/sections"
    response = client.get(path)
    assert response.status_code == 200
    body = response.json()
    positions = [r["position"] for r in body]
    assert positions == sorted(positions)
    assert len(body) == 2
    assert set(body[0]) == {"section_id", "position", "norm_hours", "planned_rate", "planned_quantity", "unit",
                            "planned_start", "planned_end", "completed_at"}
    assert body[0]["completed_at"] is not None
    # Форма правки отправляет прочитанное назад, сняв поля только для чтения (extra="forbid").
    edited = [{key: value for key, value in row.items() if key != "completed_at"} for row in body]
    assert client.put(path, json=edited).status_code == 200
    assert client.get(path).json() == body


def test_list_order_cost_lines(client, session):
    order = make_order(session)
    replace_cost_lines(session, SYS, order.id, [
        CostLine(CostKind.MATERIALS, D("300000")),
        CostLine(CostKind.LOGISTICS, D("15000")),
        CostLine(CostKind.MATERIALS, D("20000")),
    ])
    path = f"{PREFIX}/orders/{order.id}/cost-lines"
    response = client.get(path)
    assert response.status_code == 200
    body = response.json()
    assert [r["kind"] for r in body] == ["logistics", "materials", "materials"]
    assert [r["amount"] for r in body] == ["15000.00", "20000.00", "300000.00"]
    assert set(body[0]) == {"id", "kind", "amount", "note", "source"}
    edited = [{key: value for key, value in row.items() if key not in ("id", "note", "source")} for row in body]
    assert client.put(path, json=edited).status_code == 200
    assert [(r["kind"], r["amount"]) for r in client.get(path).json()] == [(r["kind"], r["amount"]) for r in body]


def test_position_ties_by_id(client, session):
    # Схема не запрещает равные позиции у участков цеха, участков заказа и этапов оплаты: ничью решает id строки.
    # Строки вставлены в порядке, обратном id (участки заказа — в порядке section_id, как у индекса заказ–участок):
    # без id в сортировке маршрут отдал бы их физическим порядком.
    order = make_order(session)
    small, large = sorted((uuid4(), uuid4()))
    with acting(session, SYS, action="section.create"):
        session.add_all([Section(id=section_id, name=name, position=1, people=4, shift_hours=D("8"), planned_rate=D("450"))
                         for section_id, name in ((large, "Резка"), (small, "Сборка"))])
        session.flush()
    first, second = sorted((uuid4(), uuid4()))
    with acting(session, SYS, action="order.sections.replace"):
        session.add_all([
            OrderSection(id=second, order_id=order.id, section_id=small, position=1, norm_hours=D("10"),
                         planned_rate=D("450")),
            OrderSection(id=first, order_id=order.id, section_id=large, position=1, norm_hours=D("10"),
                         planned_rate=D("450")),
        ])
        session.flush()
    early, late = sorted((uuid4(), uuid4()))
    with acting(session, SYS, action="order.payment_stages.replace"):
        session.add_all([PaymentStage(id=stage_id, order_id=order.id, position=1, name=name, share=D("0.5"))
                         for stage_id, name in ((late, "Аванс"), (early, "Расчёт"))])
        session.flush()

    sections = client.get(f"{PREFIX}/sections")
    assert sections.status_code == 200, sections.text
    assert [r["id"] for r in sections.json()] == [str(small), str(large)]
    plan = client.get(f"{PREFIX}/orders/{order.id}/sections")
    assert plan.status_code == 200, plan.text
    # У строки участка заказа в ответе нет id: строка с меньшим id (first) — участка large.
    assert [r["section_id"] for r in plan.json()] == [str(large), str(small)]
    stages = client.get(f"{PREFIX}/orders/{order.id}/payment-stages")
    assert stages.status_code == 200, stages.text
    assert [r["id"] for r in stages.json()] == [str(early), str(late)]


def test_lists_unknown_parent_404(client):
    missing = uuid4()
    for path in (f"/accounts/{missing}/statements", f"/sections/{missing}/piece-rates", f"/workers/{missing}/pay-rates",
                 f"/orders/{missing}/sections", f"/orders/{missing}/cost-lines"):
        assert _body(client.get(f"{PREFIX}{path}")) == (404, {"error": "not_found"}), path


def test_new_lists_human_only(agent_client):
    agent = agent_client()
    some = uuid4()
    for path in ("/legal-entities", "/counterparties", f"/accounts/{some}/statements", f"/sections/{some}/piece-rates",
                 f"/workers/{some}/pay-rates", f"/orders/{some}/sections", f"/orders/{some}/cost-lines"):
        assert _body(agent.get(f"{PREFIX}{path}")) == (403, {"error": "humans_only"}), path


def test_offer_outcome_actions_listed_for_humans(client):
    response = client.get(f"{PREFIX}/actions")
    assert response.status_code == 200
    rows = {row["name"]: row for row in response.json()}
    for name in ("offer.send", "offer.accept", "offer.decline"):
        assert rows[name]["risk"] == "high"
        assert rows[name]["agent"] is False
        assert rows[name]["stage"] is None
