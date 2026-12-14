# План 50. Экран «Сделки»: доска и список с выводимой стадией — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** в кабине есть экран «Сделки»: доска по стадиям и список, где у каждой сделки видны заказчик, название, сумма, доля
оплаты, срок, ответственный и тип. Стадия не вводится руками, её выводит сервер из состояния заявки, КП, заказа, участков и
отметок рабочих.

**Architecture:** чистая функция `deal_stage` и сборка карточек в `src/bulat/services/deals.py`, читающий маршрут
`GET /api/v1/deals` (только человек из офиса). Веб-страница `/deals` рисует ответ доской и таблицей, фильтры работают на
клиенте, как на странице заказов. Миграций, действий реестра и записи в журнал нет.

**Tech Stack:** FastAPI + SQLAlchemy, React/Vite (vitest).

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-absorb-shop-crm-design.md`, раздел «Решения дизайна» п. 1 и таблица
планов (одобрен владельцем 2026-12-07 «да»). План 50 строится ПОВЕРХ плана 49: поле `ready` в `sdd.json` описывает main после его слияния.

## Global Constraints

- Только чтение: ни миграций, ни действий реестра, ни `acting`, ни записи в журнал. `GET /deals` — `reader(False,
  roles=OFFICE)`: владелец, staff и technologist читают; мастер, рабочий, планшет и агентский токен получают отказ как у других
  человеческих чтений офиса. Маршрут НЕ входит в `AGENT_READABLE`; `tests/test_registry.py::test_route_completeness` остаётся
  зелёным без правок списков.
- Ключи стадий, ровно восемь и в этом порядке: `new`, `calc`, `approval`, `prep`, `work`, `done`, `closed`, `declined`.
- Правила стадии (первое подошедшее, сверху вниз). **Есть заказ:** `closed` — статус заказа `closed`; `done` — у заказа есть
  хотя бы один участок и у всех `OrderSection.completed_at` не `null`; `work` — есть хотя бы одна отметка времени
  (`TimeEntry`) со статусом не `rejected`; иначе `prep` (в него входят и черновик заказа, и активный заказ без отметок).
  **Заказа нет:** исход заявки `client_declined` или `shop_declined` — `declined`; заявка `draft` — `new`; `review` — `calc`;
  `confirmed` без исхода — `approval`, если у заявки есть КП в статусе `issued` или `sent`, иначе `calc`. Исход `order` без
  заказа невозможен (CHECK в базе): функция отвечает `ValueError`.
- Завершённость участка = `OrderSection.completed_at` (его ставит `services.orders.complete_order_section`). Новой отметки
  «готово» этот план не вводит: стадия `done` показывает то, что мастера отметили на участках.
- Одна сделка — одна карточка. Заявка, у которой `order_id` не `null`, в ответ не попадает: сделку представляет её заказ.
  Заказ без заявки тоже карточка.
- Ответ `GET /deals`: `{"stages": [8 ключей по порядку], "deals": [карточка]}`; карточка — `kind` (`"inquiry"` или
  `"order"`), `id`, `number`, `title`, `counterparty_name`, `amount`, `stage`, `ready_by`, `responsible_name`,
  `responsible_user_id`, `order_type_name`, `order_type_id`, `paid_share`. Поля `*_id` добавлены мной к контракту, нужны
  фильтрам. Деньги — строками: `amount` через `money()`, `paid_share` через `fixed(value, 4)`; даты — ГГГГ-ММ-ДД.
- Содержимое карточки заявки: `number`, `title` — из заявки; `counterparty_name` — имя контрагента, при его отсутствии
  `client_name`; `amount` — `price_net` последнего по `version` КП не в статусе `draft`, иначе `null`; `ready_by`,
  `responsible_*`, `order_type_*`, `paid_share` — `null` (это поля заказа). Карточка заказа: `amount` — `price_net` заказа
  (без НДС, как в карточке заказа), `ready_by`, `responsible_user_id`, `order_type_id` — поля заказа из плана 49,
  `responsible_name` — `User.display_name`, `order_type_name` — имя типа.
- `paid_share` заказа = (сумма `MoneyAllocation.amount` категории `client_receipt` по заказу, приход со знаком «+»,
  возврат «−», как в `invoice_paid`) / (`price_net × (1 + vat_rate)`), четыре знака; цена 0 — `null`, не деление на ноль;
  переплата больше 1 отдаётся как есть.
- Фильтры маршрута: `stage` (ключ из восьми, иное — 422), `type` и `responsible` (UUID), `q` (подстрока без учёта регистра в
  `title`, `number`, `counterparty_name`). Фильтры по типу и ответственному оставляют только заказы (у заявок этих полей нет).
  Веб первой версии фильтрует сам на клиенте по полному ответу (как страница заказов), потому что списки типов и
  ответственных берутся из него; параметры сервера проверены тестами.
- Число SQL-запросов не зависит от числа сделок: счётчики участков, отметок, поступлений и КП считаются группирующими
  запросами, имена — пакетной выборкой, без запроса на каждую карточку.
- Нет в этом плане: перетаскивания карточек, ручной смены стадии, дефицита материала (план 51), записей и кнопок
  действий.
- Python-тесты на этой машине не идут. Из корня worktree: `bash ".superpowers/sdd/2026-12-07-bulat-deals-board/remote.sh" pytest -q <пути>`,
  успех — последняя строка `REMOTE_RC=0`. Известные падения, не наши: 10 в `tests/test_backup.py`,
  `tests/test_web_fixtures.py::test_every_fixture_has_route`. Веб: `npm --prefix web test`,
  `npm --prefix web run typecheck`, `npm --prefix web run build`. UI — `desops-architect` (семантические токены,
  `@desops/ui-kit`, тексты в `web/src/i18n/ru.ts`), контраст WCAG AA. Данные тестов вымышленные; номеров, имён и сумм
  настоящего цеха нигде.
- README правится в той же задаче, что меняет поведение.

## Review Focus

1. Заявка, из которой вырос заказ, и сам заказ — одна карточка (заказ); отказная заявка без заказа — `declined`; заявка
   `confirmed` без выданного КП — `calc`, а не `approval`.
2. Заказ без участков и отметок — `prep`; все участки завершены, не закрыт — `done`; закрытый — `closed`, даже если участки
   не завершены; отметка со статусом `rejected` не переводит заказ в `work`.
3. Цена заказа 0 — `paid_share: null` без деления на ноль; переплата (поступлений больше цены с НДС) отдаётся числом больше 1,
   веб показывает не больше 100 %; пустой `deals` и пустая база — 200, а не 404.
4. Число запросов к базе при 1 и при 12 сделках одно и то же (нет запроса на карточку).
5. Доска на узком экране ≥ 360 px: прокручивается внутри своего контейнера, страница не расширяется; карточка — одна
   ссылка, читается с клавиатуры; смысл стадии не держится только на цвете.

---

### Task 1: Сервер — стадия, сборка карточек, `GET /api/v1/deals`

**Files:** `src/bulat/services/deals.py` (новый), `src/bulat/api/routers/deals.py` (новый), `src/bulat/api/app.py`
(подключить роутер под `/api/v1`, `dependencies=authed`, как `reports`), `README.md`, `tests/test_deals.py` (новый),
`tests/test_web_fixtures.py` (построитель `_deals` и строка `"deals.json"` в `FIXTURE_ROUTES`),
`web/src/test/fixtures/deals.json` (новый).

**Interfaces — Consumes:** поля плана 49 `Order.ready_by`, `Order.responsible_user_id`, `Order.order_type_id` и модель типа
заказа с именем; читать точные имена из кода main. `User.display_name`, `Counterparty.name`, `Inquiry.order_id`,
`Offer.status/version/price_net`, `OrderSection.completed_at`, `TimeEntry.status`, `MoneyAllocation`.

**Interfaces — Produces:**
- `STAGES: tuple[str, ...]` (`bulat/services/deals.py`) — восемь ключей по порядку.
- `deal_stage(*, inquiry_status: InquiryStatus | None, inquiry_outcome: InquiryOutcome | None, offer_open: bool,
  order_status: OrderStatus | None, sections_total: int, sections_completed: int, entries: int) -> str` — чистая функция по
  правилам из Global Constraints; `ValueError`, если нет ни заказа, ни заявки или исход `order` без заказа.
- `list_deals(s: Session, *, stage: str | None = None, type_id: UUID | None = None, responsible_id: UUID | None = None,
  q: str | None = None) -> dict` — `{"stages": list[str], "deals": list[dict]}`; порядок карточек: по индексу стадии, внутри
  стадии по номеру по убыванию.
- `GET /api/v1/deals` по контракту из Global Constraints; неизвестная `stage` — 422.

- [ ] **Step 1: Тесты** `tests/test_deals.py` — `test_deal_stage_truth_table` (параметризована: все строки таблицы правил, в том
  числе приоритет `closed` над `done`, `done` над `work`, `rejected`-отметки не считаются, черновик заказа без отметок —
  `prep`), `test_deal_stage_rejects_inconsistent`, `test_deals_empty_database`, `test_deals_one_card_per_deal` (заявка с заказом
  не дублируется), `test_deals_inquiry_card_amount_from_latest_issued_offer`, `test_deals_order_card_fields` (срок,
  ответственный, тип из полей плана 49), `test_deals_paid_share` (приход и возврат со знаком, цена 0 — `null`, переплата > 1),
  `test_deals_rejected_entry_stays_prep`, `test_deals_filters` (stage, type и responsible оставляют только заказы, q без
  учёта регистра, неизвестная stage — 422), `test_deals_roles` (owner, staff, technologist — 200; master, агент — отказ),
  `test_deals_query_count_constant` (счётчик запросов через событие SQLAlchemy при 1 и 12 сделках — равны). Построитель
  `_deals` в `tests/test_web_fixtures.py`: в ответе обязательно карточка заявки и карточка заказа с заполненными срок,
  ответственный, тип и `paid_share`, чтобы `_empty_lists` и сверка формы прошли; `deals.json` — ответ этого построителя.
- [ ] **Step 2:** прогон `tests/test_deals.py` — FAIL.
- [ ] **Step 3:** реализация. Сборка — группирующими запросами (участки: `count(*)` и `count(completed_at)` по заказу; отметки:
  `count(*)` где статус не `rejected`; поступления: сумма со знаком по заказу; КП: последняя непустая версия на заявку),
  имена — пакетной выборкой по множествам id. Деньги и даты — через сериализаторы `bulat.api.serialize`.
- [ ] **Step 4:** новые и затронутые тесты (`test_deals.py`, `test_registry.py`, `test_web_fixtures.py`) — PASS, затем полный
  прогон тремя кусками; README — раздел «Сделки» (стадии и правила таблицей, формат ответа, что стадия выводится, что `done`
  опирается на отметки завершения участков).
- [ ] **Step 5:** сообщение коммита пишет драйвер SDD.

### Task 2: Веб — экран «Сделки»: доска, список, фильтры, навигация

**Files:** `web/src/deals/deals-page.tsx`, `web/src/deals/deals-board.tsx`, `web/src/deals/deals-list.tsx`,
`web/src/deals/types.ts` (новые), `web/src/deals/deals.test.tsx` (новый), `web/src/test/deals-reply.ts` (новый, построитель
ответа по образцу `web/src/test/setup-reply.ts`), `web/src/app/routes.tsx` (маршрут `deals` в офисной группе),
`web/src/app/app-shell.tsx` (пункт «Сделки» с `roles: OFFICE`, сразу после «Утро»), `web/src/i18n/ru.ts`, `README.md`
(абзац в разделе «Сделки» о том, как читать экран).

**Interfaces — Consumes:** `GET /api/v1/deals` из задачи 1 (`web/src/test/fixtures/deals.json` как образец формы);
`useApi`, `Block`, `Table`, `Tabs`, `StatusBadge`, `money` из `web/src/orders/economics-block.tsx`.

**Interfaces — Produces:** тип `DealCard` и `DealsReply` в `web/src/deals/types.ts`; страница `DealsPage` по маршруту `/deals`;
ключи i18n `nav.deals`, `deals.*`, `deals.stage.<ключ>` для всех восьми стадий.

- [ ] **Step 1: Тесты** `web/src/deals/deals.test.tsx`: доска показывает восемь колонок в порядке `stages` с числом карточек;
  карточка выводит номер, название, заказчика, сумму с пометкой «без НДС», долю оплаты (`paid_share: null` — «—», больше 1 —
  «100 %»), срок, ответственного, тип; карточка заказа ведёт на `/orders/<id>`, заявки — на `/inquiries/<id>`; переключатель
  «Доска / Список» меняет вид, в списке те же сделки таблицей со стадией `StatusBadge`; фильтры по типу, ответственному и
  строке поиска сужают оба вида (опции фильтров берутся из ответа); пустой `deals` — пустое состояние словами; сбой чтения —
  строка ошибки с повтором, остальное не ломается; контейнер доски прокручивается по горизонтали (`overflow-x-auto`), колонки
  имеют минимальную ширину; все восемь ключей `deals.stage.*` есть в словаре; пункт навигации виден владельцу, staff и
  technologist.
- [ ] **Step 2:** прогон `npm --prefix web test -- src/deals` — FAIL.
- [ ] **Step 3:** реализация по образцу `web/src/orders/orders-page.tsx` (один `useApi` с `refresh: true`, вид и фильтры в
  строке запроса). Без перетаскивания и без кнопок смены стадии. Тона стадий: `new`, `calc`, `prep`, `closed` — `neutral`;
  `approval` — `warning`; `work`, `done` — `good`; `declined` — `critical`; название стадии всегда текстом.
- [ ] **Step 4:** `npm --prefix web test`, `typecheck`, `build` — PASS.
- [ ] **Step 5:** сообщение коммита пишет драйвер SDD.
