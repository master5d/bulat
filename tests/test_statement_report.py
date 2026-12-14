from datetime import date
from decimal import Decimal as D
from uuid import uuid4

from bulat.api.serialize import report_payload
from bulat.domain import MoneyCategory, MoneyDirection
from bulat.services.accounts import OperationInput, import_statement
from bulat.services.allocation import create_rule, run_rules, statement_report
from factories import SYS, make_bank_account, make_legal_entity


DAY = date(2026, 11, 2)
SIX = {"by_rules", "by_agent", "manual", "queue", "proposed", "agent_approved"}


def _statement(session, account, count, *, day=DAY, purposes=None):
    purposes = purposes or [None] * count
    result = import_statement(
        session, SYS, account.id, period_start=day.replace(day=1), period_end=day,
        operations=[OperationInput(day, MoneyDirection.OUT, D("10.00"), purpose=purpose,
                                   external_id=f"op-{uuid4().hex[:8]}") for purpose in purposes],
    )
    session.commit()
    return result.statement.id, result.created


def _account(session):
    return make_bank_account(session, make_legal_entity(session))


def _body(operation_id, category="rent", **extra):
    return {"payload": {"operation_id": str(operation_id), "lines": [{"amount": "10.00", "category": category}]},
            "reason": "назначение: аренда", **extra}


def _set_stage(client, stage):
    assert client.put("/api/v1/actions/operation.allocate/stage", json={"stage": stage}).status_code == 200


def _propose(agent, operation_id, **extra):
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_body(operation_id, **extra))
    assert response.status_code == 201
    return response.json()["decision"]["id"]


def _approve(client, decision_id):
    response = client.post(f"/api/v1/decisions/{decision_id}/approve", json={})
    assert response.status_code == 200 and response.json()["status"] == "approved"


def test_report_six_fields_sum_to_total(client, agent_client, session):
    account = _account(session)
    create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, purpose_contains="аренда")
    sid, (ruled, agented, manual, queued, proposed, approved) = _statement(
        session, account, 6, purposes=["Аренда цеха", None, None, None, None, None])
    run_rules(session, SYS, [ruled.id])
    session.commit()
    agent = agent_client("dispatcher")
    _approve(client, _propose(agent, approved.id))
    _propose(agent, proposed.id)
    _set_stage(client, 2)
    assert agent.post("/api/v1/agent/actions/operation.allocate", json=_body(agented.id)).status_code == 200
    assert client.put(f"/api/v1/operations/{manual.id}/allocation",
                      json=[{"amount": "10.00", "category": "utilities"}]).status_code == 200
    r = statement_report(session, sid)
    assert (r.by_rules, r.by_agent, r.manual, r.queue, r.proposed, r.agent_approved) == (1, 1, 1, 1, 1, 1)
    assert r.total == 6


def test_report_proposed_counts_pending_agent_decision(client, agent_client, session):
    account = _account(session)
    sid, (first, _, _) = _statement(session, account, 3)
    _, (other,) = _statement(session, account, 1, day=date(2026, 12, 2))
    agent = agent_client("dispatcher")
    _propose(agent, first.id)
    # Решение по операции другой выписки на этот отчёт не влияет.
    _propose(agent, other.id)
    r = statement_report(session, sid)
    assert r.proposed == 1
    assert r.queue == 2
    assert r.total == 3


def test_report_agent_approved_counts_approved_agent_decision(client, agent_client, session):
    account = _account(session)
    sid, (operation,) = _statement(session, account, 1)
    agent = agent_client("dispatcher")
    _approve(client, _propose(agent, operation.id))
    r = statement_report(session, sid)
    assert (r.agent_approved, r.manual, r.by_agent) == (1, 0, 0)

    direct_sid, (direct,) = _statement(session, account, 1, day=date(2026, 12, 2))
    _set_stage(client, 2)
    assert agent.post("/api/v1/agent/actions/operation.allocate", json=_body(direct.id)).status_code == 200
    r = statement_report(session, direct_sid)
    assert (r.by_agent, r.agent_approved) == (1, 0)


def test_report_agent_approved_lost_after_manual_reallocation(client, agent_client, session):
    account = _account(session)
    sid, (operation,) = _statement(session, account, 1)
    agent = agent_client("dispatcher")
    _approve(client, _propose(agent, operation.id))
    assert statement_report(session, sid).agent_approved == 1
    response = client.put(f"/api/v1/operations/{operation.id}/allocation",
                          json=[{"amount": "10.00", "category": "utilities"}])
    assert response.status_code == 200
    r = statement_report(session, sid)
    assert r.agent_approved == 0
    assert r.manual == 1


def test_report_payload_six_shares(client, agent_client, session):
    account = _account(session)
    sid, (first, _) = _statement(session, account, 2)
    _propose(agent_client("dispatcher"), first.id)
    r = statement_report(session, sid)
    payload = report_payload(r, sid)
    assert set(payload["shares"]) == SIX
    assert sum(payload[key] for key in SIX) == payload["total"] == 2
    assert (payload["proposed"], payload["queue"]) == (1, 1)


def test_run_rules_report_has_zero_proposed(session):
    account = _account(session)
    _statement(session, account, 2)
    report = run_rules(session, SYS).report
    assert report.proposed == 0 and report.agent_approved == 0
    assert report.total == 2
