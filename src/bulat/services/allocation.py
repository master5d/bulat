"""Rule-based allocation orchestration."""

from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID, uuid4

from sqlalchemy import exists, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.db.models import AllocationRule, AllocationRun, Counterparty, Decision, Invoice, LegalEntity, MoneyAccount, MoneyAllocation, MoneyOperation, MoneyStatement, Order
from bulat.domain import AccountKind, AllocationMethod, DecisionStatus, InvoiceStatus, MoneyCategory, MoneyDirection, ORDER_CATEGORIES
from bulat.errors import InvalidRule, NotFound, RuleInactive, RulePositionTaken
from bulat.journal import Actor, acting, frame
from bulat.matching import OpenInvoice, OpFacts, UserRule, match_operation
from bulat.money import q2
from bulat.services.accounts import AllocationInput, StatementResult, import_statement, allocate_operation, allocations_of
from bulat.services.invoices import invoice_paid


RULES_ACTOR = Actor("system", "money-rules")
POSITION_INDEX = "uq_allocation_rules_active_position"
REPORT_KEYS = ("by_rules", "by_agent", "manual", "queue", "proposed", "agent_approved")
ALLOCATE_ACTION = "operation.allocate"


@dataclass(frozen=True)
class AllocationReport:
    total: int
    by_rules: int
    by_agent: int
    manual: int
    queue: int
    proposed: int = 0
    agent_approved: int = 0

    def shares(self) -> dict[str, Decimal]:
        if self.total == 0:
            zero = Decimal(0)
            return {key: zero for key in REPORT_KEYS}
        total = Decimal(self.total)
        return {key: Decimal(getattr(self, key)) / total for key in REPORT_KEYS}


@dataclass(frozen=True)
class RunOutcome:
    run_id: UUID
    initiated_by: str
    report: AllocationReport


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def _position_taken(s: Session, position: int) -> bool:
    return s.scalar(select(AllocationRule.id).where(
        AllocationRule.active.is_(True), AllocationRule.position == position
    ).limit(1)) is not None


def _position_index_violated(error: IntegrityError) -> bool:
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None) == POSITION_INDEX


def create_rule(s: Session, actor: Actor, *, name: str, category: MoneyCategory,
                counterparty_tax_id: str | None = None, purpose_contains: str | None = None,
                direction: MoneyDirection | None = None, order_id: UUID | None = None,
                position: int | None = None) -> AllocationRule:
    tax_id = counterparty_tax_id.strip() if counterparty_tax_id and counterparty_tax_id.strip() else None
    purpose = purpose_contains.strip() if purpose_contains and purpose_contains.strip() else None
    if tax_id is None and purpose is None:
        raise InvalidRule(code="rule_without_condition")
    if order_id is not None:
        if category not in ORDER_CATEGORIES:
            raise InvalidRule(code="order_not_allowed_for_category")
        _required(s, Order, order_id)
    if position is not None and _position_taken(s, position):
        raise RulePositionTaken()
    if position is None:
        position = s.scalar(select(AllocationRule.position).order_by(AllocationRule.position.desc()).limit(1)) or 0
        position += 1
    rule = AllocationRule(position=position, name=name, direction=direction,
                          counterparty_tax_id=tax_id, purpose_contains=purpose,
                          category=category, order_id=order_id, active=True)
    try:
        # Проверка выше — для понятного ответа; гонку двух запросов ловит индекс, откатывается только точка сохранения.
        with s.begin_nested(), acting(s, actor, action="allocation_rule.create"):
            s.add(rule)
            s.flush()
    except IntegrityError as error:
        if _position_index_violated(error):
            raise RulePositionTaken() from None
        raise
    return rule


def deactivate_rule(s: Session, actor: Actor, rule_id: UUID) -> AllocationRule:
    rule = _required(s, AllocationRule, rule_id)
    with acting(s, actor, action="allocation_rule.deactivate"):
        rule.active = False
        s.flush()
    return rule


def move_rule(s: Session, actor: Actor, rule_id: UUID, position: int) -> AllocationRule:
    rule = _required(s, AllocationRule, rule_id)
    if not rule.active:
        raise RuleInactive()
    if rule.position == position:
        return rule
    old = rule.position
    try:
        with s.begin_nested(), acting(s, actor, action="allocation_rule.move"):
            other = s.scalar(select(AllocationRule).where(
                AllocationRule.active.is_(True), AllocationRule.position == position
            ).limit(1))
            if other is not None:
                # Обмен через свободную временную позицию: индекс не допускает двух активных правил на одной.
                other.position = (s.scalar(select(func.max(AllocationRule.position))) or 0) + 1
                s.flush()
            rule.position = position
            s.flush()
            if other is not None:
                other.position = old
                s.flush()
    except IntegrityError as error:
        if _position_index_violated(error):
            raise RulePositionTaken() from None
        raise
    return rule


def list_rules(s: Session) -> list[AllocationRule]:
    return list(s.scalars(select(AllocationRule).order_by(AllocationRule.position, AllocationRule.id)).all())


def _context(s: Session):
    own_tax_ids = frozenset(entity.tax_id.strip() for entity in s.scalars(select(LegalEntity)).all() if entity.tax_id and entity.tax_id.strip())
    own_accounts = frozenset(account.number.strip() for account in s.scalars(select(MoneyAccount).where(MoneyAccount.kind == AccountKind.BANK)).all() if account.number and account.number.strip())
    invoices = list(s.scalars(select(Invoice).where(Invoice.status == InvoiceStatus.ISSUED)).all())
    paid = invoice_paid(s, [invoice.id for invoice in invoices])
    counterparties = {row.id: row.tax_id for row in s.scalars(select(Counterparty)).all()}
    open_invoices = {
        invoice.id: OpenInvoice(invoice.id, invoice.order_id, invoice.number, counterparties[invoice.counterparty_id], q2(invoice.amount - paid[invoice.id]))
        for invoice in invoices if q2(invoice.amount - paid[invoice.id]) > 0
    }
    rules = [UserRule(rule.id, rule.direction, rule.counterparty_tax_id, rule.purpose_contains, rule.category, rule.order_id)
             for rule in list_rules(s) if rule.active]
    entities = {account.id: account.legal_entity_id for account in s.scalars(select(MoneyAccount)).all()}
    invoice_entities = {invoice.id: invoice.legal_entity_id for invoice in invoices}
    known_rows = [
        (invoice.legal_entity_id, counterparties[invoice.counterparty_id], invoice.number)
        for invoice in s.scalars(select(Invoice).where(Invoice.status != InvoiceStatus.DRAFT)).all()
    ]
    by_entity: dict[UUID | None, set[tuple[str, str]]] = {None: set()}
    entities_by_pair: dict[tuple[str, str], set[UUID]] = {}
    for entity_id, tax_id, number in known_rows:
        pair = (tax_id, number)
        by_entity.setdefault(entity_id, set()).add(pair)
        by_entity[None].add(pair)
        entities_by_pair.setdefault(pair, set()).add(entity_id)
    known_by_entity = {entity_id: frozenset(pairs) for entity_id, pairs in by_entity.items()}
    ambiguous_cash_numbers = frozenset(pair for pair, entity_ids in entities_by_pair.items() if len(entity_ids) > 1)
    return own_tax_ids, own_accounts, open_invoices, rules, entities, invoice_entities, known_by_entity, ambiguous_cash_numbers


def _unallocated_operations(s: Session, operation_ids: list[UUID] | None) -> list[MoneyOperation]:
    if operation_ids is not None and not operation_ids:
        return []
    allocated = exists(select(MoneyAllocation.id).where(MoneyAllocation.operation_id == MoneyOperation.id))
    query = (
        select(MoneyOperation)
        .join(MoneyStatement, MoneyOperation.statement_id == MoneyStatement.id)
        .where(~allocated)
    )
    if operation_ids is not None:
        query = query.where(MoneyOperation.id.in_(operation_ids))
    return list(s.scalars(query.order_by(
        MoneyOperation.day, MoneyStatement.created_at, MoneyOperation.line_no, MoneyOperation.id,
    )).all())


def run_rules(s: Session, initiator: Actor, operation_ids: list[UUID] | None = None) -> RunOutcome:
    run_id = uuid4()
    started_at = datetime.now(timezone.utc)
    with frame(s, reason=None, source_doc=f"allocation_run:{run_id}"):
        report = _allocate_by_rules(s, operation_ids)
    with acting(s, initiator, action="allocation.run"):
        s.add(AllocationRun(id=run_id, initiated_by=initiator.label(), started_at=started_at, report=asdict(report)))
        s.flush()
    return RunOutcome(run_id, initiator.label(), report)


def _allocate_by_rules(s: Session, operation_ids: list[UUID] | None) -> AllocationReport:
    operations = _unallocated_operations(s, operation_ids)
    own_tax_ids, own_accounts, open_invoices, rules, entities, invoice_entities, known_by_entity, ambiguous_cash_numbers = _context(s)
    empty_known: frozenset[tuple[str, str]] = frozenset()
    total = by_rules = 0
    for operation in operations:
        account_entity = entities.get(operation.account_id)
        candidates = [
            invoice for invoice in open_invoices.values()
            if account_entity is None or invoice_entities[invoice.id] == account_entity
        ]
        known_numbers = known_by_entity.get(account_entity, empty_known)
        ambiguous_numbers = ambiguous_cash_numbers if account_entity is None else empty_known
        match = match_operation(
            OpFacts(operation.direction, Decimal(operation.amount), operation.counterparty_tax_id, operation.counterparty_account, operation.purpose),
            own_tax_ids=own_tax_ids, own_accounts=own_accounts, invoices=candidates, rules=rules,
            known_numbers=known_numbers, ambiguous_numbers=ambiguous_numbers,
        )
        total += 1
        if match is None:
            continue
        allocate_operation(s, RULES_ACTOR, operation.id, [AllocationInput(operation.amount, match.category, match.order_id, match.invoice_id)], method=AllocationMethod.RULE, rule=match.rule)
        by_rules += 1
        if match.invoice_id is not None:
            invoice = open_invoices[match.invoice_id]
            outstanding = q2(invoice.outstanding - operation.amount)
            if outstanding > 0:
                open_invoices[match.invoice_id] = OpenInvoice(invoice.id, invoice.order_id, invoice.number, invoice.counterparty_tax_id, outstanding)
            else:
                del open_invoices[match.invoice_id]
    return AllocationReport(total, by_rules, 0, 0, total - by_rules)


def statement_report(s: Session, statement_id: UUID) -> AllocationReport:
    operations = list(s.scalars(select(MoneyOperation).where(MoneyOperation.statement_id == statement_id).order_by(
        MoneyOperation.day, MoneyOperation.created_at, MoneyOperation.line_no, MoneyOperation.id,
    )).all())
    rows = allocations_of(s, [operation.id for operation in operations])
    pending, approved = _agent_decisions(s, [operation.id for operation in operations])
    counts = dict.fromkeys(REPORT_KEYS, 0)
    for operation in operations:
        lines = rows[operation.id]
        if not lines:
            counts["proposed" if operation.id in pending else "queue"] += 1
        elif lines[0].method is AllocationMethod.RULE:
            counts["by_rules"] += 1
        elif lines[0].method is AllocationMethod.AGENT:
            counts["by_agent"] += 1
        elif _created_by_decision({str(line.id) for line in lines}, approved.get(operation.id, [])):
            counts["agent_approved"] += 1
        else:
            counts["manual"] += 1
    return AllocationReport(len(operations), **counts)


def _agent_decisions(s: Session, operation_ids: list[UUID]) -> tuple[set[UUID], dict[UUID, list[set[str]]]]:
    # Одним запросом по payload->>'operation_id' (JSONB, PostgreSQL): решения агента по операциям выписки.
    if not operation_ids:
        return set(), {}
    decisions = s.scalars(select(Decision).where(
        Decision.action == ALLOCATE_ACTION,
        Decision.proposed_by.like("agent:%"),
        Decision.status.in_((DecisionStatus.PENDING, DecisionStatus.APPROVED)),
        Decision.payload["operation_id"].astext.in_([str(operation_id) for operation_id in operation_ids]),
    )).all()
    pending: set[UUID] = set()
    approved: dict[UUID, list[set[str]]] = {}
    for decision in decisions:
        operation_id = UUID(decision.payload["operation_id"])
        if decision.status == DecisionStatus.PENDING:
            pending.add(operation_id)
            continue
        result = decision.result if isinstance(decision.result, list) else []
        approved.setdefault(operation_id, []).append(
            {str(row["id"]) for row in result if isinstance(row, dict) and "id" in row})
    return pending, approved


def _created_by_decision(line_ids: set[str], decided: list[set[str]]) -> bool:
    # R19: одобренное предложение агента исполняет человек (method = manual); доля агента — пока строки те же.
    return any(line_ids <= ids for ids in decided)


def import_and_allocate(s: Session, actor: Actor, account_id: UUID, *, period_start, period_end, operations, source_doc=None) -> tuple[StatementResult, AllocationReport]:
    result = import_statement(s, actor, account_id, period_start=period_start, period_end=period_end, operations=operations, source_doc=source_doc)
    run_rules(s, actor, [operation.id for operation in result.created])
    return result, statement_report(s, result.statement.id)
