# Ревью задачи 5 плана 1 (раунд 0)

База `9a1a32e`, голова — рабочее дерево (не закоммичено, по правилу лаборатории).

## Spec Compliance

- ✅ Spec compliant. Каждый пункт брифа сверен с диффом:
  - `domain.py:53-117` — `CostKind`, `SectionState`, `OrderSectionPlan`, `CostLine`, `Labor.total`, `SectionEconomics`, `OrderEconomics` с полями и значениями по брифу. Второго `Labor` нет (grep `^class` — по одному на имя).
  - `economics.py:19` `READINESS_FLOOR = Decimal("0.10")`.
  - `readiness` (`economics.py:24-37`): количество → `done/planned` без верхней границы; даты → `(today-start).days+1` / длина, зажато в [0, 1]; иначе `None`. Пример 19 ноября → 0,5 сходится.
  - Смета участка (`:70-80`): `norm_hours × planned_rate`, начисления и накладные через `estimate_coefficients`.
  - Факт участка — сумма `EntryCost` по `entry.section_id`, нет записей → `None` (`:81-82`).
  - Прогноз (`:85-104`): все семь значений `method` реализованы по ветвям брифа, включая `done_no_fact` и `too_early` при `progress is None`.
  - Участки вне плана — в конце, `sorted(key=str)`, смета 0, `unplanned` (`:107-109`).
  - Нетрудовые: все четыре вида (`_costs`), `costs_fact=None` без `entry_costs` и `fact_lines`, прогноз закрыт → факт, открыт → max (`:111-121`).
  - Итоги и маржа (`:123-137`), `margin_fact`/`fact_total` → `None` без факта (Review Focus п. 1), готовность <10 % и ≥100 % (п. 3).
  - Тесты: все 7 тестов брифа на месте, цифры совпадают (`worked_example`: 461200 / 664200, прогноз участка 100000/30000/50000).
- ⚠️ Cannot verify from diff: полный `uv run pytest` исполнитель не прогнал (ограничение песочницы); по данным обёртки — 65 passed, rc 0. Контроллер перепроверяет вторым запуском ПРОВЕРИТЬ.

## Strengths

- Реализация ложится на бриф ветка в ветку; весь расчёт на `Decimal`, деления на ноль нет: `progress` в знаменателе только при `>= READINESS_FLOOR`; длина интервала ≥ 1.
- Чистая функция без I/O, `frozen` dataclasses, ключевые аргументы в `order_economics` — удобно для тестов и API задачи 11.
- Граница «нет факта ≠ 0» выдержана строго (`fact_total is None`), и тест `test_estimate_only_has_no_fact` её закрепляет.
- Тесты проверяют поведение на числах, а не моки; краевые случаи плана (too_early, volume_done, closed, unplanned, readiness по времени) покрыты.

## Issues

### Critical (Must Fix)

Нет.

### Important (Should Fix)

Нет.

### Minor (Nice to Have)

1. `src/bulat/economics.py:95, 104` — `readiness(...)` вычисляется дважды для одного участка (внутри `else`-ветки и снова в конструкторе `SectionEconomics`), `done_quantity.get(...)` тоже дважды. Вынести `progress` до ветвления и использовать в обеих местах. Поведение не меняется.
2. `src/bulat/economics.py:102, 104, 108, 116, 120, 123, 124` — строки до 166 символов (7 строк >100), остальной файл и тесты переформатированы коротко. Конфигурации ruff в `pyproject.toml` нет, поэтому гейта нет, но для читаемости разбить на несколько строк.
3. `src/bulat/economics.py:115-119` — закрытый заказ без единой фактической строки (`costs_fact is None`) прогнозирует нетрудовые затраты по смете, тогда как бриф говорит «закрыт → факт по виду». Случай пограничный (закрытый заказ без факта вообще), поведение разумное, но неописанное: добавить тест или строку в документацию, чтобы решение стало осознанным.
4. `tests/test_economics.py:81-82` — при переформатировании пропал поясняющий комментарий брифа `# готовность 0,05` у `test_too_early_takes_larger_of_estimate_and_fact` (plan_drift). Вернуть: без него неочевидно, почему `0.5 / 10` даёт `too_early`.
5. `src/bulat/economics.py:112` — `costs_from_fact_lines.copy()`: копия лишняя, `_costs` и так возвращает свежий словарь. Косметика.

## Assessment

**Task quality:** Approved

**Reasoning:** Соответствует брифу построчно, ограничения Review Focus 1 и 3 соблюдены, деления на ноль нет; замечания — дублирование вызова `readiness`, длинные строки и потерянный комментарий в тесте — на приёмку не влияют.

VERDICT KEEP | spec ✅ | quality Approved
