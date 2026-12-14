from contextlib import contextmanager
from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import event, func, select

from bulat.country.ru import complete_inn
from bulat.db.models import AllocationRun, Counterparty, JournalEntry, LegalEntity
from bulat.domain import AccountKind, AllocationMethod, InvoiceStatus, MoneyCategory, MoneyDirection
from bulat.errors import InvalidRule, NotFound, RuleInactive, RulePositionTaken
from bulat.journal import Actor
from bulat.services import allocation as allocation_service
from bulat.services.accounts import OperationInput, allocations_of, create_account, import_statement
from bulat.services.allocation import (
    RULES_ACTOR,
    AllocationReport,
    create_rule,
    deactivate_rule,
    import_and_allocate,
    list_rules,
    move_rule,
    run_rules,
    statement_report,
)
from bulat.services.invoices import cancel_invoice, create_invoice, invoice_paid, issue_invoice, payment_state
from bulat.services.orders import create_order
from bulat.services.settings import create_counterparty, create_legal_entity
from factories import SYS, make_bank_account, make_cash_account, make_legal_entity, make_order


DAY = date(2026, 11, 2)
IN, OUT = MoneyDirection.IN, MoneyDirection.OUT
RULE = AllocationMethod.RULE
ACTOR = Actor("human", "test")
# ИНН незнакомых контрагентов — демо, с «00».
LANDLORD = complete_inn("003333333")
STRANGER = complete_inn("001111111")
SUPPLIER = complete_inn("004444444")
CLIENT_Y = complete_inn("002222222")


def op(amount, direction=IN, *, tax_id=None, account=None, purpose=None, day=DAY):
    return OperationInput(day, direction, D(amount), counterparty_tax_id=tax_id, counterparty_account=account, purpose=purpose)


def _load(session, account, *operations, start=DAY, end=DAY):
    return import_and_allocate(session, SYS, account.id, period_start=start, period_end=end, operations=list(operations))


def _report(total, by_rules, queue):
    return AllocationReport(total=total, by_rules=by_rules, by_agent=0, manual=0, queue=queue)


def _issued(session, order, amount):
    invoice = create_invoice(session, SYS, order.id, amount=D(amount), issued_on=DAY)
    return issue_invoice(session, SYS, invoice.id)


def _client_tax_id(session, order):
    return session.get(Counterparty, order.counterparty_id).tax_id


def _bank(session, order):
    return make_bank_account(session, session.get(LegalEntity, order.legal_entity_id))


def _sole_trader(session):
    return create_legal_entity(session, SYS, name="ИП Демо", tax_id=complete_inn("0012345678"), vat_mode="usn")


def _lines(session, operations):
    rows = allocations_of(session, [operation.id for operation in operations])
    return [
        [(line.category, line.method, line.rule, line.order_id, line.invoice_id) for line in rows[operation.id]]
        for operation in operations
    ]


def test_import_report_shares(session):
    order = make_order(session)
    own = session.get(LegalEntity, order.legal_entity_id)
    invoice = _issued(session, order, "1200")
    rent = create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD)
    result, report = _load(
        session, _bank(session, order),
        op("50000", OUT, tax_id=own.tax_id, purpose="Перевод собственных средств"),
        op("1200", tax_id=_client_tax_id(session, order), purpose=f"Оплата по счету № {invoice.number} от 02.11.2026"),
        op("30000", OUT, tax_id=LANDLORD, purpose="Аренда цеха за ноябрь"),
        op("700", tax_id=STRANGER, purpose="Возврат займа"),
        op("900", OUT, tax_id=SUPPLIER, purpose="Оплата по договору 5"),
    )
    assert report == _report(5, 3, 2)
    assert report.shares() == {"by_rules": D("0.6"), "by_agent": D("0"), "manual": D("0"), "queue": D("0.4"),
                               "proposed": D("0"), "agent_approved": D("0")}
    assert _lines(session, result.created) == [
        [(MoneyCategory.TRANSFER, RULE, "own_transfer", None, None)],
        [(MoneyCategory.CLIENT_RECEIPT, RULE, "invoice_number", order.id, invoice.id)],
        [(MoneyCategory.RENT, RULE, f"user:{rent.id}", None, None)],
        [],
        [],
    ]
    assert invoice_paid(session, [invoice.id]) == {invoice.id: D("1200.00")}
    assert statement_report(session, result.statement.id) == report


def test_empty_report_shares():
    assert AllocationReport(0, 0, 0, 0, 0).shares() == {
        "by_rules": D("0"),
        "by_agent": D("0"),
        "manual": D("0"),
        "queue": D("0"),
        "proposed": D("0"),
        "agent_approved": D("0"),
    }


def test_rules_see_only_issued_invoices(session):
    order = make_order(session)
    draft = create_invoice(session, SYS, order.id, amount=D("1000"), issued_on=DAY)
    cancelled = _issued(session, order, "1000")
    cancel_invoice(session, SYS, cancelled.id)
    client = _client_tax_id(session, order)
    result, report = _load(
        session, _bank(session, order),
        op("1000", tax_id=client, purpose=f"Оплата по счету № {draft.number}"),
        op("1000", tax_id=client, purpose=f"Оплата по счету № {cancelled.number}"),
    )
    assert report == _report(2, 0, 2)
    assert _lines(session, result.created) == [[], []]
    assert (draft.status, cancelled.status) == (InvoiceStatus.DRAFT, InvoiceStatus.CANCELLED)


def test_two_payments_one_invoice_in_one_run(session):
    order = make_order(session)
    invoice = _issued(session, order, "1000")
    account = _bank(session, order)
    client = _client_tax_id(session, order)
    purpose = f"Оплата по счету № {invoice.number}"
    result, report = _load(session, account, op("600", tax_id=client, purpose=purpose), op("600", tax_id=client, purpose=purpose))
    # Вторая 600 больше остатка 400 — в очередь, какая бы из двух ни шла первой.
    assert report == _report(2, 1, 1)
    assert sorted(len(lines) for lines in _lines(session, result.created)) == [0, 1]
    assert invoice_paid(session, [invoice.id]) == {invoice.id: D("600.00")}
    # Следующая выписка берёт остаток из базы: 1000 − 600 = 400.
    _, report = _load(session, account, op("400", tax_id=client, purpose=purpose))
    assert report == _report(1, 1, 0)
    paid = invoice_paid(session, [invoice.id])[invoice.id]
    assert (paid, payment_state(invoice.amount, paid)) == (D("1000.00"), "paid")
    # Оплаченный счёт не открыт: его номер больше ничего не разносит.
    _, report = _load(session, account, op("100", tax_id=client, purpose=purpose))
    assert report == _report(1, 0, 1)


def test_run_rules_after_new_rule(session):
    account = make_bank_account(session, make_legal_entity(session))
    rent = op("30000", OUT, tax_id=LANDLORD, purpose="Аренда цеха за ноябрь")
    result, report = _load(session, account, rent)
    assert report == _report(1, 0, 1)
    rule = create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, direction=OUT)
    # Пустой список — ни одной операции, а не все.
    assert run_rules(session, ACTOR, []).report == _report(0, 0, 0)
    assert run_rules(session, ACTOR).report == _report(1, 1, 0)
    assert statement_report(session, result.statement.id) == _report(1, 1, 0)
    assert _lines(session, result.created) == [[(MoneyCategory.RENT, RULE, f"user:{rule.id}", None, None)]]
    # Список ограничивает прогон; разнесённое повторный прогон не трогает.
    first, second = import_statement(session, SYS, account.id, period_start=DAY, period_end=DAY, operations=[rent, rent]).created
    assert run_rules(session, ACTOR, [first.id]).report == _report(1, 1, 0)
    assert _lines(session, [second]) == [[]]
    assert run_rules(session, ACTOR).report == _report(1, 1, 0)
    assert run_rules(session, ACTOR).report == _report(0, 0, 0)


def test_rule_allocation_journal(session):
    order = make_order(session)
    invoice = _issued(session, order, "1000")
    result, _ = _load(
        session, _bank(session, order),
        op("1000", tax_id=_client_tax_id(session, order), purpose=f"Оплата по счёту № {invoice.number}"),
    )
    operation = result.created[0]
    [line] = allocations_of(session, [operation.id])[operation.id]
    [entry] = session.scalars(select(JournalEntry).where(
        JournalEntry.entity == "money_allocations", JournalEntry.entity_id == str(line.id),
    )).all()
    assert RULES_ACTOR.label() == "system:money-rules"
    assert (entry.actor, entry.action, entry.reason) == ("system:money-rules", "operation.allocate", "rule:invoice_number")


def test_deactivated_rule_ignored(session):
    account = make_bank_account(session, make_legal_entity(session))
    rule = create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD)
    assert deactivate_rule(session, SYS, rule.id).active is False
    assert list_rules(session) == [rule]
    _, report = _load(session, account, op("30000", OUT, tax_id=LANDLORD))
    assert report == _report(1, 0, 1)
    actions = session.scalars(select(JournalEntry.action).where(
        JournalEntry.entity == "allocation_rules", JournalEntry.entity_id == str(rule.id),
    ).order_by(JournalEntry.id)).all()
    assert actions == ["allocation_rule.create", "allocation_rule.deactivate"]
    with pytest.raises(NotFound):
        deactivate_rule(session, SYS, uuid4())


def test_create_rule_validation(session):
    order = make_order(session)
    for condition in ({}, {"counterparty_tax_id": "  ", "purpose_contains": ""}):
        with pytest.raises(InvalidRule) as error:
            create_rule(session, SYS, name="Без условия", category=MoneyCategory.RENT, **condition)
        assert error.value.code == "rule_without_condition"
    with pytest.raises(InvalidRule) as error:
        create_rule(session, SYS, name="Аренда заказа", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, order_id=order.id)
    assert error.value.code == "order_not_allowed_for_category"
    with pytest.raises(NotFound):
        create_rule(session, SYS, name="Металл", category=MoneyCategory.MATERIALS, counterparty_tax_id=SUPPLIER, order_id=uuid4())
    metal = create_rule(session, SYS, name="Металл", category=MoneyCategory.MATERIALS, counterparty_tax_id=SUPPLIER, order_id=order.id)
    create_rule(session, SYS, name="Зарплата", category=MoneyCategory.SALARY, purpose_contains="заработн")
    create_rule(session, SYS, name="Налог", category=MoneyCategory.TAX, purpose_contains="налог", position=0)
    assert [(rule.position, rule.name) for rule in list_rules(session)] == [(0, "Налог"), (1, "Металл"), (2, "Зарплата")]
    assert (metal.order_id, metal.counterparty_tax_id, metal.purpose_contains, metal.active) == (order.id, SUPPLIER, None, True)


def test_internal_transfer_both_sides(session):
    company = make_legal_entity(session)
    sole = _sole_trader(session)
    company_bank = make_bank_account(session, company)
    sole_bank = make_bank_account(session, sole, number="00802810000000000002")
    cash = make_cash_account(session, company)
    sent, _ = _load(
        session, company_bank,
        op("200000", OUT, tax_id=sole.tax_id, account=sole_bank.number, purpose="Перевод собственных средств"),
        op("15000", OUT, tax_id=company.tax_id, purpose="Снятие наличных"),
    )
    received, _ = _load(
        session, sole_bank,
        op("200000", tax_id=company.tax_id, account=company_bank.number, purpose="Перевод собственных средств"),
    )
    cashed, _ = _load(session, cash, op("15000", tax_id=company.tax_id, purpose="Поступление наличных"))
    transfer = [(MoneyCategory.TRANSFER, RULE, "own_transfer", None, None)]
    assert _lines(session, sent.created + received.created + cashed.created) == [transfer] * 4
    # Свой счёт узнаётся по номеру и без ИНН, и после закрытия: свои — все банковские счета (решение контроллера).
    closed = create_account(
        session, SYS, name="Старый счёт ИП", kind=AccountKind.BANK, legal_entity_id=sole.id,
        number="00802810000000000009", opened_on=date(2026, 1, 1), closed_on=date(2026, 10, 31),
    )
    moved, report = _load(
        session, company_bank,
        op("5000", tax_id=None, account=closed.number, purpose="Перевод остатка", day=date(2026, 10, 20)),
        start=date(2026, 10, 1), end=date(2026, 10, 31),
    )
    assert report == _report(1, 1, 0)
    assert _lines(session, moved.created) == [transfer]


def test_invoice_rules_stay_within_entity(session):
    order = make_order(session, "E-1")
    company = session.get(LegalEntity, order.legal_entity_id)
    client_x = session.get(Counterparty, order.counterparty_id)
    client_y = create_counterparty(session, SYS, name="Клиент Y", tax_id=CLIENT_Y)
    sole = _sole_trader(session)

    def sole_order(number, counterparty):
        return create_order(
            session, SYS, number=number, legal_entity_id=sole.id, counterparty_id=counterparty.id,
            title="Заказ ИП", price_net=D("5000"), vat_rate=D("0"), estimate_date=DAY,
        )

    company_invoice = _issued(session, order, "1000")
    sole_invoice = _issued(session, sole_order("E-2", client_x), "1000")
    y_invoice = _issued(session, sole_order("E-3", client_y), "500")
    assert company_invoice.number == sole_invoice.number == "1"
    # Платёж на счёт ООО гасит только счета ООО.
    result, report = _load(
        session, make_bank_account(session, company),
        op("1000", tax_id=client_x.tax_id, purpose="Оплата по счету № 1"),
        op("500", tax_id=client_y.tax_id, purpose="Оплата за металлоконструкции"),
    )
    assert report == _report(2, 1, 1)
    assert _lines(session, result.created) == [
        [(MoneyCategory.CLIENT_RECEIPT, RULE, "invoice_number", order.id, company_invoice.id)],
        [],
    ]
    paid = invoice_paid(session, [sole_invoice.id, y_invoice.id])
    assert [payment_state(item.amount, paid[item.id]) for item in (sole_invoice, y_invoice)] == ["unpaid", "unpaid"]
    # Касса без юрлица видит открытые счета всех юрлиц.
    cashed, report = _load(session, make_cash_account(session), op("500", tax_id=client_y.tax_id))
    assert report == _report(1, 1, 0)
    assert _lines(session, cashed.created) == [
        [(MoneyCategory.CLIENT_RECEIPT, RULE, "invoice_amount", y_invoice.order_id, y_invoice.id)],
    ]


def test_payment_naming_a_settled_invoice_goes_to_queue(session):
    # Назван погашенный или отменённый счёт клиента, а у другого его счёта остаток равен платежу: платёж — в очередь,
    # а не в другой счёт по сумме и не в правило клиента. Так и в одном прогоне, и в следующей выписке.
    order = make_order(session)
    first, second = _issued(session, order, "1000"), _issued(session, order, "1000")
    account = _bank(session, order)
    client = _client_tax_id(session, order)
    create_rule(session, SYS, name="Клиент", category=MoneyCategory.CLIENT_RECEIPT, counterparty_tax_id=client)
    named = f"Оплата по счету № {first.number}"
    _, report = _load(session, account, op("1000", tax_id=client, purpose=named), op("1000", tax_id=client, purpose=named))
    assert report == _report(2, 1, 1)
    assert invoice_paid(session, [first.id, second.id]) == {first.id: D("1000.00"), second.id: D("0")}
    later = date(2026, 11, 3)
    _, report = _load(session, account, op("1000", tax_id=client, purpose=named, day=later), start=later, end=later)
    assert report == _report(1, 0, 1)
    cancelled = _issued(session, order, "500")
    cancel_invoice(session, SYS, cancelled.id)
    latest = date(2026, 11, 4)
    _, report = _load(session, account, op("1000", tax_id=client, purpose=f"Оплата по счету № {cancelled.number}",
                                           day=latest), start=latest, end=latest)
    assert report == _report(1, 0, 1)
    assert invoice_paid(session, [second.id]) == {second.id: D("0")}
    # Без названного номера платёж на сумму открытого счёта по-прежнему гасит его по сумме.
    _, report = _load(session, account, op("1000", tax_id=client, purpose="Оплата по договору", day=latest),
                      start=latest, end=latest)
    assert report == _report(1, 1, 0)
    assert invoice_paid(session, [second.id]) == {second.id: D("1000.00")}


def test_rule_position_must_be_free(session):
    # Две активные записи с одной позицией упорядочились бы по uuid — порядок правил не был бы задан. Позиция без
    # номера — следующая за наибольшей; снятое правило позицию освобождает.
    rent = create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=5)
    with pytest.raises(RulePositionTaken) as error:
        create_rule(session, SYS, name="Ещё аренда", category=MoneyCategory.RENT, purpose_contains="аренд", position=5)
    assert (error.value.code, error.value.http_status) == ("rule_position_taken", 409)
    assert create_rule(session, SYS, name="Свет", category=MoneyCategory.UTILITIES, purpose_contains="свет").position == 6
    deactivate_rule(session, SYS, rent.id)
    again = create_rule(session, SYS, name="Новая аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD,
                        position=5)
    assert again.position == 5
    assert sorted((item.position, item.active) for item in list_rules(session)) == [(5, False), (5, True), (6, True)]


def _journal(session, action):
    return session.scalars(select(JournalEntry).where(JournalEntry.action == action).order_by(JournalEntry.id)).all()


def test_run_records_allocation_run(session):
    outcome = run_rules(session, Actor("human", "test"))
    run = session.get(AllocationRun, outcome.run_id)
    assert run is not None
    assert run.initiated_by == "human:test" and outcome.initiated_by == "human:test"
    assert run.report["total"] == outcome.report.total
    [entry] = _journal(session, "allocation.run")
    assert (entry.actor, entry.entity, entry.entity_id) == ("human:test", "allocation_runs", str(outcome.run_id))


def test_rule_allocations_carry_run_document(session):
    order = make_order(session)
    invoice = _issued(session, order, "1000")
    import_statement(session, SYS, _bank(session, order).id, period_start=DAY, period_end=DAY, operations=[
        op("1000", tax_id=_client_tax_id(session, order), purpose=f"Оплата по счёту № {invoice.number}"),
    ])
    outcome = run_rules(session, ACTOR)
    assert outcome.report == _report(1, 1, 0)
    entries = _journal(session, "operation.allocate")
    assert entries
    assert {(entry.actor, entry.reason, entry.source_doc) for entry in entries} == {
        ("system:money-rules", "rule:invoice_number", f"allocation_run:{outcome.run_id}"),
    }


def test_import_records_run_with_importer(session):
    account = make_bank_account(session, make_legal_entity(session))
    import_and_allocate(session, Actor("human", "test"), account.id, period_start=DAY, period_end=DAY,
                        operations=[op("30000", OUT, tax_id=LANDLORD)])
    [run] = session.scalars(select(AllocationRun)).all()
    assert run.initiated_by == "human:test"
    assert run.report["total"] == 1


def test_move_rule_swaps_positions(session):
    a = create_rule(session, SYS, name="A", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=1)
    b = create_rule(session, SYS, name="B", category=MoneyCategory.UTILITIES, purpose_contains="свет", position=2)
    moved = move_rule(session, ACTOR, a.id, 2)
    assert moved is a
    assert (a.position, b.position) == (2, 1)
    assert list_rules(session) == [b, a]
    entries = _journal(session, "allocation_rule.move")
    assert [entry.entity_id for entry in entries] == [str(b.id), str(a.id), str(b.id)]
    assert {entry.actor for entry in entries} == {"human:test"}


def test_move_rule_to_free_position(session):
    a = create_rule(session, SYS, name="A", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=1)
    assert move_rule(session, ACTOR, a.id, 7).position == 7
    assert len(_journal(session, "allocation_rule.move")) == 1


def test_move_rule_rejects(session):
    a = create_rule(session, SYS, name="A", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=1)
    gone = create_rule(session, SYS, name="Старое", category=MoneyCategory.RENT, purpose_contains="аренд", position=2)
    deactivate_rule(session, SYS, gone.id)
    with pytest.raises(RuleInactive) as error:
        move_rule(session, ACTOR, gone.id, 5)
    assert (error.value.code, error.value.http_status) == ("rule_inactive", 409)
    before = session.scalar(select(func.count()).select_from(JournalEntry))
    assert move_rule(session, ACTOR, a.id, 1) is a
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == before
    with pytest.raises(NotFound):
        move_rule(session, ACTOR, uuid4(), 1)


def test_position_race_is_409(session, monkeypatch):
    # Проверка свободной позиции опоздала: второе правило поймал индекс uq_allocation_rules_active_position.
    create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=5)
    monkeypatch.setattr(allocation_service, "_position_taken", lambda s, position: False)
    with pytest.raises(RulePositionTaken) as error:
        create_rule(session, SYS, name="Ещё аренда", category=MoneyCategory.RENT, purpose_contains="аренд", position=5)
    assert (error.value.code, error.value.http_status) == ("rule_position_taken", 409)
    # Сессия пригодна дальше: откатилась только точка сохранения.
    light = create_rule(session, SYS, name="Свет", category=MoneyCategory.UTILITIES, purpose_contains="свет", position=6)
    assert [(rule.position, rule.name) for rule in list_rules(session)] == [(5, "Аренда"), (6, "Свет")]
    assert light.active is True


def test_deactivated_rule_frees_position(session):
    a = create_rule(session, SYS, name="A", category=MoneyCategory.RENT, counterparty_tax_id=LANDLORD, position=3)
    deactivate_rule(session, SYS, a.id)
    fresh = create_rule(session, SYS, name="B", category=MoneyCategory.RENT, purpose_contains="аренд", position=3)
    assert (fresh.position, fresh.active, a.active) == (3, True, False)


@contextmanager
def _count_queries(engine):
    statements = []

    def before_cursor_execute(conn, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    event.listen(engine, "before_cursor_execute", before_cursor_execute)
    try:
        yield statements
    finally:
        event.remove(engine, "before_cursor_execute", before_cursor_execute)


def test_run_rules_filters_in_query(session, engine):
    account = make_bank_account(session, make_legal_entity(session))
    small = import_statement(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[op("100", tax_id=STRANGER, purpose=f"Операция {i}") for i in range(4)],
    ).created
    with _count_queries(engine) as statements_small:
        outcome_small = run_rules(session, ACTOR, [small[0].id, small[1].id])
    assert outcome_small.report == _report(2, 0, 2)

    extra = import_statement(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[op("100", tax_id=STRANGER, purpose=f"Лишняя {i}") for i in range(196)],
    ).created
    assert len(small) + len(extra) == 200

    loaded = []

    @event.listens_for(allocation_service.MoneyOperation, "load")
    def _on_load(target, context):
        loaded.append(target.id)

    try:
        session.expunge_all()
        with _count_queries(engine) as statements_large:
            outcome_large = run_rules(session, ACTOR, [extra[0].id, extra[1].id])
    finally:
        event.remove(allocation_service.MoneyOperation, "load", _on_load)

    assert outcome_large.report == _report(2, 0, 2)
    assert set(loaded) == {extra[0].id, extra[1].id}
    assert len(statements_large) == len(statements_small)


def test_known_numbers_built_once(session, engine, monkeypatch):
    order = make_order(session)
    account = _bank(session, order)
    for i in range(30):
        _issued(session, order, str(1000 + i))
    created = import_statement(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[op("500", tax_id=STRANGER, purpose=f"Платёж {i}") for i in range(50)],
    ).created
    assert len(created) == 50

    seen_known_ids = set()
    orig_match = allocation_service.match_operation

    def spy_match(*args, **kwargs):
        seen_known_ids.add(id(kwargs["known_numbers"]))
        return orig_match(*args, **kwargs)

    monkeypatch.setattr(allocation_service, "match_operation", spy_match)
    with _count_queries(engine) as statements:
        outcome = run_rules(session, ACTOR)

    assert outcome.report == _report(50, 0, 50)
    invoice_queries = [sql for sql in statements if "FROM invoices" in sql]
    assert len(invoice_queries) <= 2
    assert len(seen_known_ids) == 1


def test_cash_ambiguous_invoice_number_not_matched(session):
    order_1 = make_order(session, "E-1")
    entity_1 = session.get(LegalEntity, order_1.legal_entity_id)
    client = session.get(Counterparty, order_1.counterparty_id)
    entity_2 = _sole_trader(session)
    order_2 = create_order(
        session, SYS, number="E-2", legal_entity_id=entity_2.id, counterparty_id=client.id,
        title="Заказ ИП", price_net=D("5000"), vat_rate=D("0"), estimate_date=DAY,
    )
    inv_1 = issue_invoice(session, SYS, create_invoice(session, SYS, order_1.id, amount=D("1000"), issued_on=DAY, number="7").id)
    inv_2 = issue_invoice(session, SYS, create_invoice(session, SYS, order_2.id, amount=D("1000"), issued_on=DAY, number="7").id)
    assert inv_1.number == inv_2.number == "7"

    cash = make_cash_account(session)
    cashed, cash_report = _load(
        session, cash,
        op("1000", tax_id=client.tax_id, purpose="оплата по счёту № 7"),
    )
    assert cash_report == _report(1, 0, 1)
    assert _lines(session, cashed.created) == [[]]

    # А также если один из двух счетов № 7 уже погашен/отменён, а в кассу снова платят по счёту № 7 (или сумма равна открытому):
    bank_1 = make_bank_account(session, entity_1)
    banked, bank_report = _load(
        session, bank_1,
        op("1000", tax_id=client.tax_id, purpose="оплата по счёту № 7"),
    )
    assert bank_report == _report(1, 1, 0)
    assert _lines(session, banked.created) == [
        [(MoneyCategory.CLIENT_RECEIPT, RULE, "invoice_number", order_1.id, inv_1.id)],
    ]
    assert invoice_paid(session, [inv_1.id, inv_2.id]) == {inv_1.id: D("1000.00"), inv_2.id: D("0")}

    # Повторный платёж в кассу «оплата по счёту № 7», когда у первого юрлица счёт № 7 уже закрыт, а у второго открыт:
    # в кассе номер № 7 есть у двух юрлиц у одного клиента — неоднозначность, правило не срабатывает!
    cashed_again, cash_report_2 = _load(
        session, cash,
        op("1000", tax_id=client.tax_id, purpose="оплата по счёту № 7"),
    )
    assert cash_report_2 == _report(1, 0, 1)
    assert _lines(session, cashed_again.created) == [[]]
    assert invoice_paid(session, [inv_2.id]) == {inv_2.id: D("0")}

