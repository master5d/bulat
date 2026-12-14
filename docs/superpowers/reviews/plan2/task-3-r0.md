# Ревью задачи 3 плана 2 Булата — схема денег и миграция 0002, раунд 0

Ревьюер: Claude (другое семейство, не исполнитель). База `f3dd1cf`, голова — рабочее дерево (не закоммичено по правилу лаборатории).
Пакет: `.superpowers/sdd/2026-11-02-bulat-part1-money/review-task-3-r0.diff`, прочитан целиком за один проход.

## Spec Compliance

- ✅ Соответствует брифу. Сверено по таблице брифа, модель за моделью:
  - Шесть моделей и `__all__`: `src/bulat/db/models.py:33-38` (в `__all__`), `:224-327` (классы). `OrderCost.allocation_id` FK + `UNIQUE` + `bank_has_allocation` + `manual_positive`: `src/bulat/db/models.py:216-221`. `ShopSettings.started_on`: `src/bulat/db/models.py:58`.
  - Колонки, длины и nullability совпадают с таблицей. Деньги везде `Numeric(14,2)`: `models.py:259-260, 277, 301-302`. `active_history=True` стоит у каждой новой колонки.
  - Все CHECK из брифа есть, тексты условий дословные, короткие имена по брифу. Модель: `models.py:235-236, 248, 268-269, 284-287, 307-308, 325-326`. Миграция: `migrations/versions/0002_money.py:31-32, 45, 63-64, 88-89, 105-108, 125-126`.
  - `UNIQUE number` (`0002_money.py:35`), `UNIQUE (account_id, external_id)` (`:93`), `UNIQUE (legal_entity_id, number)` (`:70`), частичный `uq_invoices_active_stage` с условием дословно из брифа (`0002_money.py:72`; `models.py:309`).
  - Внешние ключи без `ondelete`/каскадов — `0002_money.py:33, 46, 65-68, 90-91, 109-111, 127` и `create_foreign_key` для `order_costs`.
  - Ревизии `revision = "0002"`, `down_revision = "0001"` — `0002_money.py:10-11`. Имена — через `op.f(...)`, как в 0001. Частичный индекс назван явно без `op.f`; конвенция `ix` (`src/bulat/db/base.py:8`) явное имя не трогает, расхождения нет.
  - `downgrade` снимает всё, что добавил `upgrade` (`0002_money.py:138-151`); о порядке см. Minor №3.
  - Тесты брифа на месте: `test_models_match_migrations` не тронут; добавлены `test_check_constraint_names_match_models` (`tests/test_migrations.py:39-57`), `test_money_downgrade_roundtrip` (`:60-81`) и `test_money_constraints` (`:84-137`). Восемь отказов и два прохода брифа есть (`:116-137`).
- ✅ Отклонение от формулы брифа в `test_check_constraint_names_match_models` — решение контроллера (r1-findings № 2). Оцениваю его как верное. Соглашение `ck_%(table_name)s_%(constraint_name)s` (`base.py:10`) переписывает короткое имя уже при привязке CHECK к таблице. Поэтому `f"ck_{table}_{c.name}"` дал бы двойной префикс, а это дефект плана. Сравнение имён в БД с `str(c.name)` сохраняет смысл теста: опечатка в литерале `op.f("ck_…")` миграции даст расхождение. Добавочная проверка `ck_<таблица>_` без `ck_<таблица>_ck_` (`tests/test_migrations.py:56-57`) ловит обратную ошибку, когда в модель вписано полное имя. Тест сверяет все таблицы, включая таблицы 0001.
- ⚠️ По диффу проверить нельзя: что миграция проходит на базе с данными плана 1. Сделана одна целевая проверка риска «новые CHECK на `order_costs` упадут на существующих строках». API плана 1 не даёт задать `source` (`src/bulat/api/schemas.py:116-120`), сумма там `gt=0`, и `CostSource.BANK` в `src/` не встречается. Значит, существующие строки — ручные и положительные, `ALTER … ADD CHECK` пройдёт. Прогон на копии реальной базы не делался: реальной базы нет, данные демо.
- ⚠️ Доказательства тестов: собственный полный прогон исполнителя не чистый — `120 passed, 84 errors`, сбой `pgserver` в песочнице (`pg_ctl: could not create restricted token`). Зелёный прогон — замер контроллера и обёртки раунда 1 (`204 passed`). Ниже приёмочный прогон ревьюера: дерево не менялось.

## Strengths

- Модель и миграция зеркальны построчно: те же условия CHECK, те же длины, `_enum(...)` даёт ровно `SAEnum(native_enum=False, length=16)`, как `enum_type` в моделях. Значения перечислений совпадают с `src/bulat/domain.py:60-98`: проверено, потому что `compare_metadata` значения не-native enum не сверяет. Самое длинное значение `other_operating` — 15 символов, укладывается в `length=16`.
- `bank_has_allocation` как равенство булевых (`(source = 'bank') = (allocation_id IS NOT NULL)`) закрывает обе стороны: банковская затрата без строки разнесения и ручная затрата со ссылкой на разнесение. Вместе с `UNIQUE allocation_id` это даёт одну затрату на строку разнесения.
- Частичный уникальный индекс правильно исключает `cancelled` и при этом пропускает `draft`. Это ровно то, что нужно правилу «пока у этапа есть действующий счёт» из решений плана.
- `test_money_constraints` после раунда 1 читается хорошо. Помощник `rejected()` (`tests/test_migrations.py:110-114`) убрал восемь копий блока `pytest.raises` + `begin_nested` + `acting`. Каждый отказ, кроме одного (Minor №2), нарушает ровно одно ограничение: `OrderCost(BANK, 10)` — только `bank_has_allocation`, `OrderCost(manual, -1)` — только `manual_positive`, второй выставленный счёт — только частичный индекс (номер другой).
- `downgrade` снимает FK/UNIQUE/CHECK с `order_costs` явно и до `drop_column`, а не полагается на каскад удаления колонки.

## Issues

### Critical (Must Fix)

Нет.

### Important (Should Fix)

Нет.

### Minor (Nice to Have)

1. `tests/test_migrations.py:76-81` — после повторного `upgrade head` тест проверяет только таблицы. Бриф требует «снова `upgrade head`: всё на месте», а возврат колонок `order_costs.allocation_id` и `shop_settings.started_on` не проверяется. Повторное добавление колонок на базе после downgrade — именно тот путь, который `test_models_match_migrations` на свежей базе не покрывает. Как чинить: в блок после второго `upgrade` добавить два `assert "allocation_id" in {c["name"] for c in inspector.get_columns("order_costs")}` и то же для `started_on`.
2. `tests/test_migrations.py:131-132` — строка разнесения со статьёй `RENT`, `invoice_id` и `order_id=order.id` нарушает сразу два CHECK: `invoice_requires_receipt` и `order_category` (`rent` не входит в список статей заказа). Если `invoice_requires_receipt` пропадёт, тест останется зелёным. Как чинить: убрать `order_id` (тогда срабатывает только `invoice_requires_receipt`, и это дословно случай брифа «`invoice_id` и статья `rent`»). Сильнее — пусть `rejected(row, constraint)` проверяет имя: `pytest.raises(IntegrityError, match=constraint)`. Psycopg кладёт имя ограничения в текст ошибки, так что каждый случай будет привязан к своему CHECK/индексу.
3. `migrations/versions/0002_money.py:147-148` — `drop_index("uq_invoices_active_stage")` стоит перед `drop_table("money_operations")`. `upgrade` создаёт индекс после `invoices` и до `money_operations` (`:72-73`), так что строго обратный порядок — сначала `money_operations`, потом индекс. На результат это не влияет, но бриф говорит «в обратном порядке». Как чинить: поменять строки 147 и 148 местами.
4. `tests/test_migrations.py:61` — база `bulat_mig` создаётся и не удаляется. Повторный вызов теста против того же `pg_server` (перезапуск в одной сессии, будущий второй тест roundtrip) упадёт на `database "bulat_mig" already exists`. Как чинить: перед `CREATE` выполнить `DROP DATABASE IF EXISTS bulat_mig;` (или удалять базу в `finally` после `engine.dispose()`).

Замечание вне находок: конвенция `uq_%(table_name)s_%(column_0_name)s` (`base.py:9`, план 1) даёт составным UNIQUE имена по первой колонке — `uq_invoices_legal_entity_id`, `uq_money_operations_account_id`. Имя вводит в заблуждение, но это наследие плана 1, а не дефект задачи.

Приёмочный прогон ревьюера: `204 passed, 1 warning in 31.91s`, rc 0. Предупреждение — `StarletteDeprecationWarning` из `fastapi/testclient.py:1` (`httpx` через `starlette.testclient`). Оно не связано с задачей 3, но вывод тестов должен быть чистым: стоит завести в бэклог отдельно.

## Assessment

**Task quality:** Approved

**Reasoning:** Схема, CHECK, частичный индекс и миграция в обе стороны совпадают с таблицей брифа дословно. Решение контроллера по формуле имён CHECK верно по существу. Все четыре находки — Minor: точность тестов и порядок строк в `downgrade`, поведение не страдает.

VERDICT KEEP | spec ✅ | quality Approved
