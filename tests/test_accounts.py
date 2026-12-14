from datetime import date
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from bulat.country.ru import complete_inn
from bulat.db.models import Invoice, JournalEntry, LegalEntity, MoneyAllocation, MoneyOperation, MoneyStatement, OrderCost
from bulat.domain import AccountKind, AllocationMethod, CostKind, CostSource, InvoiceStatus, MoneyCategory, MoneyDirection
from bulat.errors import InvalidAccount, InvalidAllocation, InvalidStatement, NotFound, OperationConflict
from bulat.journal import acting
from bulat.services.accounts import (
    AllocationInput,
    OperationInput,
    account_vat_payer,
    allocate_operation,
    allocations_of,
    clear_allocation,
    create_account,
    import_statement,
    list_operations,
)
from bulat.services.invoices import create_invoice, issue_invoice
from bulat.services.reports import order_economics_on
from bulat.services.settings import create_legal_entity
from factories import SYS, make_bank_account, make_cash_account, make_coefficients, make_legal_entity, make_order


DAY = date(2026, 11, 2)


def op(amount=D("100"), *, external_id="x-1", day=DAY, direction=MoneyDirection.OUT, **kw):
    return OperationInput(day, direction, amount, external_id=external_id, **kw)


def _import(session, account, *operations, start=DAY, end=DAY, **kw):
    return import_statement(session, SYS, account.id, period_start=start, period_end=end, operations=list(operations), **kw)


def _money_operation(session, account, amount=D("100"), **kw):
    return _import(session, account, op(amount, **kw)).created[0]


def _count(session, model):
    return session.scalar(select(func.count()).select_from(model))


def _journal(session, action, entity=None):
    query = select(JournalEntry).where(JournalEntry.action == action)
    if entity is not None:
        query = query.where(JournalEntry.entity == entity)
    return session.scalars(query.order_by(JournalEntry.id)).all()


def _change(entry):
    # Журнал построчный: у вставки нет «до», у удаления нет «после».
    return "insert" if entry.before is None else "delete" if entry.after is None else "update"


def test_create_account_rules(session):
    entity = make_legal_entity(session)
    with pytest.raises(InvalidAccount) as no_number:
        create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id)
    with pytest.raises(InvalidAccount) as no_entity:
        create_account(session, SYS, name="Банк", kind=AccountKind.BANK, number="00702810000000000009")
    with pytest.raises(InvalidAccount) as dates:
        create_account(session, SYS, name="Касса", kind=AccountKind.CASH, opened_on=DAY, closed_on=date(2026, 1, 1))
    with pytest.raises(NotFound):
        create_account(session, SYS, name="Касса", kind=AccountKind.CASH, legal_entity_id=uuid4())
    assert (no_number.value.code, no_entity.value.code) == ("bank_requires_entity_and_number",) * 2
    assert dates.value.code == "invalid_account_dates"
    cash = make_cash_account(session)
    assert (cash.kind, cash.legal_entity_id) == (AccountKind.CASH, None)
    assert [entry.entity_id for entry in _journal(session, "account.create")] == [str(cash.id)]


def test_import_statement(session):
    account = make_cash_account(session)
    start, end = date(2026, 11, 1), date(2026, 11, 30)
    result = _import(session, account, op(), op(D("50"), external_id="x-2", day=end), start=start, end=end, source_doc="test.txt")
    assert len(result.created) == 2 and result.duplicates == 0
    assert (result.statement.period_start, result.statement.period_end) == (start, end)
    assert {operation.statement_id for operation in result.created} == {result.statement.id}
    entries = _journal(session, "statement.import")
    assert sorted(entry.entity for entry in entries) == ["money_operations", "money_operations", "money_statements"]
    assert {entry.source_doc for entry in entries} == {"test.txt"}


def test_import_validation(session):
    account = make_cash_account(session)
    _import(session, account, op(external_id="base"))
    good = op(external_id="good")
    cases = [
        (op(day=date(2026, 11, 3)), "operation_outside_period"),
        (op(D("0")), "invalid_amount"),
        (op(vat_amount=D("101")), "invalid_vat_amount"),
        (op(external_id="good"), "duplicate_external_id"),
    ]
    # Плохая операция стоит второй: годная первая тоже не записывается.
    for bad, code in cases:
        with pytest.raises(InvalidStatement) as error:
            _import(session, account, good, bad)
        assert (error.value.code, error.value.detail) == (code, {"index": 1})
        assert (_count(session, MoneyStatement), _count(session, MoneyOperation)) == (1, 1)
    with pytest.raises(InvalidStatement) as error:
        _import(session, account, good, start=DAY, end=date(2026, 11, 1))
    assert error.value.code == "invalid_period"
    with pytest.raises(NotFound):
        import_statement(session, SYS, uuid4(), period_start=DAY, period_end=DAY, operations=[good])
    assert (_count(session, MoneyStatement), _count(session, MoneyOperation)) == (1, 1)


def test_import_rejects_fractional_kopecks(session):
    account = make_cash_account(session)
    for operation in (op(D("100.005")), op(vat_amount=D("1.001"))):
        with pytest.raises(InvalidStatement) as error:
            _import(session, account, operation)
        assert (error.value.code, error.value.detail) == ("amount_precision", {"index": 0})
    [created] = _import(session, account, op(D("100.50"), external_id="exact-kopecks")).created
    assert created.amount == D("100.50")


def test_import_respects_account_dates(session):
    bound = date(2026, 10, 5)
    before, after = date(2026, 10, 4), date(2026, 10, 6)
    opened = create_account(session, SYS, name="Касса после открытия", kind=AccountKind.CASH, opened_on=bound)
    closed = create_account(session, SYS, name="Закрытая касса", kind=AccountKind.CASH, closed_on=bound)
    unrestricted = make_cash_account(session)
    for account, operation_day in ((opened, before), (closed, after)):
        with pytest.raises(InvalidStatement) as error:
            _import(session, account, op(day=operation_day), start=before, end=after)
        assert (error.value.code, error.value.detail) == ("operation_outside_account_dates", {"index": 0})
    assert _import(session, opened, op(day=bound, external_id="on-open"), start=before, end=after).created
    assert _import(session, closed, op(day=bound, external_id="on-close"), start=before, end=after).created
    assert _import(session, unrestricted, op(day=before), start=before, end=after).created


def test_operations_keep_statement_order(session):
    account = make_cash_account(session)
    first, second = _import(
        session,
        account,
        op(external_id=None),
        op(external_id=None),
    ).created
    with acting(session, SYS):
        first.id = UUID(int=2)
        second.id = UUID(int=1)
        session.flush()
    assert [(row.id, row.line_no) for row in list_operations(session)] == [
        (UUID(int=2), 0),
        (UUID(int=1), 1),
    ]


def test_reimport_is_idempotent(session):
    account = make_cash_account(session)
    operations = [op(), op(D("50"), external_id="x-2")]
    first = _import(session, account, *operations)
    second = _import(session, account, *operations)
    assert len(first.created) == 2
    assert second.created == [] and second.duplicates == 2
    assert (_count(session, MoneyOperation), _count(session, MoneyStatement)) == (2, 2)


def test_conflicting_duplicate_writes_nothing(session):
    account = make_cash_account(session)
    _import(session, account, op())
    with pytest.raises(OperationConflict) as error:
        _import(session, account, op(D("50"), external_id="new"), op(D("101")))
    assert error.value.detail == {"external_id": "x-1"}
    assert (_count(session, MoneyStatement), _count(session, MoneyOperation)) == (1, 1)


def test_split_allocation_creates_order_cost(session):
    account = make_bank_account(session, make_legal_entity(session))
    assert account_vat_payer(session, account) is True
    order = make_order(session)
    operation = _money_operation(session, account, D("1200"), vat_amount=D("200"))
    result = allocate_operation(session, SYS, operation.id, [
        AllocationInput(D("700"), MoneyCategory.MATERIALS, order.id),
        AllocationInput(D("500"), MoneyCategory.RENT),
    ])
    assert [(row.category, row.amount, row.order_id) for row in result] == [
        (MoneyCategory.MATERIALS, D("700"), order.id),
        (MoneyCategory.RENT, D("500"), None),
    ]
    assert allocations_of(session, [operation.id]) == {operation.id: result}
    costs = session.scalars(select(OrderCost).where(OrderCost.order_id == order.id)).all()
    # 700 − q2(200 × 700 / 1200) = 700 − 116.67
    assert [(cost.kind, cost.amount, cost.source, cost.allocation_id, cost.day) for cost in costs] == [
        (CostKind.MATERIALS, D("583.33"), CostSource.BANK, result[0].id, DAY),
    ]
    make_coefficients(session)
    assert order_economics_on(session, order.id, DAY).costs_fact[CostKind.MATERIALS] == D("583.33")


def test_allocation_validation(session):
    account = make_cash_account(session)
    operation = _money_operation(session, account, direction=MoneyDirection.IN)
    order, other = make_order(session, "T-1"), make_order(session, "T-2")

    def invoice(number, status):
        return Invoice(legal_entity_id=order.legal_entity_id, counterparty_id=order.counterparty_id, order_id=order.id,
                       number=number, issued_on=DAY, amount=D("100"), vat_amount=D("0"), status=status)

    with acting(session, SYS):
        draft, issued = invoice("1", InvoiceStatus.DRAFT), invoice("2", InvoiceStatus.ISSUED)
        session.add_all([draft, issued])
        session.flush()
    receipt = MoneyCategory.CLIENT_RECEIPT
    checks = [
        ([], "empty_allocation"),
        ([AllocationInput(D("150"), MoneyCategory.RENT), AllocationInput(D("-50"), MoneyCategory.RENT)], "invalid_amount"),
        ([AllocationInput(D("1"), MoneyCategory.RENT)], "allocation_sum_mismatch"),
        ([AllocationInput(D("100"), MoneyCategory.RENT, order.id)], "order_not_allowed_for_category"),
        ([AllocationInput(D("100"), MoneyCategory.RENT, invoice_id=issued.id)], "invoice_requires_receipt"),
        ([AllocationInput(D("100"), receipt, invoice_id=draft.id)], "invoice_not_payable"),
        ([AllocationInput(D("100"), receipt, other.id, issued.id)], "invoice_order_mismatch"),
    ]
    for lines, code in checks:
        with pytest.raises(InvalidAllocation) as error:
            allocate_operation(session, SYS, operation.id, lines)
        assert error.value.code == code
    for method, rule in [(AllocationMethod.RULE, None), (AllocationMethod.MANUAL, "own_transfer")]:
        with pytest.raises(InvalidAllocation) as error:
            allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.RENT)], method=method, rule=rule)
        assert error.value.code == "rule_name_mismatch"
    with pytest.raises(NotFound):
        allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.MATERIALS, uuid4())])
    assert _count(session, MoneyAllocation) == 0
    # Пустой заказ строки со счётом клиенту заполняется заказом счёта.
    [row] = allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), receipt, invoice_id=issued.id)])
    assert (row.order_id, row.invoice_id) == (order.id, issued.id)


def test_rule_allocation_writes_reason(session):
    account = make_cash_account(session)
    operation = _money_operation(session, account)
    [row] = allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.RENT)],
                               method=AllocationMethod.RULE, rule="own_transfer")
    assert (row.method, row.rule) == (AllocationMethod.RULE, "own_transfer")
    assert {entry.reason for entry in _journal(session, "operation.allocate")} == {"rule:own_transfer"}


def test_reallocation_replaces_order_cost(session):
    account = make_cash_account(session)
    first, second = make_order(session, "T-1"), make_order(session, "T-2")
    operation = _money_operation(session, account)
    allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.MATERIALS, first.id)])
    old_id = session.scalar(select(OrderCost.id).where(OrderCost.order_id == first.id))
    allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.MATERIALS, second.id)])
    assert session.scalar(select(OrderCost).where(OrderCost.order_id == first.id)) is None
    new = session.scalar(select(OrderCost).where(OrderCost.order_id == second.id))
    assert (new.amount, new.source) == (D("100.00"), CostSource.BANK)
    changes = sorted((entry.entity_id, _change(entry)) for entry in _journal(session, "operation.allocate", "order_costs"))
    assert changes == sorted([(str(old_id), "insert"), (str(old_id), "delete"), (str(new.id), "insert")])


def test_supplier_refund_is_negative_order_cost(session):
    # Неплательщик (ИП на УСН): НДС в выписке известен, но из затраты не вычитается.
    order = make_order(session)
    sole_trader = create_legal_entity(session, SYS, name="ИП Демо", tax_id=complete_inn("0012345678"), vat_mode="usn")
    account = make_bank_account(session, sole_trader)
    assert account_vat_payer(session, account) is False
    assert account_vat_payer(session, make_cash_account(session)) is False
    operation = _money_operation(session, account, D("120"), direction=MoneyDirection.IN, vat_amount=D("20"))
    allocate_operation(session, SYS, operation.id, [AllocationInput(D("120"), MoneyCategory.MATERIALS, order.id)])
    cost = session.scalar(select(OrderCost).where(OrderCost.order_id == order.id))
    assert (cost.kind, cost.amount, cost.source) == (CostKind.MATERIALS, D("-120.00"), CostSource.BANK)


def test_clear_allocation(session):
    account = make_cash_account(session)
    order = make_order(session)
    operation = _money_operation(session, account)
    allocate_operation(session, SYS, operation.id, [AllocationInput(D("100"), MoneyCategory.MATERIALS, order.id)])
    clear_allocation(session, SYS, operation.id)
    assert (_count(session, MoneyAllocation), _count(session, OrderCost)) == (0, 0)
    assert list_operations(session, unallocated=True) == [operation]
    assert {(entry.entity, _change(entry)) for entry in _journal(session, "operation.unallocate")} == {
        ("order_costs", "delete"), ("money_allocations", "delete"),
    }


def test_list_operations_filters(session):
    account, other = make_cash_account(session), make_cash_account(session)
    early, late = _import(session, account, op(day=date(2026, 11, 1)), op(external_id="x-2"), start=date(2026, 11, 1)).created
    [third] = _import(session, other, op(day=date(2026, 11, 3)), start=date(2026, 11, 3), end=date(2026, 11, 3)).created
    assert list_operations(session, account_id=account.id) == [early, late]
    assert list_operations(session, account_id=other.id) == [third]
    assert list_operations(session, start=DAY, end=DAY) == [late]
    assert list_operations(session, start=DAY) == [late, third]
    assert list_operations(session, end=DAY) == [early, late]
    assert list_operations(session, unallocated=False) == []
    allocate_operation(session, SYS, late.id, [AllocationInput(D("100"), MoneyCategory.RENT)])
    assert list_operations(session, unallocated=True) == [early, third]
    assert list_operations(session, unallocated=False) == [late]


def test_bank_account_number_not_blank(session):
    # Пустой номер банковского счёта — не номер; по краям пробелы не хранятся: по номеру узнаётся свой перевод.
    entity = make_legal_entity(session)
    for blank in ("", "   "):
        with pytest.raises(InvalidAccount) as error:
            create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=blank)
        assert error.value.code == "bank_requires_entity_and_number"
    account = create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id,
                             number=" 00702810000000000002 ")
    assert account.number == "00702810000000000002"


def test_manual_invoice_line_stays_within_entity(session):
    # Счёт клиенту выставляет юрлицо: деньгами одного юрлица вручную не гасится счёт другого — правила держат ту же
    # границу (`test_invoice_rules_stay_within_entity`). Касса без юрлица — без ограничения.
    order, other = make_order(session, "E-1"), make_order(session, "E-2")
    foreign = issue_invoice(session, SYS, create_invoice(session, SYS, other.id, amount=D("100"), issued_on=DAY).id)
    bank = make_bank_account(session, session.get(LegalEntity, order.legal_entity_id))
    operation = _money_operation(session, bank, direction=MoneyDirection.IN)
    lines = [AllocationInput(D("100"), MoneyCategory.CLIENT_RECEIPT, invoice_id=foreign.id)]
    with pytest.raises(InvalidAllocation) as error:
        allocate_operation(session, SYS, operation.id, lines)
    assert error.value.code == "invoice_entity_mismatch"
    assert _count(session, MoneyAllocation) == 0
    cash_operation = _money_operation(session, make_cash_account(session), direction=MoneyDirection.IN, external_id="x-2")
    [row] = allocate_operation(session, SYS, cash_operation.id, lines)
    assert row.invoice_id == foreign.id
