# Ревью задачи 8 (сервисы настроек и заказов), раунд 0

База `852fca3`, голова — рабочее дерево (не закоммичено, по правилу лаборатории). Читал diff целиком, плюс `models.py` (типы `status`, unique-ограничения) и `journal.py`/`errors.py` (конструктор `BulatError(code=…)`) — по именованным рискам ниже.

## Spec Compliance

- ✅ `errors.py`: все 6 классов с кодами из брифа; `InvalidPlan`/`InvalidState` принимают `code=` через `BulatError.__init__` (`src/bulat/errors.py:7-12`), дефолты `invalid_plan`/`invalid_state` не противоречат брифу.
- ✅ `services/settings.py`: все 11 функций брифа с нужными `action` (`shop.update`, `holiday.add`, `coefficients.add`, `legal_entity.create`, `counterparty.create`, `section.create`, `piece_rate.add`, `worker.create`, `pay_rate.add`); `get_shop` → `NotFound` (:290-294); ИНН/КПП идут через `get_package(get_shop(s).country)` (:349-350, :363-366, :383-386), российского кода в сервисе нет; `workdays_to_mask` (:411); `shop_calendar` (:448-450).
- ✅ `services/orders.py`: все 8 функций, `OrderSectionInput`/`PaymentStageInput` по сигнатуре; переходы только draft→active→closed (:158-160); ставка `None` → ставка участка (:191); конец раньше начала → `invalid_plan_dates` (:176-177); дубль участка → `duplicate_section` (:172-173); пустой список снимает этапы, иначе Σ долей ≠ 1 → `SharesMustSumToOne` (:232-233); `add_order_cost` закрытый заказ принимает (:245-251, проверки `_open_for_plan` нет).
- ✅ Общие правила: сигнатура `(s, actor, …)`, запись внутри `acting(...)`, `s.flush()`, коммита нет; несуществующий id → `NotFound`.
- ✅ `tests/factories.py`: все 7 имён брифа с заданными значениями; `make_legal_entity`/`make_counterparty` заводят цех сами (`_ensure_shop`, :489-491) — закрывает разбор `task-8-red1-findings.md`.
- ✅ Тесты: все 8 именованных тестов брифа присутствуют, имена совпадают.
- ✅ Нет лишнего: ни одной функции вне интерфейса брифа (`_required`, `_order`, `_open_for_plan`, `_tax_package`, `_ensure_shop` — приватные помощники).
- ⚠️ `complete_order_section` (orders.py:203-212) и `replace_payment_stages` (:229-242) на закрытом заказе бросают `OrderClosed`. Бриф и решения плана говорят «правки плана и сметы»; отметка участка — часть плана, этапы оплаты формально не план/смета. Из этого diff проверить намерение нельзя (спека/задачи 9–11, где закрытый заказ и поздние платежи, не в diff). Не находка; контроллеру сверить со спекой, нужен ли запрет на этапы оплаты закрытого заказа.
- ⚠️ Нет ТDD-свидетельства RED (отчёт: `uv` упал по правам кэша); итоговый прогон обёртки — 100 passed, судья PASS (по условиям пакета). Процесс, не код.

## Strengths

- Единый шаблон: проверка существования/статуса до `acting`, запись и `flush` внутри — журнал получает осмысленный `action`, а отказ не оставляет полузаписи.
- `replace_*`: удаление старых строк и `flush` до вставки новых — `UNIQUE (order_id, section_id)` (models.py:156) не ловит собственную замену.
- Валидация плана целиком (дубли, даты, существование участков) выполняется до первой записи (orders.py:170-177) — отказ атомарен.
- Σ долей считается в `Decimal` с начальным `Decimal(0)`, без float (:232).
- Обед хранится как `"HH:MM"` в JSONB без Python-объектов `time` (settings.py:317) — сериализуется журналом.
- Тест журнала привязан к `entity_id` и проверяет `action` (test_services_settings.py:670-671).

## Issues

### Critical
нет.

### Important
нет.

### Minor

1. `tests/test_services_orders.py:604-607` — `test_replace_sections_keeps_only_new_set` проверяет только возвращаемый список `result`, а он содержит новые строки при любой реализации; «остаётся только B» в БД не проверено (удали код стирания старых строк — тест останется зелёным, упадёт только на UNIQUE при пересечении наборов, но не при `[A,B]` → `[B]`). Чинить: добавить `assert [r.section_id for r in session.scalars(select(OrderSection)).all()] == [second.id]` (`OrderSection` уже импортирован и не используется — `test_services_orders.py:572`).
2. `tests/test_services_orders.py:627` — в `test_closed_order_is_frozen` результат `add_order_cost` не проверяется; «проходит» значит только «не бросило». Чинить: `assert cost.amount == D("10")` / запрос строки.
3. `src/bulat/services/orders.py:175` — переменная `section` присваивается и не используется; участок затем читается повторно в :185 (`s.get`). Чинить: `_required(s, Section, plan.section_id)` без присваивания в проверке, в цикле записи использовать словарь `{id: section}` из первой проверки.
4. `src/bulat/services/orders.py:91` — `section_id: object`. Чинить: `UUID` (модели используют `Mapped[UUID]`); то же для нетипизированных `legal_entity_id`, `counterparty_id`, `order_id`, `worker_id`, `section_id` в сигнатурах (orders.py:129-130, settings.py:421, 430, 439).
5. `src/bulat/services/settings.py:307-308` — `raise InvalidSettings()` внутри `except` без `from None`/`from exc`; цепочка исключений засоряет трейс. Чинить: `raise InvalidSettings() from None`.
6. `src/bulat/services/orders.py:84` — `CostLine, CostKind` вне алфавитного порядка (остальные импорты отсортированы); косметика, при подключении ruff/isort всплывёт.
7. `src/bulat/services/__init__.py:1-2` — docstring по-английски при русскоязычном проекте и пустая строка после него; косметика.

## Assessment

Реализация соответствует брифу: все функции, коды ошибок, `action` журнала, фабрики и 8 тестов на месте, лишнего нет. Журнал, статусы, замена наборов и порядок «проверка → acting → flush» сделаны корректно; рисков уровня Critical/Important не найдено. Замечания только Minor (слабая проверка БД в одном тесте, лишняя переменная, типы id, стиль). Два ⚠️ про закрытый заказ (`complete_order_section`, `replace_payment_stages`) — вопрос к спеке, не к коду. Повторный прогон `uv run --offline pytest -q` на неизменном дереве — см. строку «Проверка» в ответе.

VERDICT KEEP | spec ✅ | quality Approved
