from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from uuid import UUID

from sqlalchemy import exists, select
from sqlalchemy.orm import Session

from bulat.country import get_package
from bulat.db.models import (
    Invoice,
    LegalEntity,
    MoneyAccount,
    MoneyAllocation,
    MoneyOperation,
    MoneyStatement,
    Order,
    OrderCost,
)
from bulat.domain import (
    AccountKind,
    AllocationMethod,
    COST_KIND_BY_CATEGORY,
    CostSource,
    InvoiceStatus,
    MoneyCategory,
    MoneyDirection,
    ORDER_CATEGORIES,
)
from bulat.errors import InvalidAccount, InvalidAllocation, InvalidStatement, NotFound, OperationConflict
from bulat.journal import Actor, acting
from bulat.money import q2
from bulat.services.settings import get_shop


@dataclass(frozen=True)
class OperationInput:
    day: date
    direction: MoneyDirection
    amount: Decimal
    external_id: str | None = None
    vat_amount: Decimal | None = None
    counterparty_name: str | None = None
    counterparty_tax_id: str | None = None
    counterparty_account: str | None = None
    purpose: str | None = None


@dataclass(frozen=True)
class StatementResult:
    statement: MoneyStatement
    created: list[MoneyOperation]
    duplicates: int


@dataclass(frozen=True)
class AllocationInput:
    amount: Decimal
    category: MoneyCategory
    order_id: UUID | None = None
    invoice_id: UUID | None = None


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def create_account(
    s: Session,
    actor: Actor,
    *,
    name: str,
    kind: AccountKind,
    legal_entity_id: UUID | None = None,
    number: str | None = None,
    bank_code: str | None = None,
    opened_on: date | None = None,
    closed_on: date | None = None,
) -> MoneyAccount:
    if number is not None:
        number = number.strip() or None
    if kind is AccountKind.BANK and (legal_entity_id is None or number is None):
        raise InvalidAccount(code="bank_requires_entity_and_number")
    if legal_entity_id is not None:
        _required(s, LegalEntity, legal_entity_id)
    if opened_on is not None and closed_on is not None and closed_on < opened_on:
        raise InvalidAccount(code="invalid_account_dates")
    account = MoneyAccount(
        name=name, kind=kind, legal_entity_id=legal_entity_id, number=number,
        bank_code=bank_code, opened_on=opened_on, closed_on=closed_on,
    )
    with acting(s, actor, action="account.create"):
        s.add(account)
        s.flush()
    return account


def import_statement(
    s: Session,
    actor: Actor,
    account_id: UUID,
    *,
    period_start: date,
    period_end: date,
    operations: list[OperationInput],
    source_doc: str | None = None,
) -> StatementResult:
    account = _required(s, MoneyAccount, account_id)
    if period_end < period_start:
        raise InvalidStatement(code="invalid_period")

    normalized: list[dict] = []
    seen: set[str] = set()
    for index, item in enumerate(operations):
        raw_amount = Decimal(item.amount)
        amount = q2(raw_amount)
        raw_vat = Decimal(item.vat_amount) if item.vat_amount is not None else None
        vat_amount = q2(raw_vat) if raw_vat is not None else None
        detail = {"index": index}
        if item.day < period_start or item.day > period_end:
            raise InvalidStatement(detail=detail, code="operation_outside_period")
        if (account.opened_on is not None and item.day < account.opened_on) or (
            account.closed_on is not None and item.day > account.closed_on
        ):
            raise InvalidStatement(detail=detail, code="operation_outside_account_dates")
        if raw_amount <= 0:
            raise InvalidStatement(detail=detail, code="invalid_amount")
        if raw_amount != amount:
            raise InvalidStatement(detail=detail, code="amount_precision")
        if raw_vat is not None:
            if raw_vat != vat_amount:
                raise InvalidStatement(detail=detail, code="amount_precision")
            if vat_amount < 0 or vat_amount > amount:
                raise InvalidStatement(detail=detail, code="invalid_vat_amount")
        if item.external_id is not None:
            if item.external_id in seen:
                raise InvalidStatement(detail=detail, code="duplicate_external_id")
            seen.add(item.external_id)
        normalized.append({
            "input": item, "amount": amount, "vat_amount": vat_amount, "line_no": index,
        })

    existing_by_external = {}
    external_ids = [row["input"].external_id for row in normalized if row["input"].external_id is not None]
    if external_ids:
        existing = s.scalars(select(MoneyOperation).where(
            MoneyOperation.account_id == account_id,
            MoneyOperation.external_id.in_(external_ids),
        )).all()
        existing_by_external = {row.external_id: row for row in existing}

    created_values = []
    duplicates = 0
    for row in normalized:
        item = row["input"]
        old = existing_by_external.get(item.external_id) if item.external_id is not None else None
        if old is None:
            created_values.append(row)
            continue
        if old.day == item.day and old.direction == item.direction and q2(old.amount) == row["amount"]:
            duplicates += 1
            continue
        raise OperationConflict(detail={"external_id": item.external_id})

    statement = MoneyStatement(
        account_id=account_id, period_start=period_start, period_end=period_end, source_doc=source_doc,
    )
    created: list[MoneyOperation] = []
    with acting(s, actor, action="statement.import", source_doc=source_doc):
        s.add(statement)
        s.flush()
        for row in created_values:
            item = row["input"]
            operation = MoneyOperation(
                account_id=account_id, statement_id=statement.id, line_no=row["line_no"],
                external_id=item.external_id, day=item.day, direction=item.direction,
                amount=row["amount"], vat_amount=row["vat_amount"],
                counterparty_name=item.counterparty_name, counterparty_tax_id=item.counterparty_tax_id,
                counterparty_account=item.counterparty_account, purpose=item.purpose,
            )
            s.add(operation)
            created.append(operation)
        s.flush()
    return StatementResult(statement=statement, created=created, duplicates=duplicates)


def account_vat_payer(s: Session, account: MoneyAccount) -> bool:
    if account.legal_entity_id is None:
        return False
    entity = _required(s, LegalEntity, account.legal_entity_id)
    return get_package(get_shop(s).country).is_vat_payer(entity.vat_mode)


def _allocation_sort(rows: list[MoneyAllocation]) -> list[MoneyAllocation]:
    return sorted(rows, key=lambda row: (row.category.value, -row.amount, str(row.id)))


def allocations_of(s: Session, operation_ids: list[UUID]) -> dict[UUID, list[MoneyAllocation]]:
    if not operation_ids:
        return {}
    rows = s.scalars(select(MoneyAllocation).where(MoneyAllocation.operation_id.in_(operation_ids))).all()
    result = {operation_id: [] for operation_id in operation_ids}
    for row in rows:
        result[row.operation_id].append(row)
    return {operation_id: _allocation_sort(items) for operation_id, items in result.items()}


def allocate_operation(
    s: Session,
    actor: Actor,
    operation_id: UUID,
    lines: list[AllocationInput],
    *,
    method: AllocationMethod = AllocationMethod.MANUAL,
    rule: str | None = None,
) -> list[MoneyAllocation]:
    operation = _required(s, MoneyOperation, operation_id)
    if not lines:
        raise InvalidAllocation(code="empty_allocation")
    if (method is AllocationMethod.RULE) != (rule is not None):
        raise InvalidAllocation(code="rule_name_mismatch")
    values = [(q2(Decimal(line.amount)), line) for line in lines]
    if any(amount <= 0 for amount, _ in values):
        raise InvalidAllocation(code="invalid_amount")
    total = q2(sum((amount for amount, _ in values), Decimal("0")))
    if total != q2(Decimal(operation.amount)):
        raise InvalidAllocation(code="allocation_sum_mismatch")

    account = _required(s, MoneyAccount, operation.account_id)
    prepared = []
    for amount, line in values:
        order = None
        invoice = None
        if line.order_id is not None:
            if line.category not in ORDER_CATEGORIES:
                raise InvalidAllocation(code="order_not_allowed_for_category")
            order = _required(s, Order, line.order_id)
        if line.invoice_id is not None:
            if line.category is not MoneyCategory.CLIENT_RECEIPT:
                raise InvalidAllocation(code="invoice_requires_receipt")
            invoice = _required(s, Invoice, line.invoice_id)
            if invoice.status is not InvoiceStatus.ISSUED:
                raise InvalidAllocation(code="invoice_not_payable")
            if account.legal_entity_id is not None and invoice.legal_entity_id != account.legal_entity_id:
                raise InvalidAllocation(code="invoice_entity_mismatch")
            if order is not None and order.id != invoice.order_id:
                raise InvalidAllocation(code="invoice_order_mismatch")
            if order is None:
                order = _required(s, Order, invoice.order_id)
        prepared.append((amount, line, order, invoice))

    reason = f"rule:{rule}" if rule is not None else None
    with acting(s, actor, action="operation.allocate", reason=reason):
        old = list(s.scalars(select(MoneyAllocation).where(MoneyAllocation.operation_id == operation_id)).all())
        old_ids = [row.id for row in old]
        if old_ids:
            costs = list(s.scalars(select(OrderCost).where(OrderCost.allocation_id.in_(old_ids))).all())
            for cost in costs:
                s.delete(cost)
            s.flush()
            for row in old:
                s.delete(row)
            s.flush()
        result = []
        for amount, line, order, invoice in prepared:
            allocation = MoneyAllocation(
                operation_id=operation_id, amount=amount, category=line.category,
                order_id=order.id if order else None, invoice_id=invoice.id if invoice else None,
                method=method, rule=rule,
            )
            s.add(allocation)
            result.append(allocation)
        s.flush()
        if account_vat_payer(s, account):
            vat_known = operation.vat_amount is not None
        else:
            vat_known = False
        for allocation, (_, line, order, _) in zip(result, prepared):
            if order is None or line.category not in COST_KIND_BY_CATEGORY:
                continue
            net = allocation.amount
            if vat_known:
                net -= q2(q2(Decimal(operation.vat_amount)) * allocation.amount / q2(Decimal(operation.amount)))
            sign = Decimal("1") if operation.direction is MoneyDirection.OUT else Decimal("-1")
            s.add(OrderCost(
                order_id=order.id, kind=COST_KIND_BY_CATEGORY[line.category], amount=q2(sign * net),
                day=operation.day, source=CostSource.BANK, allocation_id=allocation.id,
            ))
        s.flush()
    return _allocation_sort(result)


def clear_allocation(s: Session, actor: Actor, operation_id: UUID) -> None:
    _required(s, MoneyOperation, operation_id)
    rows = list(s.scalars(select(MoneyAllocation).where(MoneyAllocation.operation_id == operation_id)).all())
    if not rows:
        return
    with acting(s, actor, action="operation.unallocate"):
        ids = [row.id for row in rows]
        for cost in s.scalars(select(OrderCost).where(OrderCost.allocation_id.in_(ids))).all():
            s.delete(cost)
        s.flush()
        for row in rows:
            s.delete(row)
        s.flush()


def list_operations(
    s: Session,
    *,
    account_id: UUID | None = None,
    start: date | None = None,
    end: date | None = None,
    unallocated: bool | None = None,
) -> list[MoneyOperation]:
    query = select(MoneyOperation).join(MoneyStatement, MoneyOperation.statement_id == MoneyStatement.id)
    if account_id is not None:
        query = query.where(MoneyOperation.account_id == account_id)
    if start is not None:
        query = query.where(MoneyOperation.day >= start)
    if end is not None:
        query = query.where(MoneyOperation.day <= end)
    allocated = exists(select(MoneyAllocation.id).where(MoneyAllocation.operation_id == MoneyOperation.id))
    if unallocated is True:
        query = query.where(~allocated)
    elif unallocated is False:
        query = query.where(allocated)
    return list(s.scalars(query.order_by(
        MoneyOperation.day, MoneyStatement.created_at, MoneyOperation.line_no, MoneyOperation.id,
    )).all())
