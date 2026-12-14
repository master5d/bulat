# План 13 — заявка и предрасчёт: справочники, расчёт работы, API — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** у цеха есть справочники тарифов за тонну и операций с ценой часа; заявка заводится раньше заказа, несёт
позиции двух способов расчёта, коэффициенты и прочие строки; Булат считает цену работы с вилкой и сводкой
происхождения и отдаёт её через API.

**Architecture:** расчёт — чистый модуль `bulat.quoting` без базы, по образцу `bulat.cutting`: модель с разбором
JSON, расчёт, отпечаток. Сервис `services/inquiries.py` хранит заявку (позиции и прочие строки — JSONB, заменяются
целиком) и собирает справочные значения на дату заявки. Сервис `services/quote_refs.py` ведёт справочники. Металл,
проверка технологом, снимок, НДС и создание заказа — план 14; экран — план 15, здесь `web/` не меняется.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic, PostgreSQL, pytest.

**Spec:** `docs/superpowers/specs/2026-11-23-bulat-estimate-design.md` (§5.1–5.3, §5.5, §5.8, §6, §7 «План 13»).

**Исполнение:** делегатами через драйвер SDD; коммиты делает контроллер.

## Global Constraints

- Данные — только вымышленные: названия изделий, классов, операций и все цифры в тестах придуманы. Цифр и изделий
  настоящего цеха нет.
- Значения по умолчанию в коде нейтральные: пустые справочники, коэффициент `1`, минуты по умолчанию `0`.
- Вызовов модели нет.
- Схема меняется одной новой миграцией `0011` поверх `0010`; прежние миграции не правятся.
- Агент меняет данные только через `POST /agent/actions/{name}`; изменяющие маршруты объявляют `human_action(...)`.
- Все записи — внутри `acting(s, actor, action=...)`; каждое действие видно в журнале.
- Деньги и массы — `Decimal`; время — `Decimal` минут; в JSON деньги, массы, минуты и коэффициенты — строки.
- `bulat.quoting` не импортирует `bulat.db`, `bulat.api`, `bulat.services`.
- Слово `estimate` в проекте занято импортом сметы (`imports/estimate_table.py`). Заявка в коде — `inquiry`,
  расчёт — `quote`.
- Имена, типы колонок, ошибки, сериализация — по образцам проекта: `uuid_col()`, `active_history=True`,
  `enum_type`, `BulatError` с `code`, `{"error": code, "detail": ...}`.
- `web/`, `uv.lock`, `pyproject.toml`, `docs/sbom.md` не меняются.
- Проверка: `uv run --offline pytest -q` из корня.

## Review Focus

- Сводка происхождения сходится с итогом до копейки на обеих границах вилки, в том числе при коэффициентах с
  длинной дробью (например `1.0375`) и при строках с суммой в доли копейки.
- Позиция с двумя классами, у одного из которых нет действующего тарифа: позиция помечена `no_tariff`, итог назван
  неполным, вилка не схлопывается молча в одну цифру.
- Разовые строки (наладка, оснастка) не умножаются на количество; оснастка не умножается на коэффициенты.
- Правка тарифа или цены часа датой не позже даты заявки меняет отпечаток заявки; правка будущей датой — нет.
- Негодный вход позиций (отрицательные минуты, количество 0, неизвестная операция, оба класса одинаковые, лишнее
  поле) отвечает 422 с номером позиции и строки; прежние позиции в базе не тронуты.
- Агент на ступени 1 не меняет заявку: появляется решение; на ступени 0 — отказ; запись в журнале несёт актора.

## Решения контроллера (общие для задач)

- **Справочник тарифов** — строки «тип изделия × класс × дата начала → цена за тонну». Действует строка с
  наибольшей `valid_from`, не превышающей дату заявки (`bulat.costing.effective`). Типы и классы — свободные строки
  цеха; отдельного справочника типов нет.
- **Справочник операций** — операция (имя, вид учёта `per_load` | `per_piece`) и её значения с датой начала: цена
  часа и минуты по умолчанию. Минуты по умолчанию значат: время одной загрузки для `per_load`, время установа на
  штуку для `per_piece`.
- **Позиции и прочие строки заявки** — JSONB, заменяются целиком одним действием `inquiry.update` вместе с шапкой.
- **Масса позиции по тоннажу** в этом плане вводится вручную (`mass_source = "manual"`); выбор марок из ведомости —
  план 14.
- **Происхождение** (`Origin`): `reference` — справочник, `program` — программа станка, `expert` — экспертно,
  `manual` — вручную. Деньги строки по тоннажу: `manual`, если масса вручную. Время программы: `program` или
  `expert` — называет человек. Минуты по умолчанию из справочника: `reference`; переопределённые — `expert`.
  Наладка: `program` или `expert`. Оснастка: `expert`. Прочие строки: `manual`.
- **Одна денежная строка — одно происхождение.** Строка операции разворачивается в отдельные строки расчёта:
  программа, установ или загрузки, наладка.
- **Округление.** Сумма строки = `q2(минуты / 60 × цена часа)` или `q2(масса × тариф)`; после коэффициентов —
  `q2(сумма × загрузка × срочность)`. Итог — сумма округлённых строк. Так сводка сходится с итогом.
- **Вилка.** У каждой строки расчёта `amount_min` и `amount_max`; у строк без второго класса они равны.
- **Неполный расчёт.** Нет действующего тарифа или цены часа — строка с нулём и `missing = "no_tariff"` |
  `"no_rate"`; `quote.complete = False`.
- **Тиражи для сравнения.** Для каждого тиража: строки `per_piece` пересчитываются на новое количество; строки
  `per_load` — пропорционально (минуты программы × тираж / количество; загрузки — `ceil(загрузки × тираж /
  количество)`), и сравнение помечается `approximate = True`. В итог заявки сравнение не входит.
- **Отпечаток** — `sha256` от канонического JSON (`sort_keys`, без пробелов, UTF-8): дата заявки, коэффициенты,
  позиции, прочие строки и справочные значения, взятые в расчёт (цена за тонну каждого использованного класса; цена
  часа и минуты по умолчанию каждой использованной операции). Шапка без даты (клиент, название, заметка) не входит.
- **Статус.** Колонка `status` заводится с тремя значениями `draft`, `review`, `confirmed`; в этом плане заявка
  всегда `draft`. Переходы — план 14.
- **НДС** в этом плане не считается: итог — без НДС. `legal_entity_id` у заявки хранится, используется в плане 14.

---

### Task 1: Модель расчёта и разбор JSON

**Files:**
- Create: `src/bulat/quoting/__init__.py`, `src/bulat/quoting/model.py`
- Modify: `src/bulat/errors.py`
- Test: `tests/test_quoting_model.py`

**Interfaces:**
- Produces (`bulat.quoting.model`):
  - `class Origin(StrEnum)`: `REFERENCE="reference"`, `PROGRAM="program"`, `EXPERT="expert"`, `MANUAL="manual"`.
  - `class OperationMode(StrEnum)`: `PER_LOAD="per_load"`, `PER_PIECE="per_piece"`.
  - `@dataclass(frozen=True) TonnagePosition(title: str, product_type: str, class_name: str,
    alt_class_name: str | None, mass_t: Decimal, mass_source: str)`.
  - `@dataclass(frozen=True) OperationLine(operation_id: UUID, program_minutes: Decimal, program_origin: Origin,
    default_minutes: Decimal | None, loads: int | None, setup_minutes: Decimal, setup_origin: Origin | None)` —
    `default_minutes` — переопределение минут по умолчанию (None = брать из справочника); `loads` обязателен для
    `per_load` и запрещён для `per_piece` (проверяет расчёт, вид операции модели неизвестен); `setup_minutes` —
    наладка, разовая; `setup_origin` обязателен, когда `setup_minutes > 0`.
  - `@dataclass(frozen=True) OperationsPosition(title: str, quantity: int, lines: tuple[OperationLine, ...],
    fixture_amount: Decimal, compare_quantities: tuple[int, ...])`.
  - `Position = TonnagePosition | OperationsPosition`.
  - `@dataclass(frozen=True) OtherLine(kind: CostKind, amount: Decimal, note: str | None)` — `kind` из
    `purchased`, `subcontract`, `logistics`; `materials` запрещён (металл — план 14).
  - `@dataclass(frozen=True) InquiryInput(inquiry_date: date, load_factor: Decimal, urgency_factor: Decimal,
    positions: tuple[Position, ...], other_lines: tuple[OtherLine, ...])`.
  - `positions_from_json(raw: object) -> tuple[Position, ...]`, `positions_to_json(positions) -> list[dict]`;
    `other_lines_from_json(raw: object) -> tuple[OtherLine, ...]`, `other_lines_to_json(lines) -> list[dict]`.
  - Ошибка разбора — `InquiryInvalid(BulatError)`, `code = "inquiry_invalid"`, `detail = {"position": n | None,
    "line": m | None, "field": имя, "reason": код}`; добавить в `src/bulat/errors.py`.
- JSON позиции: `{"method": "tonnage", "title", "product_type", "class_name", "alt_class_name", "mass_t",
  "mass_source"}` или `{"method": "operations", "title", "quantity", "lines": [{"operation_id", "program_minutes",
  "program_origin", "default_minutes", "loads", "setup_minutes", "setup_origin"}], "fixture_amount",
  "compare_quantities"}`.

- [ ] **Step 1: Write the failing tests** в `tests/test_quoting_model.py`:
  - `test_roundtrip`: `positions_from_json(positions_to_json(p)) == p` для позиции каждого способа; то же для
    прочих строк.
  - `test_rejects` (параметризованный, каждый случай — `InquiryInvalid` с названным `field`): `mass_t <= 0`;
    `mass_source != "manual"`; `alt_class_name == class_name`; пустой `title`; `quantity < 1`;
    `program_minutes < 0`; `program_origin` не из `program`/`expert`; `setup_minutes > 0` без `setup_origin`;
    `loads < 1`; `fixture_amount < 0`; `compare_quantities` с нулём или повтором; неизвестный `method`; лишнее
    поле; `amount < 0` у прочей строки; `kind = "materials"` у прочей строки; больше 3 знаков после запятой у
    `mass_t`, больше 2 — у минут и денег.
  - `test_error_names_position_and_line`: ошибка во второй строке третьей позиции даёт `position == 3`, `line == 2`.
  - `test_limits`: больше 200 позиций или больше 200 строк в позиции — `InquiryInvalid` с `reason == "too_many"`.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_quoting_model.py` — FAIL (модуля нет).
- [ ] **Step 3: Implement** модель и разбор. Числа принимаются строкой или числом JSON, разбираются в `Decimal`
  без потери точности; `bool` числом не считается.
- [ ] **Step 4: Run** тот же тест — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 2: Расчёт, вилка, происхождение, отпечаток

**Files:**
- Create: `src/bulat/quoting/calc.py`, `src/bulat/quoting/fingerprint.py`
- Modify: `src/bulat/quoting/__init__.py`
- Test: `tests/test_quoting_calc.py`, `tests/test_quoting_fingerprint.py`

**Interfaces:**
- Consumes: всё из Task 1.
- Produces:
  - `@dataclass(frozen=True) OperationRef(name: str, mode: OperationMode, hour_price: Decimal | None,
    default_minutes: Decimal)` — `hour_price is None` значит «нет действующей цены часа».
  - `@dataclass(frozen=True) References(tariffs: Mapping[tuple[str, str], Decimal],
    operations: Mapping[UUID, OperationRef])`.
  - `@dataclass(frozen=True) QuoteLine(label: str, origin: Origin, base_min: Decimal, base_max: Decimal,
    amount_min: Decimal, amount_max: Decimal, factored: bool, missing: str | None)` — `base_*` до коэффициентов,
    `amount_*` после; у строк с `factored == False` они равны. `label` — код вида строки: `tonnage`, `program`,
    `per_piece_default`, `loads`, `setup`, `fixture`, `other`.
  - `@dataclass(frozen=True) Comparison(quantity: int, batch: Decimal, per_piece: Decimal, approximate: bool)`.
  - `@dataclass(frozen=True) PositionQuote(index: int, lines: tuple[QuoteLine, ...], total_min: Decimal,
    total_max: Decimal, comparisons: tuple[Comparison, ...])`.
  - `@dataclass(frozen=True) Quote(positions: tuple[PositionQuote, ...], other: tuple[QuoteLine, ...],
    work_base_min, work_base_max, work_min, work_max, total_min, total_max: Decimal,
    provenance_min: Mapping[Origin, Decimal], provenance_max: Mapping[Origin, Decimal], complete: bool)`.
  - `price_inquiry(inquiry: InquiryInput, refs: References) -> Quote`.
  - `quote_to_json(quote: Quote) -> dict` — деньги строками через `q2`.
  - `used_refs(inquiry: InquiryInput, refs: References) -> dict` — только справочные значения, взятые в расчёт.
  - `inquiry_fingerprint(inquiry: InquiryInput, refs: References) -> str`.
  - Неизвестная операция или `loads` не по виду операции — `InquiryInvalid` (`reason`: `unknown_operation`,
    `loads_required`, `loads_forbidden`) с номером позиции и строки.
- Формулы: см. «Решения контроллера». Коэффициент = `load_factor × urgency_factor`. `factored` истинно для
  `tonnage`, `program`, `per_piece_default`, `loads`, `setup`; ложно для `fixture` и `other`. `work_*` — сумма строк
  позиций; `total_* = work_* + сумма прочих`. Строка `setup` с нулём минут и строка `fixture` с нулём не выводятся.

- [ ] **Step 1: Write the failing tests.** Вымышленные справочники: тариф `("Фермы", "Серийные простые") = 1000.00`,
  `("Фермы", "Со сложными узлами") = 1200.00`; операция «Раскрой листа» `per_load`, цена часа `600.00`, минуты по
  умолчанию `20`; операция «Фрезеровка» `per_piece`, `900.00`, `3`.
  - `test_tonnage_single_class`: масса `12.500`, один класс → `amount_min == amount_max == D("12500.00")`,
    `origin == Origin.MANUAL`.
  - `test_tonnage_two_classes_fork`: тот же вход со вторым классом → `total_min == D("12500.00")`,
    `total_max == D("15000.00")`; порядок классов во входе на границы не влияет.
  - `test_per_load`: программа `90` мин (`program`), `loads=3`, наладки нет → строки `program` `900.00` и `loads`
    `600.00` (`reference`).
  - `test_per_piece`: количество `40`, программа `2.5` мин (`expert`), установ из справочника → `program`
    `1500.00` (`expert`), `per_piece_default` `1800.00` (`reference`); с `default_minutes="1"` — `600.00`,
    `origin == Origin.EXPERT`.
  - `test_one_time_not_multiplied`: количество `40`, `setup_minutes=30` → строка `setup` `450.00`;
    `fixture_amount=5000` → строка `fixture` `5000.00`, `factored is False`.
  - `test_factors`: `load_factor="1.0375"`, `urgency_factor="1.2"`: у каждой строки
    `amount == q2(base × D("1.245"))`; оснастка и прочие строки не меняются; `work_min` равен сумме `amount_min`.
  - `test_provenance_sums_to_total`: смешанная заявка (обе позиции, вилка, оснастка, прочая строка, коэффициенты):
    `sum(provenance_min.values()) == total_min` и то же для `max`.
  - `test_missing_tariff`: класс без тарифа → строка с нулём, `missing == "no_tariff"`, `complete is False`; когда
    тарифа нет только у второго класса — так же, `amount_min == amount_max == 0` у этой строки.
  - `test_missing_rate`: `hour_price=None` → `missing == "no_rate"`, `complete is False`.
  - `test_comparisons`: `per_piece`, количество `40`, `compare_quantities=(10, 100)`, наладка и оснастка заданы →
    `per_piece` при 100 меньше, чем при 10; `approximate is False`; с `per_load`-строкой — `approximate is True`,
    загрузки при тираже 100 из `loads=3` на 40 штук равны `8`.
  - `test_loads_mode_mismatch`: `loads` у `per_piece` и отсутствие `loads` у `per_load` — `InquiryInvalid`.
  - `test_empty_inquiry`: без позиций и строк → все суммы `0.00`, `complete is True`.
  - Отпечаток: одинаков при перестановке ключей входа; меняется при правке массы, коэффициента, даты, тарифа
    использованного класса, цены часа использованной операции; **не** меняется при правке тарифа неиспользованного
    класса и операции, которой нет в заявке.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_quoting_calc.py tests/test_quoting_fingerprint.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** те же тесты — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 3: База — справочники и заявка

**Files:**
- Modify: `src/bulat/db/models.py`, `src/bulat/domain.py`
- Create: `migrations/versions/0011_inquiries.py`
- Test: `tests/test_inquiry_models.py`; дополнить `tests/test_migrations.py` по его образцу

**Interfaces:**
- Produces (модели):
  - `TonnageTariff` (`tonnage_tariffs`): `id`, `product_type String(128)`, `class_name String(128)`,
    `description Text null`, `valid_from Date`, `price_per_t Numeric(14, 2)`; уникально
    `(product_type, class_name, valid_from)`; `price_per_t >= 0`.
  - `Operation` (`operations`): `id`, `name String(128) unique`, `mode` (`enum_type(OperationMode)`),
    `position Integer`.
  - `OperationRate` (`operation_rates`): `id`, `operation_id FK`, `valid_from Date`, `hour_price Numeric(12, 2)`,
    `default_minutes Numeric(8, 2)`; уникально `(operation_id, valid_from)`; оба значения `>= 0`.
  - `ShopSettings.load_factor_default Numeric(6, 4)`, `server_default="1"`, проверка `> 0`.
  - `Inquiry` (`inquiries`): `id`, `number String(32) unique`, `inquiry_date Date`, `client_name String(255)`,
    `counterparty_id FK null`, `legal_entity_id FK null`, `title String(255)`, `reply_due Date null`,
    `note Text null`, `status` (`enum_type(InquiryStatus)`, по умолчанию `draft`), `load_factor Numeric(6, 4)`,
    `urgency_factor Numeric(6, 4)` (обе `> 0`), `positions JSONB` (по умолчанию `[]`), `other_lines JSONB` (по
    умолчанию `[]`).
  - `bulat.domain.InquiryStatus(StrEnum)`: `DRAFT`, `REVIEW`, `CONFIRMED`. `OperationMode` модель базы импортирует
    из `bulat.quoting.model`.

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiry_models.py`: вставка и чтение каждой модели;
  нарушение каждого ограничения (`price_per_t < 0`, повтор `(product_type, class_name, valid_from)`, повтор имени
  операции, `load_factor = 0`, повтор номера заявки) даёт `IntegrityError`; у новой заявки `status == "draft"`,
  `positions == []`. Миграция: `upgrade` с `0010` и `downgrade` обратно проходят, схема после `upgrade` совпадает с
  моделями (как проверяет существующий тест миграций).
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiry_models.py tests/test_migrations.py` — FAIL.
- [ ] **Step 3: Implement** модели и миграцию `0011` (`down_revision = "0010"`).
- [ ] **Step 4: Run** те же тесты — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 4: Справочники — сервис, API, действия

**Files:**
- Create: `src/bulat/services/quote_refs.py`
- Modify: `src/bulat/api/routers/settings.py`, `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/errors.py`
- Test: `tests/test_quote_refs.py`; обновить счётчики и множества в `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, `tests/test_read_roles.py` там, где они перечисляют действия и маршруты

**Interfaces:**
- Produces (`bulat.services.quote_refs`):
  - `add_tariff(s, actor, *, product_type: str, class_name: str, description: str | None, valid_from: date,
    price_per_t: Decimal) -> TonnageTariff`
  - `list_tariffs(s) -> list[TonnageTariff]` — по типу, классу, дате.
  - `create_operation(s, actor, *, name: str, mode: OperationMode) -> Operation`
  - `add_operation_rate(s, actor, *, operation_id: UUID, valid_from: date, hour_price: Decimal,
    default_minutes: Decimal) -> OperationRate`
  - `list_operations(s) -> list[dict]` — операция и все её значения.
  - `set_load_factor_default(s, actor, value: Decimal) -> ShopSettings`
  - `references_on(s, on: date) -> References` — действующие на дату значения; операция без действующего значения
    входит с `hour_price=None`, `default_minutes=Decimal(0)`.
- Действия реестра (все `OWNER`, без агента): `tariff.add` «Тариф за тонну», `operation.create` «Операция»,
  `operation_rate.add` «Цена часа операции», `shop.load_factor` «Коэффициент загрузки по умолчанию».
- Маршруты (`/api/v1/settings/...`): `POST /tariffs`, `GET /tariffs`, `POST /operations`, `GET /operations`,
  `POST /operations/{operation_id}/rates`, `PUT /load-factor`, `GET /load-factor`. Чтение — `reader(True,
  roles=OFFICE)`; пути чтения добавить в `AGENT_READABLE`.
- Ошибки: повтор ключа тарифа или значения операции — `DuplicateReference` (`code = "duplicate_reference"`, 409 по
  образцу существующих конфликтов проекта); неизвестная операция — `NotFound`.

- [ ] **Step 1: Write the failing tests** в `tests/test_quote_refs.py`:
  - владелец добавляет тариф, операцию, значение; офис читает, но `POST` отвечает `role_forbidden`; мастер не читает;
  - `references_on`: из двух значений тарифа с датами `2026-01-01` и `2026-06-01` на `2026-05-31` берётся первое,
    на `2026-06-01` — второе; до первой даты класса в `tariffs` нет; операция без значений — `hour_price is None`;
  - повтор `(тип, класс, дата)` — 409 `duplicate_reference`, в базе одна строка;
  - отрицательная цена, пустое имя, `load_factor <= 0` — 422;
  - каждое изменяющее действие оставляет запись журнала с именем действия.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_quote_refs.py tests/test_registry.py tests/test_read_roles.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** те же тесты и `tests/test_journal_completeness.py` — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 5: Заявка — сервис и API для человека

**Files:**
- Create: `src/bulat/services/inquiries.py`, `src/bulat/api/routers/inquiries.py`
- Modify: `src/bulat/api/app.py`, `src/bulat/api/schemas.py`, `src/bulat/autonomy/registry.py`,
  `src/bulat/autonomy/executors.py`, `src/bulat/errors.py`
- Test: `tests/test_inquiries.py`; обновить перечни в `tests/test_registry.py`, `tests/test_read_roles.py`

**Interfaces:**
- Consumes: `bulat.quoting` (Task 1–2), `references_on` (Task 4).
- Produces (`bulat.services.inquiries`):
  - `create_inquiry(s, actor, *, number: str, inquiry_date: date, client_name: str, title: str,
    counterparty_id: UUID | None = None, legal_entity_id: UUID | None = None, reply_due: date | None = None,
    note: str | None = None) -> Inquiry` — `load_factor` берётся из `shop.load_factor_default`, `urgency_factor = 1`.
  - `update_inquiry(s, actor, inquiry_id: UUID, data: InquiryUpdate) -> Inquiry` — заменяет шапку, коэффициенты,
    позиции и прочие строки целиком; вход сначала разбирается и считается (`price_inquiry`), и только при успехе
    пишется.
  - `inquiry_state(s, inquiry_id: UUID) -> dict` — `{"inquiry": шапка, "positions": [...], "other_lines": [...],
    "quote": quote_to_json(...), "fingerprint": str, "references": used_refs(...)}`.
  - `list_inquiries(s) -> list[dict]` — шапка, `total_min`, `total_max`, `complete`; по дате, новые сверху.
- Схемы: `InquiryCreateInput`, `InquiryUpdate` (pydantic; `positions` и `other_lines` — сырой JSON, разбирает
  `bulat.quoting`).
- Действия реестра: `inquiry.create` «Заявка», `inquiry.update` «Правка заявки» — `OFFICE`, `risk="low"`,
  `agent=True`. Исполнители в `EXECUTORS`: маршрут человека и путь агента идут через одну реализацию.
- Маршруты: `POST /inquiries`, `GET /inquiries`, `GET /inquiries/{inquiry_id}`, `PUT /inquiries/{inquiry_id}`.
  Чтение — `reader(True, roles=OFFICE)`; пути — в `AGENT_READABLE`.
- Ошибки: повтор номера — `DuplicateInquiryNumber` (`duplicate_inquiry_number`, 409); неизвестные контрагент или
  юрлицо — `NotFound`; заявка не в статусе `draft` — `InquiryNotDraft` (`inquiry_not_draft`, 409).

- [ ] **Step 1: Write the failing tests** в `tests/test_inquiries.py`:
  - создание берёт `load_factor` из настройки цеха; у новой заявки пустой расчёт с нулями и `complete is True`;
  - `PUT` с позицией по тоннажу и позицией по операциям: `GET` возвращает расчёт, равный `quote_to_json(
    price_inquiry(...))` для того же входа и справочников на дату заявки;
  - `PUT` с ошибкой во второй позиции: 422 `inquiry_invalid` с `position == 2`; прежние позиции в базе целы;
  - добавление тарифа с `valid_from` не позже даты заявки меняет `fingerprint` в `GET`; с датой позже — нет;
  - смена `inquiry_date` на дату до начала действия тарифа даёт `no_tariff` и `complete is False`;
  - заявка со статусом `review` (выставлен в тесте напрямую в базе) — `PUT` отвечает 409 `inquiry_not_draft`;
  - мастер получает `role_forbidden` на всех четырёх маршрутах; офис проходит;
  - создание и правка оставляют записи журнала с именами действий;
  - список отдаёт `total_min`, `total_max`, `complete` и сортирован по дате по убыванию.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiries.py tests/test_registry.py tests/test_read_roles.py` — FAIL.
- [ ] **Step 3: Implement.**
- [ ] **Step 4: Run** те же тесты — PASS.
- [ ] **Step 5: Commit** (контроллер).

### Task 6: Заявка для агента и сквозная приёмка

**Files:**
- Modify: `src/bulat/autonomy/executors.py`, `src/bulat/mcp/server.py`, `src/bulat/api/schemas.py`,
  `tests/test_never.py` (`VALID_PAYLOADS`), `tests/test_registry.py` (множества действий агента и риска),
  `tests/test_journal_completeness.py`, `tests/test_mcp.py` по их образцам; `README.md` и `BACKLOG.md` — строка о
  плане 13
- Test: `tests/test_inquiry_agent.py`, `tests/test_inquiry_acceptance.py`

**Interfaces:**
- Consumes: действия `inquiry.create`, `inquiry.update` (Task 5), справочники (Task 4).

- [ ] **Step 1: Write the failing tests.**
  - `tests/test_inquiry_agent.py`: на ступени 1 `POST /agent/actions/inquiry.update` создаёт решение, заявка не
    меняется; после одобрения человеком заявка изменена и расчёт пересчитан; на ступени 0 — отказ по образцу
    существующих тестов; на ступени 2 агент меняет заявку сам, запись журнала несёт актора-агента; негодные позиции
    в решении при одобрении дают решение в `FAILED` с кодом `inquiry_invalid`, заявка не меняется.
  - `tests/test_inquiry_acceptance.py` — приёмка плана 13 на вымышленных данных, одной историей через API:
    1. позиция по тоннажу с одним классом даёт одну цифру, с двумя — вилку; итог заявки складывает вилки двух
       позиций;
    2. позиция по операциям считает оба вида учёта времени; наладка и оснастка не умножены на количество;
    3. у каждой строки есть происхождение; суммы `provenance_min` и `provenance_max` равны `total_min` и
       `total_max`;
    4. новая строка тарифа меняет отпечаток заявки; прежняя строка тарифа осталась в `GET /settings/tariffs`;
    5. пустые справочники: позиция помечена `no_tariff`, `complete is False`, ответ 200.
- [ ] **Step 2: Run** `uv run --offline pytest -q tests/test_inquiry_agent.py tests/test_inquiry_acceptance.py` — FAIL.
- [ ] **Step 3: Implement** недостающее (перечни тестов, инструменты MCP, если они строятся не из реестра).
- [ ] **Step 4: Run** полный прогон `uv run --offline pytest -q` — PASS.
- [ ] **Step 5: Commit** (контроллер).

---

## Приёмка плана 13 (контроллер)

1. Полный прогон `uv run --offline pytest -q` зелёный; `npm --prefix web test`, `typecheck`, `build` зелёные (`web/`
   не менялся).
2. Пять пунктов приёмки §7 дизайна закрыты тестом `tests/test_inquiry_acceptance.py`; контроллер читает тест и
   сверяет с дизайном.
3. На стенде: справочники и заявка заведены через API вымышленными значениями, расчёт в ответе сверен вручную для
   одной позиции каждого способа.
4. Проверка репозитория на имена и цифры настоящего цеха — пусто.
5. Финальное ревью ветки — `docs/superpowers/reviews/plan13/final-r0.md`; долг — в `BACKLOG.md`.
