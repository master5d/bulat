# Ревью задачи 8 плана 2 — HTTP API денег, раунд 0

База `5cb074c`, голова — рабочее дерево (не закоммичено по правилу лаборатории). Дифф — `review-task-8-r0.diff`, прочитан
целиком за один проход; файлы вне диффа открывались только под названные риски (ниже, «Проверки вне диффа»).

## Spec Compliance

- ✅ Spec compliant.
  - Файлы брифа — все с хунками: `src/bulat/api/routers/money.py` (новый), `tests/test_api_money.py` (новый),
    `src/bulat/api/schemas.py:159-214` (семь схем брифа), `src/bulat/api/app.py:60,66` (роутер `money`),
    `src/bulat/api/routers/settings.py:25-27` (`PUT /shop/started-on`).
  - Схемы: денежные поля `Field(gt=0)` (`schemas.py` `OperationInput.amount`, `AllocationInput.amount`,
    `InvoiceInput.amount`), `vat_amount` — `Field(ge=0)`; `InvoiceInput` — ровно поля брифа с `None` по умолчанию.
  - «Ровно одно из `payment_stage_id` и `amount`» → 422 `{"error": "invoice_needs_stage_or_amount"}` —
    `money.py:170-171`; `issued_on` по умолчанию — сегодня по поясу цеха, `money.py:37-38,173`.
  - Все 16 строк таблицы эндпоинтов на месте: `money.py:98-204` + `settings.py:25-27`. Статусы 201 у `POST /accounts`,
    `POST …/statements`, `POST /orders/{id}/invoices`; 204 у `DELETE …/allocation` (`money.py:142-145`).
  - Все изменяющие эндпоинты берут `actor: Actor = A` (`money.py:99,109,137,143,149,159,164,169,193,198`,
    `settings.py:26`); читающие — без актёра.
  - `POST …/statements` идёт через `import_and_allocate` (`money.py:111-113`), ответ — `statement/created/duplicates/report`.
  - `REPORT` — `money.py:41-48`: доли через `fixed(…, 4)`; `run` отдаёт `statement_id: null` (`money.py:165`).
  - `INVOICE` — `money.py:90-95` и `185-190`: `paid`, `outstanding`, `payment_state`.
  - `PROFIT/FIG/BASE` — `money.py:51-87`: `sources` отсортированы (`:54`, `:78`), `per_month = money(op / 3)` (`:68`),
    `profit_payload` живёт в `routers/money.py`, как требует бриф; `comparable.rolling` тоже с `per_month` (`:82`).
  - `GET /accounts` по `name` (`money.py:105`), правила по `position` (через `list_rules`, `services/allocation.py:84`).
  - `PUT …/allocation` — метод `AllocationMethod.MANUAL` (`money.py:139`).
  - Этап чужого заказа → `not_found` (`money.py:175-177`) — решение пакета исполнено.
  - Тесты: все восемь функций брифа с проверками брифа (`tests/test_api_money.py:37-192`); юрлицо — через
    `POST /legal-entities` (`:11-18`), как требует бриф.
  - Лишнего нет: новых зависимостей нет, вне ИЗМЕНИТЬ ничего не тронуто (по `## Files changed` пакета).
- ⚠️ Cannot verify from diff:
  - «После 409 не записано ничего, даже строка выписки» (Review Focus 1): тест проверяет только операции
    (`tests/test_api_money.py:70`); строку `MoneyStatement` API не показывает. Гарантия живёт в сервисе задачи 4/7 —
    контроллеру сверить, что её тест сервисного уровня есть (это вне задачи 8).
  - Полный прогон `259 passed` — по замеру обёртки раунда починки 1; сам исполнитель тесты не запускал (песочница,
    `PermissionError` на `%TEMP%` и uv-кэше) — см. Minor 4.

## Strengths

- Роутер тонкий: вся логика — в сервисах задач 4–7, роутер только собирает DTO и сериализует
  (`money.py:109-116`, `137-140`). Ошибки сервисов идут через `BulatError`-обработчик `create_app` без перехвата.
- `GET /operations` и `GET /invoices` не делают N+1: строки разнесения и «оплачено» берутся одним запросом на пачку
  (`money.py:131`, `187`).
- Проверка этапа чужого заказа (`money.py:175-177`) закрывает дыру, которую бриф не называл: без неё по `order_id` A
  можно было выставить счёт по этапу заказа B.
- `profit_payload` детерминирован: словари статей отсортированы по ключу (`money.py:56,59`), округление — только на
  выходе через `money()` (`serialize.py:30-31`), как требует глобальное ограничение.
- Тест (эталон контроллера) проверяет поведение, а не форму: незнакомая операция именно в очереди (`:57-58`),
  после 409 записанной осталась только прежняя операция при валидной первой в пакете (`:65-70`), метод `manual`
  у строк сплита (`:78-80`), отменённый счёт правило не видит (`:104-107`, `:118`), база считается числом
  `"100.00"` из майского прихода 600 / 6 (`:162-176`), актёр у пяти изменяющих (`:180-192`).
  Решение контроллера добавить проверки сверх списка брифа внутрь тех же восьми функций — оправдано: первый
  прогон показал, что слабый тест пропустил бы реальный сбой (платёж без ИНН не разносится, `matching.py:73-90`).

## Issues

### Critical (Must Fix)

Нет.

### Important (Should Fix)

Нет.

### Minor (Nice to Have)

1. `src/bulat/api/routers/money.py:185-190` — форма `INVOICE` собрана второй раз, параллельно `_invoice_payload`
   (`:90-95`). Если формат счёта поменяется (новое поле), одно место забудут. Чинить: `_invoice_payload(invoice, paid)`
   принимает уже посчитанное `paid`; одиночные эндпоинты зовут `invoice_paid(session, [id])[id]` перед вызовом,
   список — передаёт из пачки.
2. `src/bulat/api/routers/money.py:170-171` — единственный в роутерах `HTTPException` с телом-словарём; остальные
   машинные ошибки идут через `BulatError` (`errors.py`). Работает (обработчик `app.py:25-30` пропускает словарь с
   `error`), но два пути для одного вида ошибки. Чинить: `raise InvalidInvoice(code="invoice_needs_stage_or_amount")`
   — тот же 422 и тот же JSON, и импорт `HTTPException` уходит.
3. `tests/test_api_money.py` — фильтры `GET /operations?account_id=&from=&to=` (`money.py:126-130`) не проверены ни
   одним тестом; алиасы `from`/`to` — единственное место, где легко ошибиться в имени параметра. Добавить одну
   проверку диапазона дат (например, в `test_profit_endpoint`, где есть операции в разных месяцах).
4. `.superpowers/.../task-8-report.md` — RED-шаг брифа (Step 2) не выполнен, исполнитель тестов не запускал ни разу
   (песочница). Первый же прогон контроллера дал `1 failed`. Код от этого не хуже, но доказательство TDD в задаче —
   замер контроллера, а не исполнителя; на будущие пакеты — давать исполнителю рабочий `--basetemp` и uv-кэш.
5. `src/bulat/api/routers/money.py:56,59,60` — строки длиной 125–138 символов; при правке читать трудно. Разбить
   генераторы словарей на несколько строк.

### Проверки вне диффа (риск → что смотрел)

- Тело 422 от `HTTPException` станет `{"detail": …}`, а не `{"error": …}` → `app.py:25-30`: обработчик отдаёт
  словарь с `error` как есть. Риска нет.
- `money(report.base.per_month)` упадёт на `None` → `serialize.py:30-31`: `money(None) → None`. Риска нет.
- `allocations[row.id]` даст `KeyError` для операции без строк → `services/accounts.py:187-194`: ключ есть у каждого
  id. Риска нет.
- Приёмочный прогон ревьюера: `259 passed, 1 warning` — предупреждение `StarletteDeprecationWarning` (httpx в
  `starlette.testclient`) приходит из `tests/test_api.py::test_actor_required` при импорте `fastapi.testclient`, к задаче
  8 не относится; записать в BACKLOG отдельно.
- Номер правила при `position=None` → `services/allocation.py:63-65`: следующий после наибольшего. Риска нет.

## Assessment

**Task quality:** Approved

**Reasoning:** Все эндпоинты, схемы и форматы ответов брифа реализованы тонким слоем над сервисами задач 4–7, решения
пакета (актёр у всех изменяющих, этап чужого заказа → `not_found`) исполнены, тест проверяет поведение, включая
409 без записи и базу числом. Остались только Minor: дублирование формы `INVOICE`, `HTTPException` вместо `BulatError`
и непокрытые фильтры `GET /operations`.

VERDICT KEEP | spec ✅ | quality Approved
