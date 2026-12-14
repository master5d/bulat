# Булат, часть 1, план 2 из 8: деньги — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** деньги цеха в Булате:
- денежные счета юрлиц и касса;
- выписки без привязки к формату банка;
- разнесение операций правилами и вручную, со сплитом;
- свой список счетов клиентам;
- внутренние переводы вне прибыли;
- операционная прибыль месяца против базы — одним методом.

План даёт сервисы, HTTP API и деньги демо-цеха.

**Architecture:** как в плане 1.
- Чистые модули без БД: `profit` (прибыль периода, покрытие выписками, окна, база) и `matching` (правила разнесения).
  Работают на неизменяемых dataclass.
- Сервисы `accounts`, `invoices`, `allocation`, `profit` пишут в БД только через ORM внутри `acting`, поэтому каждое
  изменение попадает в журнал.
- Роутер `money` отдаёт JSON.
- Формата банка здесь нет. Адаптер плана 8 превращает `kl_to_1c.txt` в `OperationInput` этого плана.

**Tech Stack:** как у плана 1 — Python 3.12, uv, SQLAlchemy 2, Alembic, psycopg 3, FastAPI, pytest, pgserver. Новых
зависимостей нет.

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md`:
- §7.4 «Деньги», §7.5 «База»;
- §7.8, пункты 1, 6, 9;
- §9, «Главная цифра».

Долг плана 1 для этого плана — `BACKLOG.md`, раздел «Долг плана 1», строка «План 2 (деньги)».

## Место плана в части 1

| План | Что даёт | Пункты приёмки §7.8 |
|---|---|---|
| 1. Ядро (принят 2026-11-02, `main` 84af59d) | модель цеха, заказы и сметы, отметки, себестоимость, смета/факт/прогноз, загрузка, журнал, API, демо-цех | 2, 3 (сервер), 5 (журнал), 7 (демо-данные) |
| **2. Деньги (этот)** | счета юрлиц, операции по счетам без привязки к формату банка, журнал кассы, внутренние переводы, разнесение правилами, свой список счетов клиентам, прибыль месяца и база | 1, 6 (правила), 9 |
| 3. Решения и автономия | пользователи и роли, реестр действий, очередь решений, список «никогда» на сервере, MCP-сервер, тест на подложенный вход | 4, 5 |
| 4. Агент-диспетчер (узкий конвейер) | разнесение остатка через шлюз, черновики счетов, напоминания, утренняя сводка | 6 |
| 5. Веб-кабина | «Утро», заказы с графиком и полосами денег, решения, деньги, настройки; DesOps, i18n | 1, 2 (экран) |
| 6. Приложение рабочего | PWA, QR и ПИН, офлайн-очередь, режим мастера, сводка рабочего, маршрутный лист A4 с QR | 3 |
| 7. Поставка демо-цеха | Docker Compose одной командой на чистую ВМ, бэкап | 7 |
| 8. Российские адаптеры | импорт «Клиент-банк» (`kl_to_1c.txt`), адаптер Эльбы на заглушке по опубликованной спецификации OpenAPI | 6 (выписка «Клиент-банк»), 8 |

Чего план 2 не делает и кто это сделает:
- **Очередь решений** — план 3. Здесь операция без строк разнесения и есть «ушла в очередь».
- **Агент** — план 4: разнесение остатка, черновики счетов по графику, напоминания. Здесь — сервисы, которые он позовёт;
  доля агента в отчёте прогона до плана 4 равна 0.
- **Экран «Деньги»** — план 5.
- **Формат банка и Эльба** — план 8: разбор `kl_to_1c.txt` и «в т. ч. НДС» из назначения платежа, адаптер Эльбы.

## Global Constraints

- Стек: «Python 3.12+, FastAPI, PostgreSQL 16+, SQLAlchemy и Alembic» (§10 п. 1). Python закреплён на 3.12.
- «Журнал только дописывается» (§10 п. 2). В нём: «кто (агент или человек), что, было и стало, почему (кратко), из
  какого документа» (§5).
  - Строки меняются только ORM-объектами внутри `acting(...)` с именем действия из задачи.
  - Запросы `update()` и `delete()` запрещены: они идут мимо журнала.
- «Задним числом … Можно только исправление поверх, со следом» (§5 п. 6).
  - Операции выписки никакой сервис не правит и не удаляет.
  - Переразнесение операции — исправление со следом в журнале.
- «Всё страновое лежит за интерфейсом «страновой пакет»» (§10 п. 0): КПП, режимы НДС и прочее российское — только в
  `src/bulat/country/ru.py`.
- Лицензии (§11): новых пакетов нет. `test_sbom_is_current` остаётся зелёным без `--write`.
- Clean-room (§11): тексты, экраны и названия функций Monograph не берём.
- Правовая граница (баннер дизайна): в цех в РФ ничего не передаётся; данные только вымышленные.
  - В демо ИНН, КПП, номера счетов и БИК начинаются с «00».
  - В денежных операциях демо нет ФИО: зарплата идёт одной операцией на вымышленный «Банк Демо» по зарплатному проекту.
- Внешних сервисов и LLM в этом плане нет. Разнесение остатка моделью — план 4, через шлюз.
- API без аутентификации (её даёт план 3): слушать только `127.0.0.1`.
- API отвечает машинными кодами ошибок, без русских текстов.
- Деньги — только `Decimal`. Округление до 0,01 (ROUND_HALF_UP, `money.q2`) делается в двух местах:
  - на выходе API;
  - при записи хранимых документных сумм: сумма и НДС счёта клиенту, затрата заказа из разнесения.

  Расчёт прибыли до выхода не округляет.
- Правила лаборатории:
  - UTF-8 без BOM, концы строк LF;
  - `git add` только поимённо;
  - перед каждым коммитом — полный прогон `uv run pytest -q` из корня;
  - коммит кончается строкой `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`;
  - push — только по слову владельца.
- Исполнение — как в плане 1 (слово владельца 2026-11-01 «1 на кодексе и выжигай api credit», затем «Opus везде»).
  - Задачи пишет Codex через обёртку делегации лаборатории.
  - Ревью делает Claude Opus через гейтвей на кредите Anthropic API.
  - Сети у исполнителя нет: команды uv — с `--offline`.
  - Шаг «Коммит» исполнитель не выполняет: коммитит контроллер после приёмки, по списку файлов из отчёта.

## Review Focus

1. **Повторная выгрузка той же выписки** или выписки за пересекающийся период.
   - Операции с тем же `external_id` пропускаются, прибыль не меняется.
   - Тот же `external_id` с другими датой, направлением или суммой → 409 `operation_conflict`. Не записано ничего,
     даже строка выписки (задачи 4, 7).
2. **Свой перевод в двух выписках** (ООО → ИП; снятие наличных: банк → касса). Обе стороны уходят в `transfer`,
   операционная прибыль не меняется, а сумма `excluded[transfer]` по обоим счетам равна 0 (задачи 6, 7).
3. **База с дырами.**
   - Месяц без выписки банка попадает в `missing`, база считается по остальным.
   - Ни одного полного месяца или не задана дата старта → базы нет (`null`), а не 0.
   - Касса не покрыта хоть в одном месяце базы → база только по банку с флагом `without_cash`. Месяц для сравнения
     тогда тоже считается по банку (задачи 2, 7).
4. **Номер счёта в назначении платежа.**
   - «№ 15» не находит счёт 150, счёт «1-15», дату «15.10.2026» и сумму «15 000-00».
   - Черновик и отменённый счёт правило не видит.
   - Два найденных счёта или оплата больше остатка → в очередь (задача 6).
5. **Возвраты.**
   - Возврат клиенту — расход по `client_receipt` со ссылкой на счёт. Он уменьшает поступления и оплаченное по счёту.
   - Возврат поставщика — приход по `materials` на заказ. Он уменьшает списания и даёт отрицательную затрату заказа.
   - Ручная затрата ≤ 0 → 422 (задачи 1, 2, 4, 5).

## Решения плана (дизайн их не фиксирует; строитель может предложить иначе — через контроллера)

**Операции, счета и выписки**
- Операция хранит сумму > 0 и направление: `in` — приход, `out` — расход. Возврат — операция обратного направления в
  той же статье.
- Источник денег — денежный счёт вида `bank` или `cash`.
  - Касса и личные карты — счета вида `cash`.
  - Юрлицо у `cash` необязательно (личная карта владельца). У `bank` обязательны юрлицо и номер счёта.
- Выписка — пакет операций по одному счёту за объявленный период. Журнал кассы вносится такими же пакетами.
  - Покрытие счёта — объединение периодов его выписок.
  - Пустой пакет за месяц значит: «касса за месяц внесена, движений нет».
  - Номер счёта контрольным ключом с БИК не проверяется: он нужен только для сверки своих переводов. Проверка ключа —
    план 8, вместе с форматом «Клиент-банк».
- Дубли ищутся по паре (счёт, `external_id`).
  - Тот же ключ с теми же датой, направлением и суммой пропускается.
  - С другими значениями — отказ всей выписки (409).
  - Без `external_id` дубли не ищутся.

**Статьи и прибыль**
- Статьи:
  - поступления — `client_receipt`;
  - операционные — `salary`, `payroll_tax`, `materials`, `purchased`, `subcontract`, `logistics`, `rent`,
    `utilities`, `consumables`, `other_operating`;
  - вне прибыли — `equipment` (показывается отдельно), `loan`, `owner`, `transfer`, `tax`.
- Три уточнения §9:
  - `purchased` (покупные) — операционная статья, как материалы;
  - `other_operating` — комиссии банка, связь, ремонт: иначе им нет статьи, и прибыль завышена;
  - `tax` — НДС к уплате, УСН, налог на прибыль. Это налоги на результат, не на ФОТ, поэтому они вне операционной
    прибыли.
- НДС «по режиму цеха» понимаю как режим юрлица счёта.
  - У плательщика (режим `vat`) суммы берутся без НДС. НДС операции — поле `vat_amount`: его заполняет адаптер выписки
    (план 8) или человек.
  - У режима `usn` и у кассы без юрлица суммы берутся как есть.
  - Если у плательщика НДС операции не известен, сумма берётся целиком, а счётчик `vat_unknown` показывается рядом с
    цифрой.
- Неразнесённые операции в прибыль не входят. Их число и суммы прихода и расхода стоят рядом с цифрой.
- Прибыль месяца — с 1-го числа по дату отчёта. Скользящее — окно ровно три месяца, кончающееся датой отчёта; его сумма
  делится на 3.

**База**
- Дата старта — `shop_settings.started_on`. База — 6 полных календарных месяцев до месяца старта.
- Месяц входит в базу, если:
  - в этом месяце открыт хотя бы один банковский счёт;
  - у каждого такого счёта выписки покрывают все его открытые дни месяца (`opened_on`/`closed_on`).
- База — среднее по вошедшим месяцам. Ни одного месяца → базы нет (`null`), а не 0. Пропущенные месяцы перечислены в
  ответе.
- Касса не покрыта хоть в одном вошедшем месяце → база считается только по банку с флагом `without_cash`. Месяц и
  скользящее для сравнения тогда тоже даются по банку.

**Разнесение**
- Разнесение — набор строк (сплит); сумма строк равна сумме операции.
- Заказ можно указать только у `client_receipt` и у четырёх статей затрат заказа (`materials`, `purchased`,
  `subcontract`, `logistics`).
- Строка такой статьи с заказом создаёт фактическую затрату заказа: `source = bank`, связь `allocation_id`.
  - У плательщика НДС затрата берётся без НДС.
  - Расход даёт плюс. Возврат поставщика даёт минус.
- Ручная затрата, как и раньше, > 0.
- Ручная затрата и разнесённый платёж — разные факты; Булат их не сводит.
- Правила применяются по порядку, первое совпадение побеждает:
  1. свой перевод;
  2. номер счёта в назначении;
  3. сумма открытого счёта;
  4. правила пользователя по позиции.
- Правило номера срабатывает, только если кандидат один и оплата не больше остатка счёта.
- По правилу разносит актор `system:money-rules`, в журнале `reason = "rule:<имя>"`.

**Счета клиентам и этапы оплаты**
- Номер счёта — сквозной по юрлицу: следующее целое после наибольшего целого номера. Номер можно задать вручную.
- Сумма счёта — с НДС. НДС = сумма × ставка ÷ (1 + ставка); суммы округляются до копейки при создании.
- Счёт по этапу — доля от цены с НДС. Последний этап забирает остаток, чтобы сумма счетов по этапам совпала с ценой до
  копейки.
- Оплачено по счёту — сумма строк разнесения со ссылкой на него; возврат клиенту её уменьшает.
- Правила видят только выставленные счета (`issued`).
- Этапы оплаты правятся на месте, по позиции.
  - Пока у этапа есть действующий счёт, его долю не изменить и сам этап не удалить (409 `stage_has_invoice`).
  - У отменённых счетов удаляемого этапа ссылка на этап снимается.
- Строки сметы остаются delete+insert: на них никто не ссылается.

**Реквизиты**
- ИП: при 12-значном ИНН КПП нет (переданный КПП — отказ); у 10-значного КПП обязателен.
- Режимы НДС — `vat` и `usn` из странового пакета. У `usn` ставка НДС заказа — только 0.

## Карта файлов

```
src/bulat/
  domain.py                 # + AccountKind, MoneyDirection, MoneyCategory, AllocationMethod, InvoiceStatus, COST_KIND_BY_CATEGORY
  errors.py                 # + ошибки денег
  country/__init__.py       # Protocol: + requires_tax_branch_code, validate_vat_mode, is_vat_payer
  country/ru.py
  profit.py                 # чистый расчёт: строки денег, прибыль периода, покрытие, окна, база
  matching.py               # чистые правила разнесения
  db/models.py              # + MoneyAccount, MoneyStatement, MoneyOperation, MoneyAllocation, Invoice, AllocationRule;
                            #   OrderCost.allocation_id; ShopSettings.started_on
  services/accounts.py      # денежные счета, выписки, ручное разнесение, список операций
  services/invoices.py      # счета клиентам
  services/allocation.py    # правила пользователя, прогон правил, отчёт прогона
  services/profit.py        # прибыль месяца, скользящее, база
  services/orders.py        # этапы оплаты — правка на месте; доли; ставка НДС заказа
  services/settings.py      # ИП без КПП, режим НДС, дата старта
  api/schemas.py  api/app.py  api/routers/{money,settings}.py
  demo/seed.py  cli.py
migrations/versions/0002_money.py
tests/
  test_profit.py  test_matching.py  test_accounts.py  test_invoices.py  test_allocation.py
  test_services_profit.py  test_api_money.py
  (правки: factories.py, test_country_ru.py, test_services_settings.py, test_services_orders.py, test_api.py,
   test_migrations.py, test_demo_seed.py)
README.md
```

---

### Task 1: Долг плана 1 перед деньгами — ИП без КПП, режим НДС, проверка входа

**Files:**
- Modify:
  - `src/bulat/country/__init__.py` — в Protocol три метода, ниже;
  - `src/bulat/country/ru.py`;
  - `src/bulat/errors.py` — три класса: `InvalidVatMode` (`"invalid_vat_mode"`), `InvalidVatRate` (`"invalid_vat_rate"`),
    `InvalidShare` (`"invalid_share"`);
  - `src/bulat/services/settings.py:97-115` — `create_legal_entity`;
  - `src/bulat/services/orders.py` — `create_order`, `replace_payment_stages`;
  - `src/bulat/api/schemas.py`;
  - `src/bulat/demo/seed.py:127-131` — ИП заводится через сервис; прямую вставку `LegalEntity` и комментарий убрать;
  - `"standard"` → `"vat"` в `tests/factories.py:58`, `tests/test_services_settings.py:24-27` и `tests/test_api.py:25`.
- Test: `tests/test_country_ru.py`, `tests/test_services_settings.py`, `tests/test_services_orders.py`, `tests/test_api.py`

**Interfaces:**
- Produces:
  - `CountryPackage.requires_tax_branch_code(tax_id: str) -> bool`. RU: `True` для 10 цифр (организация), `False`
    для 12 (ИП).
  - `CountryPackage.validate_vat_mode(value: str) -> bool`. RU: `value in {"vat", "usn"}`.
  - `CountryPackage.is_vat_payer(vat_mode: str) -> bool`. RU: `vat_mode == "vat"`. Режим `vat` — плательщик НДС (ОСНО
    или УСН с НДС), `usn` — без НДС.
  - `create_legal_entity(s, actor, *, name, tax_id, tax_branch_code: str | None = None, vat_mode)`:
    - ИНН проверяется как раньше;
    - если `requires_tax_branch_code(tax_id)` — КПП обязателен и проверяется, иначе КПП должен быть `None`; нарушение
      любого из двух правил → `InvalidTaxBranchCode`;
    - режима нет в пакете → `InvalidVatMode`.
  - `create_order`: у юрлица-неплательщика `vat_rate != 0` → `InvalidVatRate`.
  - `replace_payment_stages`: доля ≤ 0 или > 1 → `InvalidShare`. Эта проверка идёт раньше проверки суммы долей.
  - Схемы API (`Field(gt=…)` / `Field(ge=…, lt=…)`):
    - `PayRateInput.amount > 0`;
    - `OrderInput`: `price_net > 0`, `0 ≤ vat_rate < 1`, `mass_t > 0`, если задан;
    - `OrderSectionInput`: `norm_hours > 0`; `planned_rate > 0` и `planned_quantity > 0`, если заданы — как у импорта
      сметы (`imports/estimate_table.py:120-131`);
    - `PaymentStageInput.share` в (0; 1];
    - `CostLineInput.amount > 0`;
    - `CostInput.amount > 0`.

    Нарушение → 422 `invalid_request` (обработчик `RequestValidationError` уже есть).

- [ ] **Step 1: Падающие тесты.**
  - `test_country_ru.py::test_tax_branch_code_required_only_for_organizations`:
    `RU.requires_tax_branch_code("0012345673") is True`;
    `RU.requires_tax_branch_code(complete_inn("0012345678")) is False`.
  - `test_country_ru.py::test_vat_modes`:
    - `validate_vat_mode` истинно для `"vat"` и `"usn"`; ложно для `"standard"`, `""` и `"VAT"`;
    - `is_vat_payer("vat") is True`, `is_vat_payer("usn") is False`.
  - `test_services_settings.py::test_sole_trader_has_no_kpp`:
    - ИНН ИП `complete_inn("0012345678")` без КПП → создан, `tax_branch_code is None`;
    - тот же ИНН с `"001601001"` → `InvalidTaxBranchCode`;
    - `"0012345673"` без КПП → `InvalidTaxBranchCode`;
    - `vat_mode="standard"` → `InvalidVatMode`.
  - `test_services_orders.py::test_usn_entity_orders_have_no_vat`: у юрлица `usn` заказ с `vat_rate=D("0.20")` →
    `InvalidVatRate`; с `D("0")` — создан.
  - `test_services_orders.py::test_stage_share_must_be_positive`: доли `[1.5, -0.5]` (сумма 1) → `InvalidShare`;
    доли `[0, 1]` → `InvalidShare`.
  - `test_api.py::test_money_inputs_must_be_positive` (parametrize). Каждый случай → 422 и `{"error": "invalid_request"}`:
    - `POST /orders/{id}/costs`: `amount` `"0"` и `"-1"`;
    - `PUT /orders/{id}/cost-lines`: `amount` `"0"`;
    - `POST /orders`: `price_net` `"0"`; `vat_rate` `"1"` и `"-0.1"`;
    - `PUT /orders/{id}/sections`: `norm_hours` `"0"`;
    - `PUT /orders/{id}/payment-stages`: `share` `"0"`;
    - `POST /workers/{id}/pay-rates`: `amount` `"0"`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_country_ru.py tests/test_services_settings.py tests/test_services_orders.py tests/test_api.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по Interfaces. Демо после правки заводит ИП через `create_legal_entity(…, tax_branch_code=None, vat_mode="usn")`.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное. В частности, `tests/test_demo_seed.py` не менялся и
  остался зелёным.
- [ ] **Step 5: Коммит (контроллер).** Поимённо файлы из Files; сообщение
  `fix(core): долг плана 1 — ИП без КПП, режим НДС из пакета, проверка денег на входе API`.

---

### Task 2: Чистый расчёт прибыли

**Files:**
- Modify: `src/bulat/domain.py`
- Create: `src/bulat/profit.py`, `tests/test_profit.py`

**Interfaces:**
- Produces в `domain.py` (значения точно такие):
  - `AccountKind(StrEnum)`: `BANK = "bank"`, `CASH = "cash"`.
  - `MoneyDirection(StrEnum)`: `IN = "in"`, `OUT = "out"`.
  - `MoneyCategory(StrEnum)`: `client_receipt`, `salary`, `payroll_tax`, `materials`, `purchased`, `subcontract`,
    `logistics`, `rent`, `utilities`, `consumables`, `other_operating`, `equipment`, `loan`, `owner`, `transfer`, `tax`.
    Имена членов — те же слова в верхнем регистре.
  - `AllocationMethod(StrEnum)`: `RULE = "rule"`, `MANUAL = "manual"`, `AGENT = "agent"`.
  - `InvoiceStatus(StrEnum)`: `DRAFT = "draft"`, `ISSUED = "issued"`, `CANCELLED = "cancelled"`.
  - `COST_KIND_BY_CATEGORY: dict[MoneyCategory, CostKind]` — `materials`, `purchased`, `subcontract`, `logistics` → одноимённые `CostKind`.
  - `ORDER_CATEGORIES: frozenset[MoneyCategory]` — `client_receipt` и ключи `COST_KIND_BY_CATEGORY`.
- Produces в `profit.py`:
  - `PROFIT_METHOD = "operating_profit_v1"`.
  - `OPERATING: frozenset[MoneyCategory]` — десять операционных статей из «Решений плана».
  - `EXCLUDED: frozenset[MoneyCategory]` — `loan`, `owner`, `transfer`, `tax`.
  - `ALL_SOURCES = frozenset({AccountKind.BANK, AccountKind.CASH})`.
  - `Period(start: date, end: date)` — frozen, `order=True`, концы включительно.
  - `MoneyLine(day: date, source: AccountKind, direction: MoneyDirection, amount: Decimal, vat: Decimal | None, vat_payer: bool, category: MoneyCategory | None)`.
    - Одна строка разнесения или одна неразнесённая операция (`category is None`).
    - `amount` — валовая часть операции, > 0.
    - `vat` — НДС внутри `amount`; `None` — неизвестен.
  - `ProfitFigure(period, sources: frozenset[AccountKind], receipts, write_offs: dict[MoneyCategory, Decimal], operating_profit, equipment, excluded: dict[MoneyCategory, Decimal], unallocated_count: int, unallocated_in, unallocated_out, vat_unknown: int)`.
    - В `write_offs` есть все ключи `OPERATING`, в `excluded` — все ключи `EXCLUDED`, включая нули.
  - `MonthCoverage(period: Period, bank: bool, cash: bool)`.
  - `Base(months: list[Period], missing: list[Period], sources: frozenset[AccountKind], without_cash: bool, figures: list[ProfitFigure], per_month: Decimal | None)`.
  - `month_of(day: date) -> Period` — календарный месяц дня.
  - `base_months(started_on: date) -> list[Period]` — 6 месяцев до месяца `started_on`, от старого к новому.
  - `rolling_period(as_of: date) -> Period`. Начало = `as_of` минус 3 месяца плюс 1 день. Если такого числа в месяце
    нет, берётся последний день месяца, затем +1 день.
  - `covers(periods: Iterable[Period], need: Period) -> bool` — каждый день `need` лежит в объединении периодов;
    стык соседних периодов покрывает.
  - `profit_for(lines: Sequence[MoneyLine], period: Period, sources: frozenset[AccountKind] = ALL_SOURCES) -> ProfitFigure`.
  - `base_profit(lines: Sequence[MoneyLine], coverage: list[MonthCoverage]) -> Base`.
- Правила `profit_for`. Берутся строки, у которых `day` попадает в `period`, а `source` — в `sources`.
  - `net = amount - vat`, если `vat_payer` и `vat` известен; иначе `net = amount`.
  - Знак: приход — `+net`, расход — `-net`.
  - Строка без статьи: `unallocated_count += 1`; валовый `amount` прибавляется к `unallocated_in` (приход) или к
    `unallocated_out` (расход).
  - Строка со статьёй, по статье:
    - `client_receipt` → `receipts += знак·net`;
    - статья из `OPERATING` → `write_offs[статья] -= знак·net`, то есть расход положителен;
    - `equipment` → `equipment -= знак·net`;
    - статья из `EXCLUDED` → `excluded[статья] += знак·net`.
  - `operating_profit = receipts - Σ write_offs`.
  - `vat_unknown` — число строк, где `vat_payer`, `vat is None`, а статья — `client_receipt`, из `OPERATING` или
    `equipment`.
- Правила `base_profit`:
  - в базу входят месяцы с `bank=True`; месяцы с `bank=False` идут в `missing`;
  - `without_cash` истинно, если у какого-то вошедшего месяца `cash=False`;
  - `sources = {BANK}`, если `without_cash`, иначе `ALL_SOURCES`;
  - `figures` — `profit_for` по каждому вошедшему месяцу с этими `sources`;
  - `per_month` — среднее `operating_profit` вошедших месяцев; ни одного месяца → `None`.

- [ ] **Step 1: Падающие тесты** `tests/test_profit.py`. Месяцы — 2026 года, если не сказано иначе.
  - `test_month_and_base_months`:
    - `month_of(date(2026, 11, 20)) == Period(date(2026, 11, 1), date(2026, 11, 30))`;
    - `base_months(date(2026, 11, 20))` — шесть периодов с мая по октябрь 2026: первый `Period(2026-05-01, 2026-05-31)`,
      последний `Period(2026-10-01, 2026-10-31)`;
    - `base_months(date(2026, 1, 15))` — с `2025-07-01` по `2025-12-31`.
  - `test_rolling_period`:
    - `rolling_period(2026-11-20) == Period(2026-08-21, 2026-11-20)`;
    - `rolling_period(2026-05-31) == Period(2026-03-01, 2026-05-31)`.
  - `test_covers`, где `P = Period(11-01, 11-30)`:
    - `covers([Period(11-01, 11-10), Period(11-11, 11-30)], P) is True`;
    - `covers([Period(11-01, 11-10), Period(11-12, 11-30)], P) is False` — дыра 11-11;
    - `covers([Period(10-15, 11-20), Period(11-05, 12-03)], P) is True`;
    - `covers([], P) is False`.
  - `test_profit_categories_and_signs`. Строки — ноябрь, `bank`, неплательщик:
    - приходы: `client_receipt` 1000, `materials` 50 (возврат поставщика), `loan` 1000, без статьи 70;
    - расходы: `salary` 300, `materials` 200, `client_receipt` 100 (возврат клиенту), `equipment` 500, `transfer` 400,
      без статьи 30.

    Ожидается:
    - `receipts == 900`;
    - `write_offs[salary] == 300`, `write_offs[materials] == 150`, прочие операционные — 0;
    - `operating_profit == 450`, `equipment == 500`;
    - `excluded == {loan: 1000, transfer: -400, owner: 0, tax: 0}`;
    - `unallocated_count == 2`, `unallocated_in == 70`, `unallocated_out == 30`, `vat_unknown == 0`.
  - `test_profit_vat_by_payer`. Строки:
    - плательщик, приход `client_receipt` 1200 с НДС 200;
    - неплательщик, приход `client_receipt` 1200 с НДС 200;
    - плательщик, расход `materials` 600, НДС неизвестен.

    Ожидается: `receipts == 2200`, `write_offs[materials] == 600`, `operating_profit == 1600`, `vat_unknown == 1`.
  - `test_profit_period_and_sources`:
    - строка 10-31 в ноябрь не входит, строка 11-30 входит;
    - строка `cash` при `sources={BANK}` не входит.
  - `test_base_skips_months_without_bank`:
    - покрытие май–октябрь: `bank` везде `True`, кроме июня; `cash` везде `True`;
    - по одному приходу `client_receipt` в месяц: май 100, июнь 999, июль 200, август 300, сентябрь 400, октябрь 500.

    Ожидается: `per_month == 300`, `missing == [июнь]`, пять месяцев в `months`, `without_cash is False`,
    `sources == ALL_SOURCES`.
  - `test_base_without_cash`:
    - то же, но у августа `cash=False`;
    - плюс приход `client_receipt` 1000 со счёта `cash` в сентябре.

    Ожидается: `without_cash is True`, `sources == {BANK}`, `per_month == 300` (касса не вошла).
  - `test_no_base_without_statements`: все шесть месяцев `bank=False` → `months == []`, `per_month is None`,
    в `missing` шесть периодов, `without_cash is False`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_profit.py -q` → FAIL.
- [ ] **Step 3: Реализовать** `domain.py` и `profit.py` по Interfaces. Без БД и без округления.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/domain.py src/bulat/profit.py tests/test_profit.py`;
  `feat(money): чистый расчёт операционной прибыли, покрытия выписками и базы`.

---

### Task 3: Схема денег и миграция 0002

**Files:**
- Modify:
  - `src/bulat/db/models.py` — шесть моделей ниже, `OrderCost.allocation_id`, `ShopSettings.started_on`, `__all__`;
  - `tests/test_migrations.py`.
- Create: `migrations/versions/0002_money.py` (`revision = "0002"`, `down_revision = "0001"`)

**Interfaces:**
- Produces: модели и таблицы. Соглашение имён и `enum_type` — как в 0001. Числа: `Numeric(14,2)` у денег. Каждой
  колонке — `active_history=True`.

| Модель / таблица | Колонки | Ограничения (имя CHECK — после `ck_<таблица>_`) |
|---|---|---|
| `MoneyAccount` / `money_accounts` | `id`, `name` (255), `kind` AccountKind, `legal_entity_id` FK null, `number` (34) null, `bank_code` (16) null, `opened_on`/`closed_on` date null | `UNIQUE number`; `bank_requires_entity_and_number`: `kind <> 'bank' OR (legal_entity_id IS NOT NULL AND number IS NOT NULL)`; `account_dates`: `closed_on IS NULL OR opened_on IS NULL OR closed_on >= opened_on` |
| `MoneyStatement` / `money_statements` | `id`, `account_id` FK, `period_start`/`period_end` date, `source_doc` text null, `created_at` tstz = now() | `statement_period`: `period_end >= period_start` |
| `MoneyOperation` / `money_operations` | `id`, `account_id` FK, `statement_id` FK, `external_id` (128) null, `day` date, `direction` MoneyDirection, `amount`, `vat_amount` null, `counterparty_name` (255) null, `counterparty_tax_id` (12) null, `counterparty_account` (34) null, `purpose` text null, `created_at` tstz = now() | `UNIQUE (account_id, external_id)`; `amount_positive`: `amount > 0`; `vat_within_amount`: `vat_amount IS NULL OR (vat_amount >= 0 AND vat_amount <= amount)` |
| `MoneyAllocation` / `money_allocations` | `id`, `operation_id` FK, `amount`, `category` MoneyCategory, `order_id` FK null, `invoice_id` FK null, `method` AllocationMethod, `rule` (64) null | `amount_positive`; `invoice_requires_receipt`: `invoice_id IS NULL OR (order_id IS NOT NULL AND category = 'client_receipt')`; `order_category`: `order_id IS NULL OR category IN ('client_receipt','materials','purchased','subcontract','logistics')`; `rule_with_rule_method`: `(method = 'rule') = (rule IS NOT NULL)` |
| `Invoice` / `invoices` | `id`, `legal_entity_id` FK, `counterparty_id` FK, `order_id` FK, `payment_stage_id` FK null, `number` (32), `issued_on` date, `due_date` date null, `amount`, `vat_amount`, `status` InvoiceStatus = draft, `created_at` tstz = now() | `UNIQUE (legal_entity_id, number)`; `amount_positive`; `vat_within_amount`: `vat_amount >= 0 AND vat_amount <= amount`; частичный уникальный индекс `uq_invoices_active_stage` на `payment_stage_id` `WHERE payment_stage_id IS NOT NULL AND status <> 'cancelled'` |
| `AllocationRule` / `allocation_rules` | `id`, `position` int, `name` (255), `direction` MoneyDirection null, `counterparty_tax_id` (12) null, `purpose_contains` (255) null, `category` MoneyCategory, `order_id` FK null, `active` bool = true | `rule_has_condition`: `counterparty_tax_id IS NOT NULL OR purpose_contains IS NOT NULL`; `order_category` — как у `money_allocations` |
| `OrderCost` (+) | `allocation_id` FK `money_allocations` null, `UNIQUE` | `bank_has_allocation`: `(source = 'bank') = (allocation_id IS NOT NULL)`; `manual_positive`: `source = 'bank' OR amount > 0` |
| `ShopSettings` (+) | `started_on` date null | |

- Внешние ключи — без каскадов: связанное удаляет сервис, явно и под журналом.
- `downgrade` снимает всё, что добавил `upgrade`, в обратном порядке.

- [ ] **Step 1: Падающие тесты** `tests/test_migrations.py`:
  - `test_models_match_migrations` — уже есть, должен остаться зелёным;
  - `test_check_constraint_names_match_models`: по каждой таблице множество имён CHECK в БД
    (`inspector.get_check_constraints`) равно `{f"ck_{table}_{c.name}"}` из `Base.metadata`. `compare_metadata` CHECK не
    сверяет;
  - `test_money_downgrade_roundtrip(pg_server)` на отдельной базе `bulat_mig`:
    - `upgrade head` → `downgrade "0001"`: таблиц `money_*`, `invoices`, `allocation_rules` и колонок
      `order_costs.allocation_id`, `shop_settings.started_on` нет;
    - снова `upgrade head`: всё на месте;
  - `test_money_constraints(session)`. Строки вставляются моделями внутри `acting`, каждый случай — в своём
    `session.begin_nested()`. `IntegrityError` дают:
    - операция с `amount=0`;
    - `vat_amount` больше суммы;
    - вторая операция с той же парой (счёт, `external_id`);
    - `OrderCost` с `source=BANK` без `allocation_id`;
    - ручной `OrderCost` с `amount=-1`;
    - второй неотменённый счёт на тот же этап;
    - строка разнесения с `invoice_id` и статьёй `rent`;
    - счёт `bank` без номера.

    Проходят без ошибки: две операции с `external_id=None`; отменённый и черновой счёт на один этап.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_migrations.py -q` → FAIL.
- [ ] **Step 3: Реализовать** модели и миграцию вручную, по таблице. Имена — через `op.f(...)`, как в 0001.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/db/models.py migrations/versions/0002_money.py tests/test_migrations.py`;
  `feat(money): схема денег — счета, выписки, операции, разнесение, счета клиентам, правила (миграция 0002)`.

---

### Task 4: Денежные счета, выписки, ручное разнесение

**Files:**
- Create: `src/bulat/services/accounts.py`, `tests/test_accounts.py`
- Modify:
  - `src/bulat/errors.py` — четыре класса:
    - `InvalidAccount` (`"invalid_account"`);
    - `InvalidStatement` (`"invalid_statement"`);
    - `OperationConflict` (`"operation_conflict"`, 409);
    - `InvalidAllocation` (`"invalid_allocation"`).

    Коды вариантов задаются при вызове, как `InvalidPlan(code=…)` в плане 1.
  - `tests/factories.py` — `make_bank_account(s, entity, number="00702810000000000001")` и
    `make_cash_account(s, entity=None)` через сервис.

**Interfaces:**
- Consumes: модели задачи 3; `COST_KIND_BY_CATEGORY`, `ORDER_CATEGORIES` (задача 2); `get_package`, `get_shop`.
- Produces в `services/accounts.py`:
  - `OperationInput(day, direction, amount, external_id=None, vat_amount=None, counterparty_name=None, counterparty_tax_id=None, counterparty_account=None, purpose=None)` — frozen dataclass.
  - `StatementResult(statement: MoneyStatement, created: list[MoneyOperation], duplicates: int)`.
  - `AllocationInput(amount: Decimal, category: MoneyCategory, order_id: UUID | None = None, invoice_id: UUID | None = None)`.
  - `create_account(s, actor, *, name, kind, legal_entity_id=None, number=None, bank_code=None, opened_on=None, closed_on=None) -> MoneyAccount`
    — действие `"account.create"`. Ошибки:
    - у `bank` нет юрлица или номера → `InvalidAccount(code="bank_requires_entity_and_number")`;
    - `closed_on < opened_on` → `InvalidAccount(code="invalid_account_dates")`;
    - юрлица нет → `NotFound`.
  - `import_statement(s, actor, account_id, *, period_start, period_end, operations: list[OperationInput], source_doc=None) -> StatementResult`
    — действие `"statement.import"`, `source_doc` идёт в журнал.
  - `allocate_operation(s, actor, operation_id, lines: list[AllocationInput], *, method=AllocationMethod.MANUAL, rule: str | None = None) -> list[MoneyAllocation]`
    — действие `"operation.allocate"`; при `rule` в журнал пишется `reason = f"rule:{rule}"`.
  - `clear_allocation(s, actor, operation_id) -> None` — действие `"operation.unallocate"`.
  - `allocations_of(s, operation_ids: list[UUID]) -> dict[UUID, list[MoneyAllocation]]`.
  - `list_operations(s, *, account_id=None, start=None, end=None, unallocated: bool | None = None) -> list[MoneyOperation]`
    — порядок по `day`, `created_at`, `id`.
  - `account_vat_payer(s, account: MoneyAccount) -> bool` — `is_vat_payer` режима юрлица счёта; без юрлица — `False`.
- Правила `import_statement`. Сначала проверяется всё, потом пишется; при любой ошибке не записано ничего.
  1. Счёт есть, иначе `NotFound`; `period_end >= period_start`, иначе `InvalidStatement(code="invalid_period")`.
  2. По каждой операции по порядку; `detail={"index": i}`:
     - день вне периода → `operation_outside_period`;
     - `amount <= 0` → `invalid_amount`;
     - `vat_amount` не в [0; amount] → `invalid_vat_amount`;
     - `external_id` повторён в пакете → `duplicate_external_id`.
  3. `external_id` уже есть у этого счёта:
     - те же `day`, `direction`, `amount` → операция пропускается и считается в `duplicates`;
     - иначе → `OperationConflict(detail={"external_id": …})`.
  4. Пишутся строка выписки (даже если новых операций нет — она даёт покрытие) и новые операции.
- Правила `allocate_operation`. Коды — `InvalidAllocation(code=…)`.
  - Пустой список → `empty_allocation`.
  - Сумма строки ≤ 0 → `invalid_amount`.
  - Сумма строк ≠ сумме операции → `allocation_sum_mismatch`.
  - Заказ у статьи вне `ORDER_CATEGORIES` → `order_not_allowed_for_category`; заказа нет → `NotFound`.
  - `invoice_id`:
    - статья не `client_receipt` → `invoice_requires_receipt`;
    - счёт не `issued` → `invoice_not_payable`;
    - заказ строки не пуст и ≠ заказу счёта → `invoice_order_mismatch`;
    - пустой заказ строки заполняется заказом счёта.
  - `method=RULE` без `rule` или `rule` при другом методе → `rule_name_mismatch`.
  - Прежние строки удаляются вместе со своими затратами заказа: сначала `OrderCost`, затем строка. Потом пишутся новые.
  - Строка с заказом и статьёй из `COST_KIND_BY_CATEGORY` создаёт `OrderCost`:
    - `order_id`, `kind`;
    - `day` = день операции, `source=BANK`, `allocation_id` = строка;
    - `amount = q2(знак · net)`, где знак: расход `+`, приход `−`;
    - `net` = сумма строки минус `q2(vat_amount операции × сумма строки ÷ сумма операции)`, если `account_vat_payer` и
      НДС известен; иначе сумма строки.
- `clear_allocation` удаляет строки и их затраты заказа. Операция возвращается в неразнесённые.

- [ ] **Step 1: Падающие тесты** `tests/test_accounts.py`. Тест со счётом клиенту вставляет `Invoice` моделью внутри
  `acting`: сервиса счетов ещё нет, он придёт в задаче 5.
  - `test_create_account_rules`:
    - `bank` без номера → `bank_requires_entity_and_number`;
    - `closed_on` раньше `opened_on` → `invalid_account_dates`;
    - `cash` без юрлица создаётся.
  - `test_import_statement`:
    - две операции → `len(created) == 2`, `duplicates == 0`;
    - у выписки период как передан;
    - в журнале есть `"statement.import"` с `source_doc == "test.txt"`.
  - `test_import_validation`: пять случаев из правил, у каждого свой код и `detail["index"]`. После каждого отказа число
    строк в `money_statements` и `money_operations` не изменилось.
  - `test_reimport_is_idempotent` (Review Focus 1): тот же пакет из двух операций с `external_id` дважды. Второй раз →
    `created == []`, `duplicates == 2`; операций по-прежнему 2, строк выписок — 2.
  - `test_conflicting_duplicate_writes_nothing` (Review Focus 1): тот же `external_id` с суммой 101 вместо 100 →
    `OperationConflict`, `detail == {"external_id": …}`; новых выписок и операций нет.
  - `test_split_allocation_creates_order_cost`:
    - счёт плательщика; расход 1200 с НДС 200;
    - разнесение `[700 materials → заказ, 500 rent]` → две строки;
    - у заказа одна `OrderCost`: `kind=MATERIALS`, `amount == D("583.33")`, `source=BANK`, `allocation_id` — первая
      строка, `day` — день операции;
    - `order_economics_on(…).costs_fact[MATERIALS]` включает 583.33.
  - `test_allocation_validation` — по коду на каждое правило:
    - `allocation_sum_mismatch`;
    - `order_not_allowed_for_category` (`rent` с заказом);
    - `invoice_requires_receipt`;
    - `invoice_not_payable` (черновой счёт);
    - `invoice_order_mismatch`;
    - `empty_allocation`.
  - `test_reallocation_replaces_order_cost`:
    - переразнести ту же операцию на другой заказ → прежней `OrderCost` нет, новая на новом заказе;
    - в журнале под `"operation.allocate"` есть удаление и вставка `order_costs`.
  - `test_supplier_refund_is_negative_order_cost` (Review Focus 5): неплательщик; приход 120, `materials` → заказ.
    У заказа `OrderCost` с `amount == D("-120.00")`, `source=BANK`.
  - `test_clear_allocation`: после `clear_allocation` строк и затрат нет; операция есть в
    `list_operations(unallocated=True)`.
  - `test_list_operations_filters`: фильтры по счёту, по периоду и по `unallocated` (`True`/`False`).
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_accounts.py -q` → FAIL.
- [ ] **Step 3: Реализовать** `services/accounts.py` по правилам.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/services/accounts.py src/bulat/errors.py tests/factories.py tests/test_accounts.py`;
  `feat(money): денежные счета, выписки с защитой от дублей, ручное разнесение со сплитом и затратой заказа`.

---

### Task 5: Счета клиентам и этапы оплаты

**Files:**
- Create: `src/bulat/services/invoices.py`, `tests/test_invoices.py`
- Modify:
  - `src/bulat/services/orders.py` — `replace_payment_stages`: правка на месте;
  - `src/bulat/errors.py` — `InvalidInvoice` (`"invalid_invoice"`, код при вызове) и `StageHasInvoice`
    (`"stage_has_invoice"`, 409);
  - `tests/test_services_orders.py`.

**Interfaces:**
- Consumes: `Invoice`, `PaymentStage`, `MoneyAllocation` (задача 3); `import_statement`, `allocate_operation` (задача 4) —
  в тестах оплат.
- Produces в `services/invoices.py`:
  - `next_invoice_number(s, legal_entity_id) -> str` — наибольший номер юрлица из одних цифр + 1; первый — `"1"`.
    Номера с другими символами в счёт не идут.
  - `create_invoice(s, actor, order_id, *, amount: Decimal, issued_on: date, due_date=None, number=None) -> Invoice`
    — действие `"invoice.create"`:
    - юрлицо и клиент берутся из заказа;
    - `vat_amount = q2(amount × vat_rate ÷ (1 + vat_rate))` по ставке заказа;
    - статус `draft`;
    - `due_date < issued_on` → `InvalidInvoice(code="invalid_due_date")`.
  - `create_stage_invoice(s, actor, payment_stage_id, *, issued_on, due_date=None, number=None) -> Invoice` —
    действие `"invoice.create"`, `due_date` по умолчанию — срок этапа. У этапа уже есть счёт не `cancelled` →
    `InvalidInvoice(code="stage_already_invoiced")`. Сумма:

    ```
    gross = q2(price_net × (1 + vat_rate))
    последний этап (наибольшая position): amount = gross − Σ q2(gross × share) по остальным этапам заказа
    остальные:                            amount = q2(gross × share)
    ```
  - `issue_invoice(s, actor, invoice_id) -> Invoice` — `draft` → `issued`, иначе `InvalidState(code="invoice_not_draft")`;
    действие `"invoice.issue"`.
  - `cancel_invoice(s, actor, invoice_id) -> Invoice` — `draft`/`issued` → `cancelled`; действие `"invoice.cancel"`.
    - На счёт есть строки разнесения → `InvalidInvoice(code="invoice_has_payments")`.
    - Уже отменён → `InvalidState(code="invalid_status_transition")`.
  - `invoice_paid(s, invoice_ids: list[UUID]) -> dict[UUID, Decimal]` — по строкам разнесения со ссылкой на счёт:
    приход `+`, расход `−`, валовые суммы. Нет строк → 0.
  - `payment_state(amount: Decimal, paid: Decimal) -> str`:
    - `paid ≤ 0` → `"unpaid"`;
    - `paid < amount` → `"partial"`;
    - `paid == amount` → `"paid"`;
    - больше → `"overpaid"`.
  - `list_invoices(s, *, order_id=None) -> list[Invoice]` — порядок по `issued_on`, `number`.
- `replace_payment_stages` (Task 1 оставил проверки долей):
  - этапы сопоставляются по `position` (индекс во входном списке); совпавшей строке меняются `name`, `share`,
    `due_date`, её `id` сохраняется;
  - лишние позиции удаляются, новые добавляются;
  - этапу с действующим счётом (не `cancelled`) нельзя сменить `share` и нельзя удалиться → `StageHasInvoice`;
  - у отменённых счетов удаляемого этапа `payment_stage_id = None`; это правка строки счёта, она тоже идёт в журнал.

- [ ] **Step 1: Падающие тесты** `tests/test_invoices.py`:
  - `test_stage_invoices_sum_to_gross_price`:
    - заказ `price_net=1000.00`, `vat_rate=0.20`; этапы 0.3333 / 0.3333 / 0.3334;
    - суммы счетов: `399.96`, `399.96`, `400.08`; НДС: `66.66`, `66.66`, `66.68`;
    - в сумме `1200.00` и `200.00`.
  - `test_manual_invoice_vat`: заказ с НДС 0.20, сумма 1200 → НДС `200.00`; заказ юрлица `usn` (ставка 0), сумма 500 →
    НДС `0.00`.
  - `test_invoice_numbers_per_entity`. Юрлицо A:
    - автономер `"1"`, затем `"2"`;
    - ручной `"15"`, затем автономер `"16"`;
    - ручной `"Д-7"`, затем автономер `"17"`;
    - повтор ручного `"15"` → `IntegrityError`.

    Юрлицо B: первый автономер `"1"`.
  - `test_invoice_lifecycle`:
    - `draft` → `issue` → `issued`;
    - повторный `issue` → `invoice_not_draft`;
    - `cancel` без оплат → `cancelled`; повторный `cancel` → `invalid_status_transition`;
    - после отмены счёт на тот же этап создаётся.
  - `test_stage_already_invoiced`: второй счёт на этап при живом первом → `stage_already_invoiced`.
  - `test_due_date_not_before_issue` → `invalid_due_date`.
  - `test_paid_and_state` (Review Focus 5). Выставлен счёт на 1200; операции разносятся через `allocate_operation`:
    - приход 500 → `"partial"`;
    - приход 700 → `"paid"`;
    - расход 100 по `client_receipt` с этим счётом (возврат клиенту) → `"partial"`, оплачено 1100;
    - приход 300 → `"overpaid"`.
  - `test_cancel_refused_with_payments` → `invoice_has_payments`.

  В `tests/test_services_orders.py`:
  - `test_payment_stages_edit_in_place`:
    - та же раскладка с новыми названиями → `id` этапов прежние;
    - у этапа с выставленным счётом смена доли → `StageHasInvoice`, удаление этапа → `StageHasInvoice`;
    - после отмены счёта этап удаляется, у счёта `payment_stage_id is None`.
  - Существующий `test_payment_stages_sum` остаётся зелёным.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_invoices.py tests/test_services_orders.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по Interfaces.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/services/invoices.py src/bulat/services/orders.py src/bulat/errors.py tests/test_invoices.py tests/test_services_orders.py`;
  `feat(money): свой список счетов клиентам — номера, этапы до копейки, оплачено по разнесению; этапы правятся на месте`.

---

### Task 6: Правила разнесения и отчёт прогона

**Files:**
- Create: `src/bulat/matching.py`, `src/bulat/services/allocation.py`, `tests/test_matching.py`, `tests/test_allocation.py`
- Modify: `src/bulat/errors.py` — `InvalidRule` (`"invalid_rule"`, код при вызове).

**Interfaces:**
- Consumes: `import_statement`, `allocate_operation`, `AllocationInput` (задача 4); `invoice_paid` (задача 5).
- Produces в `matching.py` (без БД):
  - `OpFacts(direction, amount, counterparty_tax_id, counterparty_account, purpose)`.
  - `OpenInvoice(id, order_id, number, counterparty_tax_id, outstanding)`.
  - `UserRule(id, direction, counterparty_tax_id, purpose_contains, category, order_id)`.
  - `Match(rule: str, category, order_id=None, invoice_id=None)`.
  - `invoice_number_found(purpose: str, number: str) -> bool`.
  - `match_operation(op: OpFacts, *, own_tax_ids: frozenset[str], own_accounts: frozenset[str], invoices: list[OpenInvoice], rules: list[UserRule]) -> Match | None`.
- Порядок `match_operation`, первое совпадение побеждает:
  1. **`"own_transfer"`** → `transfer`. ИНН контрагента среди своих юрлиц или его счёт среди своих банковских счетов.
     Направление любое.
  2. **`"invoice_number"`** → `client_receipt` с заказом и счётом. Условия:
     - приход;
     - кандидаты — открытые счета с тем же ИНН клиента, у которых `invoice_number_found(purpose, number)`;
     - кандидат ровно один, и сумма операции ≤ его остатка.
  3. **`"invoice_amount"`** → то же. Приход; ровно один открытый счёт с тем же ИНН клиента и остатком, равным сумме
     операции.
  4. **`f"user:{id}"`** — первое правило пользователя по порядку списка, у которого совпали все заданные условия:
     - направление;
     - ИНН;
     - `purpose_contains` — без учёта регистра (`casefold`).

     Даёт `category` и `order_id` правила.
- `invoice_number_found` — номер стоит сразу за пометкой счёта и отделён от соседних знаков. Шаблон без учёта регистра:

  ```python
  _W = "0-9A-Za-zА-Яа-яЁё"
  rf"(?<![{_W}])(?:сч[её]т[а-яё]*|сч\.?|№|N)\s*(?:№|N)?\s*{re.escape(number)}(?![{_W}/\-])(?![.,]\d)"
  ```
- Produces в `services/allocation.py`:
  - `RULES_ACTOR = Actor("system", "money-rules")`.
  - `AllocationReport(total: int, by_rules: int, by_agent: int, manual: int, queue: int)` с методом
    `shares() -> dict[str, Decimal]` — доли по `total`; при `total == 0` все доли 0.
  - `create_rule(s, actor, *, name, category, counterparty_tax_id=None, purpose_contains=None, direction=None, order_id=None, position=None) -> AllocationRule`
    — действие `"allocation_rule.create"`; `position=None` → последнее + 1. Ошибки:
    - нет ни ИНН, ни подстроки → `InvalidRule(code="rule_without_condition")`;
    - заказ у статьи вне `ORDER_CATEGORIES` → `InvalidRule(code="order_not_allowed_for_category")`;
    - заказа нет → `NotFound`.
  - `deactivate_rule(s, actor, rule_id) -> AllocationRule` — действие `"allocation_rule.deactivate"`.
  - `list_rules(s) -> list[AllocationRule]` — по `position`.
  - `run_rules(s, operation_ids: list[UUID] | None = None) -> AllocationReport`:
    - берёт неразнесённые операции — все или из списка — по порядку `day`, `created_at`, `id`;
    - контекст:
      - ИНН всех юрлиц;
      - номера банковских счетов;
      - счета `issued` с остатком > 0 (остаток = сумма − `invoice_paid`);
      - активные правила по `position`.
    - совпадение → `allocate_operation(s, RULES_ACTOR, op.id, [AllocationInput(op.amount, …)], method=RULE, rule=match.rule)`;
      остаток счёта в контексте сразу уменьшается на сумму операции;
    - отчёт: `total` — рассмотрено, `by_rules` — разнесено, `queue` — осталось; `by_agent` и `manual` равны 0.
  - `statement_report(s, statement_id) -> AllocationReport` — по текущему состоянию операций выписки. Метод операции —
    метод её строк (у одной операции он один); без строк — `queue`.
  - `import_and_allocate(s, actor, account_id, *, period_start, period_end, operations, source_doc=None) -> tuple[StatementResult, AllocationReport]`
    — `import_statement`, затем `run_rules` по созданным операциям, затем `statement_report` выписки.

- [ ] **Step 1: Падающие тесты.**

  `tests/test_matching.py`:
  - `test_own_transfer`: свой ИНН → `transfer`; свой номер счёта при чужом ИНН → `transfer`; расход тоже.
  - `test_invoice_number_boundaries` (Review Focus 4). Открытый счёт `"15"`, остаток 1000, операция 500.
    - Находят: «Оплата по счету № 15 от 01.10.2026», «оплата сч.15, НДС не облагается», «Счёт N15».
    - Не находят: «Оплата по счёту №150», «Оплата по счету № 1-15», «Оплата по договору от 15.10.2026»,
      «Сумма 15 000-00, счет 7», «INN 15».
  - `test_invoice_number_single_candidate_no_overpayment`:
    - счета 15 и 16; «Оплата по счетам № 15, № 16» → `None`;
    - один счёт 15 с остатком 1000, операция 1500 → `None`.
  - `test_invoice_amount_rule`:
    - номера нет, у ИНН один открытый счёт с остатком, равным сумме → `invoice_amount`;
    - два таких счёта → `None`; сумма не совпала → `None`; расход → `None`.
  - `test_user_rules`:
    - правило «ИНН X → rent» срабатывает; «`заработн` → salary» срабатывает на «ПЕРЕЧИСЛЕНИЕ ЗАРАБОТНОЙ ПЛАТЫ»;
    - правило с ИНН и подстрокой требует обоих условий;
    - фильтр направления работает;
    - из двух подходящих выигрывает первое.
  - `test_rule_precedence`: свой перевод бьёт номер счёта; номер счёта бьёт правило пользователя.

  `tests/test_allocation.py`:
  - `test_import_report_shares` (приёмка §7.8 п. 6, часть правил). Пять операций:
    - свой перевод;
    - оплата выставленного счёта по номеру;
    - оплата аренды по правилу ИНН;
    - две незнакомые.

    Отчёт: `total=5`, `by_rules=3`, `by_agent=0`, `manual=0`, `queue=2`; `shares()["queue"] == Decimal("0.4")`.
  - `test_rules_see_only_issued_invoices`: номер чернового счёта в назначении → операция в очереди.
  - `test_two_payments_one_invoice_in_one_run`: счёт 1000; две операции по 600 с его номером в одной выписке → первая
    разнесена, вторая в очереди (600 больше остатка 400).
  - `test_run_rules_after_new_rule`: операция в очереди; `create_rule` + `run_rules()` → разнесена;
    `statement_report` показывает `queue=0`, `by_rules=1`.
  - `test_rule_allocation_journal`: запись журнала с `actor == "system:money-rules"` и `reason == "rule:invoice_number"`.
  - `test_deactivated_rule_ignored`.
  - `test_create_rule_validation`: `rule_without_condition`; `order_not_allowed_for_category`.
  - `test_internal_transfer_both_sides` (Review Focus 2):
    - выписка ООО — расход 200 000 на ИНН ИП; выписка ИП — приход 200 000 от ИНН ООО;
    - снятие наличных: расход банка ООО с его же ИНН и приход кассы ООО с ИНН ООО;
    - все четыре операции разнесены по `own_transfer` в `transfer`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_matching.py tests/test_allocation.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по Interfaces.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/matching.py src/bulat/services/allocation.py src/bulat/errors.py tests/test_matching.py tests/test_allocation.py`;
  `feat(money): разнесение правилами — свой перевод, номер и сумма счёта, правила пользователя; отчёт прогона`.

---

### Task 7: Прибыль месяца, скользящее и база

**Files:**
- Create: `src/bulat/services/profit.py`, `tests/test_services_profit.py`
- Modify: `src/bulat/services/settings.py` — `set_started_on`

**Interfaces:**
- Consumes: `profit.py` (задача 2); модели (задача 3); `account_vat_payer`, `import_statement`, `allocate_operation`
  (задача 4); `import_and_allocate` (задача 6) — в тестах.
- Produces:
  - `services.settings.set_started_on(s, actor, started_on: date) -> ShopSettings` — действие `"shop.started_on"`.
  - `services.profit.money_lines(s, start: date, end: date) -> list[MoneyLine]` — по операциям с днём в
    [`start`; `end`]:
    - у разнесённой операции — строка на каждую строку разнесения, `vat` = НДС операции × сумма строки ÷ сумма
      операции, без округления;
    - у неразнесённой — одна строка с `category=None` и НДС операции;
    - `vat_payer` — `account_vat_payer`; `source` — вид счёта.
  - `services.profit.month_coverage(s, months: list[Period]) -> list[MonthCoverage]`:
    - счёт открыт в месяце, если `opened_on` пусто или ≤ конца месяца, а `closed_on` пусто или ≥ начала месяца;
    - нужный отрезок счёта — пересечение месяца с [`opened_on`; `closed_on`];
    - `bank` — есть хотя бы один открытый банковский счёт, и у каждого такого счёта `covers` (периоды его выписок,
      нужный отрезок);
    - `cash` — то же для счетов `cash`; если ни один `cash` не открыт, `cash` истинно.
  - `ProfitReport(as_of, method, month: ProfitFigure, rolling: ProfitFigure, base: Base | None, comparable_month: ProfitFigure | None, comparable_rolling: ProfitFigure | None)`.
  - `services.profit.profit_report(s, as_of: date) -> ProfitReport`:
    - строки — один вызов `money_lines(s, start, as_of)`, где `start` — раннее из начала первого месяца базы и начала
      `rolling_period(as_of)`;
    - `month` — `profit_for` за [1-е число месяца `as_of`; `as_of`];
    - `rolling` — `profit_for` за `rolling_period(as_of)`;
    - `base` — `None`, если `started_on` не задан; иначе `base_profit(lines, month_coverage(s, base_months(started_on)))`;
    - `comparable_*` — те же периоды с `sources=base.sources`, но только если `base.without_cash`; иначе `None`;
    - `method = PROFIT_METHOD`.

- [ ] **Step 1: Падающие тесты** `tests/test_services_profit.py`. Старт — 2026-11-01, отчёт — 2026-11-20.
  - `test_month_and_rolling_periods`:
    - `report.month.period == Period(2026-11-01, 2026-11-20)`;
    - `report.rolling.period == Period(2026-08-21, 2026-11-20)`;
    - операция 11-21 в месяц не входит.
  - `test_base_needs_every_day_of_bank`:
    - выписки банка: май целиком; июнь двумя пакетами 1–15 и 16–30; июля нет; август–октябрь целиком;
    - `base.months` — май, июнь, август, сентябрь, октябрь; `base.missing == [июль]`.
  - `test_account_opened_mid_base`: второй банковский счёт с `opened_on=2026-09-15` и выписками 09-15…10-31 — база
    полная. Без его сентябрьской выписки сентябрь уходит в `missing`.
  - `test_no_base`:
    - без даты старта → `report.base is None`;
    - с датой старта, но без банковских счетов → `base.per_month is None`.
  - `test_without_cash_comparable` (Review Focus 3):
    - выписки кассы — май–сентябрь, октября нет; в ноябре приход кассы 1000 `client_receipt`;
    - `base.without_cash is True`;
    - `report.comparable_month.sources == {BANK}`;
    - `report.month.receipts - report.comparable_month.receipts == 1000`.
  - `test_internal_transfer_does_not_move_profit` (Review Focus 2): прибыль месяца до и после двух сторон перевода ООО →
    ИП и снятия наличных одинакова; `month.excluded[transfer] == 0`.
  - `test_reimport_keeps_profit` (Review Focus 1): повторная выгрузка той же ноябрьской выписки не меняет
    `report.month`.
  - `test_split_vat_share`: плательщик, расход 1200 с НДС 200, разнесён 600 `materials` + 600 `rent` →
    `write_offs[materials] == 500`, `write_offs[rent] == 500`.
  - `test_set_started_on_journaled`: в журнале есть `"shop.started_on"`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_services_profit.py -q` → FAIL.
- [ ] **Step 3: Реализовать** по Interfaces.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/services/profit.py src/bulat/services/settings.py tests/test_services_profit.py`;
  `feat(money): прибыль месяца против базы одним методом — скользящее за 3 месяца, покрытие выписками, без кассы`.

---

### Task 8: HTTP API денег

**Files:**
- Create: `src/bulat/api/routers/money.py`, `tests/test_api_money.py`
- Modify:
  - `src/bulat/api/schemas.py` — `AccountInput`, `OperationInput`, `StatementInput`, `AllocationInput`, `RuleInput`,
    `InvoiceInput`, `StartedOnInput`;
  - `src/bulat/api/app.py` — подключить роутер `money`;
  - `src/bulat/api/routers/settings.py` — `PUT /shop/started-on`.

**Interfaces:**
- Consumes: сервисы задач 4–7.
- Схемы:
  - денежные поля — `Field(gt=0)`, `vat_amount` — `Field(ge=0)`;
  - `InvoiceInput(payment_stage_id: UUID | None = None, amount: Decimal | None = None, issued_on: date | None = None, due_date=None, number=None)`;
    нужно ровно одно из `payment_stage_id` и `amount`, иначе 422 `{"error": "invoice_needs_stage_or_amount"}`;
  - `issued_on` по умолчанию — сегодня по поясу цеха.
- Produces — эндпоинты под `/api/v1`. Все изменяющие требуют `X-Bulat-Actor`.

| Метод и путь | Ответ |
|---|---|
| `POST /accounts` | 201, `entity(account)` |
| `GET /accounts` | список по `name` |
| `POST /accounts/{id}/statements` | 201, `{"statement": entity, "created": n, "duplicates": n, "report": REPORT}` через `import_and_allocate` |
| `GET /statements/{id}/report` | `REPORT` |
| `GET /operations?account_id=&from=&to=&status=allocated\|unallocated` | `[entity(op) + {"status", "allocations": [entity(line)…]}]` |
| `PUT /operations/{id}/allocation` | список строк, метод `manual` |
| `DELETE /operations/{id}/allocation` | 204 |
| `POST /allocation-rules`, `GET /allocation-rules`, `POST /allocation-rules/{id}/deactivate` | `entity(rule)` / список по `position` |
| `POST /allocation/run` | `REPORT` по всем неразнесённым, `"statement_id": null` |
| `POST /orders/{id}/invoices` | 201, `INVOICE` |
| `GET /invoices?order_id=` | `[INVOICE]` |
| `POST /invoices/{id}/issue`, `POST /invoices/{id}/cancel` | `INVOICE` |
| `PUT /shop/started-on` | `entity(shop)` |
| `GET /money/profit?as_of=` | `PROFIT`; `as_of` по умолчанию — сегодня по поясу цеха |

- Форматы ответов:
  - `REPORT = {"statement_id": str|null, "total", "by_rules", "by_agent", "manual", "queue", "shares": {"by_rules", "by_agent", "manual", "queue"}}` —
    доли строками `fixed(…, 4)`.
  - `INVOICE = entity(invoice) + {"paid": money, "outstanding": money, "payment_state": str}`.
  - `PROFIT = {"method", "as_of", "month": FIG, "rolling": FIG + {"per_month"}, "base": BASE|null, "comparable": null|{"month": FIG, "rolling": FIG + {"per_month"}}}`.
    Функция `profit_payload(report: ProfitReport) -> dict` живёт в `routers/money.py`; она же нужна тесту демо.
  - `FIG = {"start", "end", "sources": ["bank", "cash"], "receipts", "write_offs": {статья: money}, "operating_profit", "equipment", "excluded": {статья: money}, "unallocated": {"count", "in", "out"}, "vat_unknown"}`.
    - `sources` отсортированы.
    - `per_month = money(rolling.operating_profit / 3)`.
  - `BASE = {"months": ["2026-05", …], "missing": [...], "sources": [...], "without_cash": bool, "per_month": money|null}`.

- [ ] **Step 1: Падающие тесты** `tests/test_api_money.py`:
  - `test_statement_roundtrip`:
    - юрлицо и банковский счёт через API;
    - выписка из двух операций: свой перевод и незнакомая → 201, `created == 2`, в отчёте `by_rules == 1`,
      `queue == 1`, `shares["queue"] == "0.5000"`;
    - тот же POST ещё раз → `created == 0`, `duplicates == 2`;
    - `GET /operations?status=unallocated` → одна операция.
  - `test_conflict_is_409`: тот же `external_id` с другой суммой → 409,
    `{"error": "operation_conflict", "detail": {"external_id": …}}`.
  - `test_manual_allocation_via_api`:
    - `PUT …/allocation` → 200;
    - сумма строк не совпала → 422 `{"error": "allocation_sum_mismatch"}`;
    - `DELETE` → 204, статус операции `unallocated`.
  - `test_invoice_flow_via_api`:
    - заказ с этапами; `POST /orders/{id}/invoices {"payment_stage_id"}` → 201 с суммой этапа;
    - `issue`;
    - выписка с «Оплата по счету № 1» на ту же сумму → `by_rules == 1`;
    - `GET /invoices?order_id=` → `payment_state == "paid"`, `outstanding == "0.00"`.
  - `test_invoice_needs_stage_or_amount`: оба поля или ни одного → 422 `invoice_needs_stage_or_amount`.
  - `test_rules_api`: создать правило → `POST /allocation/run` разносит операцию; `deactivate` → `active` ложно.
  - `test_profit_endpoint`:
    - `PUT /shop/started-on {"started_on": "2026-11-01"}`; банковские выписки май–ноябрь;
    - `GET /money/profit?as_of=2026-11-20`:
      - `method == "operating_profit_v1"`;
      - `month.start == "2026-11-01"`, `month.end == "2026-11-20"`;
      - `rolling.start == "2026-08-21"`;
      - `base.months == ["2026-05", "2026-06", "2026-07", "2026-08", "2026-09", "2026-10"]`;
      - `base.per_month` — строка денег, `comparable is None`.
  - `test_money_writes_need_actor`: `POST /accounts` без заголовка → 400 `actor_required`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_api_money.py -q` → FAIL.
- [ ] **Step 3: Реализовать** роутер и схемы. Ошибки — через существующие обработчики `create_app`.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/api/routers/money.py src/bulat/api/routers/settings.py src/bulat/api/schemas.py src/bulat/api/app.py tests/test_api_money.py`;
  `feat(api): деньги — счета, выписки, разнесение, правила, счета клиентам, прибыль против базы`.

---

### Task 9: Деньги демо-цеха

**Files:**
- Modify: `src/bulat/demo/seed.py`, `src/bulat/cli.py`, `tests/test_demo_seed.py`, `README.md` (раздел «Деньги»)

**Interfaces:**
- Consumes: сервисы задач 4–7; `profit_payload` (задача 8).
- Produces:
  - `DemoSummary` получает два поля: `operations: int`, `invoices: int`;
  - строка CLI дописывается: `… time_entries=N operations=M invoices=K`.
- Содержимое: всё вымышленное, генератор тот же `random.Random(seed)`, актор `system:demo-seed`.
  - **Счета:**
    - «Расчётный счёт ООО» — `bank`, ООО;
    - «Расчётный счёт ИП» — `bank`, ИП;
    - «Касса ООО» — `cash`, ООО.

    Номера банковских счетов — «00» + 18 цифр генератора, БИК — «00» + 7 цифр.
  - **Старт** `started_on` — 1-е число месяца `today`. Месяцы — шесть базовых и текущий; в текущем только дни ≤ `today`.
  - **Выписки.** По каждому счёту одна выписка на месяц, период — весь месяц (текущий — по `today`). Порядок
    хронологический, через `import_and_allocate`. Все счета клиентам создаются и выставляются до первой выписки.
  - **Контрагенты денег** — вымышленные, ИНН через `_make_inn`, все с «00»:
    - «Казначейство Демо» — налоги на ФОТ;
    - «Арендодатель Демо»;
    - «Энергосбыт Демо»;
    - «Металлобаза Демо»;
    - «Станкоторг Демо»;
    - «Профиль-Сталь Демо»;
    - «Банк Демо» — зарплатный проект.
  - **Правила пользователя:**
    - по ИНН: Казначейство → `payroll_tax`, Арендодатель → `rent`, Энергосбыт → `utilities`, Металлобаза → `materials`,
      Станкоторг → `equipment`;
    - по ИНН каждого из 4 клиентов → `client_receipt`;
    - по подстроке: `заработн` → `salary`, `расходн` → `consumables`.
  - **Ежемесячные движения.** Числа месяца фиксированы. НДС у ООО — `q2(сумма × 20/120)`; у зарплаты, налогов и
    переводов — 0.
    - ООО:
      - 3 оплаты клиентов по 1 200 000–1 500 000 без номера счёта (5, 15, 25);
      - зарплата 900 000–1 000 000 на «Банк Демо» с назначением «Перечисление заработной платы» (10);
      - налоги на ФОТ 270 000–300 000 (28);
      - аренда 240 000 (3);
      - коммуналка 90 000–130 000 (20);
      - материалы «Металлобазе» 1 300 000–1 600 000 (12);
      - перевод ИП 200 000 (14);
      - снятие наличных 60 000 на свой ИНН (6).
    - ИП: оплата клиента 600 000–800 000 без НДС (18); приход перевода от ООО (14).
    - Касса ООО: приход снятия с ИНН ООО (6); две покупки «расходники» по 15 000–30 000 с НДС (7, 21).
    - Оборудование «Станкоторгу» 450 000 — один раз, в третьем месяце базы.
  - **Текущий месяц, сверх обычного** (оба — по счёту ООО):
    - платёж «Профиль-Стали» (на `today − 1`, без правила) → очередь;
    - приход от незнакомого ИНН с назначением «Оплата по договору» (на `today`) → очередь.
  - **Счета клиентам:**
    - у заказов не в черновике счёт на аванс — `create_stage_invoice` на день `start`, затем `issue`;
    - у закрытых ещё счёт на расчёт — на день `end`;
    - оплаты — на счёт юрлица заказа, от ИНН клиента заказа, на полную сумму счёта, с назначением
      «Оплата по счету № {номер} от {ДД.ММ.ГГГГ}»:
      - закрытые заказы — оба счёта, на `start + 2` и `end + 1`;
      - активные — аванс у трёх из четырёх, на `start + 2`;
      - дата оплаты не позже `today`.

- [ ] **Step 1: Падающие тесты** `tests/test_demo_seed.py`:
  - `test_seed_money_is_sane`. Вызов `report = profit_report(session, TODAY)`:
    - **счета и старт:**
      - счетов 3; номера и БИК банковских начинаются с «00»;
      - `started_on == date(2026, 11, 1)`;
    - **база:**
      - `len(report.base.months) == 6`, `report.base.missing == []`;
      - `report.base.without_cash is False`, `report.base.per_month > 0`;
      - `report.month.period == Period(date(2026, 11, 1), TODAY)`;
      - сумма `excluded[transfer]` по `report.base.figures` равна 0;
      - оборудование > 0 ровно в одном месяце базы;
      - `vat_unknown == 0` у месяца и у каждого месяца базы;
    - **отчёт прогона** последней выписки ООО: `by_rules ≥ 1`, `queue ≥ 1`, `by_agent == 0`, `manual == 0`;
    - **счета клиентам:**
      - все счета закрытых заказов — `"paid"`;
      - хотя бы один аванс активного заказа — `"unpaid"`;
    - **операции:**
      - все дни операций ≤ `TODAY`;
      - все непустые ИНН контрагентов начинаются с «00».
  - `test_seed_is_deterministic`: к снимку прогнозов добавить `profit_payload(profit_report(session, TODAY))`; оба
    снимка совпадают.
  - `test_cli_seed`: вывод содержит `operations=` и `invoices=`.
- [ ] **Step 2: Прогнать.** `uv run --offline pytest tests/test_demo_seed.py -q` → FAIL.
- [ ] **Step 3: Реализовать** засев.
  - В `README.md` раздел «Деньги», 5–8 строк:
    - что входит в прибыль и что нет;
    - переводы между своими счетами;
    - НДС по режиму юрлица;
    - база и скользящее;
    - доли отчёта прогона.
  - Числа в README — только те, что видны в тестах.
- [ ] **Step 4: Прогнать.** `uv run --offline pytest -q` → всё зелёное.
- [ ] **Step 5: Коммит (контроллер).** `src/bulat/demo/seed.py src/bulat/cli.py tests/test_demo_seed.py README.md`;
  `feat(demo): деньги демо-цеха — полгода выписок, касса, переводы, счета клиентам, очередь`.

---

## Проверка плана целиком

- [ ] `uv run --offline pytest -q` из корня → всё зелёное; хвост вывода — в отчёт.
- [ ] `uv run --offline bulat sbom` совпадает с `docs/sbom.md`.
- [ ] Приёмка §7.8 на демо (`bulat demo seed --today 2026-11-20` на чистой базе, затем API):
  - **п. 1** — `GET /money/profit`. Одна функция `profit_for` считает и месяцы базы, и текущий месяц; в ответе
    `method` и периоды.
  - **п. 6, часть правил** — `GET /statements/{id}/report` даёт доли правил, агента (0) и очереди. Порог задаётся после
    первого замера на выписке «Клиент-банк» в плане 8.
  - **п. 9** — переводы между своими юрлицами в `excluded.transfer`, касса входит в прибыль.
- [ ] `git status` чистый; `git log --oneline` — 9 коммитов задач этого плана.
- [ ] `BACKLOG.md`:
  - план 2 — «готов»;
  - строка долга «План 2 (деньги)» закрыта, кроме upsert строк сметы — решение «оставить» с причиной из «Решений плана»;
  - следующий — план 3.
