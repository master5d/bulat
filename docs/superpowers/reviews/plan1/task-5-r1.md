# Повторное ревью задачи 5 плана 1 — раунд починки 1

## Finding Verdicts

1. **Закрытый заказ без факта прогнозирует нетрудовые по смете** — ADDRESSED.
   `src/bulat/economics.py:146-154`: при `order_closed` прогноз по виду = `costs_from_fact_lines[kind]`
   (всегда словарь, нули там, где строк нет), и от `costs_fact` не зависит. Ветка открытого заказа
   (`max(смета, факт)`) цела (`:149-152`). `costs_fact` без факта остаётся `None` (`:141-145`), поэтому
   `fact_total` (`:159-164`) и `margin_fact` (`:178`) тоже `None`. Трудовой `done_no_fact` не тронут (`:93-98`).
   Тест `tests/test_economics.py:96-107` точен: все четыре вида = 0, `costs_fact is None`, `fact_total is None`,
   `forecast_total == 234000`. Арифметика сверена: ZAG 100×400×1,8 = 72 000, SB 200×450×1,8 = 162 000.
2. **`readiness(...)` и `done_quantity.get(...)` считались дважды** — ADDRESSED.
   Один вызов `section_readiness` до ветвления (`economics.py:90-92`), используется в `progress` (`:102`) и в
   `SectionEconomics` (`:119`). Других вызовов `readiness` в `order_economics` нет.
3. **Строки до 166 символов** — ADDRESSED.
   `awk 'length>100'` по `src/bulat/economics.py` ничего не вывел. Разбивка не меняет логику (сверено по диффу).
4. **Выпавший комментарий `# готовность 0,05`** — ADDRESSED.
   `tests/test_economics.py:82`: `...sections[1]  # готовность 0,05`, дословно в конце строки `sb = econ(...)`.
5. **Лишний `.copy()`** — ADDRESSED.
   `economics.py:143`: `costs_fact = costs_from_fact_lines`. Псевдоним безопасен: словарь создаётся в `_costs`
   (`:46-50`) и после этого не мутируется; `costs_estimate` — отдельный словарь.

## New Breakage in the Fix Diff

None. Проверено:
- Ветка открытого заказа сохраняет прежнюю семантику (`costs_fact is None` → `_ZERO` в `max`).
- Закрытый заказ с фактом даёт тот же результат, что и раньше (`costs_fact` равен `costs_from_fact_lines`).
- Остальные правки диффа — только перенос строк и подъём `readiness` до ветвления.
- Новый тест не пересекается с существующими.

Прогон `uv run --offline pytest -q -p no:cacheprovider` из корня: 66 passed, как заявлено в пакете. Рабочее дерево
этим ревью не менялось.

## Out-of-Scope Observations

None.

## Итог раунда

Все пять находок ADDRESSED, новой поломки Critical/Important нет.

VERDICT KEEP | fixes ✅
