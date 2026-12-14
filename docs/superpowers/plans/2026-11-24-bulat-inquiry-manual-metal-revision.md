# План 16. Ручная сумма металла заявки и сверка версии при правке

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** закрыть два главных пункта «Долга плана 15»: заявка по тоннажу без ведомости деталей при металле цеха
получает ручную сумму металла (спека §5.4), а правка заявки со старой карточки больше не затирает чужую.

**Architecture:** у заявки появляются два поля — счётчик `revision` и `metal_manual_amount`. Счётчик растёт при каждой
записи в черновик; `PUT /inquiries/{id}` и `PUT /inquiries/{id}/metal` присылают прочитанный `revision` и получают
409 при расхождении. Ручная сумма хранится в заявке, задаётся через `PUT .../metal`, в расчёт входит строкой металла
с происхождением «вручную»; пока её нет, строка — пробел, заявка неполная.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy, Alembic (миграция 0013); web — React 19, vitest.

**Spec:** `docs/superpowers/specs/2026-11-23-bulat-estimate-design.md` (§5.1, §5.4, §5.5).

## Global Constraints

- Клиент не считает деньги; пробел не показывается числом (решения контроллера плана 15).
- Данные только вымышленные, демо-ИНН начинаются с 00; имён, сумм и порогов реальных цехов в коде и тестах нет.
- Clean-room; без GPL/AGPL; новых зависимостей план не вводит.
- Тексты экрана — только через `web/src/i18n/ru.ts`; заслон `tests/test_web_quote_keys.py` должен остаться зелёным.
- Заслон фикстур `tests/test_web_fixtures.py` остаётся проверкой формы.
- Отпечаток существующих заявок без ручной суммы не меняется: ключ `manual_amount` входит в отпечаток, только когда
  значение задано.
- Проверки из корня: `uv run --offline pytest -q`, `npm --prefix web test -- --maxWorkers=2`,
  `npm --prefix web run typecheck`, `npm --prefix web run build`,
  `pwsh -NoProfile -File <desops>/scripts/lint-design.ps1 -Path web/src`.
- Делегаты не коммитят и не пушат; шаг «Commit» выполняет контроллер.

## Правила поведения (решения плана)

**Версия.**
1. `inquiries.revision` — целое, с 1. Растёт на 1 при записи, которая изменила строку заявки: правка `PUT`,
   `PUT .../metal`, замена ведомости деталей. Повтор без изменений версию не меняет (запись журнала о повторе
   остаётся как есть).
2. `PUT /inquiries/{id}` и `PUT /inquiries/{id}/metal` требуют поле `revision`. Не совпало с сохранённым — ошибка
   `inquiry_stale`, HTTP 409, `detail = {"revision": <текущая>}`; ничего не записано. Сверка идёт под блокировкой
   строки (`for_update=True`), раньше разбора содержимого на деньги, но позже проверки «заявка — черновик».
3. Замена ведомости деталей версию не сверяет (это загрузка файла, а не правка с карточки), но увеличивает.
4. Действия проверки (`submit`, `confirm`, `return`, `reopen`, `order`, `close`) версию не сверяют и не меняют:
   подтверждение уже привязано к отпечатку.
5. `revision` виден в `inquiry` состояния и списка (через `inquiry_payload`). В отпечаток и снимок не входит.
6. Агент: полезные нагрузки `inquiry.update` и `inquiry.metal.set` несут `revision`; предложение, устаревшее к моменту
   исполнения, падает той же ошибкой.

**Ручная сумма металла.**
1. `inquiries.metal_manual_amount` — `Numeric(14, 2)`, `NULL` или ≥ 0. Задаётся полем `manual_amount` в
   `PUT .../metal` (строка-десятичное или `null`).
2. Сумму можно задать, только когда режим — «металл цеха» и ведомости деталей у заявки нет. Иначе
   `inquiry_invalid`: поле `manual_amount`, причина `parts_present` (ведомость есть) или `customer_metal` (режим
   заказчика). Отрицательная или с тремя знаками после запятой — причины, которые уже даёт общий разбор денег.
3. Замена ведомости деталей обнуляет сумму (`NULL`). Переключение режима на «металл заказчика» тем же запросом
   обязано прислать `manual_amount: null`.
4. Расчёт: режим «металл цеха», ведомости нет, в заявке есть хотя бы одна позиция по тоннажу → строка металла
   `metal_manual`, происхождение `manual`, без наценки на металл. Сумма задана — строка равна ей; не задана —
   `missing = "no_manual_metal"`, заявка неполная (отправить на проверку и создать заказ нельзя — это уже делает
   существующая проверка полноты). Позиций по тоннажу нет или режим заказчика — строки нет, сумма в расчёт не идёт.
5. Отпечаток: при `has_parts == False` и заданной сумме в блок металла добавляется `"manual_amount"` каноническим
   десятичным.
6. Состояние: `metal.manual_amount` — строка с двумя знаками или `null`.
7. Экран: в блоке металла при `parts == 0` и режиме цеха — поле «Металл суммой» с пометкой «вручную» и кнопкой
   сохранения; пустое поле сохраняет `null`. Подписи «без металла по тоннажу» и «цена без металла позиций по
   тоннажу» с экрана уходят вместе с ключами: их место занимает пробел строки `metal_manual`.

## Review Focus

1. Две вкладки: правка шапки в одной, позиции в другой — вторая получает 409, чужая правка цела.
2. Агентское предложение `inquiry.update`, одобренное после чужой правки, не затирает её.
3. Существующая подтверждённая заявка без ведомости после миграции не получает «справочники изменились».
4. Сумма задана, затем загружена ведомость — сумма не входит в цену дважды и не остаётся «спящей».
5. Сумма `0` — законное значение (не пробел); пустое поле — пробел, а не ноль.

---

### Task 1: Версия заявки на сервере

**Files:**
- Create: `migrations/versions/0013_inquiry_revision_manual_metal.py`
- Modify: `src/bulat/db/models.py` (класс `Inquiry`), `src/bulat/errors.py`, `src/bulat/api/schemas.py`,
  `src/bulat/services/inquiries.py`, `src/bulat/services/inquiry_metal.py`, `src/bulat/autonomy/executors.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/demo/inquiries.py`, `src/bulat/api/routers/inquiries.py`,
  `src/bulat/api/routers/inquiry_metal.py`
- Test: `tests/test_inquiries.py`, `tests/test_inquiry_metal.py`, `tests/test_inquiry_agent.py`,
  `tests/test_inquiry_models.py`, `tests/test_migrations.py`, `tests/test_mcp.py`, `tests/test_registry.py`,
  `tests/test_journal_completeness.py`, `tests/test_never.py`, `tests/test_inquiry_review.py`,
  `tests/test_inquiry_order.py`, `tests/test_demo_inquiries.py`, `tests/test_inquiry_acceptance.py`,
  `tests/test_inquiry_metal_acceptance.py`

**Interfaces:**
- Produces: столбцы `Inquiry.revision: Mapped[int]` (`server_default="1"`, `CHECK revision >= 1`) и
  `Inquiry.metal_manual_amount: Mapped[Decimal | None]` (`CHECK metal_manual_amount >= 0`); миграция 0013 добавляет
  оба (второй пока никем не читается — им займётся задача 2).
- Produces: `class InquiryStale(BulatError)`: `code = "inquiry_stale"`, `http_status = 409`, `detail` с текущей
  версией.
- Produces: `InquiryUpdate.revision: int` и `InquiryMetalInput.revision: int` (обязательные, ≥ 1).
- Produces: `set_inquiry_metal(s, actor, inquiry_id, *, mode, variant, revision)`.

- [ ] **Step 1: красные тесты.** В `tests/test_inquiries.py`:
  - `test_put_with_current_revision_bumps_it`: новая заявка имеет `revision == 1`; `PUT` с `revision: 1`,
    меняющий `title`, возвращает `revision == 2`.
  - `test_put_with_stale_revision_is_rejected`: после первой правки второй `PUT` с `revision: 1` → 409,
    `code == "inquiry_stale"`, `detail == {"revision": 2}`; `title` в базе — от первой правки.
  - `test_put_without_revision_is_invalid`: тело без `revision` → ошибка в общем формате `inquiry_invalid`.
  - `test_unchanged_put_keeps_revision`: повтор того же тела с актуальной версией оставляет её прежней.
  В `tests/test_inquiry_metal.py`: `test_metal_put_checks_and_bumps_revision` (смена режима: 1 → 2; повтор со
  старой версией → 409) и `test_parts_import_bumps_revision` (импорт без поля версии увеличивает её).
  В `tests/test_inquiry_agent.py`: `test_stale_update_proposal_fails_on_execution` — предложение `inquiry.update`
  с `revision: 1`, затем человеческая правка, затем исполнение предложения → `inquiry_stale`, чужая правка цела.
  В `tests/test_migrations.py` — 0013 в цепочке, оба столбца есть, `revision == 1` у строки, созданной до миграции.
- [ ] **Step 2:** `uv run --offline pytest -q tests/test_inquiries.py tests/test_inquiry_metal.py tests/test_inquiry_agent.py tests/test_migrations.py` → новые тесты красные.
- [ ] **Step 3: реализация.** Сверка — в `update_inquiry` и `check_inquiry_update` сразу после
  `editable_inquiry_parts(...)`, в `set_inquiry_metal` сразу после `require_inquiry(...)`. Увеличение версии — там же,
  где сейчас ставится `last_edited_by`, и только если строка действительно изменилась (`s.is_modified(inquiry,
  include_collections=False)` до `journal_unchanged_inquiry`); в `replace_inquiry_parts` — при изменившемся отпечатке
  ведомости. Демо-посев передаёт актуальную версию.
- [ ] **Step 4:** остальные тесты из блока Test поправить под обязательное поле `revision`; прогон тех же файлов
  зелёный, затем `uv run --offline pytest -q` зелёный.
- [ ] **Step 5: Commit** — `feat(inquiry): версия заявки и отказ устаревшей правке (план 16, задача 1)`.

### Task 2: Ручная сумма металла на сервере

**Files:**
- Modify: `src/bulat/quoting/model.py` (`MetalInput`), `src/bulat/quoting/calc.py` (`_metal_lines`),
  `src/bulat/quoting/fingerprint.py` (`_metal_payload`), `src/bulat/services/inquiry_metal.py`
  (`set_inquiry_metal`, `replace_inquiry_parts`, `MetalContext.quote_input`, `MetalContext.state`),
  `src/bulat/api/schemas.py` (`InquiryMetalInput`), `src/bulat/autonomy/executors.py`,
  `src/bulat/autonomy/registry.py`, `src/bulat/demo/inquiries.py`
- Test: `tests/test_quoting_calc.py`, `tests/test_quoting_fingerprint.py`, `tests/test_quoting_model.py`,
  `tests/test_inquiry_metal.py`, `tests/test_inquiry_review.py`, `tests/test_inquiry_order.py`,
  `tests/test_inquiry_agent.py`, `tests/test_demo_inquiries.py`, `tests/test_inquiry_acceptance.py`,
  `tests/test_inquiry_metal_acceptance.py`, `tests/test_inquiries.py`, `tests/test_mcp.py`, `tests/test_registry.py`

**Interfaces:**
- Consumes: столбец `Inquiry.metal_manual_amount`, `set_inquiry_metal(..., revision)` из задачи 1.
- Produces: `MetalInput.manual_amount: Decimal | None = None`;
  `set_inquiry_metal(s, actor, inquiry_id, *, mode, variant, revision, manual_amount: Decimal | None)`;
  `InquiryMetalInput.manual_amount: QuoteDecimal | None = None`; строка расчёта с меткой `"metal_manual"`,
  причина пробела `"no_manual_metal"`; ключ состояния `metal.manual_amount`.

- [ ] **Step 1: красные тесты.**
  `tests/test_quoting_calc.py`:
  - `test_manual_metal_line_for_tonnage_without_parts`: режим цеха, `has_parts=False`, позиция по тоннажу,
    `manual_amount=Decimal("1000.00")`, наценка `0.2000` → в `quote.metal` одна строка `label == "metal_manual"`,
    `origin == Origin.MANUAL`, `amount_min == amount_max == Decimal("1000.00")`, `missing is None`, `complete`.
  - `test_missing_manual_metal_makes_quote_incomplete`: то же без суммы → `missing == "no_manual_metal"`,
    `quote.complete is False`.
  - `test_zero_manual_metal_is_a_value`: `manual_amount=Decimal("0")` → `missing is None`, `complete`.
  - `test_no_manual_line_for_customer_metal_or_operations_only`: режим заказчика либо только позиции по операциям →
    строки `metal_manual` нет, заявка полная.
  `tests/test_quoting_fingerprint.py`: без суммы отпечаток равен отпечатку до правки (закрепить литералом из
  существующего теста без ведомости); с суммой — другой; `1000` и `1000.00` дают один отпечаток.
  `tests/test_inquiry_metal.py`: сумма принимается при режиме цеха без ведомости и видна в `metal.manual_amount`
  как `"1000.00"`; `parts_present` и `customer_metal` — `inquiry_invalid` с полем `manual_amount`; импорт ведомости
  обнуляет сумму, и строки `metal_manual` в расчёте нет; `null` снимает сумму.
  `tests/test_inquiry_review.py`: заявку по тоннажу без ведомости и без суммы нельзя отправить на проверку
  (`inquiry_incomplete`); с суммой — можно, и сумма входит в `total_min` снимка.
- [ ] **Step 2:** `uv run --offline pytest -q tests/test_quoting_calc.py tests/test_quoting_fingerprint.py tests/test_inquiry_metal.py tests/test_inquiry_review.py` → новые красные.
- [ ] **Step 3: реализация** по разделу «Ручная сумма металла». Демо-посев: черновикам по тоннажу без ведомости с
  металлом цеха задать вымышленную сумму, чтобы состояния демо остались прежними.
- [ ] **Step 4:** те же файлы зелёные, затем `uv run --offline pytest -q` зелёный.
- [ ] **Step 5: Commit** — `feat(inquiry): ручная сумма металла заявки без ведомости (план 16, задача 2)`.

### Task 3: Версия на экране

**Files:**
- Modify: `web/src/inquiries/types.ts`, `web/src/inquiries/save.ts`, `web/src/inquiries/metal-block.tsx`,
  `web/src/inquiries/inquiry-card.tsx`, `web/src/i18n/ru.ts`, `web/src/test/fixtures/inquiries.json`,
  `web/src/test/fixtures/inquiry-operations.json`, `web/src/test/fixtures/inquiry-tonnage.json`
- Test: `web/src/inquiries/save.test.ts`, `web/src/inquiries/metal-block.test.tsx`,
  `web/src/inquiries/inquiry-card.test.tsx`, `web/src/inquiries/inquiries-page.test.tsx`,
  `web/src/inquiries/positions-block.test.tsx`, `web/src/inquiries/tonnage-form.test.tsx`,
  `web/src/inquiries/operations-form.test.tsx`, `tests/test_web_fixtures.py`

**Interfaces:**
- Consumes: `inquiry.revision` в состоянии, ошибка `inquiry_stale` (409).
- Produces: `InquiryUpdateBody.revision: number`; `updateBody(card, change)` берёт `card.inquiry.revision`;
  `PUT .../metal` из блока металла шлёт `revision`; ключи `inquiry.stale.text` («Заявку изменили в другом окне.
  Правка не сохранена.») и `inquiry.stale.reload` («Обновить карточку»).

- [ ] **Step 1: красные тесты.** `save.test.ts`: `updateBody` кладёт `revision` из карточки. `inquiry-card.test.tsx`:
  ответ 409 `inquiry_stale` на сохранение из диалога показывает текст `inquiry.stale.text` и кнопку
  `inquiry.stale.reload`; нажатие перечитывает карточку (второй `GET`), диалог закрыт, введённое не отправлено
  повторно. `metal-block.test.tsx`: тело `PUT .../metal` содержит `revision`; 409 показывает тот же текст.
- [ ] **Step 2:** `npm --prefix web test -- --maxWorkers=2 src/inquiries` → новые красные.
- [ ] **Step 3: реализация.** Обработка `inquiry_stale` — в одном месте (`save.ts`), формы её не дублируют. Фикстуры
  получают `revision`.
- [ ] **Step 4:** `npm --prefix web test -- --maxWorkers=2`, `npm --prefix web run typecheck`,
  `uv run --offline pytest -q tests/test_web_fixtures.py tests/test_web_quote_keys.py` зелёные.
- [ ] **Step 5: Commit** — `feat(web): версия заявки в правке и сообщение об устаревшей карточке (план 16, задача 3)`.

### Task 4: Ручная сумма металла на экране и документы

**Files:**
- Modify: `web/src/inquiries/metal-block.tsx`, `web/src/inquiries/price-panel.tsx`, `web/src/inquiries/types.ts`,
  `web/src/inquiries/inquiry-card.tsx`, `web/src/i18n/ru.ts`, `web/src/test/fixtures/inquiry-tonnage.json`,
  `web/src/test/fixtures/inquiry-operations.json`, `README.md`, `BACKLOG.md`
- Test: `web/src/inquiries/metal-block.test.tsx`, `web/src/inquiries/price-panel.test.tsx`,
  `web/src/inquiries/inquiry-card.test.tsx`, `tests/test_web_quote_keys.py`, `tests/test_web_fixtures.py`

**Interfaces:**
- Consumes: `metal.manual_amount`, строка `metal_manual`, причина `no_manual_metal`, `revision` из задачи 3.
- Produces: ключи `inquiry.line.metal_manual` («Металл суммой»), `inquiry.missing.no_manual_metal` («Сумма металла
  не задана»), `inquiry.metal.manual.label` («Металл суммой, ₽»), `inquiry.metal.manual.hint` («Ведомости деталей
  нет — металл вводится вручную»), `inquiry.metal.manual.save` («Сохранить сумму»); ключи
  `inquiry.card.price.metal_without_tonnage` и `inquiry.card.price.total_without_tonnage_metal` удалены вместе с
  кодом, который их показывал.

- [ ] **Step 1: красные тесты.** `metal-block.test.tsx`: при `parts: 0` и режиме цеха поле суммы видно, значение
  из `metal.manual_amount`; сохранение `1000,50` шлёт `manual_amount: "1000.50"` с текущими `mode`, `variant`,
  `revision`; пустое поле шлёт `null`; при ведомости или режиме заказчика поля нет; переключение на режим заказчика
  шлёт `manual_amount: null`; для статуса не «черновик» поле только читается. `price-panel.test.tsx`: строка
  `metal_manual` с пометкой «вручную» и суммой; с `missing: "no_manual_metal"` — текст причины, а не число, и
  большая цена не показана; текста «без металла» на экране нет.
- [ ] **Step 2:** `npm --prefix web test -- --maxWorkers=2 src/inquiries` → новые красные.
- [ ] **Step 3: реализация.** Ввод суммы разбирается тем же помощником, что остальные денежные поля заявки
  (`web/src/inquiries/format.ts`); клиент сумму не складывает и не округляет.
- [ ] **Step 4:** все пять проверок из Global Constraints зелёные.
- [ ] **Step 5: документы.** `README.md` — строка плана 16 в таблице планов; `BACKLOG.md` — из «Долга плана 15»
  убрать два закрытых пункта, завести «Долг плана 16», если остался.
- [ ] **Step 6: Commit** — `feat(web): металл суммой в карточке заявки (план 16, задача 4)`.

## Приёмка

Стенд, три пользователя (диспетчер, технолог, владелец): заявка по тоннажу без ведомости при металле цеха неполная
до ввода суммы; после ввода цена на экране равна цене из API; две вкладки с одной заявкой — вторая правка получает
сообщение об устаревшей карточке и после обновления видит чужую правку. Итог — `docs/superpowers/reviews/plan16/acceptance.md`.
