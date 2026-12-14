# План 43. Ведомость элементов КМ как основа сметы — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** приём PDF узнаёт и принимает «ведомость элементов» КМ (марка, профиль, сталь, масса марки); массы марок идут в
позиции по тоннажу выбором «из марок», металл считается сам: масса × (1 + отход) × цена тонны × (1 + наценка).

**Architecture:** новый вид таблицы разбора `elements` (свой словарь шапки, свои пометки, свой ответ модели); принятие
пишет `inquiries.elements` (JSONB) вместо деталей; `resolve_part_masses` и металл читают массы марок из деталей или из
элементов; новая строка сметы `metal_elements` и настройка цеха `km_waste` (миграция 0020). Раскрой не трогается.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (pgserver в тестах); dispatcher → шлюз LLM (пул текста);
React 19, `@desops/ui-kit`, i18n `web/src/i18n/ru.ts`.

**Spec:** `docs/superpowers/specs/2026-12-06-bulat-km-elements-design.md`, включая «Решения агента по вопросам проверки
строителем» (обязательны).

## Global Constraints

- Данные в тестах и фикстурах — только вымышленные: шапка как у пилотной ведомости элементов допустима, но массы,
  набор марок и профили в фикстуре `km-elements.pdf` и в тестах — свои (значения в примерах ниже — иллюстрация
  формы, а не данные пилота). Без имени файла, шифра, адреса и клиента пилота.
- Номер миграции: этот план — 0020 (down 0019) при слиянии после плана 42; какой план сливается вторым, тот и
  перенумеровывает свою миграцию.

- Вид таблицы `elements`; `ELEMENT_FIELDS = ("mark", "profile", "steel", "quantity", "weight", "total")`. Обязательны
  `mark` и масса: `total` или пара `weight` + `quantity`. Масса марки = `total`, иначе `weight × quantity`.
- У деталей приоритет: шапка, дающая разметку `spec` (длина и количество), остаётся `spec`. Простое «Марка» по-прежнему
  `steel` в `spec`; в словарь элементов голое «марка» не входит.
- Строка с пустой маркой сразу после строки элемента — продолжение той же марки; у марки ровно одна строка с массой.
- Коды пометок: блокирующие `weight_missing`, `bad_total`, `mark_missing`, `mark_repeated`, `mixed_kinds`, `unit_suspect`,
  `bad_mark`; мягкие `total_mismatch` (расхождение `total` и `weight × quantity` больше 2 % от `total`), `mixed_profiles`.
  `unit_suspect` — единица «т»/«тн» в шапке массы или масса марки больше 100 000 кг.
- Ответ модели о колонках: `{"kind": "spec" | "elements" | "none", "columns": [...]}`; ответ с ключом `spec` — `failed`.
  Шаг и сервер выкладываются вместе; payload действия без `kind` читается как `spec` (решения, уже стоящие в очереди).
- `inquiries.elements`: список `{mark, profile, steel, total_kg, source: {table, row, page}}`, `total_kg` — строка
  десятичного числа (`"515"`). В заявке есть либо детали, либо элементы: кто принят последним, тот и действует.
- Строка `metal_elements` (origin `reference`) — только при `MetalMode.SHOP` и непустых элементах; по марке
  `q2(total_kg / 1000 × (1 + km_waste) × price_per_tonne)`, сумма по маркам × (1 + `metal_markup`). Хотя бы одна цена
  `None` → `missing = "no_metal_price"`, сумма строки 0. `metal_manual` при элементах не строится; ручной ввод →
  `elements_present`.
- Цена тонны — `Rules.rule_for(profile, steel)` как есть (профиль КМ = группа); источник `"default"`, если вернулось
  `rules.default` (сравнение `is`), иначе `"rule"`. Нормализатора сечений нет.
- `shop_settings.km_waste NUMERIC(5,4) NOT NULL DEFAULT 0.05`, CHECK `km_waste_range` (0 ≤ km_waste ≤ 0.5); хранится
  долей, в вебе — процентами. `inquiries.elements JSONB NOT NULL DEFAULT '[]'`.
- **Миграция:** `migrations/versions/0020_km_elements.py`, `revision = "0020"`, `down_revision = "0019"` — при слиянии
  после плана 42 (он добавляет 0018 и 0019). Если план 43 сливается раньше — номер `0018`, `down_revision = "0017"`, а
  план 42 перенумеровывается; номер решает контроллер при слиянии.
- Новых действий реестра нет: принятие — `inquiry.intake.accept`, правки разбора — `inquiry.intake.edit`, ответ модели —
  `inquiry.intake.model_columns`, отход — `shop.metal_markup` (тот же маршрут `PUT /settings/metal-markup`). Любая
  запись — внутри `with acting(s, actor, action=...)`.
- Данные в тестах — вымышленные или таблица t5 пилота (марки, профили, массы) без имени файла, шифра и клиента.
- Python-тесты на этой машине не идут. Команда из корня worktree:
  `bash ".superpowers/sdd/2026-11-27-bulat-project-intake-model/remote.sh" pytest -q <пути>` (далее
  `REMOTE pytest -q …`), успех — `REMOTE_RC=0`. Известные падения, не наши: 10 в `tests/test_backup.py` и
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веб: `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build`; `src/worker/enter.test.tsx` нестабилен.
- Коммиты делает контроллер: последний шаг задачи — записать сообщение в файл во временном каталоге `commit-msg-43-taskN.txt`.
  README правится в той же задаче, что меняет поведение. Веб — по скиллу `desops-architect` (токены, `@desops/ui-kit`).

## Review Focus

1. Существующие спецификации (фикстуры `tests/data/intake/*.pdf`, шапка с голым «Марка») после правки словаря
   распознаются как раньше — `spec`, та же разметка. Тест — задача 1.
2. Приём деталей после элементов (xlsx или PDF) и элементов после деталей — в смете один металл, без двойного счёта;
   позиции «из марок» с марками, которых нет в новом источнике, отказывают `unknown_mark`, разбор остаётся открытым.
   Тесты — задачи 3 и 4.
3. Одна марка без цены тонны среди оценённых — строка металла 0 с `no_metal_price`, смета неполна, частичная сумма не
   выдаётся за итог. Тест — задача 5.
4. Смена цены правила материалов или `km_waste` после подтверждения сметы — `references_changed = true`. Тест — задача 5.
5. Марка, записанная кириллицей и латиницей («К1»/«K1»), и марка, растянутая на две строки с двумя массами, —
   блокируют приём (`mark_repeated`, `bad_total`). Тест — задача 1.

---

### Task 1: Распознавание вида `elements` и пометки (без базы)

**Files:**
- Create: `src/bulat/intake/elements.py`
- Modify: `src/bulat/intake/headers.py`, `src/bulat/intake/recognize.py` (`_fields`, `apply_mapping`, `build_intake`),
  `src/bulat/intake/flags.py` (`intake_flags`)
- Test: `tests/test_intake_elements.py` (новый), `tests/test_intake_recognize.py`, `tests/test_intake_flags.py` (прогон без правок)

**Interfaces:**
- Produces (`headers.py`): `ELEMENT_FIELDS`; `ELEMENT_HEADER_WORDS: dict[str, str]`; `element_key(text: str) -> str` —
  `norm_header`, затем срезать хвост единицы регэкспом `_UNIT`, затем удалить всё, кроме букв и цифр (`[\W_]+`);
  `valid_element_mapping(mapping: Mapping[str, int], width: int) -> bool`;
  `map_element_columns(header: Sequence[str], extra: Mapping[str, str] = {}) -> tuple[dict[str, int] | None, str | None]`
  (`by` = `"dictionary"` или `"shop"`, как `_map_columns`); `fields_of(kind: str) -> tuple[str, ...]` (`FIELDS` для
  `spec`, `ELEMENT_FIELDS` для `elements`). `_shop_words` не меняется (фильтрует `FIELDS`); запомненные слова для
  элементов — те же записи `intake_headers`, отфильтрованные по `ELEMENT_FIELDS` и пропущенные через `element_key`.
- Produces (`recognize.py`): `_fields(cells, mapping, kind: str = "spec") -> dict[str, str]` (числовые поля элементов —
  `quantity`, `weight`, `total`); `apply_mapping(table, mapping, *, by="human", kind="spec") -> bool` ставит
  `table["kind"] = kind`.
- Produces (`elements.py`): `@dataclass(frozen=True) ElementLine(mark: str, profile: str, steel: str, total_kg: Decimal,
  table: str, row: str, page: int)`; `element_flags(tables: list[dict]) -> list[Flag]` (только включённые таблицы
  `elements`); `has_elements(data: dict) -> bool` (есть включённая таблица `elements` с невыключенной строкой);
  `consolidate_elements(data: dict) -> tuple[list[ElementLine], list[dict]]` — при блокирующих пометках
  `ValueError("intake_blocked")`, результат `{"position": n, "rows": [...], "pages": [...]}` по марке (n — порядковый
  номер марки); `elements_to_json(lines) -> list[dict]`; `elements_from_json(data: list[dict]) -> list[ElementLine]`.

Словарь `ELEMENT_HEADER_WORDS` (ключи — в виде `element_key`): `маркаэлемента`, `маркаэл` → `mark`; `состав`,
`сечение`, `профиль` → `profile`; `наименованиеилимаркаметалла`, `маркаметалла`, `маркастали`, `сталь` → `steel`;
`колво`, `количество`, `кол`, `шт` → `quantity`; `массаэлемента`, `весэлемента`, `масса1шт`, `массаед` → `weight`;
`общийвес`, `общийвескг`, `примечаниеобщийвес`, `примечаниеобщийвескг`, `массамарки`, `весмарки`, `весмаркикг`,
`общаямасса`, `массаобщ` → `total`.

Группировка строк таблицы `elements` (порядок строк, выключенные пропускаются): непустая `mark` открывает группу;
пустая `mark` при открытой группе — продолжение; пустая `mark` без открытой группы — `mark_missing` на строке. Профиль и
сталь марки — из первой строки группы; другой непустой профиль в продолжении — `mixed_profiles` на этой строке. Масса
строки: непустой `total` → число > 0 или `bad_total`; иначе пара `weight` и `quantity` → произведение (нечисло →
`bad_total`); обе формы и расхождение больше 2 % — `total_mismatch`, в расчёт идёт `total`. Вторая строка с массой в
группе — `bad_total` на ней; группа без массы — `weight_missing` на первой строке; масса группы > 100 000 —
`unit_suspect` на первой строке; `mark_name_reason(mark)` не `None` — `bad_mark`. `mark_repeated` — по
`lookalike_key(mark)` среди всех включённых таблиц `elements`, на каждой строке-открывателе повтора.

- [ ] **Step 1: Тесты** `tests/test_intake_elements.py` с константами `PILOT_HEADER = ("Марка элемента", "эскиз", "поз.",
  "состав", "Наименование или марка металла", "Примечание (Общий вес, кг)")` и `PILOT_ROWS` — вымышленные строки
  `("К1","▢","","Гн.□150×6","С245","515")`, `("К2","▢","","Гн.□120×4","С245","640")`,
  `("Б1","工","","30Б1","С255","720")`, `("Ф1","\\ \\","","слож.","С245","430")`, `("Р","▢","","Гн.□80×4","С245","")`
  (у «Р» пустой вес), чтение `build_intake(PdfRead(1, (), (RawTable(1, "Ведомость элементов", (PILOT_HEADER,
  *PILOT_ROWS)),)))`:
  - `test_pilot_table_is_elements`: `kind == "elements"`, `mapping == {"mark": 0, "profile": 3, "steel": 4, "total": 5}`,
    `mapped_by == "dictionary"`, `mark is None`; `rows[0]["fields"] == {"mark": "К1", "profile": "Гн.□150×6",
    "steel": "С245", "quantity": "", "weight": "", "total": "515"}`.
  - `test_pilot_only_row_r_blocks`: блокирующие `[(f.code, f.table, f.row) for f in intake_flags(data) if f.blocking]
    == [("weight_missing", "t1", "t1r5")]`; после `rows[4]["excluded"] = True` блокирующих нет,
    `consolidate_elements(data)` даёт 4 строки, `sum(total_kg) == Decimal("2305")`, первая —
    `ElementLine("К1", "Гн.□150×6", "С245", Decimal("515"), "t1", "t1r1", 1)`.
  - `test_continuation_row_joins_mark`: строки `("К1", …, "Гн.□150×6", "С245", "515")`, `("", …, "Гн.□100×4", "С245", "")`
    → нет `mark_missing`, мягкий `mixed_profiles` на `t1r2`, одна `ElementLine` с профилем `"Гн.□150×6"`; во второй
    строке вес `"10"` → `bad_total` на `t1r2`.
  - `test_first_row_without_mark_is_mark_missing`; `test_lookalike_marks_repeat` (`"К1"` и латинское `"K1"` → `mark_repeated`
    на обеих строках, блокирует).
  - `test_weight_and_quantity_give_mass`: шапка `("Марка элемента", "Сечение", "Марка стали", "Кол-во", "Масса 1 шт., кг",
    "Общий вес, кг")`, строка `("К1", "20П", "С255", "2", "100", "205")` → `total_mismatch` мягкий, масса 205; та же без
    колонки общего веса → масса 200.
  - `test_tonnes_in_header_is_unit_suspect` (`"Общий вес, т"` → `unit_suspect` блокирует) и
    `test_mass_over_100000_is_unit_suspect` (`"100001"`).
  - `test_mixed_kinds_blocks_until_one_kind_excluded`: таблица `spec` (шапка `HEADER` и строка `PART` из
    `test_intake_recognize.py`, с маркой) + таблица элементов → `Flag("mixed_kinds", True, None, None, None)`; после
    исключения любой — пометки нет.
  - `test_elements_table_has_no_table_mark_flags`: на таблице `elements` нет `mark_count_missing`, `double_count`.
  - `test_plain_marka_stays_steel_in_spec`: `HEADER` с `"Марка"` вместо `"Марка стали"` → `kind == "spec"`, `steel` = 3.
  - `test_manual_elements_mapping`: `apply_mapping(table, {"mark": 0, "total": 5}, kind="elements")` → `kind ==
    "elements"`, ключи `fields` == `set(ELEMENT_FIELDS)`; `valid_element_mapping({"mark": 0}, 6) is False`,
    `valid_element_mapping({"mark": 0, "weight": 1, "quantity": 2}, 6) is True`.
  - `test_elements_json_roundtrip`: `elements_from_json(elements_to_json(lines)) == lines`, `total_kg` в JSON — `"515"`.
- [ ] **Step 2:** `REMOTE pytest -q tests/test_intake_elements.py` — FAIL (нет модуля).
- [ ] **Step 3:** реализовать `headers.py`, `recognize.py` (в `build_intake`: если `_map_columns` вернул `None`, до
  проверки продолжения и шапки-числа попробовать `map_element_columns`; таблица `elements` получает `mark = None`),
  `elements.py`, `flags.py` (табличные проверки марки и `_row_flags` — только для `spec`; счётчик `marks` — без таблиц
  `elements`; добавить `element_flags(tables)` и `mixed_kinds`).
- [ ] **Step 4:** `REMOTE pytest -q tests/test_intake_elements.py tests/test_intake_recognize.py tests/test_intake_flags.py
  tests/test_intake_consolidate.py tests/test_intake_pdf_tables.py` — PASS.
- [ ] **Step 5:** сообщение коммита `feat(intake): план 43 задача 1 — вид таблицы elements` в `commit-msg-43-task1.txt`;
  коммитит контроллер.

### Task 2: Шаг модели — вид таблицы в ответе о колонках

**Files:**
- Modify: `src/bulat/intake/model_work.py` (`apply_model_columns`), `src/bulat/services/inquiry_intake.py`
  (`apply_model_columns`), `src/bulat/autonomy/executors.py` (`IntakeModelColumnsPayload`, `_intake_model_columns`,
  `_precheck_intake_model_columns`), `src/bulat/dispatcher/intake.py` (`columns_message`, `decide_columns`, отправка
  payload), `src/bulat/dispatcher/prompts.py` (`INTAKE_COLUMNS_PROMPT`), `README.md` (раздел «Приём проекта из PDF — модель»)
- Test: `tests/test_intake_model_work.py`, `tests/test_dispatcher_intake.py`, `tests/test_inquiry_intake_model.py`

**Interfaces:**
- Consumes: `ELEMENT_FIELDS`, `valid_element_mapping`, `apply_mapping(..., kind=)` (задача 1).
- Produces: `model_work.apply_model_columns(data, table_id, outcome, mapping, kind: str = "spec") -> None` (проверка
  `valid_mapping` или `valid_element_mapping` по `kind`, иначе `ModelWorkRejected("bad_mapping")`);
  `inquiry_intake.apply_model_columns(session, actor, inquiry_id, revision, table, outcome, mapping, *, kind="spec",
  dry_run=False) -> dict`; `IntakeModelColumnsPayload.kind: Literal["spec", "elements"] = "spec"`;
  `decide_columns(answer: dict, width: int) -> tuple[str, str | None, dict[str, int] | None]` — (outcome, kind, mapping);
  payload шага при `mapped` несёт `"kind"`.
- `columns_message` кладёт `"fields": {"spec": [*FIELDS, "skip"], "elements": [*ELEMENT_FIELDS, "skip"]}`.
- Промпт: строка определения вида — «Определи вид таблицы: spec — ведомость деталей (есть профиль, длина, количество и
  масса); elements — ведомость элементов КМ (есть марка элемента и масса марки или масса одного элемента и количество,
  длины нет); none — ни то, ни другое.»; поля колонок — из списка `fields` выбранного вида; формат ответа —
  `{"kind": "spec" | "elements" | "none", "columns": ["<поле или skip>", …]}` (при `none` `columns` можно не давать).

- [ ] **Step 1: Тесты:**
  - `test_decide_columns_shapes` (расширить): `({"kind": "elements", "columns": ["mark", "skip", "skip", "profile",
    "steel", "total"]}, 6)` → `("mapped", "elements", {"mark": 0, "profile": 3, "steel": 4, "total": 5})`;
    `{"kind": "none"}` → `("not_spec", None, None)`; `{"spec": True, "columns": [...]}` → `("failed", None, None)`;
    `kind="spec"` с `"mark"` в колонках и `kind="elements"` с `"length"` → `failed`; неизвестный `kind` → `failed`.
  - `test_columns_message_lists_fields_of_both_kinds`: `json.loads(...)["fields"]` равен словарю выше.
  - `test_model_elements_mapping_applied` (`test_intake_model_work.py`): `apply_model_columns(data, "t1", "mapped",
    {"mark": 0, "total": 5}, kind="elements")` → `kind == "elements"`, `mapped_by == "model"`; `{"mark": 0}` с
    `kind="elements"` → `ModelWorkRejected("bad_mapping")`.
  - `test_model_columns_payload_without_kind_is_spec` (`test_inquiry_intake_model.py`): действие без `kind` размечает как
    `spec`; `kind: "parts"` → 422.
  - `test_columns_elements_answer_reaches_server` (`test_dispatcher_intake.py`, фикстура `unknown`): модель отвечает
    `{"kind": "elements", …}` → payload действия с `"kind": "elements"`, таблица в разборе — `elements`, второй прогон
    модель не зовёт.
- [ ] **Step 2:** `REMOTE pytest -q tests/test_intake_model_work.py tests/test_dispatcher_intake.py tests/test_inquiry_intake_model.py` — FAIL.
- [ ] **Step 3:** реализация; README — формат ответа и поле `kind` действия `inquiry.intake.model_columns`.
- [ ] **Step 4:** тот же прогон + `tests/test_registry.py tests/test_dispatcher_steps.py` — PASS.
- [ ] **Step 5:** `commit-msg-43-task2.txt` — `feat(dispatcher): план 43 задача 2 — модель различает ведомость элементов`.

### Task 3: Хранение, миграция, правки разбора и принятие элементов

**Files:**
- Create: `migrations/versions/0020_km_elements.py` (обе колонки и CHECK `ck_shop_settings_km_waste_range`; downgrade
  снимает их), `tests/test_intake_elements_accept.py`
- Modify: `src/bulat/db/models.py` (`Inquiry.elements: Mapped[list[dict]]` JSONB `default=list`,
  `server_default=text("'[]'::jsonb")`, `active_history=True`; `ShopSettings.km_waste: Mapped[Decimal]` `Numeric(5, 4)`,
  `server_default="0.05"`, `active_history=True`, `CheckConstraint("km_waste >= 0 AND km_waste <= 0.5", name="km_waste_range")`),
  `src/bulat/api/schemas.py` (`IntakeMapColumns.kind: Literal["spec", "elements"] = "spec"`,
  `InquiryIntakeAcceptResult.elements: int = 0`), `src/bulat/services/inquiry_intake.py` (`_apply_edits`, `intake_state`,
  `accept_intake`), `src/bulat/services/inquiry_metal.py` (`replace_inquiry_elements`, `replace_inquiry_parts`),
  `src/bulat/api/serialize.py` (`inquiry_payload` исключает `elements`), `src/bulat/api/routers/inquiry_intake.py`,
  `scripts/make_intake_fixtures.py` + `tests/data/intake/km-elements.pdf` + `tests/data/intake/README.md`, `README.md`
  (таблица API разбора: `map_columns.kind`, ответ `accept`, вид `elements`)
- Test: `tests/test_intake_elements_accept.py`, `tests/test_migrations.py`

**Interfaces:**
- Consumes: `ElementLine`, `has_elements`, `consolidate_elements`, `elements_to_json`, `fields_of`, `valid_element_mapping`
  (задача 1).
- Produces: `replace_inquiry_elements(s, actor, inquiry_id, elements: list[ElementLine]) -> int` — пустой список →
  `EmptyParts`; проверка позиций `resolve_part_masses(positions, [], elements)` (в задаче 3 — через временный словарь масс
  марок, в задаче 4 — через новую сигнатуру); внутри `acting(..., action="inquiry.intake.accept")` удаляет
  `InquiryPart` и `InquiryCuttingPlan` заявки, пишет `inquiry.elements = elements_to_json(elements)`, `revision += 1`,
  `last_edited_by`; `metal_manual_amount` не трогает. `replace_inquiry_parts` при непустых `inquiry.elements` ставит
  `[]` (это изменение → `revision += 1`). `accept_intake(...) -> dict[str, int]` (`{"parts": n, "elements": m}`);
  маршрут отдаёт его как есть.
- Правки разбора: `map_columns` с `kind` проверяет `valid_mapping`/`valid_element_mapping` и зовёт `apply_mapping(...,
  kind=)`; `set_fields` на таблице `elements` принимает поля `ELEMENT_FIELDS` (иначе `unknown_field`), на `unknown` —
  `not_spec`; `set_mark` на таблице `elements` — `not_spec`. `can_accept` считает строки включённых таблиц `spec` и `elements`.
- Фикстура `km-elements.pdf`: одна страница, заголовок «Ведомость элементов», шапка `PILOT_HEADER`, строки t5 пилота;
  ячейки «эскиз» пустые (в подмножестве DejaVu нет «工»).

- [ ] **Step 1: Тесты** `tests/test_intake_elements_accept.py` (помощники `inquiry`, `upload_project` из
  `test_inquiry_intake.py`, `upload as upload_parts`, `RULES` из `test_inquiry_metal.py`); общий помощник
  `accept_km(client, path) -> dict` (загрузка, исключение `t1r8`, принятие) — его берут задачи 4 и 5:
  - `test_km_accept_writes_elements_and_drops_parts_and_plan`: до — детали из xlsx и рассчитанный раскрой; ответ
    `{"parts": 0, "elements": 7}`; блок металла: `parts == 0`, `plan is None`; в базе 7 элементов, первый ==
    `{"mark": "К1", "profile": "Гн.□150×6", "steel": "С245", "total_kg": "515", "source": {"table": "t1", "row": "t1r1",
    "page": 1}}`; ревизия заявки выросла; журнал `inquiry.intake.accept` на `inquiries`.
  - `test_row_r_blocks_until_weight_entered`: `can_accept is False`; `set_fields` `t1r8` `{"total": "500"}` → `True`,
    приём даёт 8 элементов.
  - `test_spec_accept_clears_elements` (после `accept_km` принять `two-marks.pdf` с числами марок) и
    `test_xlsx_parts_clear_elements` → `inquiry.elements == []`.
  - `test_unknown_table_mapped_as_elements_by_owner` (`unknown-headers.pdf`, `map_columns` `{"mark": 0, "profile": 1,
    "steel": 3, "total": 7}`, `kind: "elements"`) → вид `elements`; без массы → `bad_mapping`; `set_fields` с `"length"`
    на строке элементов → `unknown_field`.
  - `test_accept_elements_refused_on_unknown_position_mark`: позиция «из марок» с маркой `Ф1` от прежних деталей →
    422 `unknown_mark`, разбор открыт, детали на месте.
  - `test_mixed_kinds_refuses_accept` → 409 `intake_blocked`.
  - `test_km_elements_migration_roundtrip` (`tests/test_migrations.py`): после upgrade `elements = '[]'`,
    `km_waste = 0.0500`, `UPDATE shop_settings SET km_waste = 0.6` → `IntegrityError`; downgrade убирает колонки.
- [ ] **Step 2:** `REMOTE pytest -q tests/test_intake_elements_accept.py tests/test_migrations.py` — FAIL.
- [ ] **Step 3:** реализация (до задачи 4 проверка позиций в `replace_inquiry_elements` — локальная: каждая марка
  позиции `mass_source == "parts"` есть среди элементов, иначе `inquiry_error("marks", "unknown_mark", position=i)`),
  фикстура, README.
- [ ] **Step 4:** `REMOTE pytest -q tests/test_intake_elements_accept.py tests/test_migrations.py tests/test_inquiry_intake.py
  tests/test_inquiry_intake_accept.py tests/test_inquiry_intake_edits.py tests/test_inquiry_metal.py tests/test_registry.py` — PASS.
- [ ] **Step 5:** `commit-msg-43-task3.txt` — `feat(inquiries): план 43 задача 3 — приём ведомости элементов`.

### Task 4: Массы марок из элементов в позициях по тоннажу и в заказе

**Files:**
- Modify: `src/bulat/services/inquiry_metal.py` (`_mark_totals`, `mark_masses`, `resolve_part_masses`, `position_facts`,
  `MetalContext.elements`, `metal_context`, `inquiry_metal_state`, `replace_inquiry_elements` — на общую проверку),
  `src/bulat/services/inquiries.py` (`check_inquiry_update`, `_quote_input`, `state_from_context`, `inquiry_state`),
  `src/bulat/services/inquiry_review.py` (`create_order_from_inquiry`)
- Test: `tests/test_inquiry_elements_positions.py`

**Interfaces:**
- Consumes: `elements_from_json`, `ElementLine` (задача 1); `accept_km` (задача 3).
- Produces: `_mark_totals(parts, elements=()) -> dict[str, tuple[Decimal, int | None]]` (у элемента штук нет — `None`);
  `mark_masses(parts, elements=()) -> list[dict]` (`pieces: None` для элементов);
  `resolve_part_masses(positions, parts, elements: Sequence[ElementLine] = ()) -> tuple[tuple[Position, ...], list[dict]]`;
  `position_facts(positions, parts, elements=())` — при штуках `None` `pieces` и `pieces_per_t` равны `None`;
  `MetalContext.elements: list[ElementLine]` (из `inquiry.elements`). Заказ из заявки с элементами создаётся без
  деталей, `mass_t` — по маркам.

- [ ] **Step 1: Тесты** `tests/test_inquiry_elements_positions.py`:
  - `test_marks_come_from_elements`: `GET /inquiries/{id}` после `accept_km` → `marks` из 7 записей, `{"mark": "К1",
    "mass_t": "0.515", "pieces": None}` среди них.
  - `test_tonnage_from_element_marks`: позиция `{**TONNAGE, "mass_source": "parts", "marks": ["К1", "К2"]}` →
    `position_facts[0]["mass_t"] == "1.129"`, `pieces is None`, `pieces_per_t is None`; `unassigned_marks` — 5 марок.
  - `test_unknown_and_reused_element_marks`: марка `"Х9"` → 422 `unknown_mark`; две позиции с `"К1"` → `mark_reused`.
  - `test_order_from_km_inquiry_takes_mass_from_elements` (помощники подтверждения из `tests/test_inquiry_order.py`):
    `mass_t` заказа `"1.129"`, деталей заказа нет.
- [ ] **Step 2:** `REMOTE pytest -q tests/test_inquiry_elements_positions.py` — FAIL.
- [ ] **Step 3:** реализация; все вызывающие передают элементы заявки.
- [ ] **Step 4:** тот же прогон + `tests/test_inquiries.py tests/test_inquiry_metal.py tests/test_inquiry_order.py
  tests/test_inquiry_review.py tests/test_intake_elements_accept.py` — PASS.
- [ ] **Step 5:** `commit-msg-43-task4.txt` — `feat(inquiries): план 43 задача 4 — масса позиций из марок КМ`.

### Task 5: Строка металла `metal_elements`, настройка `km_waste`, отпечаток, КП

**Files:**
- Modify: `src/bulat/quoting/model.py` (`MetalInput`), `src/bulat/quoting/calc.py` (`_metal_lines`),
  `src/bulat/quoting/fingerprint.py` (`_metal_payload`), `src/bulat/services/inquiry_metal.py` (`price_elements`,
  `elements_fingerprint`, `MetalContext.quote_input/state`, `metal_context`, `check_inquiry_metal`, `set_metal_markup`),
  `src/bulat/services/quote_refs.py` (`km_waste_value`), `src/bulat/api/schemas.py` (`MetalMarkupInput`),
  `src/bulat/api/serialize.py` (`metal_markup_payload`), `src/bulat/api/routers/settings.py`, `src/bulat/offers/documents.py`
  (`_LINE_LABELS`, `_extra_line_source`, `_tonnage_source`), `README.md` (смета: `metal_elements`, `elements_present`,
  настройка `km_waste`)
- Test: `tests/test_quoting_calc.py`, `tests/test_quoting_fingerprint.py`, `tests/test_inquiry_elements_metal.py` (новый),
  `tests/test_offer_documents.py`

**Interfaces:**
- Consumes: `ElementLine`, `MetalContext.elements` (задачи 1, 4); `Rules.rule_for`, `Rule.price_per_tonne`.
- Produces: `@dataclass(frozen=True) ElementPrice(mark: str, profile: str, steel: str, total_kg: Decimal,
  price_per_tonne: Decimal | None, price_source: str, amount: Decimal | None)`;
  `price_elements(elements, rules: Rules, km_waste: Decimal) -> tuple[list[ElementPrice], Decimal | None]` (вторая
  часть — сумма закупки, `None`, если есть цена `None`); `elements_fingerprint(prices, km_waste) -> str` (sha256
  канонического JSON марок, масс, цен и `km_waste`); `MetalInput.has_elements: bool = False`,
  `MetalInput.elements_fingerprint: str | None = None` (закупка — в `purchase`, нехватка — в `missing`);
  `MetalContext.km_waste: Decimal`; `state()` добавляет `"elements": [{mark, profile, steel, total_kg, price_per_tonne,
  price_source, amount}]`, `"km_waste": "0.0500"`, `"elements_purchase": str | None`.
- `km_waste_value(value) -> Decimal` — `_reference_decimal(value, quantum=Decimal("0.0001"), maximum=Decimal("0.5"))`;
  `set_metal_markup(s, actor, value: Decimal | None, *, km_waste: Decimal | None = None) -> ShopSettings` (действие
  `shop.metal_markup`); `MetalMarkupInput`: оба поля необязательны, хотя бы одно, иначе `invalid_request`; GET/PUT
  `/settings/metal-markup` → `{"metal_markup": "0.0000", "km_waste": "0.0500"}`.
- КП: `_LINE_LABELS["metal_elements"] = "металл по ведомости элементов"`; источник строки — `f"по ведомости элементов КМ,
  с отходом {N} %"`, `N` = `km_waste × 100` без хвостовых нулей из `snapshot["metal"]["km_waste"]`;
  `_tonnage_source(..., elements: bool = False)` пишет «ведомость элементов КМ, марка …» вместо «ведомость деталей».

- [ ] **Step 1: Тесты:**
  - `tests/test_quoting_calc.py`: `test_metal_elements_line_shop` — `MetalInput(MetalMode.SHOP, "no_splice",
    Decimal("0.1"), Decimal("52185.00"), 0, Decimal(0), None, None, has_parts=False, has_elements=True)` с позицией по
    тоннажу → одна строка металла `metal_elements`, origin `reference`, сумма `57403.50`, `metal_manual` нет;
    `test_metal_elements_missing_price` (`purchase=None`, `missing="no_metal_price"`) → сумма `0.00`, `complete is False`;
    `test_customer_mode_with_elements_has_no_metal_line`.
  - `tests/test_quoting_fingerprint.py`: `test_elements_fingerprint_in_metal_payload` — другой `elements_fingerprint`
    или `purchase` меняют `inquiry_fingerprint`.
  - `tests/test_inquiry_elements_metal.py` (правила: по умолчанию `price_per_tonne` 90000, правило
    `("Гн.□150×6", None)` 100000; наценка 0; `km_waste` по умолчанию):
    `test_element_prices_and_sources` — К1 `amount "52185.00"`, `price_source "rule"`; К2 `"59724.00"`, `"default"`;
    строка сметы `metal_elements` = сумма марок; `test_missing_price_blocks_metal_total` — цены по умолчанию нет → строка
    `0.00`, `missing "no_metal_price"`, `complete false`, у марок без правила `amount null`;
    `test_manual_metal_refused_with_elements` → 422 `elements_present`; сумма, введённая до приёма, остаётся в
    `metal_manual_amount`, строки `metal_manual` нет; `test_rule_or_waste_change_marks_confirmed_quote_stale` — после
    подтверждения смена цены правила → `references_changed true`; то же для `km_waste`;
    `test_km_waste_setting` — PUT `{"km_waste": "0.08"}` → GET `"0.0800"`, наценка прежняя; `"0.6"` → 422; журнал
    `shop.metal_markup`; роль staff → 403.
  - `tests/test_offer_documents.py`: `test_metal_elements_source_text` → `"по ведомости элементов КМ, с отходом 5 %"`;
    позиция «из марок» при элементах → `"ведомость элементов КМ, марка К1"`.
- [ ] **Step 2:** `REMOTE pytest -q tests/test_quoting_calc.py tests/test_quoting_fingerprint.py tests/test_inquiry_elements_metal.py tests/test_offer_documents.py` — FAIL.
- [ ] **Step 3:** реализация; README.
- [ ] **Step 4:** тот же прогон + `tests/test_inquiry_metal.py tests/test_inquiry_metal_acceptance.py tests/test_quote_refs.py
  tests/test_services_settings.py tests/test_inquiries.py tests/test_inquiry_review.py tests/test_web_quote_keys.py` — PASS;
  затем полный `REMOTE pytest -q` — только известные падения.
- [ ] **Step 5:** `commit-msg-43-task5.txt` — `feat(quoting): план 43 задача 5 — металл по ведомости элементов`.

### Task 6: Веб — экран разбора

**Files:**
- Modify: `web/src/intake/types.ts` (`ELEMENT_FIELDS`, `kind: "spec" | "elements" | "unknown"`, `map_columns.kind`),
  `web/src/intake/table-editor.tsx` (`ColumnMapForm`: выбор «Вид таблицы» — «Ведомость деталей» / «Ведомость элементов»,
  поля и обязательность по виду: элементы — марка и общий вес или вес + количество; `MarkForm` только для `spec`),
  `web/src/intake/intake-table.tsx` (колонки `ELEMENT_FIELDS` для `elements`, правка строк и для `elements`),
  `web/src/intake/row-editor.tsx` (поля по виду таблицы), `web/src/intake/labels.ts` (`FLAG_CODES` + `mixed_kinds`,
  `mixed_profiles`, `bad_mark`; подпись поля `mark`), `web/src/intake/intake-page.tsx` (текст подтверждения при
  элементах), `web/src/intake/api.ts` (`acceptIntake` → `{parts, elements}`), `web/src/i18n/ru.ts`
- Test: `table-editor.test.tsx`, `intake-table.test.tsx`, `row-editor.test.tsx`, `labels.test.ts`, `intake-page.test.tsx`

**Interfaces:**
- Consumes: `IntakeMapColumns.kind`, вид `elements`, коды пометок, ответ `accept` (задачи 1–3).
- Тексты: `intake.kind.spec` «Ведомость деталей», `intake.kind.elements` «Ведомость элементов»,
  `intake.field.mark` «Марка элемента», `intake.flag.mixed_kinds` «В разборе и детали, и элементы: исключите один вид»,
  `intake.flag.mixed_profiles` «У марки несколько профилей: цена по профилю первой строки»,
  `intake.flag.bad_mark` «Недопустимое имя марки», `intake.accept.text_elements` «Массы марок заменят ведомость деталей
  и раскрой заявки».

- [ ] **Step 1: Тесты:** `maps unknown table as elements` (тело `map_columns` с `kind: "elements"`, без длины —
  отправка разрешена; без массы — ошибка у формы); `elements table shows element columns and edits rows`
  (`set_fields` с полем `total`); `row editor offers element fields only`; `every server flag code has text`
  (новые коды); `accept dialog mentions marks replace parts when elements present`.
- [ ] **Step 2:** `npm --prefix web test -- src/intake` — FAIL.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS.
- [ ] **Step 5:** `commit-msg-43-task6.txt` — `feat(web): план 43 задача 6 — ведомость элементов в разборе`.

### Task 7: Веб — карточка заявки (позиции, металл) и настройка отхода

**Files:**
- Modify: `web/src/inquiries/types.ts` (`MarkMass.pieces: number | null`; `metal.elements?`, `metal.km_waste?`,
  `metal.elements_purchase?` — у старых снимков их нет), `web/src/inquiries/metal-block.tsx` (таблица марок; ручная
  сумма скрыта при элементах), `web/src/inquiries/tonnage-form.tsx` (подпись «Из марок», пустой список),
  `web/src/inquiries/positions-block.tsx` (штуки `null`), `web/src/settings/tariffs-tab.tsx` (`QuoteDefault` для
  `km_waste` рядом с наценкой, ввод в процентах, 0–50, до двух знаков), `web/src/test/fixtures/metal-markup.json`
  (+ `"km_waste": "0.0500"`), `web/src/i18n/ru.ts`
- Test: `metal-block.test.tsx`, `tonnage-form.test.tsx`, `positions-block.test.tsx`, `web/src/settings/quoting.test.tsx`

**Interfaces:**
- Consumes: `metal.elements`, `metal.km_waste`, `metal.elements_purchase`, строка `metal_elements`, `marks[].pieces = null`,
  `/settings/metal-markup` с `km_waste` (задачи 4–5).
- Тексты: `inquiry.line.metal_elements` «Металл по ведомости элементов», `inquiry.edit.parts` «Из марок»,
  `inquiry.card.metal.no_parts` «Марок нет: загрузите ведомость деталей или элементов», `inquiry.reason.elements_present`
  «Металл рассчитывается по ведомости элементов.», `inquiry.card.metal.price_source.rule` «по правилу»,
  `inquiry.card.metal.price_source.default` «по умолчанию», `inquiry.card.metal.no_price` «нет цены тонны»,
  `inquiry.card.metal.elements_total` «С отходом {waste} % и наценкой {markup} %: {amount}»,
  `settings.tariffs.km_waste` «Отход при оценке по КМ, %».

- [ ] **Step 1: Тесты:** `metal block lists marks with price source and total` (колонки марка, профиль, сталь, масса,
  цена тонны + источник словами, сумма; итог из строки `metal_elements`); `mark without price shows warning badge and
  no total`; `manual metal hidden when elements present`; `tonnage form labels mark source and shows element marks
  without pieces`; `old snapshot without elements renders`; `km waste saved as fraction` (ввод `8` → тело
  `{"km_waste": "0.08"}`; `60` → ошибка у поля).
- [ ] **Step 2:** `npm --prefix web test -- src/inquiries src/settings` — FAIL.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — PASS; `REMOTE pytest -q tests/test_web_fixtures.py` —
  только известное падение.
- [ ] **Step 5:** `commit-msg-43-task7.txt` — `feat(web): план 43 задача 7 — металл и марки по КМ в карточке`.

## Проверка на пилоте (контроллер, после слияния)

Повторный приём пилотного PDF в заявке пилота: t5 — `elements`, «Р» без веса блокирует; после исключения или ввода
веса разбор принимается, марки видны в выборе позиции, строка `metal_elements` считается при заполненных правилах
материалов.

## Отклонения от спецификации

- «Настройки → Металл» в вебе нет: отход ставится во вкладке «Тарифы» рядом с «Наценкой на металл» (тот же маршрут и
  действие `shop.metal_markup`).
- Слова шапки из спецификации («примечаниеобщийвескг») сравниваются через `element_key` (без скобок, запятых и хвоста
  единицы): `norm_header` оставляет «(» и «,», и «Примечание (Общий вес, кг)» иначе не совпадёт.
