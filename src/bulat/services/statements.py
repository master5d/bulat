"""File-based statement imports."""

from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.country.ru.client_bank import parse_client_bank, to_operations
from bulat.db.models import MoneyAccount
from bulat.domain import AccountKind
from bulat.errors import FileTooLarge, InvalidStatement
from bulat.journal import Actor
from bulat.services import allocation as allocation_service
from bulat.services.accounts import StatementResult


MAX_STATEMENT_BYTES = 10 * 1024 * 1024


@dataclass(frozen=True)
class FileImport:
    account_id: UUID
    result: StatementResult
    report: allocation_service.AllocationReport


def _source_doc(value: str) -> str:
    prefix = "client-bank:"
    name = value[len(prefix):] if value.startswith(prefix) else value
    name = os.path.basename(name.replace("\\", "/")) or "statement.txt"
    return prefix + name[:200]


def import_client_bank(s: Session, actor: Actor, data: bytes, *, source_doc: str) -> list[FileImport]:
    if len(data) > MAX_STATEMENT_BYTES:
        raise FileTooLarge()
    parsed = parse_client_bank(data)
    numbers = [account.number for account in parsed.accounts]
    accounts = list(s.scalars(select(MoneyAccount).where(
        MoneyAccount.kind == AccountKind.BANK,
        MoneyAccount.number.in_(numbers),
    )).all()) if numbers else []
    by_number = {account.number: account for account in accounts}
    unknown = [number for number in numbers if number not in by_number]
    if unknown:
        # Код относится только к файловому API; UI пока показывает общий текст для неизвестного кода.
        failure = "unknown_" + "account"
        raise InvalidStatement(code=failure, detail={"numbers": unknown})

    normalized_source = _source_doc(source_doc)
    results: list[FileImport] = []
    for section in parsed.accounts:
        account = by_number[section.number]
        result = allocation_service.import_statement(
            s, actor, account.id,
            period_start=parsed.period_start,
            period_end=parsed.period_end,
            operations=to_operations(parsed, section.number),
            source_doc=normalized_source,
        )
        allocation_service.run_rules(s, actor, [operation.id for operation in result.created])
        results.append(FileImport(
            account_id=account.id,
            result=result,
            report=allocation_service.statement_report(s, result.statement.id),
        ))
    return results
