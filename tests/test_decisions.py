import threading
import time as clock
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select

from bulat.autonomy.executors import EXECUTORS, Executor
from bulat.autonomy.registry import ACTIONS
from bulat.db.models import Decision, Invoice, JournalEntry, MoneyAllocation, PaymentStage, User
from bulat.db.session import BulatSession
from bulat.domain import AccountKind, DecisionStatus, MoneyDirection, TokenKind, UserRole
from bulat.errors import BulatError, DecisionNotPending
from bulat.journal import Actor, acting
from bulat.services import decisions as service
from bulat.services.accounts import OperationInput, create_account, import_statement
from bulat.services.orders import PaymentStageInput, replace_payment_stages
from factories import SYS, make_legal_entity, make_order, make_user


DISPATCHER = Actor("agent", "dispatcher")


def _body(response):
    return response.status_code, response.json()


def _count(session, model, *where):
    return session.scalar(select(func.count()).select_from(model).where(*where))


def _operation(session, amount=D("10.00")):
    entity = make_legal_entity(session)
    account = create_account(session, SYS, name="Банк Демо", kind=AccountKind.BANK, legal_entity_id=entity.id,
                             number="00702810000000000001")
    result = import_statement(session, SYS, account.id, period_start=date(2026, 11, 1), period_end=date(2026, 11, 30),
                              operations=[OperationInput(date(2026, 11, 2), MoneyDirection.OUT, amount,
                                                         external_id=f"op-{uuid4().hex[:8]}")])
    return result.created[0]


def _allocate_body(operation_id, **extra):
    return {"payload": {"operation_id": str(operation_id), "lines": [{"amount": "10.00", "category": "rent"}]},
            "reason": "назначение: оплата счёта 5", "source_doc": "statement:1", **extra}


def _set_stage(client, name, stage):
    assert client.put(f"/api/v1/actions/{name}/stage", json={"stage": stage}).status_code == 200


def _propose(session, name, payload, *, agent=DISPATCHER, now=None, reason="предложение агента"):
    model = EXECUTORS[name].payload.model_validate(payload)
    decision = service.propose(session, agent, name, model, reason=reason, source_doc=None,
                               now=now or datetime.now(timezone.utc))
    session.commit()
    return decision


def _invoice_payload(order):
    return {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"}


def test_executors_match_agent_actions():
    assert set(EXECUTORS) == {n for n, a in ACTIONS.items() if a.agent}


def test_agent_stage2_executes_in_frame(client, agent_client, session):
    operation = _operation(session)
    _set_stage(client, "operation.allocate", 2)
    agent = agent_client("dispatcher")
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_allocate_body(operation.id))
    assert response.status_code == 200
    body = response.json()
    assert set(body) == {"result"}
    assert [(line["category"], line["amount"]) for line in body["result"]] == [("rent", "10.00")]
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "operation.allocate")).first()
    assert entry.actor == "agent:dispatcher"
    assert entry.reason == "назначение: оплата счёта 5"
    assert entry.source_doc == "statement:1"


def test_agent_stage1_proposes(agent_client, session):
    operation = _operation(session)
    agent = agent_client("dispatcher")
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_allocate_body(operation.id))
    assert response.status_code == 201
    decision = response.json()["decision"]
    assert decision["status"] == "pending"
    assert decision["proposed_by"] == "agent:dispatcher"
    assert decision["action"] == "operation.allocate"
    assert _count(session, MoneyAllocation, MoneyAllocation.operation_id == operation.id) == 0
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.propose")).one()
    assert entry.actor == "agent:dispatcher"
    created = datetime.fromisoformat(decision["created_at"])
    expires = datetime.fromisoformat(decision["expires_at"])
    assert expires - created == timedelta(days=30)


def test_propose_flag_at_stage2(client, agent_client, session):
    operation = _operation(session)
    _set_stage(client, "operation.allocate", 2)
    agent = agent_client("dispatcher")
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_allocate_body(operation.id, propose=True))
    assert response.status_code == 201
    assert response.json()["decision"]["status"] == "pending"
    assert _count(session, MoneyAllocation, MoneyAllocation.operation_id == operation.id) == 0


def test_agent_stage0_disabled(client, agent_client, session):
    operation = _operation(session)
    _set_stage(client, "operation.allocate", 0)
    agent = agent_client("dispatcher")
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_allocate_body(operation.id))
    assert _body(response) == (403, {"error": "action_disabled"})
    assert _count(session, Decision) == 0


def test_agent_path_errors(client, agent_client, session):
    operation = _operation(session)
    agent = agent_client("dispatcher")
    body = _allocate_body(operation.id)
    assert _body(client.post("/api/v1/agent/actions/operation.allocate", json=body)) == (403, {"error": "agent_only"})
    assert _body(agent.post("/api/v1/agent/actions/no.such", json=body)) == (404, {"error": "unknown_action"})
    assert _body(agent.post("/api/v1/agent/actions/section.create", json=body)) == (
        403, {"error": "action_not_for_agents"})
    extra = {**body, "payload": {**body["payload"], "bogus": "секрет-123"}}
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=extra)
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert all(set(item) == {"loc", "type", "msg"} for item in response.json()["detail"])
    assert "секрет-123" not in response.text
    response = agent.post("/api/v1/agent/actions/operation.allocate", json={**body, "reason": ""})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert _count(session, Decision) == 0


def test_agent_service_refusal_writes_nothing(client, agent_client, session):
    _operation(session)
    _set_stage(client, "operation.allocate", 2)
    agent = agent_client("dispatcher")
    journal_before, decisions_before = _count(session, JournalEntry), _count(session, Decision)
    response = agent.post("/api/v1/agent/actions/operation.allocate", json=_allocate_body(uuid4()))
    assert _body(response) == (404, {"error": "not_found"})
    assert (_count(session, JournalEntry), _count(session, Decision)) == (journal_before, decisions_before)


def test_approve_executes_in_decision_frame(client, session):
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={"note": "ок"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "approved"
    assert body["result"]["id"]
    assert body["decided_by"] == "human:test"
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "invoice.create")).one()
    assert entry.actor == "human:test"
    assert entry.reason == f"decision:{decision.id}"
    approved = session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.approve")).one()
    assert approved.reason == "ок"


def test_approve_service_refusal_fails(client, session):
    order = make_order(session)
    replace_payment_stages(session, SYS, order.id, [PaymentStageInput("Аванс", D("1"))])
    before = _count(session, PaymentStage, PaymentStage.order_id == order.id)
    payload = {"order_id": str(order.id), "stages": [{"name": "Аванс", "share": "0.5"}, {"name": "Остаток", "share": "0.6"}]}
    decision = _propose(session, "order.payment_stages.replace", payload)
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("failed", "shares_must_sum_to_one")
    assert _count(session, PaymentStage, PaymentStage.order_id == order.id) == before
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.fail")).one()


def test_approve_failure_rolls_back_partial_effects(client, session, monkeypatch):
    real = EXECUTORS["invoice.create"]

    class Boom(BulatError):
        code = "boom"
        http_status = 409

    def boom(s, actor, payload):
        real.run(s, actor, payload)
        s.flush()
        raise Boom()

    monkeypatch.setitem(EXECUTORS, "invoice.create", Executor(real.payload, boom))
    order = make_order(session)
    before = _count(session, Invoice, Invoice.order_id == order.id)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("failed", "boom")
    assert _count(session, Invoice, Invoice.order_id == order.id) == before
    assert _count(session, JournalEntry, JournalEntry.action == "invoice.create") == 0
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.fail")).one()


def test_approve_twice_409(client, session):
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    assert client.post(f"/api/v1/decisions/{decision.id}/approve", json={}).status_code == 200
    second = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert _body(second) == (409, {"error": "decision_not_pending"})


def test_approve_expired_409(client, session):
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order),
                        now=datetime.now(timezone.utc) - timedelta(days=31))
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert _body(response) == (409, {"error": "decision_expired"})
    session.expire_all()
    stored = session.get(Decision, decision.id)
    assert stored.status == DecisionStatus.EXPIRED
    assert stored.decided_by == "system:decisions"


def test_approve_wrong_role_403(client_as, session):
    order = make_order(session)
    from factories import make_section, make_worker
    from bulat.domain import PayScheme

    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    invoice = _propose(session, "invoice.create", _invoice_payload(order))
    rate = _propose(session, "pay_rate.add", {"worker_id": str(worker.id), "valid_from": "2026-11-01",
                                              "scheme": "hourly", "amount": "500"})
    master = client_as("master", login="master-1", section=section)
    staff = client_as("staff", login="staff-1")
    assert _body(master.post(f"/api/v1/decisions/{invoice.id}/approve", json={})) == (403, {"error": "role_forbidden"})
    assert _body(staff.post(f"/api/v1/decisions/{rate.id}/approve", json={})) == (403, {"error": "role_forbidden"})


def test_reject_requires_note(client, session):
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    response = client.post(f"/api/v1/decisions/{decision.id}/reject", json={})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    response = client.post(f"/api/v1/decisions/{decision.id}/reject", json={"note": "не тот заказ"})
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"
    assert response.json()["note"] == "не тот заказ"
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.reject")).one()
    assert entry.actor == "human:test"
    assert _count(session, Invoice, Invoice.order_id == order.id) == 0


def test_agent_sees_only_own(client, agent_client, session):
    order = make_order(session)
    mine = _propose(session, "invoice.create", _invoice_payload(order), agent=DISPATCHER)
    theirs = _propose(session, "invoice.create", _invoice_payload(order), agent=Actor("agent", "other"))
    other = agent_client("other")
    listed = other.get("/api/v1/decisions")
    assert listed.status_code == 200
    assert [row["id"] for row in listed.json()] == [str(theirs.id)]
    assert _body(other.get(f"/api/v1/decisions/{mine.id}")) == (404, {"error": "not_found"})
    assert other.get(f"/api/v1/decisions/{theirs.id}").json()["proposed_by"] == "agent:other"
    owner_ids = {row["id"] for row in client.get("/api/v1/decisions").json()}
    assert owner_ids == {str(mine.id), str(theirs.id)}
    assert client.get("/api/v1/decisions", params={"status": "approved"}).json() == []
    assert client.get(f"/api/v1/decisions/{mine.id}").json()["id"] == str(mine.id)


def test_expire_overdue_journal(session):
    order = make_order(session)
    old = datetime.now(timezone.utc) - timedelta(days=40)
    first = _propose(session, "invoice.create", _invoice_payload(order), now=old)
    second = _propose(session, "invoice.create", _invoice_payload(order), now=old)
    live = _propose(session, "invoice.create", _invoice_payload(order))
    assert service.expire_overdue(session, datetime.now(timezone.utc)) == 2
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "decision.expire")).all()
    assert {entry.entity_id for entry in entries} == {str(first.id), str(second.id)}
    assert {entry.actor for entry in entries} == {"system:decisions"}
    assert session.get(Decision, live.id).status == DecisionStatus.PENDING


def _fresh_database(pg_server, name):
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def test_cli_decisions_expire(pg_server, monkeypatch, capsys):
    database_url = _fresh_database(pg_server, "bulat_dec")
    engine = create_engine(database_url)
    try:
        with BulatSession(bind=engine) as s:
            order = make_order(s)
            old = datetime.now(timezone.utc) - timedelta(days=40)
            _propose(s, "invoice.create", _invoice_payload(order), now=old)
            _propose(s, "invoice.create", _invoice_payload(order))

        from bulat.cli import main

        monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
        assert main(["decisions", "expire"]) == 0
        assert capsys.readouterr().out.strip() == "expired=1"
        with BulatSession(bind=engine) as s:
            entry = s.scalars(select(JournalEntry).where(JournalEntry.action == "decision.expire")).one()
            assert entry.actor == "system:decisions"
    finally:
        engine.dispose()


def test_stored_payload_unparseable_fails(client, session):
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    with acting(session, SYS, action="decision.propose"):
        decision.payload = {"bogus": 1}
        session.flush()
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("failed", "invalid_request")
    assert _count(session, Invoice, Invoice.order_id == order.id) == 0


def _forged_decision(session):
    # Колонка action — строка без ограничения: действие не из реестра бывает только при подделке базы.
    order = make_order(session)
    decision = _propose(session, "invoice.create", _invoice_payload(order))
    with acting(session, SYS, action="decision.propose"):
        decision.action = "bogus.action"
        session.flush()
    return order, decision


def test_unknown_action_approve_fails(client, session):
    order, decision = _forged_decision(session)
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("failed", "unknown_action")
    assert _count(session, Invoice, Invoice.order_id == order.id) == 0


def test_unknown_action_owner_only(client, client_as, session):
    _, decision = _forged_decision(session)
    staff = client_as("staff", login="staff-1")
    assert _body(staff.post(f"/api/v1/decisions/{decision.id}/approve", json={})) == (403, {"error": "role_forbidden"})
    response = client.post(f"/api/v1/decisions/{decision.id}/reject", json={"note": "подделка"})
    assert response.status_code == 200
    assert response.json()["status"] == "rejected"


def test_concurrent_approve_one_wins(pg_server):
    database_url = _fresh_database(pg_server, "bulat_race")
    engine_a, engine_b = create_engine(database_url), create_engine(database_url)
    try:
        with BulatSession(bind=engine_a) as s:
            order = make_order(s)
            order_id = order.id
            user_id = make_user(s, "race-owner", UserRole.OWNER).id
            decision_id = _propose(s, "invoice.create", _invoice_payload(order)).id

        a_done, release = threading.Event(), threading.Event()
        outcome = {}

        def principal(s):
            from bulat.api.deps import Principal

            return Principal(TokenKind.HUMAN, None, s.get(User, user_id), None)

        def run_a():
            with BulatSession(bind=engine_a) as s:
                try:
                    decision = service.approve(s, principal(s), decision_id, note=None, now=datetime.now(timezone.utc))
                    outcome["a"] = decision.status
                    a_done.set()
                    release.wait(timeout=10)
                    s.commit()
                except Exception as error:  # noqa: BLE001 — поток передаёт ошибку проверке
                    outcome["a"] = error
                    a_done.set()

        def run_b():
            with BulatSession(bind=engine_b) as s:
                try:
                    service.approve(s, principal(s), decision_id, note=None, now=datetime.now(timezone.utc))
                    s.commit()
                    outcome["b"] = "approved"
                except Exception as error:  # noqa: BLE001
                    outcome["b"] = error

        thread_a = threading.Thread(target=run_a)
        thread_a.start()
        assert a_done.wait(timeout=10)
        thread_b = threading.Thread(target=run_b)
        thread_b.start()
        # B успевает упереться в FOR UPDATE, пока A держит транзакцию; иначе он увидит approved — исход тот же.
        clock.sleep(0.5)
        release.set()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)
        assert not thread_a.is_alive() and not thread_b.is_alive()
        assert outcome["a"] == DecisionStatus.APPROVED
        assert isinstance(outcome["b"], DecisionNotPending)
        with BulatSession(bind=engine_a) as s:
            assert _count(s, Invoice, Invoice.order_id == order_id) == 1
            assert s.get(Decision, decision_id).status == DecisionStatus.APPROVED
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_approve_export_with_bad_elba_settings_fails_not_500(client, session, monkeypatch):
    from bulat.services import invoices as invoices_service

    order = make_order(session, number="E-9", price_net=D("10000.00"))
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("12000.00"), issued_on=date(2026, 11, 5))
    invoice = invoices_service.issue_invoice(session, SYS, draft.id)
    decision = _propose(session, "invoice.export", {"invoice_id": str(invoice.id)})
    monkeypatch.setenv("BULAT_ELBA_KEY", "k-bad-settings")
    monkeypatch.setenv("BULAT_ELBA_URL", "ftp://x")
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["error"]) == ("failed", "elba_config_invalid")
    assert "k-bad-settings" not in response.text
