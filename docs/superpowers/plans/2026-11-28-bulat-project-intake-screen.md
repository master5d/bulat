# План 20. Приём проекта из PDF — экран

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** офис загружает PDF проекта у заявки, видит статус разбора, сверяет и правит строки, размечает колонки,
задаёт марки и принимает ведомость — на экране, без вызовов API руками.

**Architecture:** только веб. Сервер не меняется: все чтения и правки уже есть (планы 17–19, `README.md` разделы
«Приём проекта из PDF»). Новый каталог `web/src/intake/`: слой данных (типы, вызовы, тексты пометок и отказов),
загрузка файла, страница разбора `inquiries/:inquiryId/intake`, правки строк и таблиц. В карточке заявки — вход:
кнопка «Загрузить проект» и строка состояния разбора.

**Tech Stack:** React 19, react-router 8, Tailwind 4, `@desops/ui-kit` через обёртки `web/src/components/`,
`lucide-react`, vitest + testing-library, `stubFetch` (`web/src/test/fetch-stub.ts`).

**Spec:** `docs/superpowers/specs/2026-11-25-bulat-project-intake-design.md` (§4.1, §4.5, §4.6, §6 «План 19 — экран»,
§10 п. 1–2); `docs/superpowers/specs/2026-11-28-bulat-lookalike-letters-design.md` (§3). Дизайн-контракт — `DESIGN.md`,
бриф — `design/briefs/2026-11-28-экран-приёма-проекта-из-pdf-у-заявки-загрузка-статус-разбора.md`.

## Global Constraints

- Сервер, схемы API и Python-тесты не меняются. Если экрану чего-то не хватает в ответе API — записать в долг, не
  дописывать сервер.
- Данные только вымышленные; фикстуры тестов — `web/src/test/fixtures/`.
- Все строки интерфейса — только в `web/src/i18n/ru.ts` (гейт `cyrillic.test.ts`); вызов — `t()` / `tp()` / `hasKey()`.
- Компоненты ui-kit — только поштучным импортом и через обёртки `web/src/components/` (`TextInput`, `Dialog`,
  `ConfirmDialog`, `Table`, `StatusBadge`, `Checkbox`, `Select`, `FormField`, `FieldError`, `ErrorLine`, `BlockFrame`);
  гейт `imports.test.ts`.
- Цвета — только токены `DESIGN.md` (гейт `color.test.ts`); плотные данные — `text-dense` (гейт `tokens.test.ts`);
  анимаций появления и движения нет (гейт `motion.test.ts`).
- Статус — всегда цвет + значок Lucide + подпись (`StatusBadge` или `OriginBadge`-образный значок), никогда один цвет.
- Цифры в таблицах — моноширинным стеком, как в существующих таблицах (класс берётся у соседей, например `metal-block.tsx`).
- Отсутствует ≠ ноль: пустая ячейка показывается как «нет значения», никогда как `0`; правка поля отправляет строку
  как введена, пустое — пустой строкой.
- Писать могут только люди: экран не прячет отказ `humans_only` / ролей — показывает `errorText`.
- Каждая правка разбора отправляет `revision` разбора; приём — `revision` разбора и `inquiry_revision` заявки.
- Проверка: `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build` — на Windows-ноутбуке
  (веб здесь работает). Python-тесты план не трогает.
- Исполнитель не коммитит; индексирует поимённо (`git add -A` / `git add .` запрещены).

## Решения плана, которые владелец может отменить

- Разбор — отдельная страница `inquiries/:inquiryId/intake`, а не блок карточки: таблицам сверки нужна ширина.
- Кнопка «Загрузить проект» — рядом с «Загрузить ведомость» в блоке металла карточки, при тех же условиях (`editable(card)`).
- Полосы прогресса нет: разбор идёт одним запросом, этапы и проценты были бы выдуманы. На время запроса — подпись
  «Разбираем PDF…» и заблокированная кнопка (бриф, предложение 3 — принято частично).
- Просмотрщика PDF нет (спека §2): ссылка на страницу открывает `GET /project-files/{file_id}#page=N` в новой вкладке.
- Порядок на странице: сводка → пометки страниц и таблиц → помеченные строки → остальные строки (спека §4.6).
- Пометка `lookalike_letters` не называет поле (форма `Flag`, долг плана 19): текст общий — «Похожие буквы разных
  алфавитов: сверьте профиль, ГОСТ и сталь».

## Интерфейс API (существующий, не меняется)

Префикс `/api/v1/inquiries/{inquiry_id}`:

| Вызов | Тело | Ответ / отказы |
| --- | --- | --- |
| `POST /project-files` | multipart: `file`, `replace` (bool), `revision` (int, ревизия открытого разбора при `replace`) | 201 `{file_id, intake_id}`; 409 `intake_open`; 413 `file_too_large`; 422 `project_file_invalid` с `detail.reason` ∈ `not_pdf, encrypted, damaged, too_large, too_many_pages, too_many_rows, timeout, read_timeout`; `intake_stale`, `intake_not_open`, `inquiry_not_draft`, `inquiry_closed` |
| `GET /project-files/{file_id}` | — | PDF `inline` |
| `DELETE /project-files/{file_id}` | — | 204; 409 `intake_accepted` |
| `GET /intake` | — | `InquiryIntakeView` (последний разбор, любой статус); 404 `not_found`, если разборов не было |
| `POST /intake/edits` | `{revision, ops[1..200]}` | вид разбора + `reset_tables[]`, `remember_skipped[]`; 422 `inquiry_invalid` с `detail{op, field, reason}`, `reason` ∈ `unknown_row, unknown_table, not_spec, unknown_field, bad_mapping, bad_mark, bad_mark_count`; `intake_stale`, `intake_not_open`, `inquiry_not_draft`, `inquiry_closed` |
| `POST /intake/accept` | `{revision, inquiry_revision}` | `{parts}`; `inquiry_stale`, `intake_stale` (`detail.revision`), 409 `intake_blocked` (`detail.blocking`), 422 `inquiry_invalid` с `reason: unknown_mark` |
| `POST /intake/cancel` | `{revision}` | вид разбора |

Операции правки: `{op:"set_fields", row, fields:{<поле>: str}}`; `{op:"confirm", row}` или `{op:"confirm", table}`;
`{op:"exclude", row|table, excluded}`; `{op:"map_columns", table, mapping:{<поле>: int}, remember}`;
`{op:"set_mark", table, mark, mark_count, no_mark}` (при `no_mark: true` — `mark` и `mark_count` равны `null`).
Поля: `position, profile, standard, steel, length, quantity, weight, total`.

Пометки `Flag{code, blocking, table, row, page}`. Блокирующие: `vision_row`, `bad_position`, `profile_missing`,
`profile_too_long`, `standard_too_long`, `steel_missing`, `steel_too_long`, `bad_length`, `length_too_large`,
`bad_quantity`, `quantity_too_large`, `bad_weight`, `weight_too_large`, `weight_too_precise`, `weight_missing`,
`bad_total`, `mark_count_missing`, `mark_repeated`, `mark_missing`, `double_count`, `unit_suspect`. Мягкие:
`page_unread`, `duplicate_position`, `weight_derived`, `weight_mismatch`, `total_unreadable`, `total_mismatch`,
`table_unknown`, `model_mapped`, `lookalike_letters`. Блокирующесть экран берёт из `flag.blocking`, а не из списка.
Список кодов исполнитель задачи 1 сверяет с `src/bulat/intake/flags.py` и `src/bulat/imports/part_fields.py`;
расхождение решается по коду сервера и называется в отчёте.

## Review Focus

1. Разбор изменили в другом окне: правка или приём получают `intake_stale` / `inquiry_stale` → экран говорит об
   этом, предлагает «Обновить разбор», введённое в форме не теряется молча (форма остаётся заполненной до обновления).
   Тест — задача 4 (правка) и задача 3 (приём).
2. Заявка ушла из черновика или закрыта; разбор принят или отменён: страница только для чтения, кнопок правки нет,
   статус разбора виден значком и подписью. Тест — задача 3.
3. Пустая ячейка и пустое поле: на экране «нет значения», в запрос уходит `""`, нигде не появляется `0`. Тест —
   задачи 3 и 4.
4. Неизвестный экрану код пометки или причины отказа (сервер добавил новый): экран не падает, показывает код через
   общий текст «Неизвестная пометка: <код>». Тест — задача 1.
5. Загрузка поверх открытого разбора: 409 `intake_open` → диалог «заменить открытый разбор?»; согласие повторяет
   запрос с `replace=true` и `revision` открытого разбора; отказ ничего не меняет. Тест — задача 2.

---

### Task 1: слой данных и тексты

**Files:**
- Create: `web/src/intake/types.ts`, `web/src/intake/api.ts`, `web/src/intake/labels.ts`
- Modify: `web/src/i18n/ru.ts`
- Test: `web/src/intake/labels.test.ts`, `web/src/intake/api.test.ts`

**Interfaces:**
- Produces:
  - `types.ts`: `IntakeView`, `IntakeTable`, `IntakeRow`, `IntakeFlag`, `IntakeSummary`, `IntakeOp`
    (дискриминированное объединение операций выше), `IntakeField` (8 полей), `IntakeStatus = "open" | "accepted" | "cancelled"`;
  - `api.ts`: `useIntake(inquiryId: string): {loading, error, data: IntakeView | null, reload}` — поверх `useApi`, 404
    `not_found` даёт `data: null` без ошибки; `sendIntakeOps(inquiryId, revision, ops): Promise<IntakeView>`;
    `acceptIntake(inquiryId, revision, inquiryRevision): Promise<{parts: number}>`;
    `cancelIntake(inquiryId, revision): Promise<IntakeView>`;
    `uploadProject(inquiryId, file: File, replace?: {revision: number}): Promise<{file_id: string; intake_id: string}>`;
    `projectFileUrl(inquiryId, fileId, page?: number): string` (`/api/v1/…/project-files/{id}` + `#page=N`);
  - `labels.ts`: `flagText(code: string): string` (ключ `intake.flag.<code>`, иначе `intake.flag.unknown` с кодом);
    `fieldLabel(field: IntakeField): string` (`intake.field.<field>`); `editErrorText(error: unknown): string | null` —
    для `ApiError` с кодом `inquiry_invalid` и `detail.reason` из списка → `intake.edit_reason.<reason>` с номером
    операции и полем; иначе `null` (вызывающий берёт `errorText`); `uploadErrorText(error): string` — для
    `project_file_invalid` по `detail.reason` → `intake.upload.reason.<reason>`, иначе `errorText(error)`.
  - `ru.ts`: ключи `intake.flag.<code>` для всех 30 кодов выше и `intake.flag.unknown`; `intake.field.<field>` ×8;
    `intake.edit_reason.<reason>` ×7 и `unknown_mark`; `intake.upload.reason.<reason>` ×8; `intake.status.<status>` ×3.
    Тексты — короткие, по-русски, без канцелярита; для полей переиспользовать формулировки `materials.col.*`, где есть.

- [ ] **Step 1: тесты** `labels.test.ts`: каждый код из экспортируемого `FLAG_CODES` (30 кодов из раздела
  «Интерфейс API») имеет ключ; `flagText("new_code_xyz")` содержит `new_code_xyz` и не бросает (Review Focus 4);
  `editErrorText(new ApiError(422, "inquiry_invalid", {op: 2, field: "mark_count", reason: "bad_mark_count"}))` —
  строка с «2»; `editErrorText` для `intake_stale` → `null`; `uploadErrorText` для каждой из 8 причин — свой текст,
  для неизвестной причины — текст `errors.project_file_invalid`. `api.test.ts` (через `stubFetch`): 404 `not_found`
  на `GET /inquiries/i1/intake` → `data === null`, `error === null`; `sendIntakeOps` шлёт `{revision, ops}` JSON;
  `uploadProject(..., {revision: 3})` шлёт `FormData` с `file`, `replace=true`, `revision=3`; без `replace` — поля
  `replace` нет или `false`.
- [ ] **Step 2:** `npm --prefix web test -- src/intake` — красный.
- [ ] **Step 3:** код.
- [ ] **Step 4:** тот же прогон и `npm --prefix web run typecheck` — зелёные.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(web): слой данных и тексты разбора проекта (план 20, задача 1)`.

### Task 2: загрузка проекта и вход из карточки

**Files:**
- Create: `web/src/intake/project-upload.tsx`, `web/src/intake/intake-status-line.tsx`
- Modify: `web/src/inquiries/metal-block.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/intake/project-upload.test.tsx`, `web/src/inquiries/metal-block.test.tsx` (существующий, дополнить)

**Interfaces:**
- Consumes: задача 1 (`uploadProject`, `useIntake`, `uploadErrorText`, `IntakeView`).
- Produces: `ProjectUpload({inquiryId, onDone(intakeId), onSendingChange?})` — поле файла `accept=".pdf,application/pdf"`
  по образцу `PartsImport` (`web/src/materials/parts-import.tsx`), кнопка «Разобрать», на время запроса — подпись
  «Разбираем PDF…» (`role="status"`) и заблокированная кнопка; на 409 `intake_open` — `ConfirmDialog` «У заявки
  уже есть открытый разбор. Заменить его новым файлом?» → повтор с `replace` и `revision` открытого разбора (берётся
  из `GET /intake`); ошибки — `uploadErrorText`. `IntakeStatusLine({inquiryId})` — одна строка в блоке металла: нет
  разбора → ничего; есть → `StatusBadge` статуса разбора, имя файла, «помечено N, блокирует M» и ссылка «Открыть разбор»
  на `inquiries/:inquiryId/intake`.
  В `MetalBlock`: кнопка «Загрузить проект» рядом с «Загрузить ведомость», при тех же условиях показа; открывает
  `Dialog` с `ProjectUpload`; после успеха — переход на страницу разбора (`useNavigate`).

- [ ] **Step 1: тесты** `project-upload.test.tsx`: успешная загрузка вызывает `onDone("k1")`; во время запроса видна
  подпись «Разбираем PDF…» и кнопка заблокирована; 422 `project_file_invalid` `reason: encrypted` → текст причины
  `encrypted`; 413 `file_too_large` → текст `errors.file_too_large`; Review Focus 5: 409 `intake_open` → диалог; «Заменить»
  → второй `POST` с `replace=true` и `revision` из `GET /intake`; «Оставить» → второго `POST` нет. `metal-block.test.tsx`:
  кнопка «Загрузить проект» есть у редактируемой заявки и нет у нередактируемой; строка состояния показывает статус
  и счётчики из фикстуры; при 404 разбора строки нет.
- [ ] **Step 2:** прицельный прогон — красный.
- [ ] **Step 3:** код; фикстура вида разбора — `web/src/test/fixtures/inquiry-intake.json` (вымышленные данные: две
  таблицы, одна неопознанная, строка зрения, мягкая и блокирующая пометки).
- [ ] **Step 4:** прицельный прогон и `typecheck` — зелёные.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(web): загрузка PDF проекта и вход в разбор из карточки (план 20, задача 2)`.

### Task 3: страница разбора — просмотр, приём, отмена

**Files:**
- Create: `web/src/intake/intake-page.tsx`, `web/src/intake/intake-summary.tsx`, `web/src/intake/intake-table.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/intake/intake-page.test.tsx`

**Interfaces:**
- Consumes: задачи 1–2; карточка заявки — тот же `GET /inquiries/{id}`, что у `InquiryCardPage` (ревизия и `editable`
  из `web/src/inquiries/format.ts`).
- Produces: маршрут `inquiries/:inquiryId/intake` → `IntakePage`. Шапка: ссылка назад к заявке, имя файла и ссылка
  на PDF, `StatusBadge` статуса разбора. `IntakeSummary` — строка счётчиков сводки (страниц, таблиц, строк, помечено,
  блокирует, не опознано, ждёт модель, модель не ответила; цифры моноширинным). Пометки уровня страницы и таблицы —
  списком с текстом `flagText`, значком и признаком «блокирует». `IntakeTable({table, flags, editable})` — заголовок
  (страница со ссылкой, марка и число марок, вид таблицы), строки: сначала помеченные, затем остальные; у строки —
  источник (значок + подпись: текст PDF / прочитано моделью / правка человека — по `origin` и `edited`), отметка
  «подтверждено» и «исключено», ячейки полей (`fields`) или сырые `cells` у неопознанной таблицы; пустое значение —
  «нет значения». Внизу страницы: «Принять ведомость» (доступна при `can_accept` и редактируемости) с `ConfirmDialog`
  («Ведомость деталей заявки будет заменена: N позиций…» — N берётся после ответа, в диалоге — без числа) и «Отменить
  разбор» с `ConfirmDialog` (`danger`). После приёма — переход в карточку заявки.

- [ ] **Step 1: тесты** `intake-page.test.tsx` (фикстура задачи 2): сводка показывает числа фикстуры; помеченная
  строка идёт раньше непомеченной; у строки зрения значок и подпись «прочитано моделью»; пустая ячейка — «нет
  значения», `0` нет (Review Focus 3); «Принять» заблокирована при `can_accept: false` и доступна при `true`; приём
  шлёт `{revision, inquiry_revision}`; 409 `intake_stale` на приёме → текст и кнопка «Обновить разбор», по ней — повторный
  `GET /intake` (Review Focus 1); Review Focus 2: заявка не редактируемая или разбор `accepted`/`cancelled` — кнопок
  приёма, отмены и правки нет, статус виден подписью; 404 разбора → текст «Разбора нет» со ссылкой на заявку.
- [ ] **Step 2:** прицельный прогон — красный.
- [ ] **Step 3:** код.
- [ ] **Step 4:** прицельный прогон, `typecheck` — зелёные.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(web): страница разбора проекта — просмотр, приём, отмена (план 20, задача 3)`.

### Task 4: правки разбора

**Files:**
- Create: `web/src/intake/row-editor.tsx`, `web/src/intake/table-editor.tsx`
- Modify: `web/src/intake/intake-table.tsx`, `web/src/intake/intake-page.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/intake/row-editor.test.tsx`, `web/src/intake/table-editor.test.tsx`

**Interfaces:**
- Consumes: задачи 1 и 3 (`sendIntakeOps`, `editErrorText`, `IntakeTable`).
- Produces: все правки идут одной функцией страницы `apply(ops: IntakeOp[])` → `sendIntakeOps` с текущей `revision`;
  ответ заменяет вид разбора; ошибка показывается у того, кто правил (`editErrorText` или `errorText`); на
  `intake_stale` — тот же блок «Обновить разбор», что в задаче 3, форма не очищается.
  - `RowEditor` (строка таблицы `kind = spec`): «Править» открывает поля строки (8 полей, `TextInput`), «Сохранить» шлёт
    один `set_fields` только с изменёнными полями; «Подтвердить» (строка зрения, не подтверждённая) — `confirm row`;
    «Исключить» / «Вернуть» — `exclude row`.
  - `TableEditor` (заголовок таблицы): марка — поле «Марка», «Число марок» (целое 1…100000), флажок «Без марки (общая
    ведомость)» → `set_mark`; «Подтвердить все строки скана» — `confirm table` (только если в таблице есть
    неподтверждённые строки зрения); «Исключить таблицу» / «Вернуть»; у неопознанной таблицы — разметка колонок:
    для каждой колонки `header[i]` — `Select` из 8 полей и «не нужно», флажок «Запомнить для цеха» → `map_columns`
    (в `mapping` — только выбранные поля; повтор поля не даёт отправить — проверка на экране). Ответ с непустым
    `remember_skipped` — строка `role="status"`, какие заголовки не запомнены и почему.

- [ ] **Step 1: тесты** `row-editor.test.tsx`: правка профиля шлёт `{op:"set_fields", row:"t1r1", fields:{profile:"…"}}`
  только с изменённым полем; очищенное поле уходит `""`, не `"0"` (Review Focus 3); «Подтвердить» шлёт `confirm row`;
  «Исключить» шлёт `exclude` с `excluded: true`; 422 `inquiry_invalid` `reason: unknown_row` → текст причины у строки;
  `intake_stale` → блок «Обновить разбор», введённое значение остаётся в поле (Review Focus 1).
  `table-editor.test.tsx`: марка «К1» и число 3 шлют `{op:"set_mark", table:"t1", mark:"К1", mark_count:3, no_mark:false}`;
  «Без марки» шлёт `mark: null, mark_count: null, no_mark: true` и блокирует поля марки; число `0` и `100001` не
  отправляются (сообщение у поля); разметка колонок шлёт `map_columns` с выбранными полями и `remember`; одно поле
  на две колонки — отправка заблокирована; `remember_skipped` в ответе показывается строкой статуса.
- [ ] **Step 2:** прицельный прогон — красный.
- [ ] **Step 3:** код.
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — зелёные (полный прогон веба; известное падение
  `web/src/worker/enter.test.tsx` на этом ноутбуке — база, см. «Долг плана 18»).
- [ ] **Step 5:** индекс поимённо; коммит контроллера `feat(web): правки разбора — строки, марки, разметка колонок (план 20, задача 4)`.

### Task 5: документы, DesOps, стенд

**Files:**
- Modify: `README.md`, `BACKLOG.md`, `DESIGN.md` (раздел «Решения»), `logs/desops.log`
- Create: `docs/superpowers/reviews/plan20/acceptance.md`

- [ ] **Step 1:** `README.md` — раздел «Приём проекта из PDF — экран (план 20)»: где вход, что на странице, какие
  действия, что видно только для чтения. `BACKLOG.md` — строка плана 20 в таблице; «Долг плана 20» (то, что экран не
  смог из-за API: поле пометки `lookalike_letters`, ручной ввод строк скана — из «Долга плана 18», иное по ходу).
- [ ] **Step 2:** `DESIGN.md`, «Решения»: строки
  `- 2026-11-28: статус разбора проекта — цвет, значок Lucide и подпись (бриф design/briefs/2026-11-28-экран-приёма-проекта-из-pdf-у-заявки-загрузка-статус-разбора.md, предложение 1)`,
  то же для предложения 2 (плотная таблица сверки, цифры моноширинным, `text-dense`) и
  `- 2026-11-28: полосы прогресса загрузки нет — разбор одним запросом, этапы были бы выдуманы; подпись «Разбираем PDF…» (бриф …, предложение 3, принято частично)`.
- [ ] **Step 3:** DesOps-проверки: `<desops>/scripts/lint-design.ps1 -Path web/src/intake`,
  `lint-contract.ps1 -ProjectDir <корень репозитория> -Sync`; строка в `logs/desops.log`:
  `2026-11-28 экран разбора проекта (план 20): engine=manual audit=<ok|findings:N> contract=<ok|draft>`.
- [ ] **Step 4 (контроллер): стенд.** API — в контейнере на Linux-узле (образ `bulat-check:py312`, `uv run bulat …` с
  демо-данными и `bulat demo inquiries`), веб — `vite` на Windows-ноутбуке с прокси `/api` через ssh-туннель; снимки экрана —
  python-playwright headless (системный Chrome). Сценарий: загрузить демо-PDF в черновик → страница разбора →
  разметить неопознанную таблицу → задать марки и числа → подтвердить строки скана (если пул зрения задан; без пула —
  видна пометка «не прочитана») → «Принять» → в карточке ведомость. Снимки смотреть глазами, вывод — в
  `acceptance.md`. Если стенд не поднимается — так и записать в «Не проверено», не подменять тестами.
- [ ] **Step 5:** индекс поимённо; коммит контроллера `docs(plan20): README, долг, DESIGN.md и приёмка экрана разбора (план 20, задача 5)`.
