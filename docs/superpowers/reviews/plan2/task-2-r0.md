# Ревью задачи 2 плана 2 «Чистый расчёт прибыли», раунд 0

Ревьюер: Claude (делегат контроллера). База `f892c1b`, HEAD — рабочее дерево (не закоммичено по правилу лаборатории).
Дифф: `review-task-2-r0.diff`; строки ниже — по рабочему дереву (`src/bulat/profit.py`, `src/bulat/domain.py`, `tests/test_profit.py`).

## Spec Compliance

- ✅ Spec compliant. Все три файла из брифа затронуты (`domain.py` M, `profit.py` A, `test_profit.py` A), лишнего нет.
  - `domain.py:60-110`: `AccountKind`, `MoneyDirection`, `MoneyCategory` (16 членов, имена = значения в верхнем регистре),
    `AllocationMethod`, `InvoiceStatus` — значения точно как в Interfaces; `COST_KIND_BY_CATEGORY` (4 статьи →
    одноимённые `CostKind`), `ORDER_CATEGORIES` = `client_receipt` ∪ ключи карты.
  - `profit.py:10-33`: `PROFIT_METHOD = "operating_profit_v1"`, `OPERATING` — ровно десять операционных статей из
    «Решений плана», `EXCLUDED` = `loan/owner/transfer/tax`, `ALL_SOURCES`.
  - `profit.py:37-83`: `Period` (frozen, `order=True`), `MoneyLine`, `ProfitFigure`, `MonthCoverage`, `Base` — поля и
    порядок совпадают с брифом.
  - `profit.py:94-100`: `month_of`, `base_months` (6 месяцев до месяца старта, от старого к новому; через год — проверено
    тестом на январь).
  - `profit.py:103-104` + `_shift_month` `profit.py:86-91`: `rolling_period` — минус 3 месяца с прижатием к последнему дню
    месяца, затем +1 день; 2026-05-31 → 2026-03-01 как в брифе.
  - `profit.py:107-117`: `covers` — заметание по отсортированным началам, стык соседних периодов покрывает, дыра → False,
    пустой список → False.
  - `profit.py:120-174`: `profit_for` — фильтр по дню и источнику, `net` по `vat_payer`/`vat`, неразнесённые считаются
    валовым `amount` отдельно по приходу и расходу, знаки по статьям как в брифе, `write_offs`/`excluded` с нулями по всем
    ключам (`profit.py:125-126`), `operating_profit = receipts − Σ write_offs`, `vat_unknown` только для
    `client_receipt`/`OPERATING`/`equipment`.
  - `profit.py:177-188`: `base_profit` — месяцы с `bank=True`, остальные в `missing`, `without_cash` только по вошедшим
    месяцам, `sources` по флагу, `per_month = None` при пустой базе. Округления нет (Global Constraints: «Расчёт прибыли до
    выхода не округляет»).
  - Девять тестов `tests/test_profit.py` соответствуют девяти тестам Step 1 с теми же данными и ожиданиями.
- ⚠️ Cannot verify from diff: что задача 7 будет собирать `MoneyLine` из ORM-строк с членами перечислений, а не с голыми
  строками (см. Minor №1) — это следующая задача; контроллеру проверить при её ревью.

## Strengths

- Чистый модуль без БД и без округления: расчёт тестируется за 0,02 с, граница с задачей 7 проведена ровно по брифу.
- `_shift_month` (`profit.py:86-91`) — одна вспомогательная функция обслуживает и `base_months`, и `rolling_period`;
  индекс месяца через `divmod` корректно переходит через год и прижимает 31-е к концу короткого месяца.
- `covers` (`profit.py:107-117`) — линейное заметание с курсором, корректно обрабатывает перекрытия и периоды, начинающиеся
  до `need.start` (третий кейс брифа).
- Нулевые ключи `write_offs`/`excluded` заводятся заранее (`profit.py:125-126`) — контракт «все ключи, включая нули»
  выполнен конструкцией, а не случайностью данных.
- Тесты проверяют реальное поведение на конкретных числах, без моков; возвраты (поставщика и клиенту) и `transfer`
  с отрицательным знаком покрыты (`tests/test_profit.py:49-70`).

## Issues

### Critical (Must Fix)

Нет.

### Important (Should Fix)

Нет.

### Minor (Nice to Have)

1. `src/bulat/profit.py:137,141,147,149,153,157` — сравнения через `is` (`line.direction is MoneyDirection.IN`,
   `line.category is MoneyCategory.CLIENT_RECEIPT` / `EQUIPMENT`), а для `OPERATING`/`EXCLUDED` — через `in` (по
   равенству). При голых строках вместо членов перечислений деньги молча теряются. Проверено прогоном:
   `MoneyLine(d,'bank','in',D(100),None,False,'client_receipt')` и расход `'equipment'` 40 дают `receipts=0`,
   `equipment=0`, `unallocated_count=0`; при этом строка `'materials'` попала бы в `OPERATING` с неверным знаком, потому
   что `'in' is MoneyDirection.IN` ложно. Сейчас риск ограничен: модели маппят перечисления через `SAEnum(cls, …)`
   (`src/bulat/db/models.py:37`) и отдают члены. Как чинить: сравнивать через `==`, а лучше приводить в
   `MoneyLine.__post_init__` (`object.__setattr__(self, "direction", MoneyDirection(self.direction))` и т. п.), и
   добавить ветку `else: raise ValueError` в цепочку статей (`profit.py:153-160`), чтобы неизвестная статья не исчезала
   молча.
2. `tests/test_profit.py:63-70` — бриф ожидает «прочие операционные — 0», а тест проверяет только `salary` и
   `materials`; контракт «в `write_offs` есть все ключи `OPERATING`» тестом не закреплён. Как чинить:
   `assert set(figure.write_offs) == OPERATING` и `assert all(v == 0 for k, v in figure.write_offs.items() if k not in
   {SALARY, MATERIALS})`.
3. `tests/test_profit.py:86-92` — значение по умолчанию `sources=ALL_SOURCES` не проверено: тест гоняет только
   `{BANK}`. Добавить вызов без `sources` и ожидание `receipts == 500`.
4. `src/bulat/profit.py:11,25` — у `OPERATING` и `EXCLUDED` нет аннотации `frozenset[MoneyCategory]`, которую задаёт
   Interfaces (в `domain.py:101,108` аннотации есть). Косметика.
5. `tests/test_profit.py:7` — `Base` импортирован и не используется; строки тестов `:43-45`, `:69-70`, `:100` длиннее
   120 символов. Косметика.

Проверки по рискам:
- Риск «ORM отдаёт строки, а не члены» → одна проверка `src/bulat/db/models.py:37`: `SAEnum(cls, native_enum=False, …)`
  возвращает члены; поэтому Minor, а не Important.
- Предупреждение в отчёте обёртки (`1 warning`) — `StarletteDeprecationWarning` из `tests/test_api.py::test_actor_required`
  (httpx в `starlette.testclient`), пришло из плана 1, к этой задаче не относится; прогон `-rw` из корня:
  `201 passed, 1 warning in 21.15s`.
- Отчёт исполнителя: статус `DONE_WITH_CONCERNS` из-за песочницы (uv-кэш, `pg_ctl`); полный прогон вне песочницы
  у обёртки и у ревьюера зелёный — забота снята.

## Assessment

**Task quality:** Approved

**Reasoning:** Реализация по пунктам совпадает с Interfaces и правилами брифа, все девять тестов Step 1 написаны с теми
же данными и проходят, деньги остаются `Decimal` без округления. Найденное — хрупкость сравнений через `is` при голых
строках и пробелы в покрытии тестов — Minor и не мешает коммиту.

VERDICT KEEP | spec ✅ | quality Approved
