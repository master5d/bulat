# Финальное ревью ветки `plan11-cutting-orders` (Булат, план 11)

- База / голова: `34db51b..5b02003` (52 файла, +4056 / -72)
- Проверено по диффу `.superpowers/sdd/2026-11-18-bulat-cutting-orders/review-final-bulat.diff`, спеке `docs/superpowers/specs/2026-11-18-bulat-materials-cutting-design.md`, `global-constraints.md` и исходным файлам ветки. Тесты не запускались, код не менялся.

## Spec compliance

| Требование / ограничение | Статус | Улика и комментарий |
|---|---|---|
| Миграция `0010` поверх `0009`, обратима, прежние миграции не тронуты | ✅ | `migrations/versions/0010_order_materials.py:13-96`, `src/bulat/db/models.py:73-78,194-207,526-566`, `tests/test_migrations.py:559-676`; `0001..0009` не менялись |
| Ведомость деталей: замена целиком, ошибка строки — 422 с кодом и номером строки без правки базы, закрытый заказ — `order_closed`, шаблон `.xlsx` | ✅ | `src/bulat/api/routers/materials.py:27-42,85-91`, `src/bulat/imports/parts_table.py:109-203`, `src/bulat/services/materials.py:60-95,139-170`, `tests/test_materials_parts.py:124-280` |
| Правила материалов цеха: чтение офисом, изменение только владельцем, невалидные правила не перезаписывают сохранённые | ✅ | `src/bulat/api/routers/settings.py:232-244`, `src/bulat/cutting/model.py:176-253`, `src/bulat/services/materials.py:119-136`, `tests/test_material_rules.py:32-119` |
| Отпечаток входа и устаревание плана при правке деталей или правил; применённая сумма не меняется сама | ✅ | `src/bulat/cutting/fingerprint.py:12-42`, `src/bulat/services/materials.py:232-244,320-332`, `tests/test_cutting_fingerprint.py:12-75`, `tests/test_cutting_plan_api.py:143-194`, `tests/test_cutting_apply.py:128-149` (см. Minor №1 про масштаб `Decimal`) |
| `preview` ничего не пишет в БД; `bulat.cutting` не импортирует `db`/`api`/`services` | ✅ | `src/bulat/services/materials.py:247-262`, `tests/test_cutting_plan_api.py:196-248`; импорты `src/bulat/cutting/*.py` используют только `bulat.cutting.*` и `bulat.money` |
| Длины — `int` мм; массы и деньги — `Decimal`, в JSON строками | ✅ | `src/bulat/cutting/report.py:190-262`, `src/bulat/cutting/model.py:227-253`, `src/bulat/api/serialize.py:137-156`, `src/bulat/services/materials.py:295-342,427-432` |
| Применение варианта: отказ на устаревшем плане, «не раскраивается», неполных ценах, закрытом заказе и `cost > max_cost` | ✅ | `src/bulat/services/materials.py:345-394`, `src/bulat/autonomy/executors.py:95-97,206-215`, `src/bulat/services/decisions.py:140-148`, `tests/test_cutting_apply.py:152-319` |
| Строка раскроя в смете одна и переживает `PUT …/cost-lines` и импорт сметы; ручные не трогаются; отчёты и экономика считают обе | ⚠️ | `src/bulat/services/orders.py:158-180`, `src/bulat/services/reports.py:75-78`, `src/bulat/services/materials.py:400-425`, `tests/test_cost_line_source.py:38-180` — на одном потоке работает, но нет блокировки и уникального индекса в БД (см. Important №2) |
| Агент меняет данные только через `POST /agent/actions/{name}`; изменяющие маршруты имеют `human_action(...)`; все записи через `acting(...)` | ⚠️ | `src/bulat/autonomy/registry.py:35,52-54,98-104`, `src/bulat/api/routers/materials.py:27-82`, `src/bulat/mcp/server.py:47-50`, `tests/test_journal_completeness.py:60-200`, `tests/test_registry.py:94-116`; события `order_parts`/`order_cutting_plans` не видны в `order_feed` (см. Minor №2) |
| Детерминированный шаг агента `cutting`, одно предложение на отпечаток, не трогает заказы в работе и с применённым вариантом | ⚠️ | `src/bulat/dispatcher/cutting.py:55-102`, `src/bulat/dispatcher/runner.py:15`, `src/bulat/services/materials.py:280-292`, `tests/test_dispatcher_cutting.py:61-348` — см. Important №1 (нестабильность пересчёта) и Important №3 (`source_doc`-связка) |
| Команда `bulat demo materials` работает только на демо-базе, вымышленные данные, тесты не ослаблены | ✅ | `src/bulat/demo/materials.py:27-90`, `src/bulat/cli.py:56-57,401-435`, `tests/test_demo_materials.py:29-167`, `tests/test_materials_acceptance.py:63-300` |
| Ограничение `global-constraints.md`: `web/`, `uv.lock`, `pyproject.toml`, `docs/sbom.md` не меняются | ⚠️ | `uv.lock`, `pyproject.toml`, `docs/sbom.md` не тронуты; `web/` изменён контроллером в `ddf35d9` (`web/src/orders/cost-lines-editor.tsx:28,180`, `web/src/test/fixtures/cost-lines.json:1-30`, `web/src/orders/order-form.test.tsx:168-183`, `web/src/i18n/ru.ts:755-763`) ради совместимости редактора сметы и фикстур с полем `source` и новыми кодами ошибок |

## Issues

### Critical
Критических дефектов не выявлено.

### Important

1. **Нестабильный повторный запуск CP-SAT в `apply_cutting_variant` при одобрении и на ступени 2**
   - **Где:** `src/bulat/services/materials.py:247-262,383-396`, `src/bulat/autonomy/executors.py:206-215`, `src/bulat/dispatcher/cutting.py:73-101` (частично занесено в `BACKLOG.md:314-321`).
   - **Что не так:** `GET …/cutting-plan/preview` (`preview_cutting_plan`) при отсутствии сохранённого плана считает CP-SAT без записи в БД. Затем исполнитель `_apply_cutting` вызывает `apply_cutting_variant(..., compute_if_missing=True)`, где при `plan_row is None or plan_row.fingerprint != current_fp` снова вызывается `_compute_plan_data` с ограничением по времени (`BULAT_CUTTING_BUDGET_SECONDS`).
   - **Чем грозит:** На ступени 1 под нагрузкой повторный расчёт при тех же деталях и правилах может дать стоимость выше `max_cost` из `/preview`, и одобренное человеком решение упадёт в `failed` с `cutting_cost_changed` (в `tests/test_materials_acceptance.py:64-66` и `tests/test_cutting_apply.py:46,238` это смягчено бюджетом 1–2 с). На ступени 2 шаг `cutting` в каждом прогоне без сохранённого плана запускает CP-SAT дважды подряд на один заказ (до 2×20 с) и при худшем результате второго прогона запишет ошибку позиции (`errors=1`, код возврата `1`).

2. **Отсутствует защита от гонки в `apply_cutting_variant`: возможен дубль строки `source='cutting'` в смете**
   - **Где:** `src/bulat/services/materials.py:383-425`, `src/bulat/db/models.py:194-207`, `migrations/versions/0010_order_materials.py:20-33`.
   - **Что не так:** Единственность строки раскроя в заказе обеспечивается только последовательностью `SELECT` → `DELETE` → `INSERT` в `apply_cutting_variant` (`src/bulat/services/materials.py:400-420`) без блокировки строки заказа (`with_for_update()`) и без частичного уникального индекса в БД (`UNIQUE (order_id) WHERE source = 'cutting'`, по образцу `uq_invoices_active_stage` в `src/bulat/db/models.py:345`).
   - **Чем грозит:** При двух конкурентных применениях при уже существующем `OrderCuttingPlan` (например, двойной клик или одновременное ручное применение и одобрение решения) в `READ COMMITTED` обе транзакции могут вставить по своей строке `OrderCostLine(source='cutting')`, что нарушает инвариант единственной строки и удваивает сумму материалов в `order_economics_on` (`src/bulat/services/reports.py:75-78`). Вносить частичный уникальный индекс безопаснее до слияния в `0010_order_materials.py`, чем отдельной миграцией позже.

3. **Дедупликация предложений `_has_cutting_proposal` опирается только на `Decision.source_doc`**
   - **Где:** `src/bulat/services/materials.py:280-292`, `src/bulat/mcp/server.py:68-85`, `src/bulat/services/decisions.py:35,63-75`.
   - **Что не так:** `_has_cutting_proposal` проверяет наличие решения только по `Decision.source_doc == f"cutting_plan:{order_id}:{fingerprint}"`. В то же время `AgentActionInput.source_doc` (`src/bulat/services/decisions.py:35`) и JSON-схема MCP-инструмента `act_order_cutting_apply` (`src/bulat/mcp/server.py:77`) оставляют `source_doc` необязательным полем без проверки формата на сервере.
   - **Чем грозит:** Если предложение по раскрою создано через MCP `act_order_cutting_apply` или прямой `POST /agent/actions/order.cutting.apply` без точной строки `cutting_plan:{order_id}:{fingerprint}` (в отличие от `src/bulat/dispatcher/invoices.py:24-27` и `reminders.py:19-22`, которые смотрят поля `payload`), `cutting_state` вернёт `proposed: False`, и диспетчер повторно создаст дублирующее предложение на тот же заказ и отпечаток (в том числе после отказа человека).

### Minor

1. **Масштаб `Decimal` в `input_fingerprint` не нормализован между парсером/правилами и БД**
   - **Где:** `src/bulat/cutting/fingerprint.py:23,35`, `src/bulat/cutting/model.py:234,243-244`, `src/bulat/db/models.py:536`.
   - **Что не так:** `input_fingerprint` включает `str(part.weight_kg)`, а `OrderPart.weight_kg` в БД — `Numeric(10, 3)`: из `parse_parts_table` приходит `Decimal("92.0")` / `"110.03"`, а из `order_parts` возвращается `Decimal("92.000")` / `"110.030"`. Аналогично `rules_to_json` сохраняет `str(Decimal)` без нормализации (`"90000.00"` ≠ `"90000"`).
   - **Чем грозит:** Перезапись правил с эквивалентным числом, но другим числом нулей после запятой помечает план как `stale` и порождает новое предложение агента; также не совпадают отпечатки, посчитанные по `PartLine` до и после сохранения в БД.

2. **`order_feed` не отражает события загрузки деталей и расчёта плана**
   - **Где:** `src/bulat/services/feed.py:22-23,69-82`.
   - **Что не так:** В `_ORDER_CHILDREN` не добавлены `order_parts` и `order_cutting_plans` (в `web/src/i18n/ru.ts` также нет `feed.entity.order_parts` и `feed.entity.order_cutting_plans`).
   - **Чем грозит:** Запись в `journal` при замене ведомости деталей и расчёте плана ведётся, но `GET /orders/{order_id}/feed` не показывает `order.parts.replace` и `order.cutting.compute` в ленте заказа.

3. **Переполнение колонок БД в `parts-import` не перехватывается парсером**
   - **Где:** `src/bulat/imports/parts_table.py:143-170`, `src/bulat/db/models.py:531-536`.
   - **Что не так:** `parse_parts_table` не проверяет ограничения колонок `OrderPart` (`profile`/`standard` ≤ 128, `steel` ≤ 64, 32-битный `Integer` для `length_mm`/`quantity`, масштаб 3 и предел `< 10^7` у `weight_kg`).
   - **Чем грозит:** Четвёртый знак в `weight_kg` молча округляется при записи в БД, а строка с длинным профилем/маркой или слишком большим числом падает на `s.flush()` с `DataError` (`422 invalid_request` без номера строки, хотя транзакция откатывается и база остаётся целой).

4. **Холостой запуск решателя в шаге `cutting` при `stage == 0`**
   - **Где:** `src/bulat/dispatcher/cutting.py:72-97`.
   - **Что не так:** Для каждого черновика с деталями сначала вызывается `GET /orders/{id}/cutting-plan/preview` (синхронный CP-SAT до `BULAT_CUTTING_BUDGET_SECONDS`), и только затем `act("order.cutting.apply", ...)` узнаёт, что действие выключено (`action_disabled`).
   - **Чем грозит:** При отключённом действии прогон шага `cutting` всё равно тратит бюджет решателя на каждый черновик без сохранённого плана.

5. **Усечение `cutting_reason` на 500 символах**
   - **Где:** `src/bulat/dispatcher/cutting.py:13,50-52` (отмечено в `BACKLOG.md:326-327`).
   - **Что не так:** Срез `[:REASON_LIMIT]` отрезает конец строки, где стоит `_MANUAL_MATERIALS_WARNING`.
   - **Чем грозит:** При очень больших суммах или длинном формате вывода предупреждение о возможных двойных материалах в смете может обрезаться.

## Strengths

- Чистая архитектура разделения слоёв: `bulat.cutting` полностью изолирован от `db`, `api` и `services`; бизнес-проверки сосредоточены в `src/bulat/services/materials.py` и одинаково применяются и на человеческом маршруте, и в исполнителе агента.
- Сильные инварианты в БД (`migrations/versions/0010_order_materials.py`, `src/bulat/db/models.py`): `applied_all_or_none`, `applied_variant_known`, `source_known`, положительность длин/количеств, `ON DELETE CASCADE` для деталей и планов, обратимый `downgrade` и проверка round-trip на существующих строках сметы (`tests/test_migrations.py`).
- Чёткая граница безопасности и аудита: все изменяющие маршруты закрыты `human_action(...)`, агент читает только разрешённые `AGENT_READABLE` / `READ_TOOLS`, `preview` не мутирует БД, закрытый заказ отвергается до чтения/разбора файла в `parts-import`, а все мутации идут через `acting(...)` с проверкой полноты журнала (`tests/test_journal_completeness.py`, `tests/test_read_roles.py`, `tests/test_registry.py`, `tests/test_mcp.py`).
- Выверенное сохранение ручной сметы: `replace_cost_lines` (`src/bulat/services/orders.py`) трогает только `CostSource.MANUAL`, а контроллер в `ddf35d9` своевременно закрыл уязвимость клиентской формы (`web/src/orders/cost-lines-editor.tsx:180`), чтобы редактирование сметы не дублировало строку раскроя.
- Плотная, честная тестовая база на вымышленных данных (`ДЕМО-001-КМД`, ИНН с `00`), проверяющая не только happy-path, но и все коды отказов, полноту журнала, права ролей, отпечаток входа, идемпотентность `bulat demo materials` и сквозной приёмочный сценарий в `tests/test_materials_acceptance.py`.

## Вердикт

**`changes requested`**

Рекомендуемые правки до слияния:
1. Закрыть гонку в `apply_cutting_variant` (`src/bulat/services/materials.py:400-425`): добавить блокировку строки заказа (`with_for_update()`) и частичный уникальный индекс на `(order_id) WHERE source = 'cutting'` в `src/bulat/db/models.py` и `migrations/versions/0010_order_materials.py`, пока миграция `0010` ещё не в основной ветке.
2. Починить `_has_cutting_proposal` (`src/bulat/services/materials.py:280-292`), чтобы распознавать предложения `order.cutting.apply` по `payload["order_id"]` и `payload["fingerprint"]` (а не только по необязательному `source_doc`), исключив дубли при вызовах через MCP.
3. По решению владельца (см. `BACKLOG.md:314-321`) определить судьбу повторного расчёта CP-SAT при одобрении и на ступени 2 (`cutting_cost_changed` без изменения входа) и отразить до слияния либо правкой, либо явным принятием риска в долге.
