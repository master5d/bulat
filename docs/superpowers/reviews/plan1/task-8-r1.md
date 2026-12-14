# Ревью задачи 8 плана 1 Булата — раунд починки 1 (повторное ревью)

Проверялся дифф «снимок ревью r0 → рабочее дерево» (`review-task-8-r1.diff`) против 9 находок.

## Finding Verdicts

1. **`replace_order_sections` стирает `completed_at` и меняет `id` (Important, находка контроллера)** — ADDRESSED.
   `src/bulat/services/orders.py:112-133`: строки читаются в `existing` по `section_id` (стр. 114); удаляются только
   участки, которых нет в новом наборе (115-117); совпавшая строка правится на месте (120, 124-130), новая вставляется
   (121-123). `id` и `completed_at` не трогаются. Проверки (дубль, существование участка, даты) остались до `acting`
   в прежнем порядке (105-111). Журнал: изменённая строка получает «update» с было/стало (`journal.py:84-90`,
   `session.dirty` + `is_modified`), а не пару delete+insert. Уникальность в модели — только
   `(order_id, section_id)` (`models.py:156`), `position` не уникален, так что порядок flush (update/insert до delete)
   не создаёт конфликта. Спека («завершённый участок — факт») соблюдена. Регресс-тест
   `tests/test_services_orders.py:402-411` проверяет `id`, `norm_hours`, `completed_at`.
2. **Тест `keeps_only_new_set` не смотрит в базу (Minor 1 r0)** — ADDRESSED.
   `tests/test_services_orders.py:366-367`: запрос `OrderSection` по заказу, остаётся только `second`. Импорт
   `OrderSection` теперь используется.
3. **В `test_closed_order_is_frozen` не проверен `add_order_cost` (Minor 2 r0)** — ADDRESSED.
   `tests/test_services_orders.py:388-390`: запрос `OrderCost` (не `OrderCostLine`, ошибка раунда 2 исправлена),
   `len == 1`, `amount == D("10")`; импорт `OrderCost` на стр. 7.
4. **В тесте журнала не проверен `actor` (Minor)** — ADDRESSED.
   `tests/test_services_settings.py:428`: `journal.actor == "human:test"`, совпадает с `Actor.label()` (`journal.py:20-21`).
5. **Неиспользуемая `section` в `replace_order_sections` (Minor 3 r0)** — ADDRESSED.
   `orders.py:109` кладёт участок в словарь `sections`, `orders.py:126` берёт `planned_rate` из него; повторного
   `s.get(Section, …)` больше нет.
6. **Идентификаторы без типа / `object` (Minor 4 r0)** — ADDRESSED.
   `orders.py:4` импорт `UUID`; аннотированы `OrderSectionInput.section_id` (26), `_order` (50), `legal_entity_id`,
   `counterparty_id` (64-65), `set_order_status` (91), `replace_order_sections` (102), `complete_order_section` (136),
   `replace_cost_lines` (148), `replace_payment_stages` (162), `add_order_cost` (178); `settings.py` — `add_piece_rate`,
   `create_worker`, `add_pay_rate` (дифф, строки ~158-175 нового файла), импорт `UUID` добавлен.
7. **`raise InvalidSettings()` без `from None` (Minor 5 r0)** — ADDRESSED.
   `settings.py` в `upsert_shop`: `raise InvalidSettings() from None`.
8. **Порядок импортов `CostLine, CostKind` (Minor 6 r0)** — ADDRESSED.
   `orders.py:19`: `CostKind, CostLine, OrderStatus`.
9. **`services/__init__.py`: английский docstring и пустая строка (Minor 7 r0)** — ADDRESSED.
   `src/bulat/services/__init__.py:1`: русский docstring, одна строка, пустой строки в конце нет.

Проверка: `PYTEST_DISABLE_PLUGIN_AUTOLOAD=1 uv run --offline pytest -q -p no:cacheprovider --basetemp …` из корня → `101 passed`, rc=0
(прогон вне песочницы ревьюера, один раз, по ПРОВЕРИТЬ пакета). Не проверено: журнал «update» для переписанного участка
напрямую (выведено из чтения `journal.py`, тестом не покрыто).

## New Breakage in the Fix Diff

Critical/Important — нет.

- **Minor** — `tests/test_services_orders.py:402-411`: регресс-тест фиксирует `id` / `norm_hours` / `completed_at`, но не
  проверяет запись журнала (`entity == "order_sections"`, `action == "order.sections.replace"`, `before`/`after` с
  `norm_hours`), хотя это часть заявленного поведения п. 1. Чинить: добавить выборку `JournalEntry` по `entity_id` и
  проверку `before["norm_hours"] == "8"`, `after["norm_hours"] == "12"`. Не блокирует.
- **Minor** — `orders.py:105`: `sections = {}` без аннотации; `dict[UUID, Section]` сделало бы словарь самодокументируемым.
  Не блокирует.

## Out-of-Scope Observations

- `orders.py:148-175`: `replace_cost_lines` и `replace_payment_stages` по-прежнему делают delete+insert с новыми `id`.
  Для них нет факта, который стирается (`OrderCostLine` и `PaymentStage` — план), так что поломки нет; но на будущие
  фактические поля (например, оплата этапа) этот паттерн небезопасен — стоит учесть в задачах 11-12.
- `orders.py:43`: `_required(s, model, key)` без аннотаций, вне диффа.

## Итог раунда

Все 9 находок ADDRESSED, новой поломки Critical/Important нет; два Minor выше — по желанию контроллера. Тесты: 101 passed.

VERDICT KEEP | fixes ✅
