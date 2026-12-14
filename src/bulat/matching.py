"""Pure matching rules for bank operations."""

from dataclasses import dataclass
from decimal import Decimal
import re
from uuid import UUID

from bulat.domain import MoneyCategory, MoneyDirection


@dataclass(frozen=True)
class OpFacts:
    direction: MoneyDirection
    amount: Decimal
    counterparty_tax_id: str | None
    counterparty_account: str | None
    purpose: str | None


@dataclass(frozen=True)
class OpenInvoice:
    id: UUID
    order_id: UUID
    number: str
    counterparty_tax_id: str | None  # NULL у контрагента без ИНН: с операцией не совпадает никогда
    outstanding: Decimal


@dataclass(frozen=True)
class UserRule:
    id: UUID
    direction: MoneyDirection | None
    counterparty_tax_id: str | None
    purpose_contains: str | None
    category: MoneyCategory
    order_id: UUID | None


@dataclass(frozen=True)
class Match:
    rule: str
    category: MoneyCategory
    order_id: UUID | None = None
    invoice_id: UUID | None = None


_W = "0-9A-Za-zА-Яа-яЁё"


def invoice_number_found(purpose: str | None, number: str) -> bool:
    if purpose is None or not number.strip():
        return False
    pattern = (
        rf"(?<![{_W}])(?:сч[её]т[а-яё]*|сч\.?|№|N)\s*"
        rf"(?:№|N)?\s*{re.escape(number)}(?![{_W}/\-])(?![.,]\d)"
    )
    return re.search(pattern, purpose, flags=re.IGNORECASE) is not None


def match_operation(
    op: OpFacts,
    *,
    own_tax_ids: frozenset[str],
    own_accounts: frozenset[str],
    invoices: list[OpenInvoice],
    rules: list[UserRule],
    known_numbers: frozenset[tuple[str, str]] = frozenset(),
    ambiguous_numbers: frozenset[tuple[str, str]] = frozenset(),
) -> Match | None:
    tax_id = op.counterparty_tax_id.strip() if op.counterparty_tax_id else ""
    account = op.counterparty_account.strip() if op.counterparty_account else ""
    if (tax_id and tax_id in own_tax_ids) or (account and account in own_accounts):
        return Match("own_transfer", MoneyCategory.TRANSFER)

    if op.direction is MoneyDirection.IN and tax_id:
        by_number = [
            invoice for invoice in invoices
            if invoice.counterparty_tax_id == tax_id
            and invoice_number_found(op.purpose, invoice.number)
            and (tax_id, invoice.number) not in ambiguous_numbers
        ]
        if len({invoice.id for invoice in by_number}) == 1:
            invoice = by_number[0]
            if op.amount <= invoice.outstanding:
                return Match("invoice_number", MoneyCategory.CLIENT_RECEIPT, invoice.order_id, invoice.id)

        if not by_number:
            # Назван известный счёт этого клиента, а открытого с таким номером нет (погашен или отменён) или номер неоднозначен: неуверенное — в очередь, правило суммы и правила пользователя молчат.
            if any(known_tax_id == tax_id and invoice_number_found(op.purpose, number) for known_tax_id, number in known_numbers):
                return None
            by_amount = [
                invoice for invoice in invoices
                if invoice.counterparty_tax_id == tax_id and invoice.outstanding == op.amount
            ]
            if len({invoice.id for invoice in by_amount}) == 1:
                invoice = by_amount[0]
                return Match("invoice_amount", MoneyCategory.CLIENT_RECEIPT, invoice.order_id, invoice.id)

    purpose = op.purpose.casefold() if op.purpose is not None else None
    for rule in rules:
        if rule.direction is not None and rule.direction is not op.direction:
            continue
        if rule.counterparty_tax_id is not None and rule.counterparty_tax_id != tax_id:
            continue
        if rule.purpose_contains is not None and (
            purpose is None or rule.purpose_contains.casefold() not in purpose
        ):
            continue
        return Match(f"user:{rule.id}", rule.category, rule.order_id)
    return None
