# План 17. Приём проекта из PDF — ядро

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [x]`) syntax for tracking.

**Goal:** заявка-черновик принимает PDF проекта: таблицы спецификаций читаются из текстового слоя, сводятся по
отправочным маркам, сверяются через API и принимаются в ведомость деталей заявки. Без модели и без экрана.

**Architecture:** чистое ядро `bulat.intake` (чтение таблиц из PDF, опознание колонок словарём, пометки, сведение)
не знает о базе. Сервис `services/inquiry_intake.py` хранит файл и разбор (JSONB), применяет правки сверки и при
приёме зовёт существующий `replace_inquiry_parts`. Пометки не хранятся, а вычисляются из данных разбора при каждом
чтении. Проверки полей детали выносятся из разбора `.xlsx` в общий валидатор.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic (миграция 0014), `pdfplumber` (MIT; тянет `pdfminer.six`
MIT, `pypdfium2` BSD-3-Clause/Apache-2.0, `Pillow` MIT-CMU, `cryptography` Apache-2.0 OR BSD-3-Clause,
`charset-normalizer` MIT — по метаданным PyPI на 2026-11-25).

**Spec:** `docs/superpowers/specs/2026-11-25-bulat-project-intake-design.md` (§4.1, §4.2, §4.5, §4.6, §5).

## Global Constraints

- Данные только вымышленные; имён, сумм, порогов и изделий реальных цехов в коде, тестах и PDF нет.
- Clean-room; без GPL/AGPL. Зависимости, `uv.lock`, `docs/sbom.md` и тестовые PDF меняет только контроллер
  (задача 0); делегаты их не трогают.
- Сервер модель не зовёт. В этом плане модели нет вовсе: неопознанная таблица остаётся неопознанной.
- Содержимое PDF — недоверенные данные: текст из файла нигде не исполняется и не попадает в журнал целиком.
- Байты файла в журнал не пишутся.
- `PartLine`, таблица `inquiry_parts`, отпечаток ведомости и поведение загрузки `.xlsx` не меняются.
- Агент не загружает, не правит и не принимает разбор; новые адреса в `AGENT_READABLE` не добавляются.
- Проверки из корня: `uv run --offline pytest -q`, `npm --prefix web test -- --maxWorkers=2`,
  `npm --prefix web run typecheck`.
- Делегаты не коммитят и не пушат; шаг «Commit» выполняет контроллер.

## Данные разбора (решения плана)

`inquiry_intakes.data` — JSONB такой формы; все числа полей — строки, как прочитаны или введены:

```json
{
  "pages": 3,
  "unread_pages": [3],
  "tables": [{
    "id": "t1", "page": 1, "title": "Спецификация стали. Марка Ф1",
    "kind": "spec",
    "header": ["Поз.", "Профиль", "..."],
    "mapping": {"position": 0, "profile": 1, "standard": 2, "steel": 3, "length": 4, "quantity": 5,
                "weight": 6, "total": 7},
    "mapped_by": "dictionary",
    "mark": "Ф1", "mark_count": null, "excluded": false,
    "declared_total": "294.45",
    "rows": [{
      "id": "t1r1", "cells": ["1", "Труба 140x140x5", "..."],
      "fields": {"position": "1", "profile": "Труба 140x140x5", "standard": "ГОСТ 30245-2003", "steel": "С355",
                 "length": "12300", "quantity": "1", "weight": "254.49", "total": "254.49"},
      "origin": "text", "edited": false, "confirmed": false, "excluded": false
    }]
  }],
  "result": null
}
```

- `kind`: `"spec"` (обязательные колонки опознаны) или `"unknown"` (в таблице есть числа, колонки не опознаны;
  `mapping` и `fields` строк — `null`). Таблицы без чисел в разбор не попадают.
- `mapped_by`: `"dictionary"`, `"shop"` (запомненная разметка цеха), `"human"`, позже `"model"`.
- `origin`: `"text"`; `"vision"` появится в плане 18, но пометка и блокировка для него делаются сейчас.
- Обязательные поля строки: `position`, `profile`, `steel`, `length`, `quantity` и хотя бы одно из `weight`
  (масса детали) и `total` (масса общая). `standard` может быть пустым, как в `.xlsx`.
- Нормализация чисел при чтении: пробелы-разделители тысяч убираются, запятая → точка. Не число — значение
  остаётся как прочитано, пометку даст валидатор.
- `result` после приёма: `[{"position": 1, "rows": ["t1r1", "t2r3"]}]` — из каких строк собрана позиция.

**Пометки** (`code`, блокирует ли приём):

| Код | Где | Блок |
| --- | --- | --- |
| коды общего валидатора детали (`bad_position`, `profile_missing`, `bad_length`, …) | строка | да |
| `weight_missing` — нет ни `weight`, ни `total` | строка | да |
| `weight_derived` — масса детали получена делением `total` на `quantity` | строка | нет |
| `weight_mismatch` — `total ≠ quantity × weight` сверх 0,01 кг на штуку | строка | нет |
| `total_mismatch` — `declared_total` не равен сумме по строкам сверх 0,05 кг | таблица | нет |
| `duplicate_position` — позиция повторилась в таблице | строка | нет |
| `vision_row` — `origin == "vision"` и `confirmed == false` | строка | да |
| `mark_count_missing` — марка есть, числа марок нет | таблица | да |
| `mark_repeated` — та же марка у двух неисключённых таблиц | таблица | да |
| `double_count` — есть таблицы с маркой и таблица без марки | таблица без марки | да |
| `table_unknown` — `kind == "unknown"` | таблица | нет |
| `page_unread` — страница без текстового слоя | страница | нет |

Исключённые строки и таблицы пометок не дают и в ведомость не идут.

**Сведение.** Ключ позиции: (`profile`, `standard`, `steel`, `length`, масса детали). Количество = сумма
`quantity × mark_count` (у таблицы без марки множитель 1). Марки позиции: `(mark, quantity × mark_count)`,
одинаковые марки складываются. Порядок — по первому появлению; позиции нумеруются с 1. Масса детали: `weight`,
а если его нет — `total / quantity`, округление до 0,001 кг.

**Жизненный цикл.** Статусы `open`, `accepted`, `cancelled`. У заявки не больше одного `open`. Загрузка при
существующем `open` → 409 `intake_open`, с полем формы `replace=true` прежний становится `cancelled`. Правки и
приём — только для `open` и только пока заявка редактируема. Файл удаляется, если у него нет разбора `accepted`;
его разбор `open` при этом становится `cancelled`. У разбора свой счётчик `revision`: каждая правка шлёт
прочитанное значение, расхождение → 409 `intake_stale`.

## Review Focus

1. PDF-«бомба»: тысячи страниц или огромная таблица не вешают запрос (пределы страниц, строк и времени).
2. Запятая и пробел в числах: `1 450`, `254,49`, `1.450,5` — последнее не число, а не 1450,5.
3. Одна и та же деталь в двух марках с разным числом марок: количество и список марок позиции верны.
4. Общая ведомость и поэлементные таблицы в одном файле не дают двойного количества молча.
5. Правка строки после подтверждения или приёма; приём при изменившейся заявке.

---

### Task 0: Зависимости и тестовые PDF (контроллер, не делегат)

**Files:**
- Modify: `pyproject.toml`, `uv.lock`, `docs/sbom.md`
- Create: `scripts/make_intake_fixtures.py`, `tests/data/intake/README.md`, `tests/data/intake/two-marks.pdf`,
  `tests/data/intake/two-marks.xlsx`, `tests/data/intake/unknown-headers.pdf`, `tests/data/intake/bad-total.pdf`,
  `tests/data/intake/general-and-marks.pdf`, `tests/data/intake/continuation.pdf`,
  `tests/data/intake/scan-page.pdf`, `tests/data/intake/encrypted.pdf`, `tests/data/intake/total-only.pdf`,
  `src/bulat/demo/data/demo-project.pdf`

- [x] `pdfplumber` в зависимости, `reportlab` в dev-группу; `uv lock`; `uv run bulat sbom --write`; лицензии в
  SBOM — без GPL/AGPL.
- [x] Генератор пишет PDF по описаниям из одного словаря; шрифт с кириллицей передаётся путём, в репозиторий
  не кладётся. Содержимое каждого файла описано в `tests/data/intake/README.md` (таблицы, марки, ожидаемые числа):
  - `two-marks.pdf` — лист Ф1 (2 строки + «Итого»), лист Ф2 (2 строки, одна деталь совпадает с Ф1);
    `two-marks.xlsx` — эталонная ведомость при числе марок Ф1 = 2, Ф2 = 3;
  - `unknown-headers.pdf` — те же данные с заголовками, которых нет в словаре;
  - `bad-total.pdf` — «Итого» не сходится на 10 кг;
  - `general-and-marks.pdf` — таблица без марки и таблица марки Ф1;
  - `continuation.pdf` — таблица марки Ф1 продолжается на второй странице без шапки;
  - `scan-page.pdf` — страница с таблицей и страница-картинка без текстового слоя;
  - `total-only.pdf` — есть «масса общая», нет «массы детали»;
  - `encrypted.pdf` — с паролем;
  - `demo-project.pdf` — три листа: Ф1, Ф2 и лист-картинка.
- [x] Commit — `chore(plan17): pdfplumber, SBOM и вымышленные PDF для разбора проекта`.

### Task 1: Общий валидатор детали

**Files:**
- Create: `src/bulat/imports/part_fields.py`
- Modify: `src/bulat/imports/parts_table.py`
- Test: `tests/test_part_fields.py`, `tests/test_parts_table.py`, `tests/test_inquiry_metal.py`,
  `tests/test_materials_parts.py`

**Interfaces:**
- Produces: `check_part_fields(*, position: object, profile: object, standard: object, steel: object,
  length: object, quantity: object, weight: object) -> tuple[PartFields | None, list[str]]` — коды ошибок те же,
  что сейчас даёт `parse_parts_table` для строки (`bad_position`, `profile_missing`, `profile_too_long`,
  `standard_too_long`, `steel_missing`, `steel_too_long`, `bad_length`, `length_too_large`, `bad_quantity`,
  `quantity_too_large`, `bad_weight`, `weight_too_large`, `weight_too_precise`); `PartFields` — замороженный
  dataclass с типизированными значениями. `check_marks(marks: tuple[tuple[str, int], ...], quantity: int) -> bool`.

- [x] **Step 1:** `tests/test_part_fields.py` — по тесту на каждый код и на чистую строку; значения-строки с
  запятой и пробелом (`"254,49"`, `"1 450"`) принимаются так же, как сейчас их принимает разбор `.xlsx` (поведение
  снять с существующего кода и закрепить тестом, не менять).
- [x] **Step 2:** прогон — красный (`ImportError`).
- [x] **Step 3:** перенести проверки полей из `parse_parts_table` в `check_part_fields`; `parse_parts_table`
  зовёт его. Тексты и порядок ошибок `.xlsx` прежние.
- [x] **Step 4:** `uv run --offline pytest -q tests/test_part_fields.py tests/test_parts_table.py
  tests/test_inquiry_metal.py tests/test_materials_parts.py` зелёный без правок существующих тестов.
- [x] **Step 5: Commit** — `refactor(imports): общий валидатор полей детали (план 17, задача 1)`.

### Task 2: Чтение таблиц из PDF

**Files:**
- Create: `src/bulat/intake/__init__.py`, `src/bulat/intake/pdf_tables.py`
- Modify: `src/bulat/errors.py`
- Test: `tests/test_intake_pdf_tables.py`

**Interfaces:**
- Produces:
  ```python
  @dataclass(frozen=True)
  class RawTable:
      page: int                 # с 1
      title: str                # текст над таблицей на той же странице, не дальше 60 пунктов; иначе ""
      rows: tuple[tuple[str, ...], ...]   # ячейки как строки, None → "", переводы строк → пробел

  @dataclass(frozen=True)
  class PdfRead:
      pages: int
      unread_pages: tuple[int, ...]       # страницы без единого символа текстового слоя
      tables: tuple[RawTable, ...]

  def read_pdf(data: bytes, *, max_pages: int = 300, max_rows: int = 20_000, budget_s: float = 30.0) -> PdfRead
  ```
- Produces: `class ProjectFileInvalid(BulatError)`: `code = "project_file_invalid"`, 422, `detail.reason` из
  `not_pdf`, `encrypted`, `damaged`, `too_many_pages`, `too_many_rows`, `read_timeout`.

- [x] **Step 1: тесты** на фикстурах задачи 0:
  - `two-marks.pdf` → 2 страницы, `unread_pages == ()`, две таблицы; `tables[0].title` содержит `"Ф1"`; первая
    строка — шапка из 8 ячеек; ячейки строки данных равны описанным в README фикстур; строка «Итого» присутствует;
  - `scan-page.pdf` → `unread_pages == (2,)`, одна таблица;
  - `continuation.pdf` → две таблицы (склейка — задача 3), у второй `title == ""`;
  - `encrypted.pdf` → `encrypted`; `b"not a pdf"` → `not_pdf`; обрезанный наполовину `two-marks.pdf` → `damaged`;
  - `max_pages=1` на двухстраничном → `too_many_pages`; `max_rows=2` → `too_many_rows`; `budget_s=0` →
    `read_timeout`.
- [x] **Step 2:** прогон — красный.
- [x] **Step 3:** реализация на `pdfplumber`: таблицы по линиям сетки (`find_tables`), бюджет времени проверяется
  между страницами, любое исключение библиотеки на открытии → `damaged`.
- [x] **Step 4:** `uv run --offline pytest -q tests/test_intake_pdf_tables.py` зелёный.
- [x] **Step 5: Commit** — `feat(intake): чтение таблиц из текстового слоя PDF (план 17, задача 2)`.

### Task 3: Опознание, пометки, сведение

**Files:**
- Create: `src/bulat/intake/headers.py`, `src/bulat/intake/recognize.py`, `src/bulat/intake/flags.py`,
  `src/bulat/intake/consolidate.py`
- Test: `tests/test_intake_recognize.py`, `tests/test_intake_flags.py`, `tests/test_intake_consolidate.py`

**Interfaces:**
- Consumes: `PdfRead`, `RawTable` (задача 2); `check_part_fields` (задача 1); `PartLine` из `bulat.cutting.model`.
- Produces:
  ```python
  FIELDS = ("position", "profile", "standard", "steel", "length", "quantity", "weight", "total")
  HEADER_WORDS: dict[str, str]          # нормализованный заголовок → поле; headers.py
  def norm_header(text: str) -> str     # без пробелов, точек и регистра
  def map_columns(header: Sequence[str], extra: Mapping[str, str] = {}) -> tuple[dict[str, int] | None, str | None]
      # (разметка, "dictionary" | "shop") или (None, None), если обязательные колонки не найдены
  def mark_from_title(title: str) -> str | None      # «… Марка Ф1» → "Ф1"; нет слова «марка» → None
  def build_intake(read: PdfRead, shop_headers: Mapping[str, str] = {}) -> dict     # форма из раздела «Данные разбора»
  def apply_mapping(table: dict, mapping: Mapping[str, int]) -> None                # заполняет fields строк, kind = "spec"

  @dataclass(frozen=True)
  class Flag:
      code: str; blocking: bool; table: str | None; row: str | None; page: int | None
  def intake_flags(data: dict) -> list[Flag]
  def consolidate(data: dict) -> tuple[list[PartLine], list[dict]]    # (ведомость, result); только при отсутствии блокирующих пометок
  ```
- `HEADER_WORDS` покрывает как минимум: «поз», «позиция», «№поз»; «профиль», «сечение», «наименование»;
  «гост», «гостпрофиля», «обозначение»; «маркастали», «сталь», «марка»; «длина», «длинамм», «l,мм»; «кол»,
  «кол-во», «количество», «шт»; «массаед», «массадетали», «масса1шт»; «массаобщ», «массаобщая», «общаямасса».
- Склейка продолжения: таблица на странице N+1 с `title == ""`, тем же числом колонок и без опознаваемой шапки
  присоединяется к последней таблице страницы N.
- Строка «Итого» (первая непустая ячейка начинается с «итого» без учёта регистра) не становится строкой данных:
  последнее число в ней пишется в `declared_total`.

- [x] **Step 1: тесты.**
  `test_intake_recognize.py`: `two-marks.pdf` → две таблицы `kind == "spec"`, `mapped_by == "dictionary"`, марки
  `"Ф1"` и `"Ф2"`, `mark_count is None`, `declared_total` первой таблицы как в README, поля первой строки —
  нормализованные строки (`"1450"`, `"254.49"`); `unknown-headers.pdf` → `kind == "unknown"`, `mapping is None`;
  то же с `shop_headers` из этих заголовков → `"spec"`, `mapped_by == "shop"`; `continuation.pdf` → одна таблица
  со строками обеих страниц; `apply_mapping` на неопознанной таблице даёт те же `fields`, что словарь; число
  `"1.450,5"` остаётся строкой как есть.
  `test_intake_flags.py` — по тесту на каждый код таблицы пометок, включая: `vision_row` снимается `confirmed`;
  исключённая таблица не даёт `mark_repeated` и `double_count`; `weight_derived` для `total-only.pdf`;
  `page_unread` для `scan-page.pdf`; чистый `two-marks.pdf` с заданными числами марок не даёт блокирующих.
  `test_intake_consolidate.py`: `two-marks.pdf`, числа марок 2 и 3 → список `PartLine`, равный разбору
  `two-marks.xlsx` через `parse_parts_table` (позиции, количества, массы, марки); `result` называет строки каждой
  позиции; при блокирующей пометке — `ValueError`.
- [x] **Step 2:** прогон — красный.
- [x] **Step 3:** реализация чистыми функциями без базы и без сети.
- [x] **Step 4:** три файла тестов зелёные.
- [x] **Step 5: Commit** — `feat(intake): опознание колонок, пометки и сведение по маркам (план 17, задача 3)`.

### Task 4: Хранение, загрузка и чтение разбора

**Files:**
- Create: `migrations/versions/0014_inquiry_intake.py`, `src/bulat/services/inquiry_intake.py`,
  `src/bulat/api/routers/inquiry_intake.py`
- Modify: `src/bulat/db/models.py`, `src/bulat/errors.py`, `src/bulat/autonomy/registry.py`,
  `src/bulat/api/app.py`, `src/bulat/api/schemas.py`, `src/bulat/journal.py`, `web/src/i18n/ru.ts`
- Test: `tests/test_inquiry_intake.py`, `tests/test_migrations.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, `tests/test_never.py`, `tests/test_read_roles.py`

**Interfaces:**
- Consumes: `read_pdf`, `build_intake`, `intake_flags`.
- Produces — таблицы:
  - `inquiry_files`: `id`, `inquiry_id` (CASCADE), `name` String(255), `size` Integer, `pages` Integer,
    `sha256` String(64), `content` LargeBinary, `uploaded_by` String(128), `uploaded_at`;
  - `inquiry_intakes`: `id`, `inquiry_id` (CASCADE), `file_id` (FK, CASCADE), `status` String(16)
    (`open|accepted|cancelled`, CHECK), `revision` Integer default 1, `data` JSONB, `created_at`, `closed_at`,
    `closed_by`; частичный уникальный индекс: один `open` на заявку;
  - `intake_headers`: `header` String(128) PK (нормализованный), `field` String(16), `created_by`, `created_at`.
- Produces — действия реестра, все `OFFICE`, без `agent=True`: `inquiry.intake.upload` («Загрузка проекта
  заявки»), `inquiry.intake.edit` («Сверка разбора проекта»), `inquiry.intake.accept` («Приём ведомости из
  проекта»), `inquiry.intake.cancel` («Отмена разбора проекта»), `inquiry.intake.file_delete` («Удаление файла
  проекта»).
- Produces — адреса под `/api/v1/inquiries/{inquiry_id}`:
  - `POST /project-files` (multipart `file`, необязательное `replace`) → 201 `{"file_id", "intake_id"}`;
    предел `MAX_PROJECT_BYTES = 30 МБ`, переопределение `BULAT_PROJECT_MAX_BYTES`; сверх → существующий
    `FileTooLarge`; имя без `.pdf` → `project_file_invalid/not_pdf`;
  - `GET /project-files/{file_id}` → байты, `application/pdf`, `Content-Disposition: inline`; только люди;
  - `DELETE /project-files/{file_id}` → 204; есть принятый разбор → 409 `intake_accepted`;
  - `GET /intake` → последний разбор заявки или 404 `not_found`; только люди; тело:
    `{"id", "status", "revision", "file": {"id", "name", "size", "pages"}, "summary": {"pages", "unread_pages",
    "tables", "unknown_tables", "rows", "flagged_rows", "blocking"}, "tables": [...], "flags": [...],
    "can_accept": bool}`;
  - `POST /intake/cancel` → 200.
- Produces — ошибки: `IntakeOpen` (`intake_open`, 409), `IntakeStale` (`intake_stale`, 409, `detail.revision`),
  `IntakeNotOpen` (`intake_not_open`, 409), `IntakeAccepted` (`intake_accepted`, 409); тексты в `ru.ts`
  (`errors.*`) — веб-заслон ключей ошибок.

- [x] **Step 1: тесты** `tests/test_inquiry_intake.py`:
  - загрузка `two-marks.pdf` в черновик → 201; `GET /intake`: `status == "open"`, `summary.tables == 2`,
    `summary.blocking == 2` (два `mark_count_missing`), `can_accept is False`;
  - `GET /project-files/{id}` возвращает те же байты и `application/pdf`;
  - вторая загрузка → 409 `intake_open`; с `replace=true` → 201, прежний разбор `cancelled`;
  - `scan-page.pdf` → `summary.unread_pages == [2]`; `encrypted.pdf` → 422 `project_file_invalid`, файла и
    разбора в базе нет;
  - файл больше предела (предел подменён `monkeypatch`) → `file_too_large`;
  - заявка не черновик → загрузка отклонена тем же кодом, что `parts-import`;
  - удаление файла открытого разбора → 204, разбор `cancelled`; `POST /intake/cancel` → `cancelled`,
    повтор → 409 `intake_not_open`;
  - запись журнала о загрузке не содержит `content` и длиннее 2 КБ не бывает;
  - токен агента: все пять адресов → отказ (тот же код, что у других человеческих действий).
  `test_migrations.py` — 0014 в цепочке, три таблицы, индекс одного открытого разбора.
- [x] **Step 2:** прогон — красный.
- [x] **Step 3:** реализация. Версию заявки загрузка не меняет: ведомость ещё не тронута.
- [x] **Step 4:** файлы блока Test зелёные; `npm --prefix web test -- --maxWorkers=2 src/test` зелёный.
- [x] **Step 5: Commit** — `feat(intake): хранение файла проекта и разбор заявки (план 17, задача 4)`.

### Task 5: Правки сверки

**Files:**
- Modify: `src/bulat/services/inquiry_intake.py`, `src/bulat/api/routers/inquiry_intake.py`,
  `src/bulat/api/schemas.py`, `src/bulat/intake/recognize.py`
- Test: `tests/test_inquiry_intake_edits.py`, `tests/test_intake_recognize.py`

**Interfaces:**
- Consumes: задача 4; `apply_mapping`, `intake_flags`.
- Produces: `POST /api/v1/inquiries/{inquiry_id}/intake/edits`, действие `inquiry.intake.edit`, тело
  `{"revision": int, "ops": [op, ...]}` (1…200 операций), ответ — то же тело, что `GET /intake`. Операции:
  - `{"op": "set_fields", "row": "t1r2", "fields": {"length": "1450"}}` — только поля из `FIELDS`; строка получает
    `edited = true`; у строки `origin == "vision"` правка поля снимает `confirmed`;
  - `{"op": "confirm", "row": "t1r2"}` и `{"op": "confirm", "table": "t1"}` — ставит `confirmed` строке или всем
    неисключённым строкам таблицы;
  - `{"op": "exclude", "row" | "table": id, "excluded": bool}`;
  - `{"op": "map_columns", "table": "t3", "mapping": {"position": 0, ...}, "remember": bool}` — номера колонок в
    пределах шапки, обязательные поля есть, колонка не повторяется; `mapped_by = "human"`; при `remember` заголовки
    пишутся в `intake_headers`;
  - `{"op": "set_mark", "table": "t1", "mark": "Ф1" | null, "mark_count": 2 | null}` — имя марки проверяется тем же
    правилом, что в `.xlsx` (`mark_name_reason`), число — целое 1…100 000.
- Все операции применяются разом или ни одна: ошибка — 422 `inquiry_invalid` с `detail = {"op": <номер с 1>,
  "field": ..., "reason": ...}`. Причины: `unknown_row`, `unknown_table`, `unknown_field`, `bad_mapping`,
  `bad_mark`, `bad_mark_count`, `not_spec` (правка полей у неопознанной таблицы).

- [x] **Step 1: тесты** `tests/test_inquiry_intake_edits.py`:
  - `set_mark` обеим таблицам `two-marks.pdf` → `summary.blocking == 0`, `can_accept is True`, `revision == 2`;
  - устаревший `revision` → 409 `intake_stale`, данные прежние;
  - `set_fields` с `"length": "abc"` принимается, строка получает блокирующую пометку `bad_length`; правка на
    `"1450"` её снимает;
  - `map_columns` на `unknown-headers.pdf` → таблица `spec`; с `remember` новая загрузка того же файла даёт
    `mapped_by == "shop"`;
  - `exclude` таблицы без марки в `general-and-marks.pdf` снимает `double_count`;
  - две операции, вторая с `unknown_row` → 422 с `detail.op == 2`, первая не применена;
  - 201 операция → 422; разбор `cancelled` → 409 `intake_not_open`; заявка не редактируема → отказ.
- [x] **Step 2:** прогон — красный.
- [x] **Step 3:** реализация: правки меняют копию `data`, затем одна запись с `revision += 1` под блокировкой
  строки разбора.
- [x] **Step 4:** тесты зелёные.
- [x] **Step 5: Commit** — `feat(intake): правки сверки разбора (план 17, задача 5)`.

### Task 6: Приём, демо и документы

**Files:**
- Modify: `src/bulat/services/inquiry_intake.py`, `src/bulat/api/routers/inquiry_intake.py`,
  `src/bulat/api/schemas.py`, `src/bulat/demo/inquiries.py`, `README.md`, `BACKLOG.md`
- Test: `tests/test_inquiry_intake_accept.py`, `tests/test_demo_inquiries.py`, `tests/test_inquiry_metal.py`

**Interfaces:**
- Consumes: `consolidate`; `replace_inquiry_parts`; `require_inquiry_revision` (план 16).
- Produces: `POST /api/v1/inquiries/{inquiry_id}/intake/accept`, действие `inquiry.intake.accept`, тело
  `{"revision": int, "inquiry_revision": int}` → `{"parts": int}`. Порядок: блокировка заявки → сверка версии
  заявки (`inquiry_stale`) → сверка версии разбора (`intake_stale`) → блокирующие пометки (409 `intake_blocked`,
  `detail.blocking`) → `consolidate` → `replace_inquiry_parts` тем же актёром → разбор `accepted`, `result`
  записан. Отказ `replace_inquiry_parts` (например, `unknown_mark`) возвращается как есть, разбор остаётся `open`.
- Produces: `bulat demo inquiries` дополнительно загружает `src/bulat/demo/data/demo-project.pdf` в
  заявку-черновик демо и оставляет разбор открытым, с заданными числами марок.

- [x] **Step 1: тесты** `tests/test_inquiry_intake_accept.py`:
  - **равенство входов:** заявка А — `two-marks.xlsx` через `parts-import`; заявка Б — `two-marks.pdf`, числа
    марок 2 и 3, приём. `GET /parts` обеих заявок равны; после расчёта раскроя с бюджетом 0 равны `metal.need` и
    `quote` обеих заявок;
  - приём увеличивает версию заявки, обнуляет ручную сумму металла, помечает прежний план раскроя устаревшим;
  - блокирующая пометка → 409 `intake_blocked`, ведомость заявки прежняя;
  - устаревшая версия заявки → `inquiry_stale`; устаревшая версия разбора → `intake_stale`;
  - позиция заявки ссылается на марку, которой нет в PDF → отказ с кодом существующего пути, разбор `open`;
  - после приёма: правки → 409 `intake_not_open`; удаление файла → 409 `intake_accepted`; `GET /intake` отдаёт
    `result`, и каждая позиция ведомости названа в нём;
  - новая загрузка после приёма создаёт новый `open`, принятый остаётся; второй приём заменяет ведомость целиком.
- [x] **Step 2:** прогон — красный.
- [x] **Step 3:** реализация.
- [x] **Step 4:** `uv run --offline pytest -q` зелёный.
- [x] **Step 5: документы.** `README.md` — раздел «Приём проекта из PDF (план 17)»: адреса, статусы, пометки,
  пределы и переменные окружения. `BACKLOG.md` — строка плана 17 в таблице планов; в «Требованиях к частям 2–4»
  порядок входа поправить: PDF — проект 2 (дизайн `2026-11-25-bulat-project-intake-design.md`), IFC — следующий
  дизайн; «Долг плана 17», если остался.
- [x] **Step 6: Commit** — `feat(intake): приём ведомости из разбора, демо-PDF и документы (план 17, задача 6)`.

## Приёмка

Стенд, API под диспетчером: загрузка `demo-project.pdf`, чтение разбора, правка числа марок, приём; ведомость и
предрасчёт заявки сходятся с эталоном; лист-картинка назван непрочитанной. Экрана в этом плане нет. Итог —
`docs/superpowers/reviews/plan17/acceptance.md`.
