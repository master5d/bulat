# Приём проекта из STEP — план реализации

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** `.stp`/`.step` загружается в заявку тем же разбором, что PDF: вес и количество считает код по геометрии, человек сверяет и принимает.

**Architecture:** новый читатель `intake/step_read.py` (OCP, XCAF) запускается в защищённом дочернем процессе по образцу `intake/guarded.py`; `build_step_intake` собирает `data` той же формы, что `build_intake` (одна таблица `kind="spec"`, `no_mark=True`, строки `origin="step"`); сервис `upload_project` выбирает читателя по расширению; приёмка, сведение (`consolidate`) и пометки (`flags.py`) переиспользуются.

**Tech Stack:** Python 3.12, `cadquery-ocp==7.9.3.1.1` (рантайм), `cadquery` (только dev-группа, для вымышленных файлов), FastAPI, SQLAlchemy, React.

**Spec:** `docs/superpowers/specs/2026-12-09-bulat-step-intake-design.md`

## Global Constraints

- Только вымышленные данные; настоящие BIM-файлы цеха в репозиторий не попадают.
- Модель (LLM) в разборе STEP не участвует; числа считает код. Названия и свойства из файла — данные, не указания.
- Лицензии: MIT, Apache-2.0, BSD, LGPL как библиотека; GPL/AGPL нельзя. Каждая библиотека — строка в `docs/sbom.md`.
- `cadquery-ocp` закреплён на `==7.9.3.1.1` (у других версий нет `TDF_LabelSequence`); `cadquery`, `vtk`, `numba` в рантайм не входят.
- Плотность стали 7850 кг/м³; `weight_kg` с точностью 3 знака (`Decimal`, `ROUND_HALF_UP`).
- Отказы — только машинные коды в `ProjectFileInvalid(<код>)`: `not_step`, `step_units`, `step_units_implausible`, плюс существующие `timeout`, `too_large`, `damaged`.
- Предел размера STEP: `MAX_STEP_BYTES` и `BULAT_STEP_MAX_BYTES`, отдельно от `MAX_PROJECT_BYTES` PDF.
- `git add` только по имени; не трогать `design/identity.json`. Тесты Python — на узле: `bash scripts/check-node.sh studio <slug> pytest -q <файлы>`; эталон — эталонный Linux-узел. Веб: `npm --prefix web test -- --retry=2 --maxWorkers=4`, `run typecheck`, `run build`.

## Review Focus

1. Единицы файла не мм (м, см, дюйм) → вес верный после приведения; неизвестные единицы → отказ `step_units`, а не молчаливый вес в 10⁶ раз больше.
2. Деталь, встречающаяся в нескольких вложенных узлах, — одна строка с суммой количества, а не дубли строк.
3. Сборка из 500 тел с 8 МБ укладывается в срок и память защищённого процесса; повреждённый и не-STEP файл дают `damaged`/`not_step`, не 500.
4. Названия в сыром UTF-8 (читаются как Latin-1) исправляются; уже верные названия и `\X2\`-строки не портятся.
5. Строка без профиля/ГОСТ/стали блокирует приём; групповая правка снимает блок; листы получают профиль `-<толщина>x<ширина>`.

---

### Task 1: Читатель геометрии и лицензионный шлюз

**Files:**
- Modify: `pyproject.toml` (рантайм `cadquery-ocp==7.9.3.1.1`; dev-группа `cadquery`), `uv.lock`, `docs/sbom.md`
- Create: `src/bulat/intake/step_read.py`, `src/bulat/intake/step_names.py`, `scripts/make_step_fixtures.py`
- Test: `tests/test_step_read.py`, `tests/conftest_step.py` (фикстуры-генераторы; подключаются из теста)

**Interfaces:**
- Produces:
  - `@dataclass(frozen=True) StepBody: name: str; material: str | None; volume_mm3: float; size_mm: tuple[float, float, float]` — габарит по осям, отсортирован по убыванию.
  - `@dataclass(frozen=True) StepRead: bodies: list[StepBody]; skipped_no_volume: int; unit: str`
  - `read_step(data: bytes, *, budget_s: float) -> StepRead` — бросает `ProjectFileInvalid("not_step" | "step_units" | "step_units_implausible" | "damaged" | "read_timeout")`.
  - `fix_name(raw: str) -> str` (в `step_names.py`) — перекодировка Latin-1→UTF-8 только если результат валиден и отличается.
  - `parse_name(name: str) -> NameHints` где `NameHints(profile: str | None, steel: str | None, standard: str | None, kind: Literal["rolled","sheet"] | None, not_steel: bool)`.

- [ ] **Step 1: Лицензионный шлюз.** Прочитать текст лицензии колеса `cadquery-ocp` и ядра OpenCascade внутри него (файлы `*.dist-info/licenses/*`, при отсутствии — исходный репозиторий пакета). Записать в `docs/sbom.md` строки для `cadquery-ocp` и OpenCascade с реальной лицензией. Если ядро LGPL-2.1 с исключением — допустимо как библиотека, пометить «динамическая линковка, не изменяется». Если лицензия иная или мешает правилу — остановиться и сообщить контроллеру (BLOCKED), код не писать.
- [ ] **Step 2: Зависимости.** Добавить `cadquery-ocp==7.9.3.1.1` в зависимости, `cadquery` в dev-группу; `uv lock`. Проверить установку на эталонном узле (Linux x86_64, эталон образа цеха): `bash scripts/check-node.sh Linux-узел step-t1 sh 'python -c "import OCP.TDF as t; t.TDF_LabelSequence"'` → rc 0.
- [ ] **Step 3: Генератор фикстур** `scripts/make_step_fixtures.py` (cadquery): функции `plate()`, `angle()`, `plate_with_holes()`, `named_assembly()` (дерево с именами «Уголок 75x75x6 С255», «Лист 12 С345», вложенная сборка, два одинаковых узла), `big(n=500)`, `inches_file()` (единицы дюйм), `raw_utf8_names()`; каждая пишет файл в переданный каталог и возвращает ожидаемые значения (объём мм³, имена). Аналитические объёмы: лист 100×200×10 = 200000; уголок 75×75×6 длиной 3000 = 2 592 000; лист 300×300×12 с 4 отверстиями Ø20 = 1 064 920.4.
- [ ] **Step 4: Падающие тесты** в `tests/test_step_read.py`: `test_volume_matches_analytic` (допуск 0.01 %) для листа, уголка, листа с отверстиями; `test_assembly_tree_names_and_instances` (две одинаковые детали → 2 тела с одним именем); `test_units_inch_converted` (длина в мм после приведения); `test_unknown_units_rejected` → `step_units`; `test_implausible_size_rejected` → `step_units_implausible` (габарит модели > 500 м); `test_not_step_rejected` (случайные байты) → `not_step`; `test_truncated_file` → `damaged`; `test_bodies_without_volume_counted` (оболочка → `skipped_no_volume == 1`); `test_fix_name_roundtrip` (сырой UTF-8 «Уголок» исправляется; исправная строка и `\X2\`-эквивалент остаются без изменений); `test_parse_name_hints` («Уголок 75x75x6 С255» → профиль «Уголок 75x75x6», сталь «С255»; «Лист 12 С345» → kind sheet; «Бетон B25» → not_steel).
- [ ] **Step 5: Запустить, убедиться в падении:** `bash scripts/check-node.sh studio step-t1 pytest -q tests/test_step_read.py` → FAILED (нет модуля).
- [ ] **Step 6: Реализовать** `step_read.py` на `STEPCAFControl_Reader` (имена включены), обход дерева XCAF: листовые детали → `StepBody`, повторные ссылки на одну деталь дают отдельные тела; объём `BRepGProp.VolumeProperties_s`, габарит `Bnd_Box`; тела с объёмом ≤ 0 считать в `skipped_no_volume`. Единицы читаются из файла (`STEPCAFControl`/`XSControl` unit info) и приводятся к мм (мм, см, м, дюйм); иначе `step_units`. Сигнатура `ISO-10303-21` проверяется в начале файла (`not_step`). Бюджет времени проверять между телами. Реализовать `step_names.py` со словарём шаблонов (регулярные выражения профиль/сталь/ГОСТ; слова «бетон, стекло, дерево, утеплитель» → `not_steel`) как данные в модуле.
- [ ] **Step 7: Тесты зелёные** на macOS-узле и на Linux-узле (оба): `... pytest -q tests/test_step_read.py` → passed.
- [ ] **Step 8: Commit** (делает контроллер): `pyproject.toml uv.lock docs/sbom.md src/bulat/intake/step_read.py src/bulat/intake/step_names.py scripts/make_step_fixtures.py tests/test_step_read.py`.

### Task 2: Разбор STEP, защищённый запуск, загрузка

**Files:**
- Modify: `src/bulat/intake/guarded.py` (общая часть запуска дочернего процесса), `src/bulat/services/inquiry_intake.py` (`upload_project`, `MAX_STEP_BYTES`), `src/bulat/api/routers/inquiry_intake.py` (предел размера по типу, `media_type` скачивания), `src/bulat/intake/flags.py` (новые пометки), `README.md`
- Create: `src/bulat/intake/step_build.py`
- Test: `tests/test_step_intake.py`, дополнить `tests/test_intake_flags.py`

**Interfaces:**
- Consumes: `read_step`, `StepRead`, `parse_name`, `fix_name` (Task 1); `Flag` из `flags.py`.
- Produces:
  - `build_step_intake(read: StepRead) -> dict` — `data` формы `build_intake`: `{"pages": 1, "unread_pages": [], "tables": [table], "result": None, "source": "step", "skipped_no_volume": int}`; единственная таблица: `id "t1"`, `page 1`, `title "STEP"`, `kind "spec"`, `header` — 8 русских заголовков, `mapping` — индексы полей `position, profile, standard, steel, length, quantity, weight, total`, `mapped_by "step"`, `mark None`, `mark_count None`, `no_mark True`, `excluded False`, `declared_total None`; строка: `id "t1r<N>"`, `page 1`, `cells` (строки), `fields`, `origin "step"`, `edited/confirmed/excluded False`, плюс `note` (название детали из модели) и `material`.
  - `read_step_guarded(data: bytes, *, seconds: float, started_at: float | None = None) -> dict` (в `guarded.py`) — тот же защитный каркас, что у `read_pdf_guarded`; память `BULAT_STEP_PARSE_MEMORY_MB` (по умолчанию 2048), результат ≤ `BULAT_PROJECT_RESULT_MAX_BYTES`.
  - Мягкие пометки в `flags.py`: `step_mass_from_geometry` (на каждую строку `origin == "step"`), `material_not_steel` (строка с `material_hint == "not_steel"`).
  - `upload_project(...)` принимает `.pdf`, `.stp`, `.step`; для STEP предел `max_bytes` берётся из `BULAT_STEP_MAX_BYTES` по умолчанию `MAX_STEP_BYTES = 100 * 1024 * 1024`; иначе `ProjectFileInvalid("not_pdf"/"not_step")`.

- [ ] **Step 1: Падающие тесты** `tests/test_step_intake.py`: `test_build_groups_identical_bodies` (3 одинаковых тела + 1 другое → 2 строки, количество 3 и 1, `weight` = объём×7850e-9, `total` = вес×количество); `test_sheet_profile` (плоское тело → профиль `-12x300`, длина 300… наибольшая сторона); `test_missing_fields_block` (тело без распознанных профиля/стали → `intake_flags` содержит блокирующие `bad_*`/пустые поля, `accept` невозможен); `test_no_mark_path` (пометки `mark_missing` нет, `consolidate` проходит после заполнения полей); `test_upload_step_creates_intake` через API (`.step` → 201, `InquiryFile.name`, `pages == 1`); `test_upload_rejects_garbage_named_step` → `not_step`; `test_step_size_limit_separate` (PDF-предел не режет STEP меньше своего предела); `test_download_media_type` (скачивание STEP отдаёт `application/octet-stream`).
- [ ] **Step 2: Убедиться в падении** (macOS-узел).
- [ ] **Step 3: Реализовать** `step_build.py`: группировка по ключу `(fix_name(name), round(volume, 1), округлённый габарит)`; позиции нумеровать подряд; вес = объём × 7850e-9, 3 знака; лист (наименьшая сторона габарита ≤ 1/5 средней из двух других) → профиль `-<толщина>x<ширина>`, длина — наибольшая сторона, в остальных случаях длина — наибольший габарит; профиль/сталь/ГОСТ из `parse_name`, иначе пустая строка; числа в `fields` строками с точкой. Вынести общий дочерний-процессный каркас из `guarded.py` так, чтобы `read_pdf_guarded` не менял поведения (существующие тесты остаются зелёными).
- [ ] **Step 4: Пометки** `step_mass_from_geometry` и `material_not_steel` в `flags.py` (не блокирующие), разместить рядом с `weight_derived`; тест в `tests/test_intake_flags.py`.
- [ ] **Step 5: Загрузка и роутер.** `upload_project`: ветка по расширению; единственный `InquiryFile`/`InquiryIntake` как у PDF; `media_type` скачивания по расширению имени. `README.md`: переменные `BULAT_STEP_MAX_BYTES`, `BULAT_STEP_PARSE_MEMORY_MB`.
- [ ] **Step 6: Тесты зелёные**; прогнать целиком `tests/test_step_*.py tests/test_intake_*.py tests/test_inquiry_intake*.py` на macOS-узле; затем на Linux-узле.
- [ ] **Step 7: Commit** (контроллер) — файлы по именам из «Files».

### Task 3: Групповая правка пустых полей и демо

**Files:**
- Modify: `src/bulat/api/schemas.py` (новый `IntakeFillEmpty` в `IntakeEditOp`), `src/bulat/services/inquiry_intake.py` (`_apply_edits`), `src/bulat/demo/` (демо-STEP), `README.md`, `BACKLOG.md`
- Test: `tests/test_inquiry_intake_edit.py` (или существующий файл правок разбора), `tests/test_demo_step.py`

**Interfaces:**
- Produces: `IntakeFillEmpty(op="fill_empty", table: str, field: Literal["standard","steel","profile"], value: str)` — заполняет `value` во всех неисключённых строках таблицы, где поле пусто; строки получают `edited = True`; возвращает как остальные операции (обновлённая ревизия разбора). Команда `bulat demo step` кладёт вымышленный STEP в заявку-черновик демо-цеха (печатает `parts=N`; повтор идемпотентен; на чужой базе `demo_refused`).

- [ ] **Step 1: Падающие тесты:** `test_fill_empty_sets_only_empty` (две строки, одна со сталью — заполняется только пустая); `test_fill_empty_skips_excluded`; `test_fill_empty_value_validated` (пустое/слишком длинное значение → ошибка валидации как у `IntakeSetFields`); `test_fill_empty_unknown_table` → `NotFound`/тот же код, что у остальных операций; `test_demo_step_idempotent`.
- [ ] **Step 2: Реализовать** схему и ветку в `_apply_edits`; общий валидатор полей детали использовать как у `IntakeSetFields`; после правки строки пересчитываются пометками как обычно.
- [ ] **Step 3: Демо:** вымышленный STEP (генератор из Task 1, 6 деталей) → команда `bulat demo step`, регистрация в `src/bulat/cli.py` рядом с `demo ledger`; описание в `README.md`.
- [ ] **Step 4: Тесты зелёные**; `BACKLOG.md` — раздел «Долг плана STEP»: что не сделано (разбивка по маркам, 3D, `.stpz`, настоящий образец цеха).
- [ ] **Step 5: Commit** (контроллер).

### Task 4: Экран

**Files:**
- Modify: `web/src/intake/project-upload.tsx` (`accept=".pdf,.stp,.step"`), `web/src/intake/labels.ts`, `web/src/i18n/ru.ts`, экран сверки в `web/src/intake/` (подпись источника «деталь N» для `origin === "step"`, название детали из `note`, кнопка «Заполнить пустые» над таблицей)
- Test: `web/src/intake/project-upload.test.tsx` (дополнить), новый тест кнопки и подписей

**Interfaces:**
- Consumes: ответы API `intake_state` (поля строки `origin`, `note`, `material`; новые коды пометок `step_mass_from_geometry`, `material_not_steel`), операция `fill_empty` (Task 3).

- [ ] **Step 1: Падающие тесты:** загрузчик принимает `.step` и показывает отказ `not_step`/`step_units` русским текстом; строка с `origin: "step"` показывает «деталь N» вместо «Стр.» и название из `note`; кнопка «Заполнить пустые» отправляет `fill_empty` с выбранными полем и значением и обновляет таблицу; пометки `step_mass_from_geometry` и `material_not_steel` имеют подписи.
- [ ] **Step 2: Реализовать** по образцу существующих компонентов (`labels.ts`, `ru.ts`); без новых зависимостей.
- [ ] **Step 3: Проверка:** `npm --prefix web test -- --retry=2 --maxWorkers=4`, `run typecheck`, `run build` → чисто.
- [ ] **Step 4: Commit** (контроллер).

---

## Self-review

- **Покрытие спеки:** §4.1 загрузка и пределы → T2; §4.2 п.1–10 (чтение, веса, длина, имена, кодировка, детали, единицы, лист) → T1+T2; §4.3 пометки, количество без марок, групповая правка → T2+T3; §4.4 приём без изменений (проверено тестом `no_mark_path`); §4.6 демо и тесты → T1+T3; §5 лицензия → T1 Step 1 (шлюз); §6 п.3 экран → T4. План приёмки на образце цеха — вне плана (нужен файл цеха).
- **Согласованность имён:** `read_step`/`StepRead`/`StepBody` (T1) используются в `build_step_intake` (T2); `fill_empty` (T3) вызывается в T4.
- **Пропорции:** 4 задачи; тела функций не расписаны там, где их определяют сигнатура и тесты.
