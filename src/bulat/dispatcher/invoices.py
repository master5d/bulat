"""Шаг черновиков счетов (D6): этап активного заказа со сроком в окне и без живого счёта → `invoice.create`.

Модель не участвует. На стадии 2 счёт создаётся черновиком — выставляет человек.
"""

from datetime import date, timedelta
from decimal import Decimal

from bulat.dispatcher.outcomes import INVOICE_LEAD_DAYS, StepResult
from bulat.dispatcher.runner import DispatcherContext, act, read, report_error
from bulat.dispatcher.templates import invoice_reason

STEP = "invoices"

# stage_already_invoiced — гонка с человеком: этап уже получил счёт, это не ошибка.
_ACTED = {"done": "drafted", "proposed": "proposed", "disabled": "disabled", "stage_already_invoiced": "invoiced"}


def _invoiced_stages(invoices: list[dict]) -> set[str]:
    return {str(item["payment_stage_id"]) for item in invoices
            if item.get("payment_stage_id") and item.get("status") != "cancelled"}


def _proposed_stages(pending: list[dict]) -> set[str]:
    return {str(item["payload"]["payment_stage_id"]) for item in pending
            if item.get("action") == "invoice.create" and isinstance(item.get("payload"), dict)
            and item["payload"].get("payment_stage_id")}


def run(ctx: DispatcherContext) -> StepResult:
    result = StepResult()
    # Фильтра по статусу у /orders нет: активные отбирает шаг; этапы прочих заказов не запрашиваются.
    orders = [item for item in read(ctx, "/orders") if item.get("status") == "active"]
    invoiced = _invoiced_stages(read(ctx, "/invoices"))
    # Свои pending — один раз за шаг, до цикла по этапам.
    proposed = _proposed_stages(read(ctx, "/decisions", {"status": "pending"}))
    horizon = ctx.today + timedelta(days=INVOICE_LEAD_DAYS)
    for order in orders:
        for stage in read(ctx, f"/orders/{order['id']}/payment-stages"):
            stage_id = str(stage["id"])
            if stage_id in invoiced:
                result.add("invoiced")
                continue
            if not stage.get("due_date"):
                result.add("no_due_date")
                continue
            due = date.fromisoformat(stage["due_date"])
            if due > horizon:
                result.add("not_due")
                continue
            if stage_id in proposed:
                result.add("already_proposed")
                continue
            outcome, _ = act(ctx, "invoice.create", {"order_id": str(order["id"]), "payment_stage_id": stage_id},
                             reason=invoice_reason(stage["name"], Decimal(stage["share"]), due),
                             source_doc=f"payment_stage:{stage_id}", propose=False)
            if outcome in _ACTED:
                result.add(_ACTED[outcome])
            else:
                report_error(ctx, result, STEP, outcome)
    return result


__all__ = ["run"]
