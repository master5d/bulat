"""Шаг напоминаний о просрочке (D7): выставленный счёт с остатком после срока → `reminder.send`.

Модель не участвует: текст — шаблон. На стадии 2 строка outbox ставится сразу. Пауза считается по
`last_reminder_on` — и для напоминаний агента, и для поставленных человеком.
"""

from datetime import date
from decimal import Decimal

from bulat.dispatcher.outcomes import REMINDER_COOLDOWN_DAYS, StepResult
from bulat.dispatcher.runner import DispatcherContext, act, read, report_error
from bulat.dispatcher.templates import reminder_body, reminder_subject

STEP = "reminders"

_ACTED = {"done": "queued", "proposed": "proposed", "disabled": "disabled"}


def _reminded(pending: list[dict]) -> set[str]:
    return {str(item["payload"]["invoice_id"]) for item in pending
            if item.get("action") == "reminder.send" and isinstance(item.get("payload"), dict)
            and item["payload"].get("invoice_id")}


def _overdue(invoice: dict, today: date) -> bool:
    # Счёт без срока не просрочен — позиции нет, как у счёта до срока.
    if invoice.get("status") != "issued" or Decimal(invoice["outstanding"]) <= 0 or not invoice.get("due_date"):
        return False
    return date.fromisoformat(invoice["due_date"]) < today


def run(ctx: DispatcherContext) -> StepResult:
    result = StepResult()
    invoices = [item for item in read(ctx, "/invoices") if _overdue(item, ctx.today)]
    # Свои pending — один раз за шаг, до цикла по счетам.
    busy = _reminded(read(ctx, "/decisions", {"status": "pending"}))
    for invoice in invoices:
        invoice_id = str(invoice["id"])
        # Своё pending проверяется до паузы: на стадии 1 первый прогон оставляет решение, а не строку outbox.
        if invoice_id in busy:
            result.add("already_proposed")
            continue
        last = invoice.get("last_reminder_on")
        if last and (ctx.today - date.fromisoformat(last)).days < REMINDER_COOLDOWN_DAYS:
            result.add("cooldown")
            continue
        due = date.fromisoformat(invoice["due_date"])
        issued = date.fromisoformat(invoice["issued_on"])
        days = (ctx.today - due).days
        number = str(invoice["number"])
        payload = {
            "invoice_id": invoice_id,
            "subject": reminder_subject(number, issued),
            "body": reminder_body(number, issued, Decimal(invoice["amount"]), due, days,
                                  Decimal(invoice["outstanding"])),
        }
        outcome, _ = act(ctx, "reminder.send", payload, reason=f"просрочка {days} дн.",
                         source_doc=f"invoice:{invoice_id}", propose=False)
        if outcome in _ACTED:
            result.add(_ACTED[outcome])
        else:
            report_error(ctx, result, STEP, outcome)
    return result


__all__ = ["run"]
