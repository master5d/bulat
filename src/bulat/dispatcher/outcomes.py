"""Исходы позиций шагов диспетчера.

Известный исход — только в `outcomes`; ошибка позиции (`model_unavailable`, код ошибки API, `unexpected_status`)
считается и в `outcomes` под своим кодом, и в `errors`.
"""

from collections import Counter
from dataclasses import dataclass, field

ALLOCATE_KNOWN = frozenset({
    "allocated", "proposed", "already_proposed", "no_model", "model_invalid", "masking_refused", "disabled",
})

# Окно черновика счёта: этап со сроком не позже сегодня + 5 дней (D6).
INVOICE_LEAD_DAYS = 5
# Пауза между напоминаниями по одному счёту (D7).
REMINDER_COOLDOWN_DAYS = 7

# drafted — стадия 2: счёт создан черновиком, выставляет человек.
INVOICES_KNOWN = frozenset({"proposed", "drafted", "already_proposed", "invoiced", "not_due", "no_due_date", "disabled"})
# queued — стадия 2: строка outbox поставлена.
REMINDERS_KNOWN = frozenset({"proposed", "queued", "already_proposed", "cooldown", "disabled"})
# applied — стадия 2: строка раскроя добавлена в смету сразу.
CUTTING_KNOWN = frozenset({
    "proposed", "applied", "already_proposed", "already_applied", "no_parts", "not_draft",
    "uncuttable", "no_prices", "disabled",
})
# Шаг intake: исходы позиций разбора проекта. mapped / not_spec / rows / empty / failed — ответ модели записан;
# stale — разбор успели изменить или позицию уже закрыли; no_model / no_vision — пул не настроен.
INTAKE_KNOWN = frozenset({
    "mapped", "not_spec", "rows", "empty", "failed", "proposed", "already_proposed", "no_model", "no_vision",
    "masking_refused", "stale", "disabled",
})

# План дня: proposed — предложение в очереди решений; nothing_to_plan — нет позиций или свободных часов.
DAYPLAN_KNOWN = frozenset({"proposed", "already_proposed", "nothing_to_plan", "disabled"})


@dataclass
class StepResult:
    outcomes: Counter[str] = field(default_factory=Counter)
    errors: int = 0
    extra: dict = field(default_factory=dict)

    def add(self, code: str, *, error: bool = False) -> None:
        self.outcomes[code] += 1
        if error:
            self.errors += 1


__all__ = [
    "ALLOCATE_KNOWN", "CUTTING_KNOWN", "DAYPLAN_KNOWN", "INTAKE_KNOWN", "INVOICES_KNOWN", "INVOICE_LEAD_DAYS", "REMINDERS_KNOWN",
    "REMINDER_COOLDOWN_DAYS", "StepResult",
]
