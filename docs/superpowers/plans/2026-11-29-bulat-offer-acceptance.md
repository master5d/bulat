# План 25. КП: отправка, принятие → заказ, отказ

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** выпущенное КП человек отмечает отправленным, принятым или отклонённым; принятие одним действием создаёт заказ
с ценой КП и графиком оплаты из условий КП; истёкшее принять нельзя; повторное принятие не создаёт второй заказ.

**Architecture:** в таблицу `offers` (миграция 0016) добавляются поля отправки, принятия, отказа и `order_id`; три
сервисные функции в `services/offers.py`; заказ создаёт готовая `inquiry_review.create_order_from_inquiry`, этапы оплаты —
готовая `orders.replace_payment_stages`; действия реестра — только человек.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL, pytest, `reportlab`.

**Spec:** `docs/superpowers/specs/2026-11-28-bulat-quote-design.md` (§5.2, §5.3, §6 «План 25», §9 — решения сильнее §5).
План 24 влит: `docs/superpowers/plans/2026-11-28-bulat-offer-entity-and-documents.md`.

## Global Constraints

- Данные только вымышленные; ИНН демо — с `00`. Прежние миграции не правятся; новая — `0016`.
- Отправка, принятие, отказ — только человек с ролью «офис» и выше: действия реестра `offer.send`, `offer.accept`,
  `offer.decline` с `risk="high"`, `never=3`, без `agent=True` (образец — `offer.issue`). Агент не выполняет их ни на
  какой ступени, ни при подложенном входе (`humans_only` на маршруте, `action_not_for_agents` на `/agent/actions/...`).
  Все действия — через `acting(...)` в журнал.
- Принятие: допустимо из `issued` или `sent`; из остальных статусов — 409 `offer_not_acceptable`; повторное
  принятие — 409 `offer_already_accepted`, второго заказа нет. Истёкшее КП (`valid_until` меньше сегодняшней даты цеха,
  как в `offer_payload.expired`) принять и отправить нельзя — 409 `offer_expired`. КП с устаревшим отпечатком
  (заявка переоткрыта/подтверждена заново, юрлицо сменилось) принять нельзя — `offer_stale`.
- Заказ при принятии: цена и НДС — из КП, юрлицо и контрагент — из КП, номер заказа — из тела запроса (`number`),
  этапы оплаты из `payment_terms`: имя «Этап N», доля = `share / 100`, срок = дата принятия (по цеху) + `days`;
  сумма долей ровно 1. Заказ и этапы создаются в одной транзакции с переходом КП в `accepted`; любая ошибка —
  ничего не записано.
- Отказ клиента (`declined`) исход заявки не ставит [спека §9]; причина обязательна (непустая после обрезки).
- Деньги — `Decimal`, `q2` из `bulat.money`. Ошибки — `BulatError` с `code` и `http_status`; тексты интерфейса не
  вводятся (экран — план 27).
- Проверка: Python-тесты на Linux-узле `bash .superpowers/sdd/<план>/remote.sh pytest [аргументы]` (локально Windows
  ARM64 не идут). Исполнитель не коммитит; `git add` поимённо.

## Review Focus

1. Принятие в день окончания срока (`valid_until` = сегодня) проходит; на следующий день — `offer_expired`.
2. Два принятия подряд (и из двух сессий): ровно один заказ, второй вызов — `offer_already_accepted` (замок на строку КП).
3. Сумма долей этапов заказа = 1 до `Numeric(5,4)`: этапы 33,33 % + 33,33 % + 33,34 % не теряют копейки, и цена
   заказа равна `price_net` КП.
4. Заявка переоткрыта после выпуска: принять КП нельзя (`offer_stale`), заказ не создан, КП не изменено.
5. Принятая версия 1, затем выпущена версия 2: v1 `replaced` принять нельзя; принятая v1 не заменяется выпуском v2
   (проверить: выпуск v2 после принятия v1 невозможен, т. к. заявка закрыта исходом `order` — `OfferStale`).

---

### Task 1: Схема, сервис, действия реестра

**Files:**
- Create: `migrations/versions/0016_offer_acceptance.py`
- Modify: `src/bulat/db/models.py` (поля `Offer`), `src/bulat/errors.py`, `src/bulat/services/offers.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/api/routers/offers.py` (три маршрута: `test_route_completeness` и
  `test_never` требуют маршрут к каждому действию реестра), `src/bulat/api/schemas.py` (`OfferSendInput`,
  `OfferAcceptInput`, `OfferDeclineInput`)
- Test: `tests/test_offer_models.py`, `tests/test_migrations.py`, `tests/test_offers.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, `tests/test_mcp.py`, `tests/test_never.py`, `tests/test_api_lists.py`

**Interfaces:**
- Маршруты и схемы (см. Task 2) добавляются здесь минимально: `human_action("offer.send|accept|decline")`,
  ответ — существующий `offer_payload` (новые поля payload — Task 2), `accept` отвечает 201.
- Consumes: `create_order_from_inquiry(s, actor, inquiry_id, *, number, counterparty_id, legal_entity_id, vat_rate,
  price_net) -> Order` (`services/inquiry_review.py`); `orders.replace_payment_stages(s, actor, order_id, stages)`
  (см. `services/orders.py`, образец вызова — `api/routers`); `get_shop(s).timezone`-логика «сегодня цеха» — как
  в `offer_payload.expired` (`api/serialize.py`), вынести общей функцией `shop_today(s)` в `services/offers.py`.
- Produces: поля `Offer.sent_at: datetime|None`, `sent_by: str|None`, `sent_note: str|None`, `accepted_at`,
  `accepted_by`, `declined_at`, `declined_by`, `decline_reason: str|None`, `order_id: UUID|None` (FK `orders.id`,
  уникальный); функции `send_offer(s, actor, offer_id, *, note: str | None) -> Offer`,
  `accept_offer(s, actor, offer_id, *, number: str) -> tuple[Offer, Order]`,
  `decline_offer(s, actor, offer_id, *, reason: str) -> Offer`, `shop_today(s) -> date`;
  ошибки `OfferNotSendable` 409 `offer_not_sendable`, `OfferNotAcceptable` 409 `offer_not_acceptable`,
  `OfferAlreadyAccepted` 409 `offer_already_accepted`, `OfferExpired` 409 `offer_expired`,
  `OfferNotDeclinable` 409 `offer_not_declinable`, `OfferDeclineReasonRequired` 422 `offer_decline_reason_required`;
  действия реестра `offer.send`, `offer.accept`, `offer.decline`.

- [ ] **Step 1: Тесты `tests/test_offers.py` (сервис) и `tests/test_offer_models.py` (схема):**
  - `send_offer` из `issued` → `sent`, заполняет `sent_at/sent_by/sent_note` (пустая заметка → `None`); из `draft`,
    `sent`, `accepted`, `replaced`, `declined` → `offer_not_sendable`; истёкшее → `offer_expired`.
  - `accept_offer` из `issued` и из `sent`: статус `accepted`, `order_id` = созданный заказ, у заказа
    `price_net == offer.price_net`, `vat_rate`, `legal_entity_id`, `counterparty_id` равны КП, `inquiry.order_id`
    указывает на заказ, исход заявки `order`; этапы заказа: имена «Этап 1…», доли `share/100`, сроки = сегодня + `days`,
    сумма долей 1 (случай 33 / 33 / 34 %). Повтор → `offer_already_accepted`, заказов не прибавилось. Из `draft`,
    `replaced`, `declined` → `offer_not_acceptable`. Срок `valid_until` = сегодня — принимается; вчера →
    `offer_expired`, заказа нет, КП не изменено. Заявка переоткрыта и подтверждена заново с другим отпечатком →
    `offer_stale`, заказа нет. Номер заказа занят → ошибка существующего кода (не 500), КП не изменено (откат).
  - `decline_offer` из `issued`/`sent` → `declined`, `declined_at/by`, `decline_reason`; пустая причина (пробелы) →
    `offer_decline_reason_required`; из `draft`/`accepted`/`replaced`/`declined` → `offer_not_declinable`;
    `inquiry.outcome` остаётся `None`.
  - Журнал: каждое из трёх действий пишет запись `offers` с действием `offer.send|accept|decline`.
  - Схема: `accepted` без `accepted_at/accepted_by/order_id` отвергается CHECK; `declined` без причины — CHECK;
    `order_id` уникален; миграция 0016 поднимается и откатывается (`tests/test_migrations.py`).
- [ ] **Step 2: Реализовать** миграцию, поля модели с CHECK-ограничениями (`accepted_fields_present`,
  `declined_fields_present`, `uq_offers_order`), ошибки, три функции и `shop_today`. Блокировка: `require_inquiry(for_update=True)`
  затем `_lock_offer` (как в `issue_offer`). `accept_offer`: проверки (статус, срок, актуальность по
  `_draft_is_current`-логике: `inquiry.status == CONFIRMED`, `inquiry.outcome is None`, отпечаток и юрлицо совпадают) →
  в одном `begin_nested`: `create_order_from_inquiry(...)`, `replace_payment_stages(...)`, затем в `acting(s, actor,
  action="offer.accept")` выставить поля КП. Этапы строить так, чтобы доли давали ровно 1: последняя доля = 1 − сумма
  прежних (`Numeric(5,4)`).
- [ ] **Step 3: Реестр.** В `autonomy/registry.py` три `_spec(..., OFFICE, risk="high", never=3)` по образцу `offer.issue`;
  обновить `tests/test_registry.py`, `tests/test_journal_completeness.py`, `tests/test_mcp.py` (агентских действий
  по-прежнему 26: новые не агентские), `tests/test_never.py` (`VALID_PAYLOADS`), `tests/test_api_lists.py`.
- [ ] **Step 4:** `bash remote.sh pytest -q tests/test_offers.py tests/test_offer_models.py tests/test_migrations.py
  tests/test_registry.py tests/test_journal_completeness.py tests/test_mcp.py tests/test_never.py tests/test_api_lists.py`
  — зелёный. Не коммитить.

### Task 2: API (поля payload, документы, сквозные тесты)

**Files:**
- Modify: `src/bulat/api/routers/offers.py`, `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py`,
  `src/bulat/services/offers.py` (документы отклонённой версии отдаются — `declined` в `_DOCUMENT_STATUSES`)
- Test: `tests/test_offers_api.py`, `tests/test_offers.py` (тест `test_offer_outcome_routes` из задачи 1 ожидал `id` на
  верхнем уровне ответа `accept`; привести к контракту `{"offer": …, "order_id": …}` этой задачи)

**Interfaces:**
- Consumes: Task 1.
- Produces (префикс `/api/v1`, `human_action("offer.send|accept|decline")`):
  - `POST /offers/{id}/send` тело `{"note": str | null}` → `offer_payload`;
  - `POST /offers/{id}/accept` тело `{"number": str}` → `{"offer": offer_payload, "order_id": str}` (201);
  - `POST /offers/{id}/decline` тело `{"reason": str}` → `offer_payload`;
  - `offer_payload` дополнен `sent_at`, `sent_by`, `sent_note`, `accepted_at`, `accepted_by`, `declined_at`,
    `declined_by`, `decline_reason`, `order_id`; `expired` = `valid_until < shop_today` и статус `issued`/`sent`.

- [ ] **Step 1: Тесты `tests/test_offers_api.py`:** полный путь выпуск → `send` → `accept` (201, `order_id` читается
  через `GET /orders/{id}`, этапы оплаты заказа по `GET`-адресу этапов, `price_net` равна цене КП) → повторный `accept`
  409 `offer_already_accepted`; `decline` с причиной и без (422); `accept` истёкшего 409 `offer_expired` (дата в
  прошлом ставится сдвигом `valid_until` прямо в БД тестом); мастер получает 403 на все три; агент: 403
  `humans_only` на маршрутах и `action_not_for_agents` на `/agent/actions/offer.send|accept|decline` на ступенях 0, 1, 2,
  с проверкой, что ни КП, ни заказы не изменились; документ отклонённой версии скачивается (200).
- [ ] **Step 2:** реализовать маршруты, схемы (`OfferSendInput`, `OfferAcceptInput`, `OfferDeclineInput`),
  сериализацию. Не вводить новых форматов ошибок.
- [ ] **Step 3:** `bash remote.sh pytest -q tests/test_offers_api.py tests/test_offers.py` — зелёный. Не коммитить.

### Task 3: Демо, документ, README, приёмка

**Files:**
- Create: `src/bulat/demo/offers.py`, `tests/test_demo_offers.py`, `docs/superpowers/reviews/plan25/acceptance.md`
- Modify: `README.md` (раздел «КП»), `BACKLOG.md` (строка плана 25, «Долг плана 25», снять пункт про «Примечание: нет
  значения»), `src/bulat/cli.py`, `src/bulat/offers/documents.py` (строка «Примечание» не печатается при пустом
  примечании — находка стенда плана 24), `tests/test_offer_documents.py`

**Interfaces:**
- Consumes: Task 1–2; образец демо-команды — `bulat demo inquiries` (`src/bulat/demo/inquiries.py`, `cli.py`).
- Produces: `uv run bulat demo offers` — только на демо-базе (иначе `demo_refused`, код 2): выпускает демо-черновик КП
  (цена — середина вилки, срок, этапы 50/50), отправляет, принимает с номером заказа «ДЕМО-ЗАКАЗ-КП» и печатает
  `offers_accepted=1 orders=1`; повтор ничего не меняет и печатает `offers_accepted=0 orders=0`; без демо-заявок
  КМД — `demo_refused`-подобный отказ с понятным кодом.

- [ ] **Step 1: Тесты:** `tests/test_demo_offers.py` — отказ на чужой базе, первый прогон создаёт заказ с этапами, повтор
  идемпотентен; `tests/test_offer_documents.py` — клиентский PDF с пустым примечанием не содержит «Примечание»,
  с заполненным — содержит.
- [ ] **Step 2:** реализовать демо, правку PDF, README (адреса `send/accept/decline`, правила принятия, срок, этапы),
  BACKLOG, каркас `acceptance.md` по образцу `plan24/acceptance.md` («Стенд — заполнит контроллер»).
- [ ] **Step 3:** `bash remote.sh pytest -q` полный; известные 12 красных (test_backup × 10, test_delivery 1,
  test_every_fixture_has_route) записать с выводом. Не коммитить.
