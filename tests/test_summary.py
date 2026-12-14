import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D

from sqlalchemy import update

from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import AGENT_READABLE
from bulat.db.models import Decision
from bulat.domain import CostKind, CostLine, DecisionStatus
from bulat.journal import Actor
from bulat.services import decisions as decisions_service
from bulat.services.invoices import create_invoice, issue_invoice
from bulat.services.orders import replace_cost_lines
from bulat.services.summary import morning_summary
from factories import SYS, make_coefficients, make_order, make_shop, make_worked_example


ON = date(2026, 11, 23)
DISPATCHER = Actor("agent", "dispatcher")


def _issued(session, order, amount, due_date, issued_on=date(2026, 11, 1)):
    invoice = create_invoice(session, SYS, order.id, amount=D(amount), issued_on=issued_on, due_date=due_date)
    return issue_invoice(session, SYS, invoice.id)


def test_morning_summary_empty_shop(session):
    make_shop(session)
    result = morning_summary(session, ON)
    assert result["on"] == "2026-11-23"
    assert result["tiles"] == {"in_work": 0, "going_negative": 0, "pending_decisions": 0, "owed": "0.00",
                               "owed_overdue": "0.00"}
    assert result["pending"] == result["overdue"] == result["load"] == []
    assert result["profit"]["base_status"] == "none"
    assert result["profit"]["base_per_month"] is None
    assert result["profit"]["period"] == {"start": "2026-11-01", "end": "2026-11-23"}
    assert result["unallocated"] == {"count": 0, "in": "0.00", "out": "0.00"}


def test_morning_summary_tiles(session):
    make_shop(session)
    make_coefficients(session)
    healthy = make_order(session, "S-1", price_net=D("1000000"), active=True)
    losing = make_order(session, "S-2", price_net=D("1000"), active=True)
    replace_cost_lines(session, SYS, losing.id, [CostLine(CostKind.MATERIALS, D("5000"))])
    _issued(session, healthy, "1200.00", due_date=date(2026, 11, 10))
    _issued(session, healthy, "300.00", due_date=date(2026, 11, 30))
    tiles = morning_summary(session, ON)["tiles"]
    assert tiles["in_work"] == 2
    assert tiles["going_negative"] == 1
    assert tiles["owed"] == "1500.00"
    assert tiles["owed_overdue"] == "1200.00"


def test_morning_summary_lists_capped_at_5(session):
    make_shop(session)
    make_coefficients(session)
    order = make_order(session, "C-1", active=True)
    for day in range(7):
        _issued(session, order, "100.00", due_date=date(2026, 11, 2 + day))
    start = datetime(2026, 11, 20, tzinfo=timezone.utc)
    payload = EXECUTORS["invoice.create"].payload.model_validate(
        {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"})
    for hour in range(7):
        decisions_service.propose(session, DISPATCHER, "invoice.create", payload, reason=f"предложение {hour}",
                                  source_doc=None, now=start + timedelta(hours=hour))
    result = morning_summary(session, ON, now=start + timedelta(hours=7))
    assert len(result["pending"]) == 5
    assert len(result["overdue"]) == 5
    assert result["overdue"][0]["days_overdue"] >= result["overdue"][-1]["days_overdue"]
    assert result["overdue"][0]["days_overdue"] == 21
    assert result["tiles"]["pending_decisions"] == 7
    assert [item["reason"] for item in result["pending"]] == [f"предложение {hour}" for hour in range(5)]
    assert result["pending"][0]["title"] == "Черновик счёта клиенту"


def test_morning_summary_has_no_workers_or_rates(session):
    make_shop(session)
    make_worked_example(session)
    result = morning_summary(session, ON)
    text = json.dumps(result, ensure_ascii=False)
    for forbidden in ("Тестовый работник", "personnel_no", "rate", "hours", "Клиент Демо"):
        assert forbidden not in text
    assert {item["section"] for item in result["load"]} == {"ZAG", "SB"}
    assert result["tiles"]["in_work"] == 1


def test_morning_route_agent_readable(session, agent_client):
    make_shop(session)
    response = agent_client("dispatcher").get("/api/v1/reports/morning", params={"on": "2026-11-23"})
    assert response.status_code == 200
    body = response.json()
    assert body["on"] == "2026-11-23"
    assert "/reports/morning" in AGENT_READABLE


def _propose_invoice(session, agent, order, reason):
    payload = EXECUTORS["invoice.create"].payload.model_validate(
        {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"})
    return decisions_service.propose(session, agent, "invoice.create", payload, reason=reason, source_doc=None,
                                     now=datetime.now(timezone.utc))


def test_morning_summary_agent_sees_only_own_pending(session, client, agent_client):
    make_shop(session)
    order = make_order(session, "A-1")
    mine = _propose_invoice(session, DISPATCHER, order, "моё")
    theirs = _propose_invoice(session, Actor("agent", "other"), order, "чужое")
    agent = agent_client("dispatcher").get("/api/v1/reports/morning", params={"on": "2026-11-23"})
    assert agent.status_code == 200
    assert [item["id"] for item in agent.json()["pending"]] == [str(mine.id)]
    assert agent.json()["tiles"]["pending_decisions"] == 1
    assert "чужое" not in json.dumps(agent.json(), ensure_ascii=False)
    human = client.get("/api/v1/reports/morning", params={"on": "2026-11-23"}).json()
    assert {item["id"] for item in human["pending"]} == {str(mine.id), str(theirs.id)}
    assert human["tiles"]["pending_decisions"] == 2


def test_morning_summary_skips_expired_pending(session):
    make_shop(session)
    order = make_order(session, "E-1")
    stale = _propose_invoice(session, DISPATCHER, order, "просрочено")
    live = _propose_invoice(session, DISPATCHER, order, "живое")
    # Срок в прошлое прямым UPDATE: это не журнал, статус остаётся pending.
    session.execute(update(Decision).where(Decision.id == stale.id)
                    .values(expires_at=datetime.now(timezone.utc) - timedelta(days=1)))
    session.flush()
    result = morning_summary(session, ON)
    assert [item["id"] for item in result["pending"]] == [str(live.id)]
    assert result["tiles"]["pending_decisions"] == 1
    session.expire_all()
    assert session.get(Decision, stale.id).status == DecisionStatus.PENDING
