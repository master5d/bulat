# Задача 4 плана 1 — повторное ревью, раунд починки 1

Источник: дифф `review-task-4-r1.diff`, рабочее дерево `src/bulat/costing.py`, `src/bulat/domain.py`, `tests/test_costing.py`, отчёт исполнителя (раздел «Раунд починки 1»).

## Finding Verdicts

1. **`pay_rates[...]` / `piece_rates[...]` дают `KeyError` вместо `NoEffectiveRate`** — ADDRESSED. `src/bulat/costing.py:58` — `effective(pay_rates.get(entry.worker_id, ()), day)`; `src/bulat/costing.py:66` — `effective(piece_rates.get(entry.section_id, ()), day)`. Пустая история попадает в `effective` (`costing.py:17-20`) и даёт `NoEffectiveRate(detail={"on": ...})`. `month_norm_hours[month_key]` и `month_marked_hours[month_key]` (`costing.py:72-73`) не тронуты, как требовалось. Тест: `tests/test_costing.py` `test_missing_history_is_no_effective_rate` — оба случая (работника нет в `pay_rates`; сдельщик с количеством, участка нет в `piece_rates`).
2. **Сдельная отметка без количества требует расценку** — ADDRESSED. `src/bulat/costing.py:62-67` — при `quantity is None or quantity <= 0` `wages = Decimal(0)` без поиска расценки; расценка ищется только в ветке `else`, то есть при количестве больше 0. С расценкой формула `piece_rate.rate * quantity` даёт прежний результат (`test_piece` не изменён и проходит). Тест: `test_piece_without_quantity_needs_no_rate`, 2×2 параметризация (`None`/`"0"` × `{}`/`{S: []}`), утверждение `wages == D("0")` точное.
3. **Выпавший комментарий `# ноябрь 2026: норма 160 ч`** — ADDRESSED. `tests/test_costing.py:134` (в рабочем дереве, строка над `def test_salary_shares():`) — комментарий дословно из брифа.
4. **`Union[Decimal, None]` вместо `Decimal | None`** — ADDRESSED. `src/bulat/domain.py:42` — `quantity: Decimal | None`; импорт `Union` удалён (`domain.py:1-5` — импортов `typing` нет).
5. **`effective` на неограниченном `TypeVar`** — ADDRESSED. `src/bulat/costing.py:10-14` — `class _Dated(Protocol): valid_from: date`, `T = TypeVar("T", bound=_Dated)`. Дефект (обращение к `valid_from` на `T` без границы) устранён. Замечание по стрикт-режиму — в «New Breakage» (Minor).

Тесты: отчёт называет покрывающие тесты и показывает вывод (`13 passed` по `test_costing.py`; полный прогон `57 passed, 1 error` из-за `PermissionError` PostgreSQL в песочнице — ограничение окружения). Контроллерский перезапуск вне песочницы — 58 passed; счёт сходится: 53 + `test_missing_history_is_no_effective_rate` (1) + `test_piece_without_quantity_needs_no_rate` (4 параметризации) = 58. Тесты мной не запускались: сомнения, не закрытого этим счётом, нет.

## New Breakage in the Fix Diff

Critical/Important — нет.

- **Minor** — `src/bulat/costing.py:63` — условие `quantity <= 0`, а не «`None` или 0», как в формулировке находки 2. Отрицательное количество теперь даёт зарплату 0 и без расценки, раньше давало отрицательную сумму `rate × quantity`. Поведение безопасное (отрицательное количество — заведомо ошибка ввода, задача 9/схема должны его отсекать), но это расширение сверх пакета. Чинить не обязательно; если расширение не нужно — `quantity is None or quantity == 0`. Предложение: оставить и зафиксировать в задаче 9 правило «количество ≥ 0».
- **Minor** — `src/bulat/costing.py:10-11` — `_Dated.valid_from: date` в протоколе объявлен как изменяемый атрибут, а `PayRate`/`PieceRate`/`Coefficients` — `@dataclass(frozen=True)` (`domain.py:14,21,28`). Строгий mypy (`--strict`) отвергает такое соответствие («expected settable variable, got read-only attribute»). Форма протокола задана самой находкой 5, поэтому это не нарушение пакета. Чинить, когда в проект войдёт type-checker (сейчас его нет: `import mypy` → `ModuleNotFoundError`): `@property def valid_from(self) -> date: ...` в протоколе.
- **Minor (тест)** — `tests/test_costing.py` `test_missing_history_is_no_effective_rate`, второй случай: `qty="1"`, в пакете — `"1.2"`. Проверяемое поведение то же (количество > 0, участка нет), расхождение безвредно.

## Out-of-Scope Observations

- `tests/test_costing.py` `test_missing_history_is_no_effective_rate` и `test_piece_without_quantity_needs_no_rate` передают пустые `month_norm_hours`/`month_marked_hours` там, где ветка окладника не достигается; если ветка когда-нибудь изменится, `KeyError` из месячных словарей замаскирует тест. Непринципиально, в финальное ревью.
- Отсутствует тест на отрицательное `quantity` (см. Minor выше) — вписать в Minor 6 (прочее покрытие), отложенный в финальное ревью.

## Итог раунда

Все пять находок ADDRESSED с уликой file:line; новой поломки Critical/Important в диффе починки нет, три Minor записаны. Файлы вне пакета (`src/**` сверх трёх указанных, `docs/superpowers/specs/**`, `README.md`, `pyproject.toml`) в диффе не затронуты.

VERDICT KEEP | fixes ✅
