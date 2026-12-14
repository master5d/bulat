# План 12 — экран материалов: вкладка «Материалы» в карточке заказа и правила материалов в настройках — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** владелец и офис в карточке заказа загружают ведомость деталей, считают раскрой, сравнивают два варианта
с деньгами, смотрят карту реза и применяют вариант к смете; владелец в настройках правит правила материалов.

**Architecture:** экран — только клиент над готовым API плана 11; новых маршрутов и действий нет. Код экрана живёт
в `web/src/materials/`: типы и форматирование отдельно от компонентов, компоненты показа (карточки вариантов,
ведомость с раскрытием, карта реза) отдельно от контейнера вкладки, который читает состояние и шлёт действия.
В ядре меняется одно: лента заказа начинает показывать записи о ведомости и плане раскроя.

**Tech Stack:** React 19, TypeScript, vitest, `@desops/ui-kit` (вендорная копия), lucide-react; Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-11-18-bulat-materials-cutting-design.md` (§4.2, §4.5, §4.6, §5, §8 «План 12»).

**Макет:** `docs/design/mockups/materials-block-v1.html`, вкладки «B. Сначала решение» и «Состояния» — выбор
владельца 2026-11-19 (`DESIGN.md`, «Решения»). Раскладка, порядок частей и состояния берутся оттуда; разметка и
стили макета не копируются — экран собирается из компонентов и токенов кабины.

**Исполнение:** делегатами через драйвер SDD (слово владельца 2026-11-18); коммиты делает контроллер.

## Global Constraints

- Данные — только вымышленные (фабрики `tests/factories.py`, `bulat.demo`). Настоящих проектов и имён нет.
- Новых зависимостей нет: `web/package.json`, `web/package-lock.json`, `uv.lock`, `pyproject.toml`, `docs/sbom.md`,
  `web/vendor/` не меняются.
- Маршруты, действия реестра, схема базы и коды ошибок не меняются; миграций нет.
- `DESIGN.md`: одна светлая тема; цвета только токенами (hex и палитра Tailwind мимо токенов запрещены —
  `lint-design.ps1`, `gates/color.test.ts`); анимаций и переходов нет, даже `transition-colors`
  (`gates/motion.test.ts`); статус — цвет, значок lucide и подпись вместе (`StatusBadge`); таблицы — `<table>` на
  токенах, текст `text-dense`; цифры — `font-mono tabular-nums`; кнопки ui-kit размера `sm`; вложенных карточек нет.
- Компоненты ui-kit импортируются поштучно (`@desops/ui-kit/components/…`); диалог — только обёртка
  `web/src/components/dialog.tsx` / `confirm-dialog.tsx`.
- Все тексты — ключами в `web/src/i18n/ru.ts` через `t()`; кириллицы в `.tsx`/`.ts` вне `ru.ts` нет
  (`gates/cyrillic.test.ts`).
- Массы и деньги приходят строками и не складываются на клиенте как `number`: итоги берутся готовыми из ответа API.
- Проверка: `uv run --offline pytest -q` из корня; `npm --prefix web test`, `npm --prefix web run typecheck`,
  `npm --prefix web run build`.

## Review Focus

- Расчёт раскроя идёт в запросе дольше общего таймаута клиента (20 с): запрос расчёта живёт 120 с, кнопка на время
  расчёта заблокирована, второй клик второго запроса не шлёт; `network_timeout` показан словами с повтором.
- План без цен (`cost: null`, `cost_complete: false`): экран не падает, вместо суммы — «цены заданы не для всех
  профилей», рекомендация подписана «по массе», «Применить» заблокировано с причиной словами.
- Короткая деталь на длинном хлысте (200 мм на 12 000 мм): подпись куска не вылезает за кусок и не наезжает на
  соседний; позиция и длина каждого куска доступны текстом без наведения.
- Ведомость с ошибками строк: показаны номер строки и причина словами; при сотнях ошибок — первые 20 и счётчик
  остальных; прежние ведомость и план на экране не меняются.
- Правила изменили в другой вкладке, человек жмёт «Применить»: ответ `cutting_plan_stale` показан, блок перечитал
  состояние и стал «устаревшим»; двойной клик «Применить» шлёт один запрос.
- Заказ закрыт: загрузки, пересчёта и применения на экране нет, план и карта реза читаются.

## Решения контроллера (общие для задач)

- **Где блок.** Пятая вкладка карточки заказа `materials`, после `sections`; адрес `?tab=materials`. Карточка
  открыта владельцу и офису — тем же ролям, что читают план раскроя.
- **Порядок частей (вариант B).** Шапка: статус плана и кнопки «Загрузить ведомость», «Пересчитать». Ниже — две
  карточки вариантов рядом с плоской оценкой. Ниже — сводная ведомость; строка профиля раскрывается кнопкой и
  показывает карту реза этой группы. Переключатель «Без стыков / Со стыками» над ведомостью выбирает, чьи хлысты,
  масса к закупке, отход и карта показаны; по умолчанию — применённый вариант, иначе рекомендуемый.
- **Точность.** Масса — один знак после запятой; длина в ведомости — метры, один знак; на карте реза — миллиметры
  целым; отход — проценты, один знак; деньги — с копейками. Разделитель тысяч — неразрывный пробел, дробный — запятая.
- **Статус плана** (значок и подпись): «актуален» — good; «устарел» — warning; «не рассчитан» — neutral.
  **Метод группы:** `optimal` — good «оптимум доказан»; `improved` — neutral «улучшено за отведённое время»;
  `heuristic` — warning «быстрая раскладка»; рядом — нижняя граница числа хлыстов.
- **Когда «Применить» заблокировано** — причина написана под кнопкой: план устарел; в варианте есть деталь «не
  раскраивается» (позиции названы); цены неполные; заказ закрыт. Вариант, применённый по текущему отпечатку,
  вместо кнопки несёт подпись «применён» с суммой и датой.
- **Предупреждение о двойном счёте** — текст спеки §4.6 — показано, когда `manual_materials` и `applied` оба есть.
- **Применение** идёт через подтверждение (`ConfirmDialog`) с названием варианта и суммой.
- **Предложение агента** (`proposed: true`): строка «Агент предложил вариант — решение ждёт в очереди» со ссылкой
  на `/decisions`.
- **Фикстуры** веб-тестов — ответы настоящих маршрутов, сверенные `tests/test_web_fixtures.py`; состояния (устарел,
  применён, без цен, не раскраивается) тесты получают правкой копии фикстуры.

---

### Task 1: Лента заказа, фикстуры экрана и ключи ленты

**Files:**
- Modify: `src/bulat/services/feed.py`, `tests/test_web_fixtures.py`, `web/src/i18n/ru.ts`
- Create: `web/src/test/fixtures/cutting-plan.json`, `web/src/test/fixtures/material-rules.json`
- Test: `tests/test_order_feed.py`, `tests/test_web_fixtures.py`

**Interfaces:**
- Produces:
  - Лента `GET /orders/{id}/feed` отдаёт записи журнала по `order_parts` и `order_cutting_plans` этого заказа.
  - `cutting-plan.json` — ответ `GET /orders/{id}/cutting-plan` заказа-черновика с посчитанным актуальным планом
    без применения: шесть вымышленных строк деталей — две группы проката (в одной деталь 12 300 мм, в другой две
    одинаковые позиции, дающие одинаковые хлысты) и одна листовая; правила — `bulat.demo.kmd_package.demo_rules()`.
  - `material-rules.json` — ответ `GET /settings/material-rules` на тех же правилах.
  - Ключи `feed.entity.order_parts` («ведомость деталей»), `feed.entity.order_cutting_plans` («план раскроя»).

- [ ] **Step 1: Тесты.** `tests/test_order_feed.py::test_feed_shows_parts_and_cutting`: после загрузки ведомости,
  расчёта и применения варианта в ленте есть записи с действиями `order.parts.replace`, `order.cutting.compute`,
  `order.cutting.apply`; повторная загрузка ведомости (прежние строки удалены) записей первой загрузки не теряет;
  записи чужого заказа в ленту не попадают. `tests/test_web_fixtures.py`: строители `_cutting_plan`,
  `_material_rules` в `FIXTURE_ROUTES`; бюджет расчёта в строителе — 2 с через `BULAT_CUTTING_BUDGET_SECONDS`.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** `_ORDER_CHILDREN` дополняется двумя таблицами (у плана раскроя первичный ключ — `order_id`);
  фикстуры записываются из ответа строителей; ключи в `ru.ts`.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_order_feed.py tests/test_web_fixtures.py` — зелёные.

### Task 2: Типы, форматирование и таймаут запроса расчёта

**Files:**
- Create: `web/src/materials/types.ts`, `web/src/materials/format.ts`
- Modify: `web/src/api/client.ts`, `web/src/i18n/ru.ts`
- Test: `web/src/materials/format.test.ts`, `web/src/api/client.test.ts`

**Interfaces:**
- Consumes: `web/src/test/fixtures/cutting-plan.json` (задача 1) — форма ответа.
- Produces:
  - `ApiRequestInit.timeoutMs?: number` — перекрывает выбор таймаута; `COMPUTE_TIMEOUT_MS = 120_000` в `client.ts`.
  - `types.ts`: `VariantKey = "no_splice" | "splice"`, `Method = "optimal" | "improved" | "heuristic"`, `Piece`
    (`position`, `length_mm`, `part: 0 | 1 | 2`), `Bar` (`stock_mm`, `remnant_mm`, `pieces`), `GroupPlan`, `Variant`,
    `SummaryRow`, `FlatEstimate`, `PlanData`, `CuttingState` (`parts`, `fingerprint`, `summary`, `plan`, `applied`,
    `manual_materials`, `proposed`) — поля и типы точно по фикстуре; `cost: string | null`.
  - `format.ts`: `kg(value: string): string`; `meters(mm: number): string`; `percent(value: string): string`;
    `rub(value: string | null): string | null`; `barRows(bars: Bar[]): { count: number; bar: Bar }[]` — одинаковые
    хлысты (та же длина хлыста и та же последовательность кусков) сведены в строку, порядок — по первому появлению;
    `stockText(group: GroupPlan): string` — «30 × 12 м», несколько длин через запятую;
    `variantOf(data: PlanData, key: VariantKey): Variant`; `groupOf(variant, row: SummaryRow): GroupPlan | null`
    (лист — `null`).

- [ ] **Step 1: Тесты.** `kg("26123.52") === "26 123,5"` (пробел неразрывный), `kg("0") === "0,0"`;
  `meters(359300) === "359,3"`; `rub("2319985.19")` оканчивается на `985,19 ₽`, `rub(null) === null`;
  `barRows([a, a, b, a])` → `[{count: 3, bar: a}, {count: 1, bar: b}]`; хлысты с теми же кусками в другом порядке не
  сводятся; `stockText` на группе фикстуры; `groupOf` листовой строки — `null`. `client.test.ts`: запрос с
  `timeoutMs: 50` обрывается `network_timeout` раньше общего таймаута; без поля поведение прежнее.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; фикстура импортируется в тест как значение типа `CuttingState` без приведения через
  `unknown`.
- [ ] **Step 4:** `npm --prefix web test -- src/materials/format.test.ts src/api/client.test.ts` и
  `npm --prefix web run typecheck` — зелёные.

### Task 3: Карта реза и сводная ведомость с раскрытием

**Files:**
- Create: `web/src/materials/cut-map.tsx`, `web/src/materials/summary-table.tsx`
- Modify: `web/src/i18n/ru.ts`
- Test: `web/src/materials/cut-map.test.tsx`, `web/src/materials/summary-table.test.tsx`

**Interfaces:**
- Consumes: `types.ts`, `format.ts` (задача 2).
- Produces:
  - `CutMap({ group }: { group: GroupPlan })` — значок и подпись метода с нижней границей; строки `barRows`:
    «×N», полоса хлыста, остаток. Кусок — доля ширины `length_mm / stock_mm`; часть со стыком (`part` 1 или 2) —
    значок и подпись «ч. 1» / «ч. 2»; остаток — штриховка на токенах и «ост. N». Подпись куска, которая не
    помещается, в полосе не рисуется. Под полосой каждой строки — тот же состав текстом: «поз. 7 — 5 980 мм, …,
    остаток 34 мм». Детали «не раскраивается» — предупреждение с позициями.
  - `SummaryTable({ data, summary, variant }: { data: PlanData | null; summary: SummaryRow[]; variant: VariantKey })` —
    столбцы: профиль, сталь, деталей, м, кг чист., хлысты, кг к закупке, отход. Строка проката — кнопка с
    `aria-expanded`; раскрытая строка показывает `CutMap` следующей строкой таблицы во всю ширину. Строка листа не
    раскрывается: в «хлысты» — «лист, надбавка N %». Без плана (`data === null`) — только первые пять столбцов.

- [ ] **Step 1: Тесты.** Карта: группа фикстуры с двумя одинаковыми хлыстами даёт строку «×2»; деталь 12 300 мм
  показана двумя кусками с подписями частей; текст под полосой называет каждую позицию и остаток; кусок 200 мм на
  хлысте 12 000 мм — подписи в полосе нет, в тексте под полосой он есть; у метода `heuristic` подпись «быстрая
  раскладка» и значок. Ведомость: числа строки равны `format` от значений фикстуры; клик по строке раскрывает
  карту именно её группы, второй клик закрывает; смена `variant` меняет хлысты и массу к закупке; строка листа без
  кнопки; `data === null` — столбцов закупки нет.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по макету (вкладка B, раскрытая строка).
- [ ] **Step 4:** `npm --prefix web test -- src/materials/cut-map.test.tsx src/materials/summary-table.test.tsx`
  и `npm --prefix web run typecheck` — зелёные.

### Task 4: Вкладка «Материалы» — варианты, расчёт, применение, состояния

**Files:**
- Create: `web/src/materials/variant-cards.tsx`, `web/src/materials/materials-tab.tsx`
- Modify: `web/src/orders/order-card.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/materials/materials-tab.test.tsx`, `web/src/orders/orders.test.tsx`

**Interfaces:**
- Consumes: `SummaryTable` (задача 3), `format.ts`, `types.ts`, `COMPUTE_TIMEOUT_MS` (задача 2); маршруты
  `GET /orders/{id}`, `GET /orders/{id}/cutting-plan`, `POST /orders/{id}/cutting-plan`,
  `POST /orders/{id}/cutting-plan/apply` с телом `{ variant, fingerprint }` (отпечаток — `plan.fingerprint`).
- Produces:
  - `VariantCards({ state, blocked, onApply })` — две карточки: хлыстов, к закупке, отход (кг и %), стыков,
    стоимость; рекомендуемая помечена значком и подписью с основанием (`recommended_by`: по стоимости или по массе);
    под карточками — плоская оценка `flat` с процентом надбавки. `blocked: string | null` — общая причина блокировки.
  - `MaterialsTab({ orderId }: { orderId: string })` — контейнер; в `order-card.tsx` вкладка `materials` после
    `sections`, ключ `order.tab.materials`.
  - Кнопка «Загрузить ведомость» в этой задаче не рисуется: её добавляет задача 5 правкой `materials-tab.tsx`.

- [ ] **Step 1: Тесты** (фикстура и её правленые копии, `stubFetch`):
  - актуальный план: обе карточки с числами фикстуры, рекомендуемая помечена, плоская оценка показана;
  - `plan: null`, детали есть: статус «не рассчитан», кнопка «Рассчитать», ведомость из `summary`;
  - `parts: 0`: пустое состояние словами, вариантов и ведомости нет;
  - `stale: true`: статус «устарел» со значком, «Применить» заблокировано с причиной; при `applied` — строка
    «в смете прежняя сумма …, сама она не меняется»;
  - вариант с `uncuttable: [9]`: причина называет позицию 9, второй вариант применить можно;
  - `cost: null`: вместо суммы — текст о ценах, рекомендация «по массе», «Применить» заблокировано;
  - `applied` по текущему отпечатку: у этого варианта подпись «применён», сумма и дата; с `manual_materials: true` —
    предупреждение о двойном счёте; без `applied` предупреждения нет;
  - `proposed: true`: строка о решении агента со ссылкой на `/decisions`;
  - «Пересчитать»: один `POST /cutting-plan`, во время запроса кнопка заблокирована и второй клик запроса не шлёт,
    после ответа экран показывает новый план; ошибка показана `ErrorLine`;
  - «Применить» → диалог с названием варианта и суммой → подтверждение шлёт один `POST …/apply` с `variant` и
    `fingerprint` плана, двойной клик — один запрос; ответ `409 cutting_plan_stale` — ошибка словами и повторное
    чтение состояния;
  - заказ `closed`: кнопок расчёта и применения нет, план показан.
  - `orders.test.tsx`: `?tab=materials` открывает вкладку.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; статусы ответов сверить с `src/bulat/errors.py`.
- [ ] **Step 4:** `npm --prefix web test -- src/materials/materials-tab.test.tsx src/orders/orders.test.tsx` и
  `npm --prefix web run typecheck` — зелёные.

### Task 5: Загрузка ведомости деталей

**Files:**
- Create: `web/src/materials/parts-import.tsx`
- Modify: `web/src/materials/materials-tab.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/materials/parts-import.test.tsx`

**Interfaces:**
- Consumes: `POST /orders/{id}/parts-import` (multipart, поле `file`; ответ `{ parts: number }`; ошибка
  `parts_import_error` с `detail.rows: { row: number; code: string }[]`), шаблон `/api/v1/templates/parts.xlsx`;
  образец — `web/src/orders/estimate-import.tsx`.
- Produces: `PartsImport({ orderId, onImported })`; в `MaterialsTab` открывается кнопкой «Загрузить ведомость»
  (в пустом состоянии показана сразу), после успеха состояние блока перечитывается. Ключи `materials.row_error.<code>`
  на каждый код строки из `src/bulat/imports/parts_table.py`.

- [ ] **Step 1: Тесты.** Успех: «загружено N деталей», `onImported` вызван; подсказка говорит, что ведомость
  заменяется целиком; ссылка на шаблон есть. Ошибка строк: список «строка 7 — причина словами» в порядке сервера,
  `row: 0` показан как «заголовок таблицы»; 25 ошибок — показаны 20 и «ещё 5»; `onImported` не вызван. Ошибка без
  `rows` (`file_too_large`, `order_closed`) — `ErrorLine`. Заслон: каждый код из `RowError(…, "код")` в
  `parts_table.py` имеет ключ `materials.row_error.<код>` (тест читает исходник, как `gates/errors-gate.test.ts`).
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `npm --prefix web test -- src/materials/parts-import.test.tsx src/materials/materials-tab.test.tsx`
  и `npm --prefix web run typecheck` — зелёные.

### Task 6: Правила материалов в настройках

**Files:**
- Create: `web/src/settings/material-rules-tab.tsx`
- Modify: `web/src/settings/settings-page.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/settings/material-rules.test.tsx`

**Interfaces:**
- Consumes: `GET /settings/material-rules`, `PUT /settings/material-rules` — тело и ответ одной формы
  (`material-rules.json`): `default` (`stock_lengths_mm`, `kerf_mm`, `end_trim_mm`, `max_splices`, `min_piece_mm`,
  `price_per_tonne`, `flat_allowance`, `splice_price`) и `rules[]` (`group`, `steel | null` и те же шесть полей
  правила); ошибка `material_rules_invalid`.
- Produces: `MaterialRulesTab()`; вкладка настроек `materials` после `coefficients`, ключ `settings.tab.materials`.
  Форма: правило по умолчанию (включая надбавку в процентах и цену стыка) и таблица правил по профилям с
  добавлением и удалением строки; длины хлыстов — список через запятую в миллиметрах; «стыков на деталь» — выбор
  0 или 1; пустая цена — «деньги по профилю не считаются», это написано подсказкой. Сохранение — одним `PUT`.

- [ ] **Step 1: Тесты.** Форма открывается со значениями фикстуры; правка цены и сохранение шлют `PUT` с полным
  телом, где неизменённые поля равны фикстуре, а числа ушли в той же форме, что пришли (строки остаются строками);
  добавленная строка профиля попадает в `rules`, удалённая пропадает; пустая цена уходит как `null`; длины
  «12000, 11700» уходят списком чисел; ввод «12 м» в длины — ошибка поля, запрос не уходит; ответ
  `material_rules_invalid` показан словами, введённое не теряется; после успеха — строка «сохранено» и подсказка,
  что планы раскроя заказов стали устаревшими.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по образцу `coefficients-tab.tsx` (`failureOf`, `FormField`, `useFocusFirstInvalid`).
- [ ] **Step 4:** `npm --prefix web test -- src/settings/material-rules.test.tsx src/settings/settings.test.tsx` и
  `npm --prefix web run typecheck` — зелёные.

### Task 7: Строка раскроя в смете и документы

**Files:**
- Modify: `README.md`, `BACKLOG.md`, `DESIGN.md`, `web/src/orders/cost-lines-editor.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/orders/order-form.test.tsx`

**Interfaces:**
- Consumes: `GET /orders/{id}/cost-lines` — строка с `source: "cutting"`, `amount`, `note`.
- Produces: над редактором строк затрат — строка только для чтения: «Материалы по раскрою — <пометка варианта>:
  сумма. Меняется применением варианта на вкладке „Материалы“» со ссылкой на `/orders/{id}?tab=materials`. В
  редактор строка раскроя по-прежнему не попадает.

- [ ] **Step 1: Тесты.** Со строкой раскроя в ответе: строка только для чтения с суммой и ссылкой показана, в
  редакторе её нет, сохранение сметы её в теле не шлёт; без строки раскроя блока нет.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация. `README.md` — раздел о вкладке «Материалы» и правилах в настройках (кто что может,
  что расчёт идёт в запросе). `DESIGN.md` — в «Решения» строка о компонентах карты реза (штриховка остатка, значок
  части, метод группы). `BACKLOG.md` — план 12 в перечне планов; из «Долг плана 11» снять закрытые экраном и лентой
  пункты.
- [ ] **Step 4:** `npm --prefix web test -- src/orders/order-form.test.tsx`, `npm --prefix web run typecheck`,
  `npm --prefix web run build` — зелёные.

---

## Приёмка (контроллер, после финального ревью)

1. Полные прогоны из корня: `uv run --offline pytest -q`; `npm --prefix web test`; `npm --prefix web run typecheck`;
   `npm --prefix web run build`; `lint-design.ps1`.
2. Стенд: чистая локальная база, `bulat demo seed`, `bulat demo materials`, `BULAT_WEB_DIST=web/dist bulat serve`.
3. Вкладка «Материалы» заказа `ДЕМО-001-КМД` открыта в браузере, снимок экрана просмотрен; числа карточек
   вариантов, ведомости и одной карты реза сверены с ответом `GET /orders/{id}/cutting-plan` с точностью экрана.
4. Правка цены в настройках делает план устаревшим: статус со значком и подписью на снимке, «Применить»
   заблокировано. После пересчёта вариант применён, строка раскроя видна в смете и в ленте заказа.
5. Метод группы показан значком и подписью на снимке раскрытой строки.
6. Запись — `docs/superpowers/reviews/plan12/acceptance.md`; слияние в `main` локально, без push.

## Замечания к запуску драйвера

- Worktree `.worktrees/plan12`, ветка `plan12-materials-screen`; в нём `npm --prefix web ci`.
- `sdd.json`: `web/` из `guard` убрать; в `guard` — `web/vendor/`, `web/package.json`, `web/package-lock.json`,
  `uv.lock`, `pyproject.toml`, `docs/sbom.md`, `docs/superpowers/specs/`, `docs/superpowers/plans/`,
  `docs/design/mockups/`. Проверки по расширению (`checks.by_ext`) для `.ts` и `.tsx` — vitest; перед первым
  раундом контроллер руками проверяет, что шаблон с путём от корня репо находит файл теста.
- `checks.always` пуст: полные прогоны делает контроллер перед коммитом задачи.
