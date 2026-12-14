"""Шаг сводки (D8): ответ `GET /reports/morning` → текст утренней сводки.

Текст идёт в файл `--summary-out` (UTF-8 без BOM, LF) или в поле `summary_text` вывода; в журнал Булата шаг не
пишет ничего — только читает отчёт.
"""

from datetime import date, datetime
from decimal import Decimal

from bulat.dispatcher.outcomes import StepResult
from bulat.dispatcher.runner import DispatcherContext, read
from bulat.dispatcher.templates import rub

STEP = "summary"

_BASE_STATUS = {"full": "база полная", "partial": "база неполная", "none": "базы нет"}


def _day(value: str) -> date:
    return date.fromisoformat(value)


def _money(value: str | None) -> str:
    # Базы может не быть вовсе (base_per_month = null): вместо суммы — прочерк.
    return "—" if value is None else f"{rub(Decimal(value))} руб."


def _items(lines: list[str]) -> list[str]:
    # Пустой список — одна строка «нет» под заголовком.
    return lines or ["нет"]


def render(report: dict) -> str:
    profit, tiles, unallocated = report["profit"], report["tiles"], report["unallocated"]
    period = profit["period"]
    lines = [
        f"Утренняя сводка на {_day(report['on']):%d.%m.%Y}",
        f"Прибыль за {_day(period['start']):%d.%m}–{_day(period['end']):%d.%m}: "
        f"{_money(profit['operating_profit'])}; база в месяц: {_money(profit['base_per_month'])} "
        f"({_BASE_STATUS[profit['base_status']]})",
        f"В работе: {tiles['in_work']} · идут в минус: {tiles['going_negative']} · "
        f"ждут решения: {tiles['pending_decisions']}",
        f"Должны нам: {_money(tiles['owed'])}, из них просрочено {_money(tiles['owed_overdue'])}",
        f"Не разнесено: {unallocated['count']} операций — приход {_money(unallocated['in'])}, "
        f"расход {_money(unallocated['out'])}",
        "Ждут решения:",
        *_items([f"— {item['title']}: {item['reason']} (до {datetime.fromisoformat(item['expires_at']):%d.%m})"
                 for item in report["pending"]]),
        "Просрочены счета:",
        *_items([f"— № {item['number']} по заказу {item['order_number']}: {_money(item['outstanding'])}, "
                 f"{item['days_overdue']} дн." for item in report["overdue"]]),
        "Загрузка участков на 7 дней:",
        *_items([f"— {item['section']}: {item['load_percent']}%{' (перегруз)' if item['overloaded'] else ''}"
                 for item in report["load"]]),
    ]
    return "\n".join(lines)


def run(ctx: DispatcherContext) -> StepResult:
    result = StepResult()
    text = render(read(ctx, "/reports/morning", {"on": ctx.today.isoformat()}))
    if ctx.summary_out is not None:
        # UTF-8 без BOM, концы строк LF при любой платформе; последняя строка закрыта переводом строки.
        ctx.summary_out.write_bytes((text + "\n").encode("utf-8"))
    else:
        result.extra["summary_text"] = text
    result.add("written")
    return result


__all__ = ["render", "run"]
