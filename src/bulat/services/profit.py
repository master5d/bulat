from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import MoneyAccount, MoneyOperation, MoneyStatement, ShopSettings
from bulat.domain import AccountKind
from bulat.profit import (
    PROFIT_METHOD,
    Base,
    MoneyLine,
    MonthCoverage,
    Period,
    ProfitFigure,
    base_months,
    base_profit,
    covers,
    profit_for,
    rolling_period,
)
from bulat.services.accounts import account_vat_payer, allocations_of


@dataclass(frozen=True)
class ProfitReport:
    as_of: date
    method: str
    month: ProfitFigure
    rolling: ProfitFigure
    base: Base | None
    comparable_month: ProfitFigure | None
    comparable_rolling: ProfitFigure | None


def money_lines(s: Session, start: date, end: date) -> list[MoneyLine]:
    operations = list(s.scalars(
        select(MoneyOperation)
        .where(MoneyOperation.day >= start, MoneyOperation.day <= end)
        .order_by(MoneyOperation.day, MoneyOperation.id)
    ).all())
    if not operations:
        return []

    account_ids = {operation.account_id for operation in operations}
    accounts = {
        account.id: account
        for account in s.scalars(select(MoneyAccount).where(MoneyAccount.id.in_(account_ids))).all()
    }
    allocations = allocations_of(s, [operation.id for operation in operations])
    vat_payers: dict = {}
    result: list[MoneyLine] = []
    for operation in operations:
        account = accounts[operation.account_id]
        if account.id not in vat_payers:
            vat_payers[account.id] = account_vat_payer(s, account)
        vat_payer = vat_payers[account.id]
        rows = allocations[operation.id]
        if not rows:
            result.append(MoneyLine(
                operation.day, account.kind, operation.direction, Decimal(operation.amount),
                Decimal(operation.vat_amount) if operation.vat_amount is not None else None,
                vat_payer, None,
            ))
            continue
        operation_amount = Decimal(operation.amount)
        for allocation in rows:
            vat = None
            if operation.vat_amount is not None:
                vat = Decimal(operation.vat_amount) * Decimal(allocation.amount) / operation_amount
            result.append(MoneyLine(
                operation.day, account.kind, operation.direction, Decimal(allocation.amount),
                vat, vat_payer, allocation.category,
            ))
    return result


def month_coverage(s: Session, months: list[Period]) -> list[MonthCoverage]:
    accounts = list(s.scalars(select(MoneyAccount)).all())
    statements = list(s.scalars(select(MoneyStatement)).all())
    statement_periods: dict = defaultdict(list)
    for statement in statements:
        statement_periods[statement.account_id].append(
            Period(statement.period_start, statement.period_end)
        )

    result = []
    for month in months:
        open_accounts = [
            account for account in accounts
            if (account.opened_on is None or account.opened_on <= month.end)
            and (account.closed_on is None or account.closed_on >= month.start)
        ]
        bank = [account for account in open_accounts if account.kind is AccountKind.BANK]
        cash = [account for account in open_accounts if account.kind is AccountKind.CASH]

        def account_need(account: MoneyAccount) -> Period:
            return Period(
                max(month.start, account.opened_on) if account.opened_on else month.start,
                min(month.end, account.closed_on) if account.closed_on else month.end,
            )

        bank_ok = bool(bank) and all(
            covers(statement_periods[account.id], account_need(account)) for account in bank
        )
        cash_ok = not cash or all(
            covers(statement_periods[account.id], account_need(account)) for account in cash
        )
        result.append(MonthCoverage(month, bank_ok, cash_ok))
    return result


def profit_report(s: Session, as_of: date) -> ProfitReport:
    shop = s.get(ShopSettings, 1)
    started_on = shop.started_on if shop is not None else None
    rolling = rolling_period(as_of)
    base_periods = base_months(started_on) if started_on is not None else []
    start = min(rolling.start, base_periods[0].start) if base_periods else rolling.start
    lines = money_lines(s, start, as_of)
    month_period = Period(as_of.replace(day=1), as_of)
    month = profit_for(lines, month_period)
    rolling_figure = profit_for(lines, rolling)
    if started_on is None:
        return ProfitReport(as_of, PROFIT_METHOD, month, rolling_figure, None, None, None)
    base = base_profit(lines, month_coverage(s, base_periods))
    comparable_month = comparable_rolling = None
    if base.without_cash:
        comparable_month = profit_for(lines, month_period, base.sources)
        comparable_rolling = profit_for(lines, rolling, base.sources)
    return ProfitReport(as_of, PROFIT_METHOD, month, rolling_figure, base, comparable_month, comparable_rolling)
