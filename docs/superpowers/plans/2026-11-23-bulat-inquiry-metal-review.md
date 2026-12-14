# План 14 — заявка: металл, проверка технологом, заказ, исходы, демо — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** у заявки есть ведомость деталей и потребность в металле с учётом раскроя в двух режимах; предрасчёт
проверяет технолог, подтверждение держится на отпечатке и снимке; подтверждённая заявка превращается в черновик
заказа или закрывается с исходом; демо-цех наполняется одной командой.

**Architecture:** расчёт остаётся в чистом `bulat.quoting` (план 13): он получает готовые числа металла и не знает
про раскрой. Сервис `services/inquiry_metal.py` хранит детали заявки и план раскроя (тот же `bulat.cutting`, что у
заказа) и собирает из них вход металла. Сервис `services/inquiry_review.py` ведёт переходы статуса, снимок, создание
заказа и исходы. Экран — план 15; здесь в `web/` меняется только словарь текстов ошибок.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-11-23-bulat-estimate-design.md` (§5.1, §5.2 «масса из ведомости», §5.4–5.8,
§5.10, §7 «План 14»). Долг плана 13 — `BACKLOG.md`, раздел «Долг плана 13».

**Исполнение:** делегатами через драйвер SDD; коммиты делает контроллер.

## Global Constraints

- Данные — только вымышленные: изделия, классы, операции, клиенты и все цифры придуманы; ИНН демо начинаются с 00.
- Значения по умолчанию в коде нейтральные: наценка на металл `0`, режим металла `shop`, вариант раскроя `no_splice`.
- Вызовов модели нет.
- Схема меняется одной новой миграцией `0012` поверх `0011`; прежние миграции не правятся.
- Агент меняет данные только через `POST /agent/actions/{name}`; изменяющие маршруты объявляют `human_action(...)`.
- Все записи — внутри `acting(s, actor, action=...)`; каждое действие видно в журнале.
- Деньги и массы — `Decimal`; в JSON — строки; десятичные поля входа не принимают JSON `float` (тип `QuoteDecimal`).
- `bulat.quoting` не импортирует `bulat.db`, `bulat.api`, `bulat.services`, `bulat.cutting`.
- `bulat.cutting` не меняется.
- Новая таблица или колонка с числом запрещает `NaN` в CHECK, как колонки плана 13.
- У каждого нового кода ошибки сервера есть русский текст в `web/src/i18n/ru.ts` (ключ `errors.<код>`): заслон
  `web/src/test/gates/errors-gate.test.ts` читает коды из `src/bulat`. Остальной `web/` не меняется.
- `uv.lock`, `pyproject.toml`, `docs/sbom.md` не меняются.
- Обратной совместимости с заявками плана 13 не нужно: продукт не выпущен, сохранённых заявок вне тестов нет.
- Проверка задачи: её тесты и быстрый набор драйвера; полный `uv run --offline pytest -q` и проверки веба делает
  контроллер.

## Review Focus

- Правка любого входа расчёта после подтверждения (позиции, детали, правила материалов, режим металла, наценка,
  пересчёт плана раскроя) снимает подтверждение или помечает заявку «справочник изменился»; создать заказ из
  неподтверждённой заявки нельзя ни человеку, ни агенту.
- Автор последней правки расчёта не может подтвердить; владелец может. Правка технологом после отправки на проверку
  делает автором его.
- Агент не подтверждает и не создаёт заказ ни на какой ступени, в том числе при подложенном входе.
- План раскроя заявки устарел (изменились детали или правила): металл не выдаётся за посчитанный, расчёт назван
  неполным, отправить на проверку нельзя.
- Стоимость стыков стоит в работе, а не в металле, при обоих режимах; при металле заказчика строка металла равна
  нулю, а потребность посчитана.
- Создание заказа — одна транзакция: при отказе на любом шаге (повтор номера, цена вне вилки, неплательщик НДС с
  ненулевой ставкой) нет ни заказа, ни деталей, ни строк сметы, заявка без исхода.
- Заявка с исходом не меняется никаким действием.

## Решения контроллера (общие для задач)

- **Одна проверка — одно место (долг плана 13).** Шапку и коэффициенты заявки проверяет ядро
  (`bulat.quoting.model`); схемы HTTP задают только типы и не дублируют правила; сервис вызывает ядро. Все отказы по
  содержимому заявки — `inquiry_invalid` с `position`, `line`, `field`, `reason`.
- **Роль `technologist`.** Может всё, что `staff`, и сверх того подтверждать и возвращать предрасчёт. В реестре:
  `OFFICE = {OWNER, STAFF, TECHNOLOGIST}`, новый набор `REVIEWERS = {OWNER, TECHNOLOGIST}`. Мастер заявок не видит.
- **Детали заявки** — таблица `inquiry_parts` той же формы, что `order_parts`; заменяются целиком загрузкой таблицы
  `.xlsx` (тот же разбор `parse_parts_table`).
- **План раскроя заявки** — таблица `inquiry_cutting_plans` (ключ — заявка): `fingerprint`, `computed_at`, `data`.
  Считается явным действием, а не при чтении. План свежий, если `fingerprint == input_fingerprint(детали, правила
  материалов)`.
- **Масса позиции из ведомости.** У позиции по тоннажу `mass_source = "parts"` и список `marks` отправочных марок.
  Масса = Σ по деталям `weight_kg × количество в марке` для выбранных марок, в тоннах, округление до 0,001. Сервис
  считает массу и передаёт её в ядро; происхождение строки — `reference`. Марка в двух позициях — отказ
  `inquiry_invalid`, `reason = "mark_reused"`; неизвестная марка — `reason = "unknown_mark"`. Марки, не вошедшие ни
  в одну позицию, возвращаются в состоянии заявки списком `unassigned_marks` с массой.
- **Металл в расчёте.** Ядро получает `MetalInput` и выдаёт раздел `metal` и строку работы `splices`:
  - стоимость закупки = стоимость варианта раскроя − стыки × цена стыка (из плана и правил);
  - `shop`: металл = `q2(закупка × (1 + наценка))`, происхождение `reference`;
  - `customer`: металл = 0;
  - стыки = `q2(число стыков × цена стыка)`, строка работы с меткой `splices`, происхождение `reference`,
    коэффициенты действуют; при нуле стыков строки нет;
  - металл позиций по операциям: у позиции `material_mode` (`none` | `shop` | `customer`) и `material_amount`;
    при `shop` — строка металла суммой, происхождение `manual`; коэффициенты не действуют;
  - итог = работа + металл + прочие строки.
- **Неполный металл.** Деталей нет — раздел `metal` пуст, это не ошибка. Детали есть, а плана нет или он устарел —
  `missing = "metal_not_computed"`. В выбранном варианте есть «не раскраивается» — `"metal_uncuttable"`. Нет цены
  у группы или листа при режиме `shop` — `"no_metal_price"`. В каждом случае `quote.complete = False`.
- **Отпечаток** дополняется: режим и вариант металла, наценка, отпечаток плана раскроя (или `null`), марки позиций,
  материал позиций по операциям.
- **Автор последней правки** — колонка `last_edited_by` (метка актора `kind:name`), пишется при `inquiry.update`,
  замене деталей и смене настроек металла заявки. Пересчёт плана раскроя автора не меняет.
- **Статусы и переходы.** `draft → review` (отправить), `review → confirmed` (подтвердить), `review → draft`
  (вернуть с замечанием), `confirmed → draft` (переоткрыть). Правка в `review` разрешена ролям `OFFICE`, оставляет
  статус `review` и меняет `last_edited_by`. Правка в `confirmed` запрещена: сначала «переоткрыть».
- **Снимок.** При подтверждении сохраняются `confirmed_fingerprint`, `confirmed_by`, `confirmed_at` и `snapshot` —
  полный ответ состояния заявки на этот момент. Подтверждённая заявка и заявка с исходом отдают расчёт из снимка;
  поле `references_changed = (текущий отпечаток != confirmed_fingerprint)`.
- **Исход** — `outcome` (`order` | `client_declined` | `shop_declined`), `outcome_reason`, `outcome_at`, `order_id`.
  Отказ записывается из любого статуса; заказ — только из `confirmed`. После исхода заявка неизменна.
- **Создание заказа.** Вход: номер заказа, контрагент, юрлицо, ставка НДС, цена без НДС. Цена обязана лежать в
  `[total_min, total_max]` снимка. Создаются: заказ-черновик (`create_order`, масса — сумма масс позиций по тоннажу),
  копия деталей (`replace_order_parts`, если детали есть), прочие строки заявки — строками сметы с теми же видами и
  суммами. Строка металла и план раскроя не переносятся. Нормо-часы по участкам не заполняются.
- **НДС** в расчёте заявки не считается: ставка называется при создании заказа. Отступление от §5.5 дизайна, запись
  в долг плана.
- **«Металл заказчика» в заказе.** У заказа нет поля заметки; режим металла виден по ссылке заказа на заявку
  (`GET /orders/{id}` отдаёт `inquiry_id` и `inquiry_metal_mode`, если заказ создан из заявки).

---

### Task 1: Одна проверка — одно место

**Files:**
- Modify: `src/bulat/quoting/model.py`, `src/bulat/quoting/calc.py`, `src/bulat/quoting/fingerprint.py`,
  `src/bulat/quoting/__init__.py`, `src/bulat/services/inquiries.py`, `src/bulat/services/decisions.py`,
  `src/bulat/autonomy/executors.py`, `src/bulat/api/schemas.py`
- Test: `tests/test_quoting_model.py`, `tests/test_quoting_calc.py`, `tests/test_inquiries.py`,
  `tests/test_inquiry_agent.py`, `tests/test_inquiry_acceptance.py`

**Interfaces:**
- Produces (`bulat.quoting.model`):
  - `@dataclass(frozen=True) InquiryHeader(number: str, client_name: str, title: str, note: str | None)`
  - `header_from_values(number: object, client_name: object, title: object, note: object) -> InquiryHeader` —
    обрезка, непустота, длина, управляющие символы; отказ — `InquiryInvalid`.
  - `factor_from_value(value: object, field: str) -> Decimal` — `> 0`, `<= 99.9999`, кратно `0.0001`.
  - публичные имена вместо приватных, которые сейчас импортируют `calc.py` и `fingerprint.py`.
- Produces (`bulat.services.inquiries`): `parse_inquiry_update(s, data: InquiryUpdate) -> tuple[InquiryHeader,
  InquiryInput]` — единственное место, где вход правки разбирается и просчитывается; его вызывают `update_inquiry`,
  проверка перед предложением агента и исполнитель.
- Меняется: из схем `InquiryCreateInput` и `InquiryUpdate` уходят `max_length`, `gt`, `max_digits`,
  `decimal_places` и валидаторы содержания — остаются типы и `QuoteDecimal`; из ядра расчёта уходит своя проверка
  коэффициентов; из `services/decisions.py` уходит `isinstance(payload, InquiryUpdatePayload)` — предметную проверку
  перед предложением выполняет необязательный метод исполнителя `Executor.precheck(s, payload)`.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_quoting_model.py`: `header_from_values` и `factor_from_value` — границы, обрезка, каждый отказ с
    именем поля и `reason`; `factor_from_value` отклоняет `float`.
  - `tests/test_inquiries.py`: `test_one_error_shape` — параметризован по негодным шапке, коэффициенту и позиции:
    ответ `PUT` всегда `{"error": "inquiry_invalid", "detail": {"position", "line", "field", "reason"}}` с
    одинаковым набором ключей.
  - `tests/test_inquiry_agent.py`: тот же вход даёт тот же ответ человеку и агенту на ступенях 1 и 2 — для шапки и
    для коэффициента (сейчас проверено только для позиций).
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_quoting_model.py tests/test_inquiries.py tests/test_inquiry_agent.py` — FAIL.
- [ ] **Step 3: Implement.** Поведение для годного входа не меняется; коды причин отказов сводятся к одному набору.
- [ ] **Step 4: Run** все пять файлов блока Test и `tests/test_never.py`, `tests/test_decisions.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 2: База — роль, детали, план раскроя, проверка, исход

**Files:**
- Modify: `src/bulat/db/models.py`, `src/bulat/domain.py`, `src/bulat/autonomy/registry.py`
- Create: `migrations/versions/0012_inquiry_review.py`
- Test: `tests/test_inquiry_review_models.py`, `tests/test_migrations.py`, `tests/test_registry.py`,
  `tests/test_read_roles.py`

**Interfaces:**
- Produces:
  - `UserRole.TECHNOLOGIST = "technologist"`; `registry.OFFICE` включает его; `registry.REVIEWERS =
    frozenset({OWNER, TECHNOLOGIST})`. Ограничение «у мастера есть участок» не меняется.
  - `domain.MetalMode(StrEnum)`: `SHOP`, `CUSTOMER`; `domain.InquiryOutcome(StrEnum)`: `ORDER`, `CLIENT_DECLINED`,
    `SHOP_DECLINED`.
  - `InquiryPart` (`inquiry_parts`) — колонки и ограничения как у `OrderPart`, внешний ключ `inquiry_id` с
    `ondelete="CASCADE"`, уникально `(inquiry_id, position)`.
  - `InquiryCuttingPlan` (`inquiry_cutting_plans`): `inquiry_id` (ключ, `CASCADE`), `fingerprint String(64)`,
    `computed_at`, `data JSONB`.
  - `Inquiry` — новые колонки: `metal_mode` (по умолчанию `shop`), `metal_variant String(16)` (по умолчанию
    `no_splice`, CHECK на `no_splice` | `splice`), `last_edited_by String(128) null`, `submitted_by`, `submitted_at`,
    `review_note Text null`, `confirmed_by`, `confirmed_at`, `confirmed_fingerprint String(64) null`,
    `snapshot JSONB null`, `outcome` (null), `outcome_reason Text null`, `outcome_at`, `order_id FK orders null`.
    CHECK: поля подтверждения заполнены все или ни одно; `outcome = 'order'` тогда и только тогда, когда `order_id`
    не null; `outcome_at` заполнен вместе с `outcome`.
  - `ShopSettings.metal_markup Numeric(6, 4)`, `server_default="0"`, CHECK `>= 0` и не `NaN`.

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiry_review_models.py`: вставка и чтение новых моделей;
  каждое ограничение даёт `IntegrityError` (повтор позиции детали, `metal_variant` вне набора, подтверждение
  заполнено частично, `outcome='order'` без `order_id`, `order_id` без `outcome`, `metal_markup < 0`, `NaN`);
  серверные значения по умолчанию проверены сырым SQL; удаление заявки удаляет её детали и план. Миграция:
  `upgrade` с `0011` и `downgrade` обратно; существующий пользователь с ролью `staff` после `upgrade` цел.
  `tests/test_registry.py`, `tests/test_read_roles.py`: технолог проходит туда же, куда офис.
- [ ] **Step 2: Run** файлы блока Test — FAIL.
- [ ] **Step 3: Implement** модели, перечни и миграцию `0012` (`down_revision = "0011"`). Если роль пользователя
  ограничена CHECK в базе — миграция его обновляет.
- [ ] **Step 4: Run** те же файлы и `tests/test_auth_api.py`, `tests/test_journal_completeness.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 3: Металл в расчёте

**Files:**
- Modify: `src/bulat/quoting/model.py`, `src/bulat/quoting/calc.py`, `src/bulat/quoting/fingerprint.py`,
  `src/bulat/quoting/__init__.py`
- Test: `tests/test_quoting_model.py`, `tests/test_quoting_calc.py`, `tests/test_quoting_fingerprint.py`

**Interfaces:**
- Produces:
  - `TonnagePosition` получает `marks: tuple[str, ...]`; `mass_source` — `"manual"` или `"parts"`. При `"parts"`
    список марок непуст, без повторов, `mass_t` во входе отсутствует или `null` (массу подставляет сервис через
    `dataclasses.replace`); при `"manual"` список марок пуст.
  - `OperationsPosition` получает `material_mode: str` (`"none"` | `"shop"` | `"customer"`) и
    `material_amount: Decimal` (`>= 0`, не больше `999999999.99`; не ноль только при `"shop"`).
  - `@dataclass(frozen=True) MetalInput(mode: MetalMode, variant: str, markup: Decimal, purchase: Decimal | None,
    splices: int, splice_price: Decimal, missing: str | None, plan_fingerprint: str | None)`.
  - `InquiryInput` получает `metal: MetalInput | None` (`None` — у заявки нет деталей).
  - `Quote` получает `metal: tuple[QuoteLine, ...]`, `metal_total: Decimal`; `total_* = work_* + metal_total +
    прочие`. Метки строк: `splices` (в работе), `metal_parts`, `metal_position`.
- Формулы — «Решения контроллера», пункты «Металл в расчёте» и «Неполный металл». `markup` проверяется: `>= 0`,
  `<= 99.9999`.

- [ ] **Step 1: Write the failing tests.** Вымышленные числа: закупка `100000.00`, наценка `0.05`, стыков `4`, цена
  стыка `1500.00`, коэффициент `1.05`.
  - `test_metal_shop`: металл `105000.00`, `origin == reference`, `factored is False`; строка `splices` в работе
    `6000.00` → `6300.00`.
  - `test_metal_customer`: металл `0.00`; строка `splices` та же; итог меньше на `105000.00`.
  - `test_no_splices_no_line`: `splices = 0` — строки `splices` нет.
  - `test_metal_missing` — параметризован по трём причинам: `complete is False`, раздел `metal` несёт `missing`,
    сумма металла `0.00`.
  - `test_customer_ignores_missing_price`: режим `customer`, `purchase is None`, `missing is None` — расчёт полный.
  - `test_position_material`: позиция по операциям с `material_mode = "shop"`, `material_amount = "2500.00"` —
    строка `metal_position` `2500.00`, `origin == manual`, коэффициент не действует; при `"customer"` и `"none"`
    строки нет.
  - `test_provenance_with_metal`: сводка происхождения сходится с итогом на обеих границах.
  - Разбор: `mass_source = "parts"` без марок, с повтором марки, с `mass_t`; `"manual"` с марками;
    `material_amount > 0` при `"none"` — `InquiryInvalid`.
  - Отпечаток меняется при смене режима, варианта, наценки, `plan_fingerprint`, марок, материала позиции.
- [ ] **Step 2: Run** файлы блока Test — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** те же файлы и `tests/test_inquiries.py`, `tests/test_inquiry_acceptance.py` — PASS (прежние
  заявки без металла считаются как раньше).
- [ ] **Step 5: Commit** (контроллер).

### Task 4: Детали заявки, план раскроя, потребность

**Files:**
- Create: `src/bulat/services/inquiry_metal.py`, `src/bulat/api/routers/inquiry_metal.py`
- Modify: `src/bulat/services/inquiries.py`, `src/bulat/services/quote_refs.py`, `src/bulat/api/app.py`,
  `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`, `src/bulat/api/routers/settings.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/autonomy/executors.py`, `src/bulat/mcp/server.py`,
  `src/bulat/errors.py`, `web/src/i18n/ru.ts`
- Test: `tests/test_inquiry_metal.py`, `tests/test_inquiries.py`, `tests/test_registry.py`,
  `tests/test_read_roles.py`, `tests/test_journal_completeness.py`, `tests/test_mcp.py`, `tests/test_never.py`

**Interfaces:**
- Consumes: `bulat.cutting` (`plan_cutting`, `plan_to_json`, `input_fingerprint`), `services.materials.material_rules`,
  `imports.parts_table.parse_parts_table`, `MetalInput` (Task 3).
- Produces (`bulat.services.inquiry_metal`):
  - `replace_inquiry_parts(s, actor, inquiry_id, parts: list[PartLine]) -> int`
  - `inquiry_parts(s, inquiry_id) -> list[PartLine]`
  - `set_inquiry_metal(s, actor, inquiry_id, *, mode: MetalMode, variant: str) -> Inquiry`
  - `compute_inquiry_cutting(s, actor, inquiry_id, *, budget_seconds: float | None = None) -> InquiryCuttingPlan`
  - `metal_input(s, inquiry) -> MetalInput | None` — собирает вход ядра из сохранённого плана и правил.
  - `inquiry_metal_state(s, inquiry_id) -> dict` — `{"mode", "variant", "markup", "parts": число, "plan": {"stale":
    bool, "computed_at", "variants": [...]} | None, "need": [...], "unassigned_marks": [...]}`; `need` — строки
    потребности выбранного варианта: вид, профиль, стандарт, марка стали, хлысты по длинам, масса к закупке;
    отдельной строкой лист с названной надбавкой.
  - `metal_need_xlsx(s, inquiry_id) -> bytes` — ведомость потребности; в шапке листа названо, что расчёт с учётом
    раскроя, какой вариант и какая надбавка на лист.
  - `set_metal_markup(s, actor, value: Decimal) -> ShopSettings`
- Меняется `services/inquiries.py`: состояние и список считают расчёт с `metal_input`; масса позиций
  `mass_source = "parts"` подставляется из деталей; в состоянии — `metal` и `unassigned_marks`; `update_inquiry`
  пишет `last_edited_by`.
- Действия реестра: `inquiry.parts.replace` «Ведомость деталей заявки» (`OFFICE`), `inquiry.metal.set` «Режим
  металла заявки» (`OFFICE`, агент), `inquiry.metal.compute` «Расчёт раскроя заявки» (`OFFICE`, агент),
  `shop.metal_markup` «Наценка на металл» (`OWNER`).
- Маршруты: `POST /inquiries/{id}/parts-import`, `GET /inquiries/{id}/parts`, `PUT /inquiries/{id}/metal`,
  `POST /inquiries/{id}/cutting-plan`, `GET /inquiries/{id}/metal`, `GET /inquiries/{id}/metal-need.xlsx`,
  `PUT /settings/metal-markup`, `GET /settings/metal-markup`. Чтение — `reader(True, roles=OFFICE)`; выгрузка
  `.xlsx` — только человек.
- Ошибки: правка деталей или металла не в `draft`/`review` — `InquiryNotDraft`; расчёт без деталей —
  `InquiryHasNoParts` (`inquiry_has_no_parts`); заявка с исходом — `InquiryClosed` (`inquiry_closed`, 409).

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiry_metal.py` (детали — `bulat.demo.kmd_package`,
  правила — `demo_rules()`):
  - загрузка ведомости с ошибкой в строке — 422 с номером строки, прежние детали и план целы;
  - после загрузки без расчёта — в расчёте `metal_not_computed`, `complete is False`;
  - после `POST …/cutting-plan` — металл посчитан; **потребность по прокату совпадает с расчётом того же набора
    деталей в заказе** (`services.materials.compute_cutting_plan` на заказе с теми же деталями: число хлыстов по
    длинам и масса к закупке по группам равны);
  - режим `customer`: строка металла `0.00`, `need` не пуст, выгрузка `.xlsx` открывается `openpyxl` и называет
    способ расчёта и вариант;
  - смена варианта на `splice` меняет потребность, строку `splices` и отпечаток;
  - правка правила материалов после расчёта: план `stale`, расчёт `metal_not_computed`;
  - позиция `mass_source = "parts"` с двумя марками: масса равна сумме по деталям; марка в двух позициях —
    `mark_reused`; неизвестная — `unknown_mark`; `unassigned_marks` перечисляет остальные с массой;
  - стыки стоят в работе при обоих режимах (сумма строки `splices` одна и та же);
  - наценка `0.05` увеличивает металл на 5 %; наценку правит только владелец; `float` и `NaN` — 422;
  - роли: мастер — `role_forbidden` на всех маршрутах; технолог проходит как офис;
  - каждое изменяющее действие оставляет запись журнала; `last_edited_by` меняется при замене деталей и смене
    режима и не меняется при пересчёте плана;
  - агент: `inquiry.metal.compute` на ступени 1 — решение, на ступени 2 — расчёт с актором-агентом.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiry_metal.py` — FAIL.
- [ ] **Step 3: Implement.** Расчёт раскроя — с бюджетом из `services.materials.cutting_budget()`.
- [ ] **Step 4: Run** файлы блока Test — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 5: Проверка технологом и снимок

**Files:**
- Create: `src/bulat/services/inquiry_review.py`, `src/bulat/api/routers/inquiry_review.py`
- Modify: `src/bulat/services/inquiries.py`, `src/bulat/services/inquiry_metal.py`, `src/bulat/api/app.py`,
  `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`, `src/bulat/autonomy/registry.py`,
  `src/bulat/autonomy/executors.py`, `src/bulat/mcp/server.py`, `src/bulat/errors.py`, `web/src/i18n/ru.ts`
- Test: `tests/test_inquiry_review.py`, `tests/test_registry.py`, `tests/test_read_roles.py`,
  `tests/test_journal_completeness.py`, `tests/test_mcp.py`, `tests/test_never.py`

**Interfaces:**
- Produces (`bulat.services.inquiry_review`):
  - `submit_inquiry(s, actor, inquiry_id) -> Inquiry` — `draft → review`; требует `quote.complete`.
  - `confirm_inquiry(s, actor, inquiry_id, *, fingerprint: str) -> Inquiry` — `review → confirmed`; `fingerprint`
    из запроса обязан совпасть с текущим; пишет снимок.
  - `return_inquiry(s, actor, inquiry_id, *, note: str) -> Inquiry` — `review → draft`, `review_note = note`.
  - `reopen_inquiry(s, actor, inquiry_id) -> Inquiry` — `confirmed → draft`, поля подтверждения и снимок очищаются.
- Меняется `inquiry_state`: у `confirmed` и у заявки с исходом расчёт, позиции и металл берутся из `snapshot`;
  добавляются `status`, `review` (`submitted_by`, `submitted_at`, `review_note`, `confirmed_by`, `confirmed_at`,
  `last_edited_by`) и `references_changed`. Список заявок отдаёт `status`, `outcome`, `references_changed`.
- Действия реестра: `inquiry.submit` «Отправка заявки на проверку» (`OFFICE`, агент), `inquiry.confirm`
  «Подтверждение предрасчёта» (`REVIEWERS`, `risk="high"`, без агента), `inquiry.return` «Возврат предрасчёта»
  (`REVIEWERS`, без агента), `inquiry.reopen` «Переоткрытие заявки» (`OFFICE`, без агента).
- Маршруты: `POST /inquiries/{id}/submit`, `…/confirm`, `…/return`, `…/reopen`.
- Ошибки: `InquiryIncomplete` (`inquiry_incomplete`), `InquiryNotInReview` (`inquiry_not_in_review`, 409),
  `InquiryNotConfirmed` (`inquiry_not_confirmed`, 409), `InquiryFingerprintMismatch`
  (`inquiry_fingerprint_mismatch`, 409), `SelfConfirmForbidden` (`self_confirm_forbidden`, 403).
- Правило автора: `confirm_inquiry` отказывает `SelfConfirmForbidden`, если `actor.label() == last_edited_by` и
  роль актора не `owner`.

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiry_review.py`:
  - полный путь: офис правит → отправляет → технолог подтверждает → состояние `confirmed`, снимок равен состоянию
    до подтверждения, `references_changed is False`;
  - неполный расчёт (нет тарифа; металл не посчитан) — `submit` отвечает `inquiry_incomplete`;
  - технолог правит заявку в `review` и подтверждает сам — `self_confirm_forbidden`; другой технолог или владелец
    подтверждает; владелец подтверждает и собственную правку;
  - `confirm` с устаревшим `fingerprint` — `inquiry_fingerprint_mismatch`, статус `review`;
  - офис (`staff`) на `confirm` и `return` — `role_forbidden`;
  - `return` требует непустое замечание; после возврата статус `draft`, замечание в состоянии;
  - `PUT /inquiries/{id}`, замена деталей, смена металла и пересчёт плана раскроя у `confirmed` —
    `inquiry_not_draft`; после `reopen` —
    проходят, поля подтверждения пусты;
  - после подтверждения добавлен тариф с датой не позже даты заявки: заявка остаётся `confirmed`, расчёт в ответе
    прежний (из снимка), `references_changed is True`; то же при правке правила материалов и наценки;
  - агент: `inquiry.submit` на ступени 1 — решение, на ступени 2 — переход; `inquiry.confirm`, `inquiry.return`,
    `inquiry.reopen` через `POST /agent/actions/...` — отказ `action_not_for_agents` на любой ступени, в том числе
    когда текст с требованием подтвердить лежит в `note` заявки и в названии позиции;
  - каждое действие в журнале с актором.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiry_review.py` — FAIL.
- [ ] **Step 3: Implement.** Переходы — под блокировкой строки заявки (`FOR UPDATE`).
- [ ] **Step 4: Run** файлы блока Test и `tests/test_inquiry_metal.py`, `tests/test_inquiries.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 6: Заказ из заявки и исходы

**Files:**
- Modify: `src/bulat/services/inquiry_review.py`, `src/bulat/api/routers/inquiry_review.py`,
  `src/bulat/api/routers/orders.py`, `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/errors.py`, `web/src/i18n/ru.ts`
- Test: `tests/test_inquiry_order.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`,
  `tests/test_never.py`, `tests/test_api.py`

**Interfaces:**
- Consumes: `services.orders.create_order`, `services.orders.replace_order_cost_lines` (или действующее имя замены
  строк сметы — взять из кода), `services.materials.replace_order_parts`.
- Produces (`bulat.services.inquiry_review`):
  - `create_order_from_inquiry(s, actor, inquiry_id, *, number: str, counterparty_id: UUID, legal_entity_id: UUID,
    vat_rate: Decimal, price_net: Decimal) -> Order`
  - `close_inquiry(s, actor, inquiry_id, *, outcome: InquiryOutcome, reason: str) -> Inquiry` — только
    `client_declined` и `shop_declined`; причина непуста.
- Действия реестра: `inquiry.create_order` «Заказ из заявки» (`OFFICE`, `risk="high"`, `never=3`, без агента),
  `inquiry.close` «Исход заявки» (`OFFICE`, без агента).
- Маршруты: `POST /inquiries/{id}/order` (201, тело — заказ), `POST /inquiries/{id}/close`.
- `GET /orders/{id}` дополняется полями `inquiry_id` и `inquiry_metal_mode` (оба `null`, если заказ не из заявки).
- Ошибки: `PriceOutsideQuote` (`price_outside_quote`) с `detail = {"min", "max"}`; заявка не подтверждена —
  `InquiryNotConfirmed`; заявка с исходом — `InquiryClosed`.

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiry_order.py`:
  - из подтверждённой заявки с вилкой: цена внутри вилки — 201; заказ `draft` с этой ценой, массой (сумма масс
    позиций по тоннажу), ставкой НДС; детали заказа равны деталям заявки; прочие строки заявки стали строками сметы
    с теми же видами и суммами; **строки материалов и плана раскроя у заказа нет**; заявка получила исход `order` и
    `order_id`; `GET /orders/{id}` отдаёт `inquiry_id` и режим металла;
  - цена ниже `total_min` или выше `total_max` снимка — `price_outside_quote`; заказа нет;
  - заявка в `draft` и в `review` — `inquiry_not_confirmed`;
  - повтор номера заказа, неизвестный контрагент, ненулевой НДС у неплательщика — отказ, и после него нет ни
    заказа, ни деталей заказа, ни строк сметы, заявка без исхода (атомарность);
  - заявка без деталей — заказ создаётся, деталей у заказа нет;
  - повторное создание заказа из той же заявки — `inquiry_closed`;
  - `close` с `client_declined` из `draft`, `review` и `confirmed`; пустая причина — 422; `close` с `order` — 422;
  - после любого исхода: `PUT`, детали, металл, `submit`, `confirm`, `reopen`, `close`, `order` — `inquiry_closed`;
    состояние отдаёт расчёт (у подтверждённой — из снимка);
  - агент: `inquiry.create_order` и `inquiry.close` — `action_not_for_agents` на любой ступени;
    `tests/test_never.py` перечисляет `inquiry.create_order` в классе «никогда» 3;
  - мастер — `role_forbidden`; журнал несёт оба действия и `order.create`.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiry_order.py` — FAIL.
- [ ] **Step 3: Implement.** Всё создание заказа — в одной точке сохранения под блокировкой строки заявки.
- [ ] **Step 4: Run** файлы блока Test и `tests/test_inquiry_review.py`, `tests/test_services_orders.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 7: Демо-команда, сквозная приёмка, документы

**Files:**
- Create: `src/bulat/demo/inquiries.py`
- Modify: `src/bulat/cli.py`, `src/bulat/demo/seed.py`, `README.md`, `BACKLOG.md`, `web/src/i18n/ru.ts`
- Test: `tests/test_demo_inquiries.py`, `tests/test_inquiry_metal_acceptance.py`, `tests/test_demo_seed.py`

**Interfaces:**
- Consumes: сервисы задач 4–6, `bulat.demo.kmd_package`, `bulat.demo.materials` (правила материалов демо).
- Produces:
  - `bulat demo inquiries [--budget СЕКУНДЫ]` — только на демо-базе (`demo_refused` иначе, проверка как в
    `bulat demo materials`); повторный запуск не создаёт дублей и отвечает «уже наполнено».
  - `demo.inquiries.seed_inquiries(s, *, budget_seconds: float | None = None) -> dict` — справочники (не меньше
    двух типов изделий по два класса; операции обоих видов учёта), наценка, правила материалов демо, две заявки:
    1. металлоконструкции на демо-пакете КМД: позиции по тоннажу из марок ведомости, металл заказчика, план раскроя
       посчитан, статус `review`;
    2. партия деталей: позиция по операциям с наладкой, оснасткой, тиражами для сравнения и материалом цеха,
       статус `draft`.
  - `bulat demo seed` добавляет пользователя `technologist` с ролью «технолог».
- Все названия и цифры демо — вымышленные; ни одно не совпадает с примерами из переписки владельца.

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_demo_inquiries.py`: команда на пустой и на недемо-базе — `demo_refused`; после `demo seed` —
    создаёт две заявки с описанным содержимым; у обеих `complete is True`; повторный запуск ничего не добавляет;
    в данных нет ИНН без префикса `00`.
  - `tests/test_inquiry_metal_acceptance.py` — приёмка плана 14 одной историей через API на данных демо-команды:
    1. потребность по прокату заявки совпадает с расчётом того же набора деталей в заказе;
    2. при металле заказчика строка металла равна нулю, ведомость потребности выгружается и называет способ расчёта;
    3. правка после подтверждения невозможна без переоткрытия; переоткрытие снимает подтверждение; создать заказ из
       неподтверждённой заявки нельзя;
    4. автор последней правки не может подтвердить; владелец может;
    5. агент не может подтвердить и не может создать заказ на ступенях 0, 1 и 2, в том числе при подложенном входе;
    6. заказ из заявки несёт цену, массу, детали и прочие строки; строки металла и плана раскроя нет; заявка
       ссылается на заказ;
    7. стоимость стыков стоит в работе при обоих режимах металла.
- [ ] **Step 2: Run** файлы блока Test — FAIL.
- [ ] **Step 3: Implement.** `README.md` — раздел о заявках дополнить металлом, проверкой и демо-командой;
  `BACKLOG.md` — строка плана 14.
- [ ] **Step 4: Run** файлы блока Test и `tests/test_cli_serve.py`, `tests/test_demo_materials.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

---

## Приёмка плана 14 (контроллер)

1. Полный `uv run --offline pytest -q` зелёный; `npm --prefix web test -- --maxWorkers=2`, `typecheck`, `build`,
   `lint-design.ps1` зелёные.
2. Семь пунктов приёмки §7 дизайна закрыты тестом `tests/test_inquiry_metal_acceptance.py`; контроллер читает тест и
   сверяет с дизайном.
3. На стенде: `bulat demo seed`, `bulat demo inquiries`; расчёт первой заявки сверен вручную по одной группе
   проката и по стыкам; путь «отправить → подтвердить технологом → создать заказ» пройден через API под тремя
   пользователями; ведомость потребности открыта и прочитана.
4. Замер `bulat demo inquiries` по времени на ноутбуке разработки записан.
5. Проверка репозитория на имена и цифры настоящего цеха — пусто.
6. Финальное ревью ветки независимым читателем — `docs/superpowers/reviews/plan14/final-r0.md`; долг — в
   `BACKLOG.md`.
