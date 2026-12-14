"""Утренняя сводка цеха (D8): только агрегаты из существующих расчётов, без новой арифметики.

Её читает агент, поэтому в ней нет работников, ставок, табеля и имён контрагентов — только номера, суммы и названия
участков.
"""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal, ROUND_HALF_UP
from typing import TYPE_CHECKING

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.serialize import json_value, money
from bulat.autonomy.registry import ACTIONS
from bulat.db.models import Decision, Invoice, Order, Section
from bulat.domain import DecisionStatus, InvoiceStatus, OrderStatus
from bulat.services import decisions as decisions_service
from bulat.services import invoices as invoices_service
from bulat.services.profit import profit_report
from bulat.services.reports import going_negative, order_economics_on, sections_load

if TYPE_CHECKING:
    from bulat.api.deps import Principal

LIST_LIMIT = 5
LOAD_DAYS = 7


def _profit(s: Session, on: date) -> tuple[dict, dict]:
    report = profit_report(s, on)
    base = report.base
    if base is None or not base.months:
        status = "none"
    elif base.missing:
        status = "partial"
    else:
        status = "full"
    month = report.month
    profit = {
        "method": report.method,
        "period": {"start": month.period.start.isoformat(), "end": month.period.end.isoformat()},
        "operating_profit": money(month.operating_profit),
        "base_per_month": money(base.per_month) if base is not None else None,
        "base_status": status,
    }
    # Как "unallocated" в _figure_payload ответа /money/profit.
    unallocated = {"count": int(month.unallocated_count), "in": money(month.unallocated_in),
                   "out": money(month.unallocated_out)}
    return profit, unallocated


def _pending(s: Session, principal: "Principal | None", now: datetime) -> tuple[int, list[dict]]:
    # Агенту — только свои решения, как в GET /decisions (D5); человеку и вызову без читающего — все.
    if principal is None:
        rows = s.scalars(select(Decision).where(Decision.status == DecisionStatus.PENDING)).all()
    else:
        rows = decisions_service.list_decisions(s, principal, status=DecisionStatus.PENDING)
    # Только живые: просроченные, ещё не переведённые в expired, не показываются; сводка в базу не пишет.
    rows = sorted((row for row in rows if row.expires_at > now),
                  key=lambda row: (row.expires_at, row.created_at, row.id))
    items = [{
        "id": str(row.id), "action": row.action,
        "title": ACTIONS[row.action].title if row.action in ACTIONS else row.action,
        "reason": row.reason, "expires_at": json_value(row.expires_at),
    } for row in rows[:LIST_LIMIT]]
    return len(rows), items


def _invoices(s: Session, on: date) -> tuple[Decimal, Decimal, list[dict]]:
    # Выставленные счета с остатком; остаток — как в GET /invoices: сумма минус invoice_paid.
    rows = [row for row in invoices_service.list_invoices(s) if row.status is InvoiceStatus.ISSUED]
    paid = invoices_service.invoice_paid(s, [row.id for row in rows])
    numbers = dict(s.execute(select(Order.id, Order.number).where(Order.id.in_({row.order_id for row in rows}))).all()) if rows else {}
    owed = owed_overdue = Decimal(0)
    overdue = []
    for row in rows:
        outstanding = Decimal(row.amount) - paid[row.id]
        if outstanding <= 0:
            continue
        owed += outstanding
        if row.due_date is not None and row.due_date < on:
            owed_overdue += outstanding
            overdue.append({"invoice_id": str(row.id), "number": row.number, "order_number": numbers[row.order_id],
                            "outstanding": money(outstanding), "days_overdue": (on - row.due_date).days})
    # Стабильная сортировка: при равной просрочке остаётся порядок list_invoices (дата, номер, id).
    overdue.sort(key=lambda item: item["days_overdue"], reverse=True)
    return owed, owed_overdue, overdue[:LIST_LIMIT]


def _load(s: Session, on: date) -> list[dict]:
    names = {section.id: section.name for section in s.scalars(select(Section)).all()}
    result = []
    for section_id, days in sections_load(s, on, on + timedelta(days=LOAD_DAYS - 1)).items():
        loads = [day.load for day in days if day.load is not None]
        percent = 0
        if loads:
            percent = int((sum(loads, Decimal(0)) / len(loads) * 100).quantize(Decimal(1), rounding=ROUND_HALF_UP))
        result.append({"section": names[section_id], "load_percent": percent,
                       "overloaded": any(day.overloaded for day in days)})
    return result


def morning_summary(s: Session, on: date, *, principal: "Principal | None" = None,
                    now: datetime | None = None) -> dict:
    now = datetime.now(timezone.utc) if now is None else now
    profit, unallocated = _profit(s, on)
    active = s.scalars(select(Order).where(Order.status == OrderStatus.ACTIVE).order_by(Order.id)).all()
    # Предикат общий со строкой /reports/orders (D10): плитка — число True по активным заказам.
    negative = sum(1 for order in active if going_negative(order, order_economics_on(s, order.id, on)))
    pending_count, pending = _pending(s, principal, now)
    owed, owed_overdue, overdue = _invoices(s, on)
    return {
        "on": on.isoformat(),
        "profit": profit,
        "tiles": {"in_work": len(active), "going_negative": negative, "pending_decisions": pending_count,
                  "owed": money(owed), "owed_overdue": money(owed_overdue)},
        "unallocated": unallocated,
        "pending": pending,
        "overdue": overdue,
        "load": _load(s, on),
    }


__all__ = ["morning_summary"]
