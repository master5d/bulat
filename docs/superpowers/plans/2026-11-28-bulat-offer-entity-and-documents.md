# План 24. КП: сущность, выпуск, документы

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** из подтверждённой заявки диспетчер готовит черновик КП, выпускает его с одной ценой внутри вилки и скачивает
клиентский и внутренний документы (PDF, xlsx); выпущенная версия неизменна, новая версия заменяет прежнюю только при
выпуске.

**Architecture:** новая таблица `offers` (миграция 0015) со своей копией снимка заявки; реквизиты юрлица и контрагента —
JSONB-колонка; чистая логика цены и документов в пакете `src/bulat/offers/`, сервис `services/offers.py`, роутер
`api/routers/offers.py`. В коде КП называется `offer`, чтобы не путать с `quote` — расчётом предрасчёта
(`quoting/`, `quote_refs.py`); в спеке `quote_id` у заказа = `offer_id` в коде (плана 25).

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL (pgserver в тестах), `reportlab` (BSD, уже в
зависимостях) и `openpyxl`, pytest.

**Spec:** `docs/superpowers/specs/2026-11-28-bulat-quote-design.md` (§5.1, §5.2, §5.4, §9 — решения сильнее текста §5).
Смежные: `2026-11-23-bulat-estimate-design.md` (снимок, вилка, отпечаток).

## Global Constraints

- Данные только вымышленные; ИНН демо — с `00`. Реквизиты — данные юрлица, в коде их нет.
- Расчёт предрасчёта и формулы проектов 1–2 не меняются. Прежние миграции не правятся; новая — `0015`.
- Новых зависимостей нет (`reportlab`, `openpyxl` уже в `pyproject.toml`); шрифт с кириллицей для PDF — из пакета
  зависимостей или системный моноширинный/без засечек с проверкой, что кириллица рисуется (не «пустые квадраты»).
- Выпуск — только человек: действие реестра `offer.issue` по образцу `inquiry.create_order` (`risk="high"`, `never=3`,
  без `agent=True`). `offer.create` и `offer.update` — `agent=True`, ступень 1 по умолчанию. Все действия — через
  `acting(...)` в журнал.
- Деньги — `Decimal`, округление `q2` из `bulat.money`; пустое значение — `NULL`, не `0`; «нет значения» на документе.
- Слов «±15 %» нигде; клиентский документ без ставок, тарифов и происхождения.
- Ошибки — классы `BulatError` в `src/bulat/errors.py` со своим `code` и `http_status`; тексты интерфейса не вводятся
  (экран — план 27).
- Проверка из корня: `uv run pytest -q` целиком. Локально (Windows ARM64) Python-тесты не идут — прогон на Linux-узле:
  `bash .superpowers/sdd/<план>/remote.sh pytest [аргументы]` (дерево узла = HEAD + правки).
- Исполнитель не коммитит; индексирует поимённо (`git add -A` / `git add .` запрещены).

## Review Focus

1. Выпуск: цена вне вилки снимка (`total_min`..`total_max`) отвергается `price_outside_quote`; цена равна границе —
   проходит; нет цены — `offer_incomplete`, а не выпуск «с нулём».
2. Устаревший черновик: заявку вернули в черновик (`reopen`) или подтвердили заново с другим отпечатком, пока КП было
   черновиком → выпуск отвергается `offer_stale`; копия снимка в КП при этом не меняется.
3. Сумма строк клиентского документа равна цене КП без НДС до копейки при любом числе позиций; при нулевом весе всех
   позиций работ — одна строка «Работы»; при металле заказчика (`metal_total = 0`) делится только работа.
4. Две версии: v2 выпускается — v1 становится `replaced` в той же транзакции; провал выпуска v2 (неполные реквизиты,
   цена вне вилки) оставляет v1 `issued`.
5. Номер одной линии КП у всех версий один; два параллельных создания черновика под юрлицо не дают одного номера.

---

### Task 1: Реквизиты юрлица и контрагента

**Files:**
- Create: `migrations/versions/0015_offers.py` (в этой задаче — только колонки реквизитов; таблицу `offers` добавляет
  задача 2 в тот же файл)
- Modify: `src/bulat/db/models.py` (`LegalEntity`, `Counterparty`), `src/bulat/services/settings.py`,
  `src/bulat/api/routers/settings.py`, `src/bulat/api/schemas.py`, `src/bulat/api/serialize.py` (`entity`),
  `src/bulat/errors.py`, `src/bulat/autonomy/registry.py`, `tests/test_registry.py`, `tests/test_api_lists.py`,
  `tests/test_journal_completeness.py`, `tests/test_migrations.py` (перечень действий реестра, сценарии журнала,
  точный набор ключей списков и исключения откатов миграций меняются вместе с кодом)
- Create: `src/bulat/offers/__init__.py`, `src/bulat/offers/requisites.py`
- Test: `tests/test_offer_requisites.py`

**Interfaces:**
- Produces:
  - колонка `requisites: Mapped[dict] (JSONB, default {}, server_default '{}')` у `legal_entities` и `counterparties`;
  - `offers/requisites.py`: `LEGAL_FIELDS = ("address", "bank_name", "bank_account", "bik", "signer_name",
    "signer_title")`, `COUNTERPARTY_FIELDS = ("address",)`, `clean_requisites(raw: dict, fields: tuple[str, ...]) -> dict`
    (строки без краёв ≤ 255; неизвестный ключ — `RequisitesInvalid`; `bank_account` — 20 цифр, `bik` — 9 цифр; пустая
    строка = ключ отсутствует), `missing_legal(entity) -> list[str]`, `missing_counterparty(entity) -> list[str]`
    (имена недостающих ключей; у юрлица также `name`/`tax_id` пустые → `name`/`tax_id`);
  - `RequisitesInvalid(BulatError)` код `requisites_invalid`, 422;
  - `PUT /api/v1/legal-entities/{id}/requisites` и `PUT /api/v1/counterparties/{id}/requisites` (тело — объект ключей,
    ответ — сущность с полем `requisites`); действия реестра `legal_entity.requisites` и `counterparty.requisites`
    (`OFFICE`, не `agent`); `GET` списков отдаёт `requisites`.

- [ ] **Step 1: Тесты** (`tests/test_offer_requisites.py`): PUT с полным набором сохраняет и возвращается в списке;
  `bik` из 8 цифр → 422 `requisites_invalid`; неизвестный ключ → 422; пустая строка стирает ключ; `missing_legal` у
  пустого юрлица называет все шесть ключей, у заполненного — пусто; PUT в журнале (`JournalEntry` действия
  `legal_entity.requisites`); роль «мастер» получает 403.
- [ ] **Step 2:** прогнать — падает. Реализовать `clean_requisites`, колонки, сервисные функции
  `set_legal_requisites(s, actor, entity_id, values)` / `set_counterparty_requisites(...)`, роуты, реестр, `entity()`.
- [ ] **Step 3:** `bash remote.sh pytest tests/test_offer_requisites.py` — зелёный, потом весь `tests/test_settings*.py`
  (контракт списков не сломан). Не коммитить.

---

### Task 2: Сущность КП, черновик, выпуск, версии

**Files:**
- Modify: `migrations/versions/0015_offers.py` (таблица `offers`), `src/bulat/db/models.py`, `src/bulat/domain.py`,
  `src/bulat/errors.py`, `src/bulat/autonomy/registry.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, `tests/test_migrations.py`
- Create: `src/bulat/offers/pricing.py`, `src/bulat/services/offers.py`
- Test: `tests/test_offers.py`, `tests/test_offer_models.py`

**Interfaces:**
- Consumes: `Inquiry` со статусом `CONFIRMED`, `snapshot`, `confirmed_fingerprint`; `require_inquiry`,
  `require_open_inquiry` из `services/inquiry_metal.py`; `acting`, `Actor` из `bulat.journal`; `missing_legal`,
  `missing_counterparty` из Task 1; `PriceOutsideQuote`, `InquiryNotConfirmed` из `errors.py`; образец транзакции —
  `create_order_from_inquiry` в `services/inquiry_review.py`.
- Produces:
  - `domain.OfferStatus(StrEnum)`: `DRAFT="draft"`, `ISSUED="issued"`, `SENT="sent"`, `ACCEPTED="accepted"`,
    `DECLINED="declined"`, `REPLACED="replaced"` (значения `sent`/`accepted`/`declined` переходами занимается план 25);
  - модель `Offer` (`offers`): `id`, `inquiry_id` FK, `legal_entity_id` FK, `counterparty_id` FK nullable,
    `number` String(32), `version` Integer ≥ 1, `status`, `snapshot` JSONB not null (копия `inquiry.snapshot`),
    `fingerprint` String(64) (= `inquiry.confirmed_fingerprint` на момент создания), `price_net` Numeric(14,2) null,
    `vat_rate` Numeric(6,4) null, `valid_until` Date null, `lead_time` Text null, `payment_terms` JSONB (список
    `{"share": "40", "days": 0}`), `note` Text null, `created_by`, `issued_by`, `issued_at` null, `revision` Integer
    ≥ 1; `UNIQUE(legal_entity_id, number, version)`, `UNIQUE(inquiry_id, version)`, частичный уникальный индекс по
    `inquiry_id` `WHERE status = 'draft'`, CHECK `status` в перечне, CHECK «выпущенная версия имеет `issued_by`,
    `issued_at`, `price_net`, `vat_rate`»;
  - ошибки: `OfferNotFound` 404 `offer_not_found`; `OfferNotDraft` 409 `offer_not_draft`; `OfferDraftExists` 409
    `offer_draft_exists`; `OfferStale` 409 `offer_stale`; `OfferIncomplete` 422 `offer_incomplete` (`detail={"missing":
    [...]}` — цена, ставка НДС, срок действия, условия оплаты, контрагент, реквизиты юрлица/контрагента);
    `OfferTermsInvalid` 422 `offer_terms_invalid` (этапы: доли в сумме 100, `days` ≥ 0, ≤ 12 этапов);
    `OfferLegalEntityRequired` 422 `offer_legal_entity_required`;
  - `offers/pricing.py`: `vat_amounts(price_net: Decimal, vat_rate: Decimal) -> tuple[Decimal, Decimal]` (НДС, с НДС;
    `q2`), `check_terms(terms: list[dict]) -> list[dict]` (нормализует доли в строки, проверяет сумму 100.00),
    `split_client_lines(snapshot_quote: dict, positions: list[dict], price_net: Decimal) -> list[ClientLine]` где
    `ClientLine = dataclass(kind: Literal["work","metal","other"], title: str, amount: Decimal)`. Правило (спека
    §9.5): строки металла и прочие берутся из снимка как есть (`metal_total`; `other[i].amount_max`); цена работы =
    `price_net − metal_total − Σ other`; вес позиции — `(position.total_min + position.total_max) / 2`; работы по
    заявке в целом (`quote["work"]`) — одна дополнительная строка «Работы по заявке» с весом из `amount_min+amount_max`;
    доли округляются `q2`, остаток округления уходит в последнюю строку работы; если сумма весов 0 — одна строка
    «Работы» на всю цену работы; сумма всех строк равна `price_net` до копейки;
  - сервис `services/offers.py`:
    - `create_offer(s, actor, inquiry_id, *, vat_rate: Decimal | None = None) -> Offer` — заявка должна быть
      `CONFIRMED` с `snapshot` и открыта; у заявки обязательно `legal_entity_id`; номер линии: если у заявки уже есть
      КП — номер последней версии, иначе `КП-{год даты заявки}-{N}`, где `N` = max по юрлицу и году + 1 под
      `SELECT … FOR UPDATE` строки юрлица; `version` = max + 1; второй черновик → `OfferDraftExists`;
      `counterparty_id` копируется из заявки;
    - `update_offer(s, actor, offer_id, data: OfferUpdate) -> Offer` — только `DRAFT`; поля `price_net`, `vat_rate`,
      `valid_until`, `lead_time`, `payment_terms`, `note`, `counterparty_id`; `revision` совпадает, иначе тот же
      конфликт ревизии, что у заявки (`require_inquiry_revision` — образец); `price_net` вне вилки →
      `PriceOutsideQuote(detail={"min", "max"})` сразу; пустое значение стирает поле;
    - `issue_offer(s, actor, offer_id) -> Offer` — блокирует заявку и КП; `OfferNotDraft`; `OfferStale`, если заявка не
      `CONFIRMED` или `confirmed_fingerprint != offer.fingerprint`; `OfferIncomplete` по списку недостающего; в одной
      транзакции прежние `ISSUED`/`SENT` версии линии → `REPLACED`, эта → `ISSUED`, `issued_by = actor.label()`,
      `issued_at = now(UTC)`;
    - `get_offer`, `list_offers(s, inquiry_id) -> list[Offer]` (версии по убыванию).
  - реестр: `offer.create` (`OFFICE`, `agent=True`), `offer.update` (`OFFICE`, `agent=True`), `offer.issue` (`OFFICE`,
    `risk="high"`, `never=3`).

- [ ] **Step 1: Тесты `tests/test_offer_models.py`** (по образцу `tests/test_inquiry_review_models.py`): CHECK выпущенной
  версии без `issued_at` отвергается; второй `draft` у заявки отвергается индексом; повтор `(inquiry_id, version)`
  отвергается; `status` вне перечня отвергается.
- [ ] **Step 2: Тесты `tests/test_offers.py`** (фикстуры `priced`/`confirm` — как в `tests/test_inquiry_review.py`):
  черновик из неподтверждённой заявки → `inquiry_not_confirmed`; номер `КП-<год>-1`, затем у другой заявки того же
  юрлица `…-2`; версия 2 после выпуска версии 1 имеет тот же номер; выпуск с ценой `total_max + 0.01` →
  `price_outside_quote`, с ценой `total_min` — проходит; выпуск без реквизитов → `offer_incomplete` с перечнем
  `missing`; `reopen` + новое подтверждение с другой правкой → выпуск черновика `offer_stale`, поле `snapshot` КП
  равно тому, что было при создании; выпуск v2 заменяет v1 (`replaced`) в той же транзакции, провальный выпуск v2
  оставляет v1 `issued`; `update_offer` выпущенного → `offer_not_draft`; доли этапов 40+40 → `offer_terms_invalid`;
  `split_client_lines`: сумма строк равна `price_net` на трёх позициях с остатком округления, при нулевых весах одна
  строка «Работы», при `metal_total = 0` металл строкой нет (сумма не нарушена); агент не может `offer.issue` ни на
  какой ступени (по образцу теста `inquiry.confirm` в `tests/test_inquiry_agent.py`); каждое действие — строка журнала.
- [ ] **Step 3:** прогнать — падает. Реализовать миграцию, модель, ошибки, `pricing.py`, сервис, реестр.
  Для `split_client_lines` весь расчёт на `Decimal` с `q2`; тест сначала на чистой функции без БД.
- [ ] **Step 4:** `bash remote.sh pytest tests/test_offer_models.py tests/test_offers.py tests/test_inquiry_review.py`
  — зелёные. Не коммитить.

---

### Task 3: Клиентский и внутренний документы

**Files:**
- Create: `src/bulat/offers/documents.py`
- Test: `tests/test_offer_documents.py`

**Interfaces:**
- Consumes: `Offer` (Task 2), `split_client_lines`, `vat_amounts`; реквизиты юрлица и контрагента (Task 1);
  `snapshot["references"]` и `quote["positions"][i]["lines"]` (поля `label`, `origin`, `amount_min`, `amount_max`,
  `missing`) из `quoting/calc.py::quote_to_json`, `fingerprint.py::used_refs`; образец xlsx — выгрузка потребности в
  `services/inquiry_metal.py` / `cutting` (найти `openpyxl` в `src/bulat`).
- Produces (в `offers/documents.py`, функции чистые: на входе данные, на выходе `bytes`, БД не читают):
  - `OfferDocumentData` — dataclass: сам `Offer` (поля), `legal` и `counterparty` как словари (`name`, `tax_id`,
    `requisites`), `inquiry_title`, `client_lines: list[ClientLine]`, `vat`, `gross`;
  - `client_pdf(data: OfferDocumentData) -> bytes`;
  - `internal_pdf(data: OfferDocumentData) -> bytes`;
  - `internal_xlsx(data: OfferDocumentData) -> bytes`;
  - `document_name(number: str, version: int, kind: str, ext: str) -> str` → `КП-2026-1-v2-client.pdf` (латиница в
    суффиксе, кириллица в номере допустима; без пробелов);
  - `source_rows(snapshot: dict) -> list[SourceRow]` — `SourceRow(label, origin, amount_min, amount_max, source)`:
    для каждой строки расчёта позиции — подпись, происхождение (`origin` как в снимке), диапазон суммы, `source` —
    текстовая ссылка на справочное значение: `references` снимка по ключу строки (тариф или операция и дата начала
    действия) либо «ведомость деталей, марка …» для строки по тоннажу, либо «вручную»/«экспертно» по `origin`;
    строка с `missing` — `source = "нет значения"`.
- Содержимое клиентского PDF (спека §5.4): шапка юрлица (наименование, ИНН, адрес, банк, счёт, БИК) и контрагента
  (наименование, ИНН, адрес); «КП № {number}, версия {version}», дата выпуска, действует до `valid_until`; таблица строк
  `client_lines` (название, сумма); итог без НДС, НДС ({ставка}), итог с НДС; срок изготовления (`lead_time` или «нет
  значения»); условия оплаты списком этапов; примечание; блок подписи (должность и ФИО подписанта). Без ставок,
  происхождения, вилки, слов «±».
- Внутренний PDF и xlsx: те же шапка и итоги + таблица «Расшифровка» из `source_rows` + сводка происхождения из
  `snapshot["quote"]["provenance_min"]/["provenance_max"]`; xlsx — листы «КП» и «Расшифровка».

- [ ] **Step 1: Тесты `tests/test_offer_documents.py`:** PDF клиентский парсится `pdfplumber` (уже в зависимостях):
  текст содержит номер, наименования обеих сторон, «нет значения» при пустом `lead_time`, кириллицу без искажений
  (строка «Спецификация»/имя юрлица читается как есть); не содержит `"±"`, слова «происхождение», «тариф», «вилка» и
  ни одного из ключей `origin` снимка; сумма чисел столбца «сумма» (парсинг таблицы `pdfplumber`) равна итогу без НДС
  до копейки; внутренний xlsx открывается `openpyxl`: лист «Расшифровка» имеет строку на каждую строку расчёта позиций,
  ячейка источника не пуста; «сводка происхождения» сходится с итогом снимка до копейки; `document_name` — примеры.
- [ ] **Step 2:** прогнать — падает. Реализовать на `reportlab.platypus` и `openpyxl`. Шрифт с кириллицей регистрировать
  при первом вызове; нет шрифта — внятное исключение `OfferDocumentFontMissing` (500, код `offer_font_missing`), не
  пустой PDF.
- [ ] **Step 3:** `bash remote.sh pytest tests/test_offer_documents.py` — зелёный. Страницу PDF отрендерить в PNG
  (`pypdfium2`, уже в зависимостях) и **посмотреть глазами**: кириллица, таблица не вылезает за поля; снимок положить
  в `docs/superpowers/reviews/plan24/` (в Task 4). Не коммитить.

---

### Task 4: API, реестр, демо, приёмка

**Files:**
- Create: `src/bulat/api/routers/offers.py`, `tests/test_offers_api.py`,
  `docs/superpowers/reviews/plan24/acceptance.md`
- Modify: `src/bulat/api/app.py` (подключение роутера — как у `inquiry_review`), `src/bulat/api/schemas.py`
  (`OfferUpdateInput`, `OfferCreateInput`, `RequisitesInput`), `src/bulat/api/serialize.py` (`offer_payload`),
  `src/bulat/autonomy/executors.py` (исполнители `offer.create`, `offer.update`), `src/bulat/errors.py`
  (`OfferDocumentUnsupported` 422 `offer_document_unsupported`, `OfferNotIssued` 409 `offer_not_issued`),
  `src/bulat/services/offers.py` (функция `document_data(s, offer_id)`, возвращающая `OfferDocumentData`: читает КП,
  юрлицо и контрагента и строит `client_lines` через
  `split_client_lines(snapshot["quote"], snapshot["positions"], price_net, snapshot["other_lines"])`),
  `src/bulat/demo/` (демо-реквизиты и черновик КП), `README.md` (раздел «КП»), `BACKLOG.md`
  (строка плана 24, «Долг плана 24»), `logs/` не трогать
- Modify (тесты, меняющиеся вместе с кодом): `tests/test_registry.py` (заглушки `OFFER_ACTIONS`/`OFFER_AGENT_ACTIONS`
  задачи 2 заменить настоящими), `tests/test_journal_completeness.py`, `tests/test_mcp.py` (число агентских действий
  24 до 26), `tests/test_never.py` (`VALID_PAYLOADS`), `tests/test_demo_inquiries.py` (демо-заявка КМД теперь подтверждена)
**Interfaces:**
- Consumes: сервис Task 2, документы Task 3, `human_action`, `execute` из `bulat.autonomy.executors` (образец —
  `api/routers/inquiry_review.py`, `api/routers/inquiry_metal.py`).
- Produces: адреса (префикс `/api/v1`):
  - `POST /inquiries/{inquiry_id}/offers` (201) тело `{"vat_rate": str | null}` → `offer_payload`; действие
    `offer.create` через `execute`;
  - `GET /inquiries/{inquiry_id}/offers` → список версий (по убыванию версии), читают офис и технолог;
  - `GET /offers/{offer_id}` → `offer_payload` (все поля + `vat_amount`, `price_gross`, `missing` — недостающее к
    выпуску, пустой список, если можно выпускать; `expired: bool` = `valid_until < сегодня` и статус `issued`/`sent`);
  - `PUT /offers/{offer_id}` тело `OfferUpdateInput` с `revision` → `offer_payload`; `offer.update` через `execute`;
  - `POST /offers/{offer_id}/issue` → `offer_payload`; `human_action("offer.issue")`;
  - `GET /offers/{offer_id}/document?kind=client|internal&format=pdf|xlsx` → файл (`Content-Disposition` с
    `document_name`); клиентский — только `pdf` (иначе 422 `offer_document_unsupported`); документы отдаются только у
    `issued`/`sent`/`accepted`/`replaced` (у черновика — 409 `offer_not_issued`);
  - `offer_payload` не содержит `snapshot` целиком (только `fingerprint`, `inquiry_id`, `number`, `version`, `status`,
    цены, условия, даты, `created_by`, `issued_by`, `issued_at`, `revision`).
  - демо: `bulat demo inquiries` дополнительно подтверждённой демо-заявке даёт реквизиты вымышленных юрлица и контрагента
    и **один черновик** КП (без выпуска); команда идемпотентна и работает только на демо-базе.

- [ ] **Step 1: Тесты `tests/test_offers_api.py`:** полный путь: создать → `PUT` с ценой в вилке, сроком, этапами 100 %
  → `GET` показывает `missing == []` → `issue` → `GET document?kind=client&format=pdf` — `application/pdf`, тело
  начинается с `%PDF`; `kind=internal&format=xlsx` — `openpyxl` открывает; `kind=client&format=xlsx` → 422;
  документ черновика → 409; мастер получает 403 на всё; ревизия устарела → 409 в формате заявки; повторный `issue` →
  `offer_not_draft`; `GET /inquiries/{id}/offers` возвращает обе версии после выпуска v2 в порядке v2, v1.
- [ ] **Step 2:** реализовать роутер, схемы, сериализацию, подключение, демо; прогнать — зелёный.
- [ ] **Step 3: README и BACKLOG.** README — раздел «КП (предложение клиенту)»: статусы плана 24, адреса, правило цены
  в вилке, что клиентский документ не несёт ставок; BACKLOG — строка «24. КП: сущность, выпуск, документы» в таблицу
  планов (готов к приёмке стенда), «Долг плана 24» со списком не сделанного (отправка/принятие/отклонение/срок — план 25,
  отчёт готовности — план 26, экран — план 27); отметку спеки «одобрена владельцем 2026-11-28» делает контроллер.
- [ ] **Step 4:** каркас `docs/superpowers/reviews/plan24/acceptance.md` по образцу `plan22/acceptance.md`: фактические
  выводы прогонов; снимки страниц PDF; «Стенд — заполнит контроллер»; «Не проверено: открытие PDF в чужих просмотрщиках,
  отправка клиенту».
- [ ] **Step 5:** полный `bash remote.sh pytest` — зелёный (известные падения — записать с выводом). Не коммитить.
