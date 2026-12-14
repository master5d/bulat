"""Тексты шагов без модели (D6, D7): причина счёта по этапу и напоминание о просрочке — шаблоны.

Подписи нет: агент не читает названия юрлиц; подпись — дело канала доставки (BACKLOG).
"""

from datetime import date
from decimal import ROUND_HALF_UP, Decimal

_CENT = Decimal("0.01")


def rub(amount: Decimal) -> str:
    # До копеек ROUND_HALF_UP, тысячи — обычным пробелом, копейки — после запятой: 1 140 000,00.
    return f"{Decimal(amount).quantize(_CENT, rounding=ROUND_HALF_UP):,.2f}".replace(",", " ").replace(".", ",")


def _percent(share: Decimal) -> str:
    # Доля в процентах без хвостовых нулей: 0.7000 → 70, 0.3333 → 33,33, 0.1250 → 12,5.
    return format((Decimal(share) * 100).normalize(), "f").replace(".", ",")


def invoice_reason(stage_name: str, share: Decimal, due: date) -> str:
    return f"этап «{stage_name}» ({_percent(share)}%) по сроку {due:%d.%m.%Y}"


def reminder_subject(number: str, issued: date) -> str:
    return f"Напоминание об оплате счёта № {number} от {issued:%d.%m.%Y}"


def reminder_body(number: str, issued: date, amount: Decimal, due: date, days: int, outstanding: Decimal) -> str:
    return "\n".join([
        "Здравствуйте!",
        f"Напоминаем об оплате счёта № {number} от {issued:%d.%m.%Y} на сумму {rub(amount)} руб.",
        f"Срок оплаты — {due:%d.%m.%Y}, просрочка — {days} дн. Остаток к оплате — {rub(outstanding)} руб.",
        "Если оплата уже отправлена, пришлите, пожалуйста, копию платёжного поручения — сверим и снимем напоминание.",
    ])


__all__ = ["invoice_reason", "reminder_body", "reminder_subject", "rub"]
