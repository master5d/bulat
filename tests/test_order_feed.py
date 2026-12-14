from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from itertools import count
from pathlib import Path
import re
from uuid import UUID, uuid4

from sqlalchemy import event, select

from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import ACTIONS
from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import JournalEntry, MoneyAllocation, OrderPart, OrderSection
from bulat.demo.kmd_package import demo_rules
from bulat.domain import DecisionStatus, MaterialUnit, MoneyCategory, MoneyDirection, MovementKind
from bulat.journal import Actor, acting
from bulat.services import decisions as decisions_service
from bulat.services.accounts import AllocationInput, OperationInput, allocate_operation, import_statement
from bulat.services.invoices import create_invoice, issue_invoice
from bulat.services.material_ledger import add_line, record_movement, remove_line, update_line
from bulat.services.materials import (
    apply_cutting_variant,
    compute_cutting_plan,
    replace_order_parts,
    set_material_rules,
)
from bulat.services.orders import OrderSectionInput, replace_order_sections
from factories import SYS, make_cash_account, make_order, make_section


DISPATCHER = Actor("agent", "dispatcher")
DAY = date(2026, 11, 2)
NOW = datetime(2026, 11, 2, 9, tzinfo=timezone.utc)
ITEM_KEYS = {"kind", "at", "actor", "action", "title", "status", "decision_id", "entity", "entity_id"}


def _propose(session, action, payload, *, now=NOW):
    model = EXECUTORS[action].payload.model_validate(payload)
    return decisions_service.propose(session, DISPATCHER, action, model, reason="предложение", source_doc=None, now=now)


def _invoice_decision(session, order, *, now=NOW):
    return _propose(session, "invoice.create", {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"},
                    now=now)


def _feed(client, order, **params):
    response = client.get(f"/api/v1/orders/{order.id}/feed", params=params)
    assert response.status_code == 200, response.text
    return response.json()


def _operation(session, account, external_id, direction=MoneyDirection.OUT):
    result = import_statement(session, SYS, account.id, period_start=DAY, period_end=DAY,
                              operations=[OperationInput(DAY, direction, D("100"), external_id=external_id)])
    return result.created[0]


def test_feed_decision_by_order_id(session, client):
    order = make_order(session)
    decision = _invoice_decision(session, order)
    [item] = [i for i in _feed(client, order) if i["kind"] == "decision"]
    assert item["decision_id"] == str(decision.id)
    assert item["status"] == "pending"
    assert item["title"] == ACTIONS["invoice.create"].title
    assert (item["action"], item["actor"], item["entity"], item["entity_id"]) == (
        "invoice.create", "agent:dispatcher", None, None)


def test_feed_decision_by_invoice_and_operation(session, client):
    order = make_order(session, "T-1")
    draft = create_invoice(session, SYS, order.id, amount=D("100"), issued_on=DAY)
    issued = issue_invoice(session, SYS, create_invoice(session, SYS, order.id, amount=D("100"), issued_on=DAY).id)
    account = make_cash_account(session)
    paid = _operation(session, account, "in-1", MoneyDirection.IN)
    allocate_operation(session, SYS, paid.id, [AllocationInput(D("100"), MoneyCategory.CLIENT_RECEIPT, invoice_id=issued.id)])
    stranger = _operation(session, account, "out-1")
    by_invoice = _propose(session, "invoice.issue", {"invoice_id": str(draft.id)})
    by_operation = _propose(session, "operation.allocate", {
        "operation_id": str(paid.id), "lines": [{"amount": "100.00", "category": "client_receipt", "invoice_id": str(issued.id)}]})
    _propose(session, "operation.allocate", {
        "operation_id": str(stranger.id), "lines": [{"amount": "100.00", "category": "rent"}]})
    feed = _feed(client, order)
    assert {i["decision_id"] for i in feed if i["kind"] == "decision"} == {str(by_invoice.id), str(by_operation.id)}
    # Отбор журнала сравнивает строки: журнал пишет order_id и invoice_id строкой UUID.
    [allocation] = session.scalars(select(JournalEntry).where(JournalEntry.entity == "money_allocations")).all()
    assert (allocation.after["order_id"], allocation.after["invoice_id"]) == (str(order.id), str(issued.id))
    assert allocation.entity_id in {i["entity_id"] for i in feed if i["kind"] == "journal"}


def test_feed_pending_allocation_proposal(session, client):
    # Форма диспетчера (dispatcher/allocate.py, allocation_line): заказ и счёт лежат в lines[], а операция не разнесена,
    # поэтому ни ключи верхнего уровня, ни разнесённые операции заказа такое предложение не находят.
    mine, billed, stranger = make_order(session, "T-1"), make_order(session, "T-2"), make_order(session, "T-3")
    invoice = issue_invoice(session, SYS, create_invoice(session, SYS, billed.id, amount=D("100"), issued_on=DAY).id)
    create_invoice(session, SYS, stranger.id, amount=D("100"), issued_on=DAY)
    account = make_cash_account(session)
    # Это предложение ниже отклоняет маршрут человека по настоящим часам: срок отсчитан от них же, а не от NOW.
    by_order = _propose(session, "operation.allocate", {
        "operation_id": str(_operation(session, account, "out-1").id),
        "lines": [{"amount": "100.00", "category": "materials", "order_id": str(mine.id), "invoice_id": None}]},
        now=datetime.now(timezone.utc))
    by_invoice = _propose(session, "operation.allocate", {
        "operation_id": str(_operation(session, account, "in-1", MoneyDirection.IN).id),
        "lines": [{"amount": "100.00", "category": "client_receipt", "order_id": None, "invoice_id": str(invoice.id)}]})
    assert session.scalars(select(MoneyAllocation)).all() == []
    # Payload хранится model_dump(mode="json"): UUID в lines[] — строкой, пустое поле — null.
    assert by_invoice.payload["lines"] == [
        {"amount": "100.00", "category": "client_receipt", "order_id": None, "invoice_id": str(invoice.id)}]

    def decisions(order):
        return {(i["decision_id"], i["status"]) for i in _feed(client, order) if i["kind"] == "decision"}

    assert decisions(mine) == {(str(by_order.id), "pending")}
    assert decisions(billed) == {(str(by_invoice.id), "pending")}
    assert decisions(stranger) == set()
    # Отклонённое предложение остаётся в ленте своего заказа: операция так и не разнесена, его находит lines[].
    rejected = client.post(f"/api/v1/decisions/{by_order.id}/reject", json={"note": "не тот заказ"})
    assert rejected.status_code == 200, rejected.text
    assert session.scalars(select(MoneyAllocation)).all() == []
    assert decisions(mine) == {(str(by_order.id), "rejected")}


def test_feed_journal_children_incl_deleted(session, client):
    first = make_section(session, "Резка")
    second = make_section(session, "Сборка", position=2)
    order = make_order(session)
    for section in (first, second):
        response = client.put(f"/api/v1/orders/{order.id}/sections",
                              json=[{"section_id": str(section.id), "position": 1, "norm_hours": "10"}])
        assert response.status_code == 200, response.text
    [deleted] = session.scalars(select(JournalEntry).where(
        JournalEntry.entity == "order_sections", JournalEntry.after.is_(None))).all()
    assert deleted.before["order_id"] == str(order.id)
    assert deleted.before["section_id"] == str(first.id)
    assert session.get(OrderSection, UUID(deleted.entity_id)) is None
    items = [i for i in _feed(client, order) if i["kind"] == "journal" and i["entity"] == "order_sections"]
    assert deleted.entity_id in {i["entity_id"] for i in items}
    assert len(items) == 3
    assert {i["title"] for i in items} == {ACTIONS["order.sections.replace"].title}


def test_feed_in_place_child_update(session, client):
    section = make_section(session)
    mine, other = make_order(session, "T-1"), make_order(session, "T-2")
    invoices, rows = {}, {}
    for order in (mine, other):
        replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"))])
        invoices[order.id] = create_invoice(session, SYS, order.id, amount=D("100"), issued_on=DAY)
        rows[order.id] = session.scalar(select(OrderSection).where(OrderSection.order_id == order.id))
        issued = client.post(f"/api/v1/invoices/{invoices[order.id].id}/issue")
        assert issued.status_code == 200, issued.text
        done = client.post(f"/api/v1/orders/{order.id}/sections/{section.id}/complete",
                           json={"completed_at": "2026-11-15T12:00:00+03:00"})
        assert done.status_code == 200, done.text
    journal = {(i["entity"], i["entity_id"], i["action"]) for i in _feed(client, mine) if i["kind"] == "journal"}
    assert ("invoices", str(invoices[mine.id].id), "invoice.issue") in journal
    assert ("order_sections", str(rows[mine.id].id), "order.section.complete") in journal
    assert ("invoices", str(invoices[other.id].id), "invoice.issue") not in journal
    assert ("order_sections", str(rows[other.id].id), "order.section.complete") not in journal


def test_feed_excludes_other_order(session, client):
    section = make_section(session)
    mine, other = make_order(session, "T-1"), make_order(session, "T-2")
    d1 = _invoice_decision(session, mine)
    _invoice_decision(session, other)
    create_invoice(session, SYS, other.id, amount=D("100"), issued_on=DAY)
    replace_order_sections(session, SYS, other.id, [OrderSectionInput(section.id, 1, D("10"))])
    feed = _feed(client, mine)
    assert {i["decision_id"] for i in feed if i["kind"] == "decision"} == {str(d1.id)}
    other_rows = {str(other.id)} | {str(row.id) for row in session.scalars(
        select(OrderSection).where(OrderSection.order_id == other.id)).all()}
    journal = [i for i in feed if i["kind"] == "journal"]
    assert not other_rows & {i["entity_id"] for i in journal}
    assert {i["entity"] for i in journal} == {"orders"}
    assert {i["entity_id"] for i in journal} == {str(mine.id)}


def test_feed_pending_first_then_newest(session, client):
    order = make_order(session)
    pending = _invoice_decision(session, order, now=datetime(2026, 11, 1, 9, tzinfo=timezone.utc))
    rejected = _invoice_decision(session, order, now=datetime(2026, 11, 2, 9, tzinfo=timezone.utc))
    with acting(session, SYS, action="decision.reject"):
        rejected.status = DecisionStatus.REJECTED
        rejected.decided_by = "human:test"
        rejected.decided_at = datetime(2026, 11, 2, 10, tzinfo=timezone.utc)
        rejected.note = "не нужно"
        session.flush()
    # Время записи журнала задаём прямой вставкой: по умолчанию at — время транзакции базы, одно на весь тест.
    session.add(JournalEntry(at=datetime(2026, 11, 3, 9, tzinfo=timezone.utc), actor="human:test", action="order.status",
                             entity="orders", entity_id=str(order.id), before={"status": "draft"},
                             after={"status": "active"}))
    session.flush()
    feed = _feed(client, order)
    assert (feed[0]["decision_id"], feed[0]["status"]) == (str(pending.id), "pending")
    rest = feed[1:]
    assert [i["at"] for i in rest] == sorted((i["at"] for i in rest), reverse=True)
    late = next(n for n, i in enumerate(rest) if i["kind"] == "journal" and i["at"].startswith("2026-11-03T09:00"))
    early = next(n for n, i in enumerate(rest) if i["decision_id"] == str(rejected.id))
    assert late < early
    assert rest[early]["status"] == "rejected"


def test_feed_limit_bounds(session, client):
    order = make_order(session)
    _invoice_decision(session, order)
    assert len(_feed(client, order, limit=1)) == 1
    assert len(_feed(client, order, limit=200)) > 1
    # Отказы — последними: неудачный запрос откатывает несохранённые данные теста на общей сессии.
    for limit in (0, 201):
        response = client.get(f"/api/v1/orders/{order.id}/feed", params={"limit": limit})
        assert (response.status_code, response.json()["error"]) == (422, "invalid_request"), limit
    missing = client.get(f"/api/v1/orders/{uuid4()}/feed")
    assert (missing.status_code, missing.json()) == (404, {"error": "not_found"})


def test_feed_no_before_after(session, client):
    section = make_section(session)
    order = make_order(session)
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"))])
    _invoice_decision(session, order)
    feed = _feed(client, order)
    assert {i["kind"] for i in feed} == {"decision", "journal"}
    for item in feed:
        assert set(item) == ITEM_KEYS


def test_feed_shows_parts_and_cutting(session, client):
    mine, other = make_order(session, "T-1"), make_order(session, "T-2")
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    first_parts = [
        PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 9050, 2, D("187.24"), (("ФС1", 2),)),
        PartLine(2, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5980, 2, D("110.03"), (("П1", 2),)),
    ]
    second_parts = [
        PartLine(1, "I30Б1", "ГОСТ Р 57837-2017", "С355", 8400, 1, D("276.36"), (("К1", 1),)),
    ]
    for order in (mine, other):
        replace_order_parts(session, SYS, order.id, first_parts)
    first_part_ids = {
        str(row.id)
        for row in session.scalars(select(OrderPart).where(OrderPart.order_id == mine.id)).all()
    }
    assert len(first_part_ids) == 2

    for order in (mine, other):
        plan = compute_cutting_plan(session, SYS, order.id, budget_seconds=0.1)
        apply_cutting_variant(
            session,
            SYS,
            order.id,
            variant="no_splice",
            fingerprint=plan.fingerprint,
        )

    feed = _feed(client, mine)
    journal = [i for i in feed if i["kind"] == "journal"]
    actions = {i["action"] for i in journal}
    assert {"order.parts.replace", "order.cutting.compute", "order.cutting.apply"} <= actions
    triples = {(i["entity"], i["entity_id"], i["action"]) for i in journal}
    assert ("order_cutting_plans", str(mine.id), "order.cutting.compute") in triples
    assert ("order_cutting_plans", str(mine.id), "order.cutting.apply") in triples

    replace_order_parts(session, SYS, mine.id, second_parts)
    for part_id in first_part_ids:
        assert session.get(OrderPart, UUID(part_id)) is None

    feed_after = _feed(client, mine)
    journal_after = [i for i in feed_after if i["kind"] == "journal"]
    part_items = [i for i in journal_after if i["entity"] == "order_parts"]
    # Записи деталей одной транзакции сведены в одну строку ленты. В тесте обе загрузки идут одной транзакцией
    # (общий at), поэтому строка одна; в работе каждая загрузка — свой запрос и своя строка.
    assert len(part_items) == 1
    assert {i["action"] for i in part_items} == {"order.parts.replace"}
    assert {i["entity_id"] for i in part_items} == {None}
    # Сведение идёт до limit: большая ведомость не вытесняет остальные записи ленты.
    short = [i for i in _feed(client, mine, limit=5) if i["kind"] == "journal"]
    assert {"order.cutting.compute", "order.cutting.apply"} <= {i["action"] for i in short}

    other_part_ids = {
        str(row.id)
        for row in session.scalars(select(OrderPart).where(OrderPart.order_id == other.id)).all()
    }
    other_ids = {str(other.id)} | other_part_ids
    assert not (other_ids & {i["entity_id"] for i in journal_after})


def test_feed_shows_material_ledger_in_order(session, client):
    mine, other = make_order(session, "ML-FEED-1"), make_order(session, "ML-FEED-2")

    # Журнал в PostgreSQL append-only (UPDATE запрещён триггером), а время транзакции одно на весь тест:
    # проставляем последовательный at в момент вставки каждой записи.
    tick = count(1)

    def _stamp(_mapper, _connection, target):
        target.at = NOW + timedelta(minutes=next(tick))

    event.listen(JournalEntry, "before_insert", _stamp)
    try:
        line = add_line(session, SYS, mine.id, material_name="Лист 10 Ст3", unit=MaterialUnit.KG, need=D("100.000"))
        temp = add_line(session, SYS, mine.id, material_name="Уголок 50", unit=MaterialUnit.M, need=D("20.000"))
        update_line(session, SYS, line.id, {"need": D("120.000")})
        remove_line(session, SYS, temp.id)
        mov_issue = record_movement(session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("80.000"), moved_on=DAY)
        mov_use = record_movement(session, SYS, line.id, kind=MovementKind.USE, qty=D("30.000"), moved_on=DAY)
        mov_return = record_movement(session, SYS, line.id, kind=MovementKind.RETURN, qty=D("10.000"), moved_on=DAY)
        mov_counter = record_movement(
            session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("15.000"), moved_on=DAY, note="Встречное движение",
        )
    finally:
        event.remove(JournalEntry, "before_insert", _stamp)

    other_line = add_line(session, SYS, other.id, material_name="Швеллер 20", unit=MaterialUnit.M, need=D("50.000"))
    update_line(session, SYS, other_line.id, {"need": D("60.000")})
    other_temp = add_line(session, SYS, other.id, material_name="Полоса 40x4", unit=MaterialUnit.M, need=D("10.000"))
    remove_line(session, SYS, other_temp.id)
    other_issue = record_movement(session, SYS, other_line.id, kind=MovementKind.ISSUE, qty=D("40.000"), moved_on=DAY)
    other_use = record_movement(session, SYS, other_line.id, kind=MovementKind.USE, qty=D("10.000"), moved_on=DAY)
    other_return = record_movement(session, SYS, other_line.id, kind=MovementKind.RETURN, qty=D("5.000"), moved_on=DAY)

    feed = _feed(client, mine)
    for item in feed:
        assert set(item) == ITEM_KEYS

    ledger_items = [
        i for i in feed if i["kind"] == "journal" and i["entity"] in ("order_material_lines", "order_material_movements")
    ]
    assert [i["at"] for i in ledger_items] == sorted((i["at"] for i in ledger_items), reverse=True)
    assert [(i["entity"], i["entity_id"], i["action"], i["title"]) for i in ledger_items] == [
        ("order_material_movements", str(mov_counter.id), "material.issue", ACTIONS["material.issue"].title),
        ("order_material_movements", str(mov_return.id), "material.return", ACTIONS["material.return"].title),
        ("order_material_movements", str(mov_use.id), "material.use", ACTIONS["material.use"].title),
        ("order_material_movements", str(mov_issue.id), "material.issue", ACTIONS["material.issue"].title),
        ("order_material_lines", str(temp.id), "material_line.remove", ACTIONS["material_line.remove"].title),
        ("order_material_lines", str(line.id), "material_line.update", ACTIONS["material_line.update"].title),
        ("order_material_lines", str(temp.id), "material_line.add", ACTIONS["material_line.add"].title),
        ("order_material_lines", str(line.id), "material_line.add", ACTIONS["material_line.add"].title),
    ]
    for item in ledger_items:
        assert item["title"] != item["action"]

    other_ids = {
        str(other.id),
        str(other_line.id),
        str(other_temp.id),
        str(other_issue.id),
        str(other_use.id),
        str(other_return.id),
    }
    assert not (other_ids & {i["entity_id"] for i in feed})


def test_feed_material_movements_not_collapsed_on_same_at(session, client):
    order = make_order(session, "ML-FEED-SAME-AT")
    line = add_line(session, SYS, order.id, material_name="Лист 8 Ст3", unit=MaterialUnit.KG, need=D("50.000"))
    first_issue = record_movement(session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("30.000"), moved_on=DAY)
    counter_issue = record_movement(
        session, SYS, line.id, kind=MovementKind.ISSUE, qty=D("10.000"), moved_on=DAY, note="Довыдача",
    )

    issue_items = [
        i
        for i in _feed(client, order)
        if i["kind"] == "journal" and i["entity"] == "order_material_movements" and i["action"] == "material.issue"
    ]
    assert len(issue_items) == 2
    assert {i["entity_id"] for i in issue_items} == {str(first_issue.id), str(counter_issue.id)}


def test_feed_entity_translations_cover_material_ledger():
    ru_ts = Path(__file__).resolve().parents[1] / "web" / "src" / "i18n" / "ru.ts"
    keys = dict(re.findall(r'(?m)^[ \t]*"(feed\.entity\.[^"]+)"\s*:\s*"([^"]+)",', ru_ts.read_text(encoding="utf-8")))
    expected_entities = {
        "orders",
        "order_sections",
        "order_cost_lines",
        "payment_stages",
        "order_costs",
        "invoices",
        "money_allocations",
        "outbox",
        "order_parts",
        "order_cutting_plans",
        "order_material_lines",
        "order_material_movements",
    }
    missing = {f"feed.entity.{name}" for name in expected_entities} - set(keys)
    assert not missing, f"Missing feed.entity translations: {sorted(missing)}"
    for name in expected_entities:
        assert keys[f"feed.entity.{name}"] != name
