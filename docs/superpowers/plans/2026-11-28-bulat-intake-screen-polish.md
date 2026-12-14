# План 21. Экран разбора проекта — форма строки на всю ширину и списки столбцов в шапке

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** закрыть две находки живой приёмки плана 20: форма правки строки перестаёт ужиматься в колонку «Действия»,
а выпадающие списки разметки столбцов стоят в шапке своих столбцов, и связь «список ↔ столбец» видна глазом.

**Architecture:** только веб, `web/src/intake/` и обёртка `web/src/components/table.tsx`. Сервер не меняется. Состояние
правки строки и выбора столбцов поднимается из потомков `RowEditor` и `ColumnMapForm` в `IntakeTable`: форма и кнопки
(строка), списки и кнопка «Сопоставить» (колонки) оказываются в разных местах разметки, а состояние у них общее.
`Table` получает два необязательных расширения: строку-подробность под строкой данных и вложение в шапку столбца.

**Tech Stack:** React 19, Tailwind 4, `@desops/ui-kit` через обёртки `web/src/components/`, vitest + testing-library,
`stubFetch`.

**Spec:** `docs/superpowers/specs/2026-11-25-bulat-project-intake-design.md` (§4.6); долг — `BACKLOG.md`, раздел
«Долг плана 20» (строки «Форма правки строки тесна» и «Списки столбцов не привязаны к столбцам глазом»; находки
стенда `docs/superpowers/reviews/plan20/acceptance.md`). Дизайн — `DESIGN.md`, бриф
`design/briefs/2026-11-28-экран-разбора-проекта-форма-правки-строки-раскрывается-отдел.md`.

## Global Constraints

- Сервер, схемы API, Python-тесты не меняются.
- Поведение правок не меняется: форма строки по-прежнему сравнивает ввод со **снимком значений при открытии**, шлёт
  только изменённые поля, очищенное поле уходит пустой строкой (не `0`), каждая правка шлёт текущую `revision`,
  устаревание не теряет введённого, закрытый разбор и нередактируемая заявка — только чтение.
- Все строки интерфейса — только в `web/src/i18n/ru.ts` (гейт `cyrillic.test.ts`), вызов `t()`.
- Ui-kit — поштучным импортом через обёртки `web/src/components/` (гейт `imports.test.ts`); цвета — токены (гейт
  `color.test.ts`, шестнадцатеричные цвета и произвольные значения запрещены); плотные данные — `text-dense`; цифры
  моноширинным; анимаций нет (гейт `motion.test.ts`).
- Статус — цвет + значок + подпись. Тема только светлая.
- Брифы DesOps: из брифа применено «вкус 1» (списки в шапке столбцов, токены, плотность 7). «Конфликт 1» (жёсткие
  hex-цвета, смена шрифта полей) и «конфликт 2» (тёмный фон), «эксперимент 1» (яркие акценты) **не применять**.
- Потребители `Table` без новых полей ведут себя как раньше (десять мест: `metal-block`, `positions-block`,
  `inquiries-page`, `accounts-tab`, `invoices-tab`, `tablets-list` и др.).
- Проверка: `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build`. Известное падение
  базы — `web/src/worker/enter.test.tsx` (на Windows-ноутбуке в плане 20 не воспроизводилось).
- Исполнитель не коммитит; индексирует поимённо (`git add -A` / `git add .` запрещены).

## Review Focus

1. Форма открыта у строки C, подтверждается/исключается другая строка (порядок строк меняется) → введённое в C на месте
   (состояние держится по `row.id`).
2. Две формы открыты одновременно → обе на всю ширину, подписи полей и легенды различимы (легенда называет позицию
   строки).
3. Строка исчезла из вида (обновление разбора) при открытой форме → форма уходит без ошибки, остальные целы.
4. Разметка столбцов: выбор не теряется при устаревании/«Обновить разбор» (состояние в `IntakeTable`, не в
   перемонтируемом потомке); пустой заголовок столбца называется «Столбец N».
5. Только чтение (закрытый разбор, нередактируемая заявка): ни форм строк, ни списков в шапке, ни «Править».

---

### Task 1: Форма правки строки — отдельная строка на всю ширину

**Files:**
- Modify: `web/src/components/table.tsx` (+ тест `web/src/components/table.test.tsx`, создать)
- Modify: `web/src/intake/row-editor.tsx`, `web/src/intake/intake-table.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/intake/row-editor.test.tsx`, `web/src/intake/intake-table.test.tsx` (создать), при необходимости
  `web/src/intake/intake-page.test.tsx`

**Interfaces:**
- Produces, `Table`: необязательный проп `details?: readonly (ReactNode | null)[]` — параллельный `rows` массив; для
  индекса с не-`null` значением сразу под строкой данных выводится вторая `<tr>` с одной `<td colSpan={columns.length}>`
  с этим содержимым. Без пропа или при `null` разметка прежняя. Ключи пары строк — стабильные: при `rowKeys` ключ строки
  данных `rowKeys[i]`, ключ подробности `${rowKeys[i]}:detail`; пару держит `React.Fragment` с ключом строки.
- Produces, `row-editor.tsx` (заменяет прежний `RowEditor` целиком; `useApplied` и `EditorError` остаются как есть):
  - `export function useRowEdits(): { drafts: ReadonlyMap<string, RowDraft>; open(row: IntakeRow): void; change(id: string, field: IntakeField, value: string): void; close(id: string): void; prune(ids: readonly string[]): void }`,
    где `RowDraft = { draft: Draft; snapshot: Draft }`. Снимок берётся при `open`, как сегодня.
  - `export function RowActions(props: { row: IntakeRow; apply: ApplyOps; busy: boolean; editing: boolean; onEdit: () => void })`
    — кнопки «Править» (только когда `!editing`, не исключена, `fields !== null`), «Подтвердить», «Исключить»/«Вернуть»
    со своими `useApplied` и `EditorError`; пока форма открыта, кнопка «Править» не показывается.
  - `export function RowForm(props: { row: IntakeRow; edit: RowDraft; apply: ApplyOps; busy: boolean; onChange(field: IntakeField, value: string): void; onClose(): void })`
    — полноширинная форма: сетка полей (`grid-cols-2 md:grid-cols-4`, поля `IntakeField` в порядке `INTAKE_FIELDS`),
    «Сохранить» и «Отмена», собственные `useApplied` и `EditorError`.
- Новые ключи: `intake.row.fields_of` — «Поля строки {position}» (легенда формы; `position` — позиция строки или её
  номер на странице, если позиции нет; подбери вызов по существующим ключам `intake.row.*`). Старый ключ
  `intake.row.fields` удалить, если он больше не используется.

- [ ] **Step 1: Тест `Table` с `details`** (`table.test.tsx`): без `details` разметка прежняя (число `<tr>` и ключи); с
  `details=[null, <p>форма</p>]` под второй строкой данных ровно одна дополнительная `<tr>` с одной ячейкой
  `colSpan` = числу колонок; смена порядка `rows` и `rowKeys` с `details` переносит подробность вместе со своей строкой.
- [ ] **Step 2:** прогнать — падает. Реализовать `details` в `table.tsx`. Прогнать — зелёный. Прогнать тесты
  потребителей `Table`: поведение прежнее.
- [ ] **Step 3: Тесты формы строки** (`row-editor.test.tsx`, перенести существующие сценарии на `RowActions`+`RowForm`
  через небольшой тестовый хост, который держит `useRowEdits`): снимок при открытии (чужая правка в виде после
  открытия не затирается); уходят только изменённые поля; очищенное поле уходит `""`; нет изменений → форма
  закрывается без запроса; Enter в поле сохраняет (форма — `<form onSubmit>`, «Сохранить» — `type="submit"`);
  устаревание оставляет форму как набрана; отказ сервера показан внутри формы; при открытии фокус на первом поле, после
  «Сохранить»/«Отмена» — на кнопке «Править» своей строки (она снова появляется); легенда формы называет позицию строки.
- [ ] **Step 4:** прогнать — падает. Реализовать `useRowEdits`, `RowActions`, `RowForm`; убрать прежний `RowEditor`.
  `prune(ids)` выбрасывает черновики строк, которых нет в `ids`.
- [ ] **Step 5: Тесты `intake-table.test.tsx`** (Review Focus 1–3, 5): форма открыта у строки C, «Подтвердить» у строки
  A меняет порядок → значение в форме C сохранилось; две формы открыты одновременно, обе в строках-подробностях на всю
  ширину (`colSpan`), легенды различимы; строка исчезла из `table.rows` при перерисовке → её форма не выводится, без
  ошибки, остальные целы; `editable=false` — нет «Править» и форм.
- [ ] **Step 6:** прогнать — падает. В `intake-table.tsx`: держать `useRowEdits()` на уровне `IntakeTable`, вызывать
  `prune` при смене списка строк (эффект), передать в `Table` `details` (форма для строк с черновиком) и ячейку
  `actions` из `RowActions`. Прогнать `npx vitest run src/intake src/components src/inquiries` — зелёный.
- [ ] **Step 7:** `npm --prefix web test`, `typecheck`, `build` — зелёные. Не коммитить.

---

### Task 2: Списки столбцов в шапке своих столбцов

**Files:**
- Modify: `web/src/components/table.tsx` (+ тест `web/src/components/table.test.tsx`)
- Modify: `web/src/intake/table-editor.tsx`, `web/src/intake/intake-table.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/intake/table-editor.test.tsx`, `web/src/intake/intake-table.test.tsx`

**Interfaces:**
- Consumes: Task 1 — `Table.details`, `IntakeTable` как держатель состояния правок.
- Produces, `Table`: `TableColumn` получает необязательное `header?: ReactNode` — выводится в `<th>` под подписью
  столбца (подпись остаётся текстом `label`, доступное имя столбца не меняется).
- Produces, `table-editor.tsx`:
  - `export function useColumnChoices(table: IntakeTable): { choices: readonly (IntakeField | "")[]; choose(index: number, value: IntakeField | ""): void; chosen: readonly IntakeField[]; incomplete: boolean; repeated: readonly IntakeField[] }`
    — перенос из `ColumnMapForm` вычислений `choices`/`chosen`/`incomplete`/`repeated` (начальные значения — из
    `table.mapping`, как сейчас; `REQUIRED_FIELDS` и правило «вес или итог» не дублировать — взять существующие).
  - `export function ColumnSelect(props: { header: string; index: number; value: IntakeField | ""; onChange(value: IntakeField | ""): void; disabled: boolean })`
    — один `Select` с вариантами «не нужно» и полями из `INTAKE_FIELDS`, `aria-label` «Столбец «{header}»» (пустой
    заголовок → «Столбец N» как сейчас), ширина по `w-full min-w-32`, высота `h-8`.
  - `ColumnMapForm` теряет сами списки: остаются легенда, подсказка «выберите столбцы…», сообщения о повторе, «Запомнить
    для цеха», «Сопоставить столбцы» и ошибка; получает `choices`-состояние пропсом (`useColumnChoices`-результат).
- `intake-table.tsx` для `table.kind === "unknown"` и `editable`: вызывает `useColumnChoices(table)` и кладёт
  `ColumnSelect` в `header` каждого сырого столбца `c{index}` (`columnsOf` получает функцию, дающую `header` столбца).
  Для не-`unknown` таблиц и для `editable=false` `header` не задаётся.

- [ ] **Step 1: Тест `Table`**: столбец с `header` выводит вложение внутри своего `<th>` под подписью; без `header`
  разметка прежняя; потребители без `header` не затронуты.
- [ ] **Step 2:** прогнать — падает. Реализовать `header` в `table.tsx`. Зелёный.
- [ ] **Step 3: Тесты** (`table-editor.test.tsx`, `intake-table.test.tsx`): 8 списков стоят в `<th>` своих столбцов
  (`within(columnheader)`), выбор в списке столбца «Размер» меняется только для него; «Сопоставить столбцы»
  недоступна, пока набор неполный; повтор поля показывает сообщение; полный набор → кнопка активна, `map_columns`
  уходит с тем же `mapping`, что и до переноса (сверить с существующим тестом); пустой заголовок столбца → «Столбец N»;
  Review Focus 4: выбор сохраняется после ответа `intake_stale` и после «Обновить разбор» с теми же `table.id`;
  `editable=false` и таблицы `spec` — списков в шапке нет.
- [ ] **Step 4:** прогнать — падает. Реализовать `useColumnChoices`, `ColumnSelect`, перенести состояние из
  `ColumnMapForm` в `IntakeTable`, подключить списки в шапку. Старые тесты `ColumnMapForm`, которые искали списки
  внутри формы, перенести на новое место.
- [ ] **Step 5:** `npx vitest run src/intake src/components src/inquiries`, затем `npm --prefix web test`, `typecheck`,
  `build` — зелёные. Не коммитить.

---

### Task 3: Документы и приёмка на стенде

**Files:**
- Modify: `README.md` (раздел «Приём проекта из PDF — экран (план 20)»: форма строки раскрывается отдельной строкой,
  списки разметки в шапке столбцов), `BACKLOG.md` (строки плана 21 и «Долг плана 20»: две закрытые находки стенда
  вычеркнуть в «Закрыто планом 21»), `DESIGN.md` (раздел «Решения»: две строки по бриф-формату
  `- 2026-11-28: <суть> (бриф design/briefs/2026-11-28-экран-разбора-проекта-форма-правки-строки-раскрывается-отдел.md, предложение 1)`),
  `logs/desops.log`
- Create: `docs/superpowers/reviews/plan21/acceptance.md`

- [ ] **Step 1:** Править README, BACKLOG, DESIGN.md; в «Решения» DesOps — только применённое («вкус 1»).
- [ ] **Step 2: DesOps.** `lint-design.ps1 -Path web/src/intake` и `-Path web/src/components`; `lint-contract.ps1
  -ProjectDir . -Sync` → `ok` (изменение `design/identity.json` только в переводах строк — **не коммитить**);
  строка в `logs/desops.log`: `2026-11-28 экран разбора — форма строки и списки столбцов: engine=manual audit=ok contract=ok`
  (если lint нашёл что-то — `audit=findings:N` и находки в долг).
- [ ] **Step 3:** каркас `acceptance.md` по образцу `docs/superpowers/reviews/plan20/acceptance.md`: «Что сделано»,
  «Проверки из корня» (фактические выводы прогонов `npm test` / `typecheck` / `build`), раздел «Стенд — заполнит
  контроллер», «Не проверено».
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — зелёные, строки выводов в `acceptance.md`. Не
  коммитить. (Шаг стенда — на контроллере: сценарий плана 20 «замена → разметка → приём» плюс ширины 1440 и 1024 px.)
