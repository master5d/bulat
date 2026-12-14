# План 11 — материалы заказа и раскрой: база, API, решения, демо — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** у заказа есть ведомость деталей, у цеха — правила материалов, у заказа хранится план раскроя; вариант
раскроя применяется к смете человеком или по решению, которое предложил агент; демо-цех наполняется одной командой.

**Architecture:** расчёт остаётся в `bulat.cutting` (план 10). Новый сервис `services/materials.py` хранит детали,
правила и последний план, считает отпечаток входа и применяет вариант одной строкой сметы с источником `cutting`.
Агент меняет смету только действием реестра `order.cutting.apply`; сам расчёт он получает чтением (`GET …/preview`),
ничего не записывая. Экран — план 12; здесь `web/` не меняется.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-11-18-bulat-materials-cutting-design.md` (§4.1, §4.2, §4.5, §4.6, §6, §8 «План 11»).

**Исполнение:** делегатами через драйвер SDD (слово владельца 2026-11-18); коммиты делает контроллер.

## Global Constraints

- Данные — только вымышленные (`bulat.demo.kmd_package`, фабрики `tests/factories.py`). Настоящих проектов нет.
- Вызовов модели нет; шаг агента детерминированный.
- Схема меняется одной новой миграцией `0010` поверх `0009`; прежние миграции не правятся.
- Агент меняет данные только через `POST /agent/actions/{name}`; изменяющие маршруты объявляют `human_action(...)`.
- Все записи — внутри `acting(s, actor, action=...)`; каждое действие видно в журнале.
- Длины — `int` мм; массы и деньги — `Decimal`; в JSON массы и деньги — строки.
- `bulat.cutting` не импортирует `bulat.db`, `bulat.api`, `bulat.services`.
- Имена, типы колонок, ошибки, сериализация — по образцам проекта: `uuid_col()`, `active_history=True`,
  `enum_type`, `BulatError` с `code` и HTTP-статусом, `{"error": code, "detail": ...}`.
- `web/`, `uv.lock`, `pyproject.toml`, `docs/sbom.md` не меняются.
- Проверка: `uv run --offline pytest -q` из корня.

## Review Focus

- Правка сметы (`PUT …/cost-lines`) и повторный импорт сметы при существующей строке раскроя: строка раскроя цела,
  ручные заменены; отчёты и прибыль считают обе.
- Решение агента одобрено после того, как изменили деталь или правило: смета не меняется, решение уходит в FAILED
  с кодом `cutting_plan_stale`.
- Сумма, записанная в смету по одобренному решению, не больше суммы, показанной в решении.
- Ведомость с ошибкой в одной строке: ответ 422 с номером строки, прежние детали и план в базе не тронуты.
- Заказ закрыт: загрузка ведомости, расчёт с записью и применение отвечают `order_closed`.
- Правила цеха без цен: план считается, применить вариант нельзя (`cutting_cost_incomplete`), агент не предлагает.

## Решения контроллера (общие для задач)

- **Отпечаток входа** — `sha256` от канонического JSON (`sort_keys`, без пробелов, UTF-8): детали по возрастанию
  позиции (позиция, профиль, стандарт, сталь, длина, количество, масса строкой) и `rules_to_json(rules)`.
  Отправочные марки и бюджет времени в отпечаток не входят.
- **Устаревший план** не хранится флагом: `stale = plan.fingerprint != текущий отпечаток`.
- **Правила цеха** — колонка `shop_settings.material_rules` (JSONB, по умолчанию `{}`), формат `rules_from_json`.
- **Строка раскроя в смете** — `OrderCostLine(kind=materials, source=cutting, note="Раскрой: без стыков" |
  "Раскрой: со стыками")`, одна на заказ.
- **Применить можно** только вариант без «не раскраивается» и с полной стоимостью (`cost_complete`).
- **Агент и расчёт.** Агент читает `GET /orders/{id}/cutting-plan/preview`: свежий сохранённый план возвращается как
  есть, иначе считается и возвращается без записи. В решение идут `order_id`, `variant`, `fingerprint`, `max_cost`.
  При одобрении исполнитель берёт сохранённый план с этим отпечатком или считает заново и сохраняет; если стоимость
  варианта вышла больше `max_cost` — ошибка `cutting_cost_changed`, смета не меняется.
- **Одно предложение на отпечаток.** `source_doc = "cutting_plan:{order_id}:{fingerprint}"`. Предложение считается
  сделанным, если есть решение `order.cutting.apply` с таким `source_doc` в статусе pending, approved, rejected или
  expired; FAILED не считается.

---

### Task 1: Ядро — правила в JSON, отпечаток, самодостаточный JSON плана

**Files:**
- Modify: `src/bulat/cutting/model.py`, `src/bulat/cutting/plan.py`, `src/bulat/cutting/report.py`,
  `src/bulat/cutting/__init__.py`, `src/bulat/cli.py`
- Create: `src/bulat/cutting/fingerprint.py`
- Test: `tests/test_cutting_model.py`, `tests/test_cutting_plan.py`, `tests/test_cutting_cli.py`,
  `tests/test_cutting_fingerprint.py`

**Interfaces:**
- Produces:
  - `rules_to_json(rules: Rules) -> dict` — обратная к `rules_from_json`: `rules_from_json(rules_to_json(r)) == r`.
  - `input_fingerprint(parts: Sequence[PartLine], rules: Rules) -> str` — 64 шестнадцатеричных знака.
  - `plan_to_json(plan: CuttingPlan, rules: Rules) -> dict` и `render_report(plan: CuttingPlan, rules: Rules) -> str`
    — `rules` обязателен.
  - `FlatEstimate.cost_complete: bool`; в JSON `flat.cost_complete`.
  - `plan_to_json` → ключи верхнего уровня: `summary`, `variants` (список из двух, у каждого `key`:
    `"no_splice"` | `"splice"`, `cost`, `cost_complete`, `uncuttable`, `bars`, `purchased_kg`, `waste_kg`,
    `waste_pct`, `splices`, `groups`), `flat`, `recommended`, `recommended_by`. Существующие ключи не переименовывать.

- [ ] **Step 1: Тесты.** `test_rules_roundtrip` (демо-правила и `Rules()`); `test_fingerprint_stable_and_sensitive`
  (тот же вход в другом порядке строк — тот же отпечаток; смена длины, количества, стали, цены, реза — другой; смена
  отправочных марок — тот же); `test_flat_cost_complete_false_on_partial_prices`;
  `test_plan_json_requires_rules` (остаток хлыста в JSON равен `remnant_mm` по демо-правилам, рез 3 мм);
  отчёт при неполных ценах несёт «цены заданы не для всех профилей» и в разделе плоской оценки.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; все вызовы `plan_to_json`/`render_report` в коде и тестах передают `rules`.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_cutting_model.py tests/test_cutting_plan.py tests/test_cutting_cli.py tests/test_cutting_fingerprint.py` — зелёные.

### Task 2: База — детали, план раскроя, правила цеха, источник строки сметы

**Files:**
- Modify: `src/bulat/domain.py`, `src/bulat/db/models.py`
- Create: `migrations/versions/0010_order_materials.py`
- Test: `tests/test_migrations.py`, `tests/test_materials_models.py`

**Interfaces:**
- Produces:
  - `domain.CostSource(StrEnum)`: `MANUAL = "manual"`, `CUTTING = "cutting"`.
  - `OrderCostLine.source: CostSource`, NOT NULL, `server_default="manual"`.
  - `ShopSettings.material_rules: Any` — JSONB, NOT NULL, `server_default='{}'`.
  - `OrderPart` (`order_parts`): `id`, `order_id` FK `orders.id` ON DELETE CASCADE, `position: int`,
    `profile: str(128)`, `standard: str(128)`, `steel: str(64)`, `length_mm: int`, `quantity: int`,
    `weight_kg: Numeric(10,3)`, `marks: JSONB` (список `[марка, количество]`). Уникальность `(order_id, position)`;
    проверки `length_mm > 0`, `quantity > 0`, `weight_kg >= 0`.
  - `OrderCuttingPlan` (`order_cutting_plans`): `order_id` — первичный ключ и FK ON DELETE CASCADE,
    `fingerprint: str(64)`, `computed_at: datetime`, `data: JSONB`, `applied_variant: str(16) | None`,
    `applied_fingerprint: str(64) | None`, `applied_at: datetime | None`, `applied_amount: Numeric(14,2) | None`.
    Проверка: четыре поля `applied_*` заданы вместе или все пусты; `applied_variant` — `no_splice` или `splice`.
- Миграция `revision = "0010"`, `down_revision = "0009"`; существующие строки сметы получают `manual`;
  `downgrade` снимает всё добавленное.

- [ ] **Step 1: Тесты.** Миграция вверх и вниз на базе с существующей строкой сметы (`source == "manual"` после
  подъёма); вставка детали с длиной 0 — отказ базы; вторая деталь с той же позицией заказа — отказ; удаление заказа
  уносит детали и план; `applied_variant` без `applied_at` — отказ.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** модели и миграция по образцу `0008_external_links.py`.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_migrations.py tests/test_materials_models.py` — зелёные.

### Task 3: Ведомость деталей заказа и правила материалов цеха

**Files:**
- Create: `src/bulat/services/materials.py`, `src/bulat/api/routers/materials.py`
- Modify: `src/bulat/errors.py`, `src/bulat/autonomy/registry.py`, `src/bulat/api/app.py`,
  `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`, `src/bulat/api/routers/settings.py`
- Test: `tests/test_materials_parts.py`, `tests/test_material_rules.py`

**Interfaces:**
- Consumes: `parse_parts_table(data, filename)`, `PartsImportError`, `rules_from_json`, `rules_to_json`, `summarize`.
- Produces (сервис):
  - `replace_order_parts(s, actor, order_id: UUID, parts: list[PartLine]) -> int` — действие `order.parts.replace`;
    заменяет ведомость целиком; закрытый заказ — `OrderClosed`; пустой список — `EmptyParts` (`parts_empty`, 422).
  - `order_parts(s, order_id) -> list[PartLine]` — по возрастанию позиции.
  - `material_rules(s) -> Rules`; `set_material_rules(s, actor, data: dict) -> Rules` — действие
    `shop.material_rules`; негодные правила — `MaterialRulesInvalid` (`material_rules_invalid`, 422); в базу идёт
    `rules_to_json(...)` разобранных правил.
- Produces (API, префикс `/api/v1`):
  - `POST /orders/{order_id}/parts-import` — файл `.xlsx`, предел 5 МБ (`FileTooLarge`), `human_action("order.parts.replace")`;
    ответ `{"parts": n}`; ошибка строк — 422 `parts_import_error`, `detail.rows = [{"row", "code"}]`.
  - `GET /orders/{order_id}/parts` — чтение офисом; список деталей (масса строкой, `marks`).
  - `GET /templates/parts.xlsx` — шаблон: шапка «Ведомости деталей» демо-пакета и одна строка-пример, на открытом
    роутере шаблонов рядом с `estimate.xlsx`.
  - `GET /settings/material-rules` (офис), `PUT /settings/material-rules` (`human_action("shop.material_rules")`) —
    тело и ответ в формате `rules_from_json`.
- Реестр: `_spec("order.parts.replace", "Ведомость деталей заказа", OFFICE)`,
  `_spec("shop.material_rules", "Правила материалов цеха", OWNER)`.

- [ ] **Step 1: Тесты.** Загрузка демо-ведомости — 17 деталей, чтение совпадает с `part_rows()`; повторная
  загрузка заменяет; файл с ошибкой в строке — 422 с номером строки, прежние детали целы; файл больше 5 МБ — 413;
  закрытый заказ — `order_closed`; сотрудник офиса правила читает, менять не может (`role_forbidden`); негодные
  правила (отрицательный рез, неизвестное поле) — 422, в базе прежние; правила по умолчанию у нового цеха —
  `Rules()`; в журнале есть записи обоих действий; шаблон открывается `parse_parts_table` без ошибок.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_materials_parts.py tests/test_material_rules.py` — зелёные.

### Task 4: Строка раскроя переживает правку и импорт сметы

**Files:**
- Modify: `src/bulat/services/orders.py`, `src/bulat/api/routers/orders.py`, `src/bulat/api/serialize.py`
- Test: `tests/test_cost_line_source.py`

**Interfaces:**
- Consumes: `OrderCostLine.source`, `CostSource`.
- Produces: `replace_cost_lines(s, actor, order_id, lines)` удаляет и вставляет только строки `manual`; строки
  `cutting` не трогает. `GET /orders/{order_id}/cost-lines` отдаёт у каждой строки `source` и `note`.
  `PUT …/cost-lines` и импорт сметы создают только `manual`; поле `source` во входе не принимается.

- [ ] **Step 1: Тесты.** Заказ со строкой `cutting` (вставлена напрямую в базу) и двумя ручными: `PUT` с одной
  новой — в базе строка раскроя и одна ручная; импорт сметы — строка раскроя цела; `PUT` с пустым списком — осталась
  только строка раскроя; отчёт затрат заказа (`services/reports.py`) суммирует обе; вход с `source` — 422.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_cost_line_source.py tests/test_estimate_import.py` — зелёные.

### Task 5: План раскроя заказа и применение варианта

**Files:**
- Modify: `src/bulat/services/materials.py`, `src/bulat/api/routers/materials.py`, `src/bulat/errors.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/autonomy/executors.py`, `src/bulat/api/schemas.py`
- Test: `tests/test_cutting_plan_api.py`, `tests/test_cutting_apply.py`

**Interfaces:**
- Consumes: `plan_cutting`, `plan_to_json`, `input_fingerprint`, `order_parts`, `material_rules`, `OrderCuttingPlan`.
- Produces (сервис):
  - `cutting_budget() -> float` — `BULAT_CUTTING_BUDGET_SECONDS`, по умолчанию 20; негодное значение — 20.
  - `compute_cutting_plan(s, actor, order_id, *, budget_seconds: float | None = None) -> OrderCuttingPlan` —
    действие `order.cutting.compute`; считает и сохраняет (поля `applied_*` прежней строки сохраняются); нет деталей
    — `OrderHasNoParts` (`order_has_no_parts`, 409); закрытый заказ — `OrderClosed`.
  - `preview_cutting_plan(s, order_id) -> dict` — `{"fingerprint", "data", "stored": bool}`; свежий сохранённый
    план возвращается без расчёта; иначе расчёт без записи.
  - `cutting_state(s, order_id) -> dict`:
    `{"parts": int, "fingerprint": str | None, "summary": [...], "plan": None | {"fingerprint", "computed_at",
    "stale": bool, "data": {...}}, "applied": None | {"variant", "fingerprint", "at", "amount"},
    "manual_materials": bool, "proposed": bool}`. `manual_materials` — есть ручная строка сметы вида `materials`.
  - `apply_cutting_variant(s, actor, order_id, *, variant: str, fingerprint: str, max_cost: Decimal | None = None,
    compute_if_missing: bool = False) -> dict` — действие `order.cutting.apply`. Ответ:
    `{"amount": str, "variant": str, "fingerprint": str, "manual_materials": bool}`.
    Ошибки (все 409): `cutting_plan_stale` — `fingerprint` не равен текущему отпечатку входа;
    `cutting_plan_missing` — сохранённого плана с этим отпечатком нет и `compute_if_missing` ложно;
    `cutting_variant_uncuttable`; `cutting_cost_incomplete`; `cutting_cost_changed` — стоимость больше `max_cost`.
    Неизвестный `variant` — 422. Действие: строки `source=cutting` заказа удаляются, вставляется одна (см. «Решения
    контроллера»), поля `applied_*` плана заполняются.
- Produces (API):
  - `POST /orders/{order_id}/cutting-plan` — `human_action("order.cutting.compute")`; ответ — `cutting_state`.
  - `GET /orders/{order_id}/cutting-plan` — офис и агент; ответ — `cutting_state`.
  - `GET /orders/{order_id}/cutting-plan/preview` — офис и агент.
  - `POST /orders/{order_id}/cutting-plan/apply` — тело `{"variant", "fingerprint"}`,
    `human_action("order.cutting.apply")`; ответ — ответ сервиса.
- Реестр: `_spec("order.cutting.compute", "Расчёт раскроя заказа", OFFICE)`,
  `_spec("order.cutting.apply", "Применение варианта раскроя", OFFICE, risk="medium", agent=True)`.
  `AGENT_READABLE` += `/orders/{order_id}/cutting-plan`, `/orders/{order_id}/cutting-plan/preview`.
- Исполнитель `EXECUTORS["order.cutting.apply"]`: модель полезной нагрузки `{order_id: UUID, variant, fingerprint,
  max_cost: Decimal}`; вызывает `apply_cutting_variant(..., compute_if_missing=True)`.

- [ ] **Step 1: Тесты** (бюджет в тестах — `BULAT_CUTTING_BUDGET_SECONDS=1` или `budget_seconds=0`):
  - расчёт на демо-ведомости с демо-правилами: план сохранён, `stale` ложно, `recommended == "splice"`;
  - правка правила или повторная загрузка изменённой ведомости → `stale` истинно; применение — `cutting_plan_stale`;
    повторная загрузка той же ведомости → `stale` ложно;
  - применение: одна строка `cutting` с суммой варианта; повторное применение другого варианта заменяет её, не
    добавляет вторую; ручная строка `materials` цела и `manual_materials` истинно;
  - вариант с «не раскраивается» (правило запрещает стыки) — `cutting_variant_uncuttable`; правила без цен —
    `cutting_cost_incomplete`; без плана — `cutting_plan_missing`; закрытый заказ — `order_closed`;
  - пересчёт после применения сохраняет `applied`;
  - `preview` не пишет в базу (число строк планов и записей журнала не меняется) и для свежего плана отдаёт
    `stored: true` с теми же данными;
  - исполнитель: решение с верным отпечатком без сохранённого плана — считает, сохраняет, применяет; с отпечатком,
    устаревшим к моменту одобрения, — решение FAILED `cutting_plan_stale`, смета не изменилась; `max_cost` меньше
    стоимости — FAILED `cutting_cost_changed`;
  - `proposed` истинно при решении в pending и в rejected, ложно при FAILED;
  - журнал содержит `order.cutting.compute` и `order.cutting.apply`.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_cutting_plan_api.py tests/test_cutting_apply.py` — зелёные.

### Task 6: Шаг агента «раскрой»

**Files:**
- Create: `src/bulat/dispatcher/cutting.py`
- Modify: `src/bulat/dispatcher/runner.py`, `src/bulat/dispatcher/outcomes.py`
- Test: `tests/test_dispatcher_cutting.py`

**Interfaces:**
- Consumes: `read(ctx, path)`, `act(ctx, name, payload, reason=, source_doc=, propose=)`; маршруты задачи 5.
- Produces: шаг `cutting` в `STEP_ORDER` перед `summary`; `CUTTING_KNOWN = frozenset({"proposed", "applied",
  "already_proposed", "already_applied", "no_parts", "not_draft", "uncuttable", "no_prices", "disabled"})`.
- Порядок по заказу: статус не `draft` → `not_draft`; `parts == 0` → `no_parts`; `applied` не пусто →
  `already_applied`; `proposed` истинно → `already_proposed`; затем `preview`; рекомендации нет (`recommended` пусто)
  → `uncuttable`; у рекомендуемого варианта `cost_complete` ложно → `no_prices`; иначе `act("order.cutting.apply",
  {order_id, variant, fingerprint, max_cost}, reason, source_doc, propose=False)`.
- `reason` — одна строка: рекомендуемый вариант, по обоим вариантам хлысты, масса к закупке, отход %, стыки,
  стоимость; плоская оценка; при `manual_materials` — «в смете есть материалы, внесённые вручную, — проверьте, не
  посчитан ли металл дважды». Текст — шаблон в `dispatcher/templates.py` не обязателен; функция в модуле шага.

- [ ] **Step 1: Тесты** по образцу `tests/test_dispatcher_steps.py`: черновик с деталями и ценами на ступени 1 —
  одно решение pending, смета не изменилась, в `reason` обе стоимости; второй прогон — `already_proposed`, решений
  по-прежнему одно; решение отклонено — следующий прогон молчит; после правки правила — новое предложение; одобрение
  человеком — строка раскроя в смете; ступень 2 — `applied` сразу; ступень 0 — `disabled`; заказ в работе —
  `not_draft`, решений нет; заказ с применённым вариантом — `already_applied`; правила без цен — `no_prices`;
  запрет стыков при детали длиннее хлыста — `uncuttable`; ручная строка материалов — предупреждение в `reason`.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_dispatcher_cutting.py tests/test_dispatcher_steps.py` — зелёные.

### Task 7: Демо-команда, сквозная приёмка, документы

**Files:**
- Create: `src/bulat/demo/materials.py`, `tests/test_demo_materials.py`, `tests/test_materials_acceptance.py`
- Modify: `src/bulat/cli.py`, `README.md`, `BACKLOG.md`

**Interfaces:**
- Consumes: `build_package`, `FILES`, `ORDER`, `demo_rules`, сервисы задач 3 и 5, проверка демо-базы — как у
  `bulat demo statement` (`DemoRefused`).
- Produces: `seed_materials(s, *, budget_seconds: float | None = None) -> dict` и команда
  `bulat demo materials [--budget SECONDS]`: на демо-базе ставит демо-правила, находит или создаёт заказ-черновик
  с номером `ДЕМО-001-КМД` (юрлицо и контрагент — первые из демо-цеха), загружает ведомость демо-пакета, считает и
  сохраняет план. Печатает `order=ДЕМО-001-КМД parts=17 plan=computed`. Повторный запуск не плодит заказы. Не
  демо-база — `demo_refused`, rc 2. Вариант команда не применяет: это показывает очередь решений.

- [ ] **Step 1: Тесты.** `tests/test_demo_materials.py`: команда на демо-базе; повторный запуск; отказ вне демо.
  `tests/test_materials_acceptance.py` — шесть пунктов приёмки §8 «План 11» подряд на одном демо-заказе, через API
  и шаг агента: (1) ведомость с ошибкой в строке; (2) применение при ручной строке материалов, затем `PUT` сметы и
  импорт сметы; (3) ступень 1: решение, одобрение, смета; (4) устаревший план и «не раскраивается»; (5) журнал
  содержит `order.parts.replace`, `shop.material_rules`, `order.cutting.compute`, `order.cutting.apply`,
  `decision.propose`; (6) отказ человека и заказ в работе.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4: Документы.** `README.md` — раздел «Материалы и раскрой»: маршруты, правила, команда, переменная
  бюджета, что агент только предлагает. `BACKLOG.md` — строка плана 11 без слова «готов» (его ставит контроллер
  после приёмки) и раздел «Долг плана 11».
- [ ] **Step 5:** `uv run --offline pytest -q` — зелёный, хвост в отчёт.

---

## Приёмка плана 11 (контроллер)

| П. | Чем проверяется |
|---|---|
| 1 | `tests/test_materials_parts.py`, п. 1 `tests/test_materials_acceptance.py` |
| 2 | `tests/test_cost_line_source.py`, `tests/test_cutting_apply.py`, п. 2 сквозного теста |
| 3 | `tests/test_dispatcher_cutting.py`, п. 3 сквозного теста |
| 4 | `tests/test_cutting_plan_api.py`, п. 4 сквозного теста |
| 5 | п. 5 сквозного теста |
| 6 | `tests/test_dispatcher_cutting.py`, п. 6 сквозного теста |

Контроллер: полный прогон `uv run pytest -q` и веб-проверки; `bulat demo materials` на локальной демо-базе и чтение
`GET …/cutting-plan` глазами; запись `docs/superpowers/reviews/plan11/acceptance.md`. Замер демо-заказа на arm64
(спека §8, п. 6 плана 10) — при выкладке на демо-ВМ, отдельным словом владельца.
