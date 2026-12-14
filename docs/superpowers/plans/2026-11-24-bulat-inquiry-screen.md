# План 15 — экран заявки: раздел «Заявки», карточка с ценой справа, справочники предрасчёта в настройках — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** офис ведёт заявку на экране от создания до заказа или отказа, технолог проверяет и подтверждает расчёт,
владелец правит тарифы и операции в настройках; цифры экрана — цифры API.

**Architecture:** экран — клиент над API планов 13–14. Код живёт в `web/src/inquiries/`: типы и форматирование
отдельно от компонентов; блоки показа (позиции, металл, цена, проверка) отдельно от контейнера карточки, который
читает состояние и шлёт действия. На клиенте цена не считается: каждая правка уходит на сервер, карточка
перечитывает состояние. На сервере добавляется одно — признаки позиции для выбора класса (спека §5.2).

**Tech Stack:** React 19, TypeScript, vitest, `@desops/ui-kit` (вендорная копия), lucide-react; Python 3.12, pytest.

**Spec:** `docs/superpowers/specs/2026-11-23-bulat-estimate-design.md` (§5.1–5.9, §7 «План 15»).

**Макет:** `docs/design/mockups/inquiry-card-v1.html`, вкладки «B. Итог всегда справа», «Список заявок» и
«Состояния» — выбор владельца 2026-11-24. Раскладка, порядок частей и состояния берутся оттуда; разметка и стили
макета не копируются — экран собирается из компонентов и токенов кабины.

**Исполнение:** делегатами через драйвер SDD; коммиты делает контроллер.

## Global Constraints

- Данные — только вымышленные (фабрики `tests/factories.py`, `bulat.demo`). Настоящих проектов, имён и цен нет.
- Новых зависимостей нет: `web/package.json`, `web/package-lock.json`, `uv.lock`, `pyproject.toml`, `docs/sbom.md`,
  `web/vendor/` не меняются.
- Маршруты, действия реестра, схема базы и коды ошибок не меняются; миграций нет. Единственная правка ответа API —
  ключ `position_facts` (задача 1).
- `DESIGN.md`: одна светлая тема; цвета только токенами (`lint-design.ps1`, `gates/color.test.ts`); анимаций и
  переходов нет (`gates/motion.test.ts`); статус и происхождение — цвет, значок lucide и подпись вместе; таблицы —
  `<table>` на токенах, текст `text-dense`; цифры — `font-mono tabular-nums`; кнопки ui-kit размера `sm`; вложенных
  карточек нет.
- Компоненты ui-kit импортируются поштучно; диалог — только обёртки `web/src/components/dialog.tsx` и
  `confirm-dialog.tsx`.
- Все тексты — ключами в `web/src/i18n/ru.ts` через `t()`; кириллицы в `.tsx`/`.ts` вне `ru.ts` нет
  (`gates/cyrillic.test.ts`). Слов «±15 %» на экране нет (спека §5.5).
- Деньги, массы и минуты приходят строками и на клиенте не складываются и не умножаются: итоги, вилка, доли
  происхождения берутся из ответа API. Доля происхождения в процентах — единственное деление на клиенте, для показа.
- Проверка: `uv run --offline pytest -q` из корня; `npm --prefix web test -- --maxWorkers=2`,
  `npm --prefix web run typecheck`, `npm --prefix web run build`.
- Файлы задачи: если правило задачи ломает тест, не названный в её **Files**, делегат правит этот тест и называет
  его в отчёте первой строкой (урок плана 14).

## Review Focus

- Заявку правят в двух вкладках: вторая шлёт подтверждение со старым отпечатком. Ответ
  `inquiry_fingerprint_mismatch` показан словами, карточка перечитана, кнопка снова активна.
- Расчёт неполный (`quote.complete: false`, строка с `missing`): вместо суммы строки — причина словами, итог
  подписан «неполный», «Отправить на проверку» заблокировано с причиной; нулём пропуск не заменяется.
- Двойной клик на любом действии (сохранить, отправить, подтвердить, создать заказ, расчёт раскроя) шлёт один запрос.
- Заявка с исходом или подтверждённая: полей ввода и кнопок правки нет, цифры — снимок; старый снимок без
  `position_facts` и без части ключей карточку не роняет.
- Цена заказа вне вилки: поле называет границы до отправки; ответ `price_outside_quote` показан словами с
  границами из ответа, диалог не закрывается, введённое не теряется.
- Ошибка `inquiry_invalid` с `detail` (`position`, `line`, `field`, `reason`): в диалоге позиции подсвечено поле и
  причина словами; причина без ключа перевода показана общим текстом и кодом, а не пустотой.
- Технолог входит в кабину и видит то же, что офис; мастер раздела «Заявки» не видит и по прямому адресу получает
  отказ словами.

## Решения контроллера (общие для задач)

- **Адреса.** `/inquiries` — список; `/inquiries/:inquiryId` — карточка. Пункт навигации «Заявки» после «Заказы».
  Раздел и кабина открыты ролям `owner`, `staff`, `technologist`.
- **Раскладка карточки (вариант B).** Шапка во всю ширину: номер, статус, название, клиент, дата, срок ответа,
  действия. Ниже две колонки: слева блок «Позиции» (позиции, затем работа и прочие строки заявки) и блок «Металл»;
  справа, закреплённо (`sticky`), блок «Цена»: вилка крупно, коэффициенты, разбор итога, «Откуда цифра», проверка.
  Уже 900 px правая колонка уходит под левую и не закреплена.
- **Когда правка разрешена.** Статус `draft` или `review` и исхода нет — как `_require_editable` сервера. Иначе
  карточка только читается.
- **Правка — диалогами, запись — целиком.** Шапка, коэффициенты, позиция, прочая строка правятся в диалоге;
  сохранение шлёт `PUT /inquiries/{id}` с полным телом (шапка, `load_factor`, `urgency_factor`, `positions`,
  `other_lines`), собранным из последнего прочитанного состояния с одной изменённой частью. После ответа карточка
  перечитывает `GET /inquiries/{id}`.
- **Статус заявки** (значок и подпись): `draft` без замечания — neutral «черновик»; `draft` с `review_note` — warning
  «возвращён с замечанием»; `review` — neutral «на проверке» со значком часов; `confirmed` — good «подтверждён»;
  исход `order` — good «заказ создан»; исходы `client_declined`, `shop_declined` — neutral «отказ клиента», «отказ
  цеха». Исход сильнее статуса.
- **Происхождение строки** (значок и подпись, один компонент `OriginBadge`): `reference` «справочник», `program`
  «программа станка», `expert` «экспертно», `manual` «вручную». Четыре разных значка lucide; цвет значка —
  `text-primary` у справочника и программы, `text-text-secondary` у экспертного и ручного. Статусные цвета
  происхождению не даются.
- **Полоса «Откуда цифра»** — доли `provenance_max` (при вилке подпись «по верхней границе»); сегменты — токены
  `seq-450`, `seq-600`, `seq-200` и штриховка на токенах для «вручную»; под полосой легенда со значком, подписью и
  процентом с одним знаком. Нулевые доли не рисуются.
- **Точность.** Деньги — с копейками; вилка — «от … до» через многоточие, при равных границах одна цифра; масса
  позиции — тонны, три знака; масса потребности — килограммы, один знак, итог — тонны, три знака; минуты — два знака;
  коэффициенты — два знака на экране, в теле запроса строка как введена.
- **Кто что видит.** Кнопки «Подтвердить», «Вернуть» — `owner`, `technologist`. Если `review.last_edited_by`
  равен `human:<логин>` и роль не `owner` — «Подтвердить» заблокировано с причиной словами; решает всё равно
  сервер. Остальные действия — всем трём ролям.
- **Фикстуры** веб-тестов — ответы настоящих маршрутов, сверенные `tests/test_web_fixtures.py`; состояния
  (возвращён, подтверждён, исход, неполный расчёт, устаревший план) тесты получают правкой копии фикстуры.
- **НДС в заявке** не показывается (долг плана 14): всюду подпись «без НДС».

---

### Task 1: Признаки позиции в ответе API и фикстуры экрана

**Files:**
- Modify: `src/bulat/services/inquiries.py`, `src/bulat/services/inquiry_metal.py`, `tests/test_web_fixtures.py`
- Create: `web/src/test/fixtures/inquiries.json`, `inquiry-tonnage.json`, `inquiry-operations.json`,
  `tariffs.json`, `quote-operations.json`, `load-factor.json`, `metal-markup.json` (все — в
  `web/src/test/fixtures/`)
- Test: `tests/test_inquiry_metal.py`, `tests/test_inquiries.py`, `tests/test_inquiry_review.py`,
  `tests/test_inquiry_order.py`, `tests/test_inquiry_acceptance.py`, `tests/test_inquiry_metal_acceptance.py`,
  `tests/test_web_fixtures.py`

**Interfaces:**
- Produces:
  - `position_facts(positions: tuple[Position, ...], parts: list[PartLine]) -> list[dict]` в
    `services/inquiry_metal.py`; по элементу на позицию, в порядке позиций:
    `{"index": int, "mass_t": str | None, "marks": int | None, "pieces": int | None, "pieces_per_t": str | None,
    "mark_mass_min_t": str | None, "mark_mass_max_t": str | None}`. Позиция по тоннажу с массой из ведомости —
    все поля; `marks` — число разных марок позиции, `pieces` — сумма количеств деталей этих марок,
    `pieces_per_t` — один знак, массы — три знака; масса марки — суммарная по марке (числа экземпляров марки в
    ведомости нет). Позиция по тоннажу с ручной массой — только `index` и `mass_t`. Позиция по операциям — только
    `index`. Нулевая масса — `pieces_per_t: null`.
  - Ключ `position_facts` в `GET /inquiries/{id}`; попадает в снимок при подтверждении и исходе; у прежнего снимка
    без ключа ответ несёт `position_facts: null`. В отпечаток не входит.
  - Фикстуры. `inquiry-tonnage.json` — `GET /inquiries/{id}` заявки на проверке: две позиции по тоннажу из
    ведомости (у первой есть второй класс), две прочие строки, металл заказчика, план «со стыками» посчитан и в нём
    есть стыки. `inquiry-operations.json` — черновик: позиция по операциям с операциями обоих видов учёта,
    оснасткой, металлом суммой и двумя тиражами сравнения, одна прочая строка. `inquiries.json` — список из этих
    двух. `tariffs.json`, `quote-operations.json`, `load-factor.json`, `metal-markup.json` — ответы
    `GET /settings/tariffs`, `/settings/operations`, `/settings/load-factor`, `/settings/metal-markup`.
  - `_OPTIONAL_LISTS` в `tests/test_web_fixtures.py` дополняется именами списков, пустых по природе, с
    комментарием-причиной на каждое: `comparisons`, `unassigned_marks`, `work`, `need`. Остальные списки фикстур
    непусты.

- [ ] **Step 1: Тесты.** `tests/test_inquiry_metal.py::test_position_facts`: ведомость с марками «А» (2 детали по
  100,000 кг и 6 по 50,000 кг) и «Б» (4 детали по 25,000 кг), позиция по тоннажу на обе марки →
  `{"index": 1, "mass_t": "0.600", "marks": 2, "pieces": 12, "pieces_per_t": "20.0", "mark_mass_min_t": "0.100",
  "mark_mass_max_t": "0.500"}`; ручная масса → признаки `None`; позиция по операциям → всё, кроме `index`, `None`.
  `tests/test_inquiries.py::test_card_carries_position_facts`: ключ есть у черновика.
  `tests/test_inquiry_review.py::test_snapshot_keeps_position_facts`: после подтверждения и правки ведомости нет —
  значения те же, что до подтверждения; `test_old_snapshot_without_facts_reads_null`: снимок без ключа, записанный
  напрямую в базу, читается с `position_facts: null`; отпечаток заявки до и после задачи одинаков
  (`tests/test_quoting_fingerprint.py` не меняется). `tests/test_web_fixtures.py`: семь строителей в
  `FIXTURE_ROUTES`; бюджет расчёта в строителе — 2 с через `BULAT_CUTTING_BUDGET_SECONDS`.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; фикстуры записываются из ответов строителей.
- [ ] **Step 4:** `uv run --offline pytest -q tests/test_inquiry_metal.py tests/test_inquiries.py
  tests/test_inquiry_review.py tests/test_inquiry_order.py tests/test_inquiry_acceptance.py
  tests/test_inquiry_metal_acceptance.py tests/test_web_fixtures.py` — зелёные.

### Task 2: Роль технолога в кабине, типы, форматирование, значки

**Files:**
- Create: `web/src/inquiries/types.ts`, `web/src/inquiries/format.ts`, `web/src/inquiries/badges.tsx`,
  `web/src/auth/roles.ts`
- Modify: `web/src/auth/auth-context.tsx`, `web/src/auth/require-role.tsx`, `web/src/app/routes.tsx`,
  `web/src/app/app-shell.tsx`, `web/src/orders/order-card.tsx`, `web/src/money/accounts-tab.tsx`,
  `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/format.test.ts`, `web/src/inquiries/badges.test.tsx`, `web/src/auth/roles.test.ts`,
  `web/src/orders/orders.test.tsx`, тесты `web/src/auth/` и `web/src/app/`, затронутые ролью

**Interfaces:**
- Consumes: фикстуры задачи 1.
- Produces:
  - `Role = "owner" | "staff" | "technologist" | "master"` — одно определение в `auth-context.tsx`,
    `require-role.tsx` его реэкспортирует. `roles.ts`: `OFFICE: Role[] = ["owner", "staff", "technologist"]`,
    `isOffice(role: Role | null | undefined): boolean`, `isReviewer(role): boolean` (`owner`, `technologist`).
    Кабина в `routes.tsx` — `roles={OFFICE}`; `canEdit` карточки заказа и `canUpload` счетов — `isOffice`.
  - `types.ts` — поля точно по фикстурам: `InquiryStatus`, `InquiryOutcome`, `Origin`, `InquiryRow` (строка
    списка), `InquiryHeader` (`inquiry`), `QuoteLine` (`label`, `origin`, `base_min`, `base_max`, `amount_min`,
    `amount_max`, `factored`, `missing: string | null`), `QuotePosition`, `Quote`, `TonnagePositionInput`,
    `OperationsPositionInput`, `PositionInput` (объединение по `method`), `OtherLineInput`, `PositionFacts`,
    `MetalState`, `NeedRow`, `InquiryCard` (`position_facts?: PositionFacts[] | null`), `Tariff`, `QuoteOperation`.
  - `format.ts`: `fork(min: string, max: string): string`; `tonnes(value: string): string` (три знака);
    `minutes(value: string): string`; `factor(value: string): string` (два знака);
    `share(part: string, parts: Record<Origin, string>): string` — процент с одним знаком;
    `statusOf(row: { status: InquiryStatus; outcome: InquiryOutcome | null; review_note: string | null }):
    { tone: StatusTone; key: MessageKey; icon: "clock" | null }`; `editable(card: InquiryCard): boolean`;
    `actorLogin(actor: string | null): string | null` — «human:ivan» → «ivan», иначе `null`.
  - `badges.tsx`: `InquiryStatusBadge({ row })`, `OriginBadge({ origin })`, `ProvenanceBar({ parts })`.
  - Ключи `nav.inquiries`, `inquiry.status.*`, `inquiry.origin.*`, `inquiry.line.<label>` на каждую метку строки
    расчёта из `src/bulat/quoting/calc.py`, `inquiry.missing.<code>` на каждый код `missing`.

- [ ] **Step 1: Тесты.** `fork("650460.11", "767473.46")` содержит обе суммы и «…»; `fork("12000.58", "12000.58")`
  — одна сумма; `tonnes("13.485") === "13,485"`; `share("2835.00", {reference: "3595.60", program: "2997.00",
  expert: "2572.98", manual: "2835.00"}) === "23,6"`; `statusOf` — семь случаев из «Решений», исход сильнее
  статуса; `editable` — `true` для `draft` и `review` без исхода, `false` для `confirmed` и любого исхода;
  `actorLogin("system:demo-inquiries") === null`. Значки: у каждого из четырёх происхождений своя подпись и свой
  значок (разные `data-origin` и разные пути SVG); `ProvenanceBar` с нулевой долей рисует три сегмента и три строки
  легенды. Заслоны: каждая метка `label=` и каждый код `missing` из `calc.py` и `services/inquiry_metal.py` имеют
  ключи (тест читает исходники, как `gates/errors-gate.test.ts`). Роль: технолог проходит `RequireRole` кабины,
  мастер — нет; у технолога есть «Изменить» в карточке заказа.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; фикстуры импортируются в тесты как значения своих типов без приведения через
  `unknown`.
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries src/auth src/app src/orders/orders.test.tsx` и
  `npm --prefix web run typecheck` — зелёные.

### Task 3: Раздел «Заявки» — список и создание

**Files:**
- Create: `web/src/inquiries/inquiries-page.tsx`, `web/src/inquiries/inquiry-header-form.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/app/app-shell.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/inquiries-page.test.tsx`

**Interfaces:**
- Consumes: `InquiryRow`, `fork`, `InquiryStatusBadge` (задача 2); `GET /inquiries`, `POST /inquiries`
  (`InquiryCreateInput`: `number`, `inquiry_date`, `client_name`, `title`, `counterparty_id`, `legal_entity_id`,
  `reply_due`, `note`), `GET /counterparties`, `GET /legal-entities`; дата цеха — `web/src/app/shop-date.tsx`.
- Produces:
  - `InquiriesPage()` на `/inquiries`. Отбор вкладками: «В работе» (нет исхода; по умолчанию), «На проверке»,
    «С исходом», «Все»; у каждой счётчик. Столбцы: номер (ссылка на карточку), название, клиент, статус, срок
    ответа, цена без НДС. Срок раньше даты цеха у заявки без исхода — critical «срок прошёл» со значком и датой.
    `complete: false` — warning «расчёт неполный» рядом с ценой; `references_changed: true` — warning «справочник
    изменился» рядом со статусом.
  - `InquiryHeaderForm({ initial, onSubmit, submitLabel })` — поля шапки; контрагент и юрлицо — выбор с пустым
    значением; используется созданием здесь и правкой шапки в задаче 5. «Новая заявка» открывает форму в диалоге;
    после `201` — переход на `/inquiries/{id}`.

- [ ] **Step 1: Тесты.** Список фикстуры: две строки, цена первой — вилка, второй — одна цифра, статус каждой —
  значок и подпись; вкладка «На проверке» оставляет одну строку, счётчики 2 / 1 / 0 / 2; срок ответа вчера —
  значок и слова, срок у заявки с исходом — без предупреждения; `complete: false` и `references_changed: true` —
  подписи видны. Пустой список — слова и кнопка «Новая заявка». Создание: пустой номер — ошибка поля, запрос не
  уходит; успешный `POST` несёт введённое, `null` в необязательных полях и переводит на карточку;
  `duplicate_inquiry_number` показан словами, введённое не теряется; двойной клик — один запрос. Мастер по адресу
  `/inquiries` получает отказ словами; пункта навигации у мастера нет, у технолога есть.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по образцу `web/src/orders/orders-page.tsx` и вкладке «Список заявок» макета.
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries/inquiries-page.test.tsx src/app` и
  `npm --prefix web run typecheck` — зелёные.

### Task 4: Карточка заявки — чтение

**Files:**
- Create: `web/src/inquiries/inquiry-card.tsx`, `web/src/inquiries/positions-block.tsx`,
  `web/src/inquiries/metal-block.tsx`, `web/src/inquiries/price-panel.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/inquiry-card.test.tsx`, `web/src/inquiries/positions-block.test.tsx`,
  `web/src/inquiries/price-panel.test.tsx`

**Interfaces:**
- Consumes: типы, `format.ts`, значки (задача 2); `GET /inquiries/{id}`; `kg`, `stockText`-подобное
  форматирование хлыстов — из `web/src/materials/format.ts`.
- Produces:
  - `InquiryCardPage()` на `/inquiries/:inquiryId` — контейнер: читает карточку, держит `reload`, раскладывает
    шапку и две колонки. Пропсы блоков: `{ card: InquiryCard; canEdit: boolean; onChanged: () => void }`.
  - `PositionsBlock` — по позиции: заголовок с номером, способ, масса или количество, источник массы (марки или
    «вручную» со значком происхождения); у позиции по тоннажу — класс с тарифом из `references.tariffs`, второй
    класс, строка признаков из `position_facts` (без неё — строки признаков нет); таблица строк расчёта: подпись,
    `OriginBadge`, сумма после коэффициентов вилкой; итог позиции и сумма до коэффициентов, если отличается; у
    позиции по операциям — время и вид учёта в подписи строки из входа позиции и `references.operations`, таблица
    тиражей: строка расчётного количества и строки `comparisons` с пометкой «оценка». Ниже — таблица «Работа и
    прочие строки заявки»: `quote.work` (с пометкой «под коэффициентами») и `quote.other`. Строка с `missing` —
    причина словами вместо суммы.
  - `MetalBlock` — режим словами, статус плана значком и подписью (актуален / устарел / не рассчитан), выбранный
    вариант с числом хлыстов и стыков обоих вариантов, строка о цене металла (сумма `metal_total`; при металле
    заказчика — «0,00, металл даёт заказчик»), строки `quote.metal`, раскрываемая таблица потребности `need` с
    итогом в тоннах, марки вне позиций (`unassigned_marks`) с массой. Без ведомости — слова «ведомость не
    загружена». Кнопок в этой задаче нет.
  - `PricePanel` — вилка `total_min…total_max` крупно с подписью «без НДС»; коэффициенты; разбор: работа до
    коэффициентов, работа после, металл, прочие, цена; `ProvenanceBar`; строка проверки из `review`: кто отправил и
    когда, замечание возврата целиком, кто подтвердил и когда, исход с причиной и ссылкой на заказ
    (`/orders/{order_id}`); пометка «справочник изменился после подтверждения» при `references_changed`; при
    `complete: false` — «расчёт неполный» со значком.

- [ ] **Step 1: Тесты** (фикстуры и правленые копии, `stubFetch`):
  - заявка по тоннажу: суммы обеих позиций, строки «стыки», прочих строк, работы до и после коэффициентов и итог
    равны `format` от значений фикстуры; признаки первой позиции показаны; второй класс назван с тарифом;
  - заявка по операциям: шесть строк с подписями и четырьмя видами происхождения, оснастка помечена как разовая,
    три строки тиражей, расчётная выделена;
  - каждая экспертная и ручная строка несёт значок и подпись, отличные от справочной;
  - `position_facts` отсутствует и `position_facts: null` — карточка рисуется, строки признаков нет;
  - строка с `missing: "no_tariff"` и `complete: false` — причина словами, итог подписан «неполный»;
  - `plan.stale: true` — статус «устарел»; `plan: null` при деталях — «не рассчитан»; `parts: 0` — «ведомость не
    загружена»; `unassigned_marks` — марки и масса названы;
  - возвращённая заявка — замечание целиком; подтверждённая — кто и когда; исход `order` — ссылка на заказ; исход
    `client_declined` — причина; `references_changed` — пометка;
  - ошибка чтения — `ErrorLine` с повтором; `404` — слова «заявка не найдена».
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по вкладке B макета.
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries` и `npm --prefix web run typecheck` — зелёные.

### Task 5: Карточка заявки — правка расчёта

**Files:**
- Create: `web/src/inquiries/tonnage-form.tsx`, `web/src/inquiries/operations-form.tsx`,
  `web/src/inquiries/save.ts`
- Modify: `web/src/inquiries/inquiry-card.tsx`, `web/src/inquiries/positions-block.tsx`,
  `web/src/inquiries/price-panel.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/save.test.ts`, `web/src/inquiries/tonnage-form.test.tsx`,
  `web/src/inquiries/operations-form.test.tsx`, `web/src/inquiries/inquiry-card.test.tsx`

**Interfaces:**
- Consumes: `InquiryHeaderForm` (задача 3); `PUT /inquiries/{id}` (`InquiryUpdate`); `GET /settings/tariffs`,
  `GET /settings/operations`, `GET /inquiries/{id}/parts`; разбор входа позиций — `positions_from_json` и
  `other_lines_from_json` в `src/bulat/quoting/model.py` (поля форм — ровно поля, которые он принимает); ошибка
  `inquiry_invalid` с `detail: { position, line, field, reason }`.
- Produces:
  - `save.ts`: `updateBody(card: InquiryCard, change: Partial<Pick<InquiryUpdateBody, "positions" | "other_lines"
    | "load_factor" | "urgency_factor">> & Partial<HeaderFields>): InquiryUpdateBody` — полное тело из карточки и
    одной правки; `saveInquiry(id: string, body: InquiryUpdateBody): Promise<void>`;
    `invalidOf(error: ApiError): { position: number | null; line: number | null; field: string; reason: string }
    | null`.
  - `TonnageForm({ value, tariffs, marks, onSubmit })` — название, тип изделия и класс (выбор из действующих
    тарифов), второй класс (необязателен, того же типа), масса: из ведомости (флажки марок с массой каждой; марки,
    занятые другими позициями, недоступны и подписаны) или вручную.
  - `OperationsForm({ value, operations, onSubmit })` — название, количество, строки операций (операция, время
    программы и его происхождение, установ и его происхождение, число загрузок у операции «по загрузкам»), оснастка,
    металл позиции (сумма или «металл заказчика»), тиражи сравнения через запятую.
  - В карточке при `canEdit`: «Изменить» у шапки, позиции и коэффициентов; «Добавить позицию» с выбором способа;
    «Удалить позицию» через `ConfirmDialog`; добавление, правка и удаление прочей строки (вид, сумма, примечание).
  - Ключи `inquiry.reason.<reason>` на каждую причину из `model.py` и `services/inquiry_metal.py`.

- [ ] **Step 1: Тесты.** `updateBody`: неизменённые части равны карточке, строки остаются строками, порядок
  позиций сохранён. Форма по тоннажу: выбор типа ограничивает классы; второй класс равный первому — ошибка поля;
  занятая марка недоступна; ручная масса «12,5» уходит строкой `"12.5"`, `mass_source: "manual"`, `marks: []`.
  Форма по операциям: у операции «по штукам» поля загрузок нет, у «по загрузкам» есть; тиражи «18, 72» уходят
  списком чисел, «18 шт» — ошибка поля. Карточка: сохранение позиции шлёт один `PUT` с полным телом и перечитывает
  карточку, цена в правой колонке — из нового ответа; `inquiry_invalid` с `position: 1, field: "class_name"`
  подсвечивает поле в открытом диалоге, причина без ключа — общий текст и код; двойной клик — один запрос;
  подтверждённая заявка и заявка с исходом — кнопок правки нет; `inquiry_closed` и `inquiry_not_draft` в ответе —
  слова и перечитывание. Заслон: каждая причина `inquiry_error(…)` и `.error(…)` из двух исходников имеет ключ.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по образцу `web/src/settings/coefficients-tab.tsx` (`failureOf`, `FormField`,
  `useFocusFirstInvalid`, `decimalText`).
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries` и `npm --prefix web run typecheck` — зелёные.

### Task 6: Металл заявки — ведомость, режим, раскрой, выгрузка

**Files:**
- Modify: `web/src/inquiries/metal-block.tsx`, `web/src/materials/parts-import.tsx`,
  `web/src/materials/materials-tab.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/metal-block.test.tsx`, `web/src/materials/parts-import.test.tsx`,
  `web/src/materials/materials-tab.test.tsx`

**Interfaces:**
- Consumes: `POST /inquiries/{id}/parts-import`, `PUT /inquiries/{id}/metal` (`{ mode, variant }`),
  `POST /inquiries/{id}/cutting-plan`, `GET /inquiries/{id}/metal-need.xlsx`; `COMPUTE_TIMEOUT_MS`.
- Produces:
  - `PartsImport({ basePath, onImported })` — `basePath` вместо `orderId` (`/orders/{id}` или `/inquiries/{id}`);
    вкладка «Материалы» заказа передаёт свой путь, поведение её прежнее.
  - В `MetalBlock` при `canEdit`: переключатель «Металл цеха / Металл заказчика»; переключатель варианта раскроя;
    «Загрузить ведомость»; «Рассчитать раскрой» / «Пересчитать»; «Скачать потребность, xlsx» — запрос с токеном,
    файл отдаётся через объектную ссылку; кнопка есть только при актуальном плане. Без `canEdit` остаётся только
    выгрузка.

- [ ] **Step 1: Тесты.** Смена режима шлёт один `PUT` с новым `mode` и прежним `variant`, затем `onChanged`; смена
  варианта — наоборот; расчёт — один `POST` с таймаутом 120 с, кнопка на время запроса заблокирована, второй клик
  запроса не шлёт; `inquiry_has_no_parts` и `network_timeout` показаны словами; после загрузки ведомости —
  `onChanged`; ошибка строк ведомости — как в заказе; выгрузка шлёт `GET` с заголовком авторизации,
  `cutting_plan_stale` в ответе показан словами; при `plan.stale` кнопки выгрузки нет; без `canEdit` переключателей
  и загрузки нет. Тесты вкладки «Материалы» заказа зелёные с новым пропсом.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries src/materials` и `npm --prefix web run typecheck` —
  зелёные.

### Task 7: Проверка, исходы, заказ из заявки

**Files:**
- Create: `web/src/inquiries/review-actions.tsx`, `web/src/inquiries/order-dialog.tsx`
- Modify: `web/src/inquiries/inquiry-card.tsx`, `web/src/inquiries/price-panel.tsx`,
  `web/src/orders/order-card.tsx`, `web/src/i18n/ru.ts`
- Test: `web/src/inquiries/review-actions.test.tsx`, `web/src/inquiries/order-dialog.test.tsx`,
  `web/src/orders/orders.test.tsx`

**Interfaces:**
- Consumes: `POST /inquiries/{id}/submit`, `/confirm` (`{ fingerprint }` — `card.fingerprint`), `/return`
  (`{ note }`), `/reopen`, `/close` (`{ outcome: "client_declined" | "shop_declined", reason }`), `/order`
  (`{ number, counterparty_id, legal_entity_id, vat_rate, price_net }`, ответ — заказ); выбор ставки НДС по режиму
  юрлица — как в `web/src/orders/order-create-page.tsx`; `isReviewer`, `actorLogin` (задача 2).
- Produces:
  - `ReviewActions({ card, onChanged })` в шапке карточки. `draft`: «Отправить на проверку» (заблокировано при
    `complete: false` и при пустой заявке, причина словами), «Отказ». `review`: проверяющему — «Подтвердить
    расчёт», «Вернуть с замечанием» (диалог, замечание обязательно); всем — «Отказ». `confirmed`: «Создать заказ»,
    «Переоткрыть» (подтверждение: расчёт вернётся в черновик), «Отказ»; при `references_changed` —
    «Пересчитать», то же переоткрытие. С исходом действий нет. «Отказ» — диалог: чей отказ и причина.
  - `OrderDialog({ card, onCreated })` — номер заказа, контрагент и юрлицо (подставлены из заявки, обязательны),
    ставка НДС, цена без НДС: при вилке поле пустое и подписано границами, при одной цифре подставлена она. После
    `201` — переход на `/orders/{id}`.
  - Тип `Order` в `order-card.tsx` получает `inquiry_id: string | null`, `inquiry_metal_mode: "shop" | "customer"
    | null`; сводка заказа показывает ссылку «из заявки» и при `customer` — слова «металл заказчика».

- [ ] **Step 1: Тесты.** Отправка: один `POST`, затем перечитывание; `inquiry_incomplete` словами. Подтверждение
  шлёт отпечаток карточки; `inquiry_fingerprint_mismatch` — слова, перечитывание, кнопка снова активна; офис кнопок
  проверяющего не видит; технолог, чей логин стоит в `last_edited_by`, видит заблокированную кнопку с причиной,
  владелец с тем же логином — активную; ответ `403` показан словами. Возврат без текста — ошибка поля. Отказ шлёт
  выбранный исход и причину. Заказ: цена вне вилки — ошибка поля с границами, запрос не уходит; цена на границе
  уходит; `price_outside_quote`, `invalid_vat_rate`, дубликат номера в ответе — слова, диалог открыт, введённое
  цело; `201` — переход на заказ; двойной клик на каждом действии — один запрос. Заявка с исходом — действий нет.
  `orders.test.tsx`: заказ с `inquiry_id` показывает ссылку на заявку и «металл заказчика»; без него — нет.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация; статусы ответов сверить с `src/bulat/errors.py`.
- [ ] **Step 4:** `npm --prefix web test -- src/inquiries src/orders` и `npm --prefix web run typecheck` —
  зелёные.

### Task 8: Справочники предрасчёта в настройках и документы

**Files:**
- Create: `web/src/settings/tariffs-tab.tsx`, `web/src/settings/quote-operations-tab.tsx`
- Modify: `web/src/settings/settings-page.tsx`, `web/src/i18n/ru.ts`, корневые `README.md`, `BACKLOG.md`,
  `DESIGN.md`
- Test: `web/src/settings/quoting.test.tsx`, `web/src/settings/settings.test.tsx`

**Interfaces:**
- Consumes: `GET`/`POST /settings/tariffs` (`product_type`, `class_name`, `description`, `valid_from`,
  `price_per_t`), `GET`/`POST /settings/operations` (`name`, `mode: "per_piece" | "per_load"`),
  `POST /settings/operations/{id}/rates` (`valid_from`, `hour_price`, `default_minutes`),
  `GET`/`PUT /settings/load-factor`, `GET`/`PUT /settings/metal-markup`.
- Produces:
  - `TariffsTab()` — вкладка `tariffs` после `materials`: таблица, сгруппированная по типу изделия и классу, у
    каждого класса действующая цена и история значений по дате начала; форма «новое значение» (новый класс или
    новая цена существующего с датой начала). Ниже — два поля с отдельным сохранением: коэффициент загрузки по
    умолчанию и наценка на металл (ввод в процентах, в теле — доля строкой).
  - `QuoteOperationsTab()` — вкладка `quote-operations` после `tariffs`: операции с видом учёта словами,
    действующей ценой часа и временем по умолчанию, история ставок; формы «новая операция» и «новая ставка».
  - Подсказка на обеих вкладках: новое значение меняет расчёт черновиков и заявок на проверке; подтверждённые
    получают пометку.

- [ ] **Step 1: Тесты.** Тарифы фикстуры сгруппированы, действующая цена — последняя по дате не позже даты цеха;
  новая цена шлёт `POST` с датой и строкой цены, запятая во вводе уходит точкой; отрицательная цена — ошибка поля;
  наценка «6,75» уходит как `"0.0675"`; коэффициент «0» — ошибка поля. Операции: вид учёта словами; новая ставка
  шлёт `POST` на адрес операции; ответ с ошибкой показан словами, введённое не теряется; двойной клик — один
  запрос. `settings.test.tsx`: `?tab=tariffs` и `?tab=quote-operations` открывают вкладки.
- [ ] **Step 2:** прогон — падают.
- [ ] **Step 3:** реализация по образцу `coefficients-tab.tsx`. `README.md` (корень репозитория) — в раздел
  «Заявки и предрасчёт» абзац «Экран»: раздел, карточка, кто что может, справочники в настройках. `DESIGN.md`
  (корень) — в «Решения»: выбор варианта B макета `inquiry-card-v1.html` (владелец, 2026-11-24), значки
  происхождения и полоса «Откуда цифра». `BACKLOG.md` (корень) — план 15 в перечне; из «Долг плана 14» снять пункт
  о типе заказа в вебе; добавить: число экземпляров марки в ведомости неизвестно, признак «одинаковых марок» не
  показан.
- [ ] **Step 4:** `npm --prefix web test -- src/settings`, `npm --prefix web run typecheck`,
  `npm --prefix web run build` — зелёные.

---

## Приёмка (контроллер, после финального ревью)

1. Полные прогоны из корня: `uv run --offline pytest -q`; `npm --prefix web test -- --maxWorkers=2`;
   `npm --prefix web run typecheck`; `npm --prefix web run build`; `lint-design.ps1 -Path web/src`.
2. Стенд: чистая локальная база, `bulat demo seed`, `bulat demo inquiries`, живая сборка
   (`BULAT_WEB_DIST=web/dist bulat serve`), три пользователя: владелец, офис, технолог.
3. Снимки экрана списка и карточек обеих демо-заявок просмотрены на ширине 1280 и 500 px; цена, суммы позиций,
   работа до и после коэффициентов и доли происхождения сверены с ответом `GET /inquiries/{id}` с точностью экрана.
4. На снимке карточки партии экспертные и ручные строки отличимы от справочных значком и подписью; в списке
   статус проверки виден без открытия карточки.
5. Путь под тремя пользователями в браузере: офис правит позицию и отправляет, технолог подтверждает, офис создаёт
   заказ ценой из вилки; карточка заказа ссылается на заявку; заявка закрыта и не правится.
6. Запись — `docs/superpowers/reviews/plan15/acceptance.md`; слияние в `main`, push.

## Замечания к запуску драйвера

- Worktree `.worktrees/plan15`, ветка `plan15-inquiry-screen`; в нём `npm --prefix web ci --prefer-offline`.
- `sdd.json`: в `guard` — `web/vendor/`, `web/package.json`, `web/package-lock.json`, `uv.lock`, `pyproject.toml`,
  `docs/sbom.md`, `docs/superpowers/specs/`, `docs/superpowers/plans/`, `docs/design/mockups/`, `migrations/`.
  Проверки по расширению для `.ts` и `.tsx` — vitest, для `.py` — pytest файла.
- Перед задачей 8 контроллер читает пакет задачи: пути `README.md`, `BACKLOG.md`, `DESIGN.md` должны остаться
  корневыми (в плане 14 драйвер подставил каталог соседнего файла).
- Исход с красной проверкой `resume --accept` не принимает: контроллер коммитит поимённо, затем
  `review N BASE HEAD` и `run N+1 LAST`.
- Ревью задач — не тем же семейством, что исполнитель, если шлюзовый пул Claude вышел из квоты; иначе независимым
  остаётся только финальное ревью, и это записывается в приёмку.
