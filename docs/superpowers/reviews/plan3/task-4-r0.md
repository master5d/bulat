# Review: Plan 3, Task 4, round 0

## Spec Compliance

- ✅ `src/bulat/autonomy/registry.py:15-90` реализует frozen `ActionSpec`, 35 записей `ACTIONS`, 10 `JOURNAL_ONLY`, 12 `AGENT_READABLE`, наборы ролей и `UNUSED_NEVER_CLASSES` по D2/D4/D7; значения `never`, `agent` и уровни риска совпадают с тестовым контрактом `tests/test_registry.py:23-48`.
- ✅ `src/bulat/services/autonomy.py:16-39` применяет `min(stage, 1)` для действий «никогда» и при чтении строки из БД, и при формировании списка; `src/bulat/services/autonomy.py:42-68` реализует требуемые ошибки, upsert `ActionStage` и журналирование `action.set_stage`/`shop.decision_ttl`.
- ✅ `src/bulat/api/deps.py:76-103` добавляет `human_action`, `reader` и `current_principal`: агент получает `humans_only`, неподходящая роль — `role_forbidden`, а неизвестное имя даёт `KeyError` при построении зависимости.
- ✅ `src/bulat/api/routers/actions.py:22-34` и `src/bulat/api/app.py:62-74` добавляют и подключают требуемые маршруты; `src/bulat/api/routers/auth.py:50-60` оставляет `/auth/me` агент-читаемым.
- ✅ `src/bulat/api/routers/settings.py:19-86`, `src/bulat/api/routers/orders.py:32-87`, `src/bulat/api/routers/time_entries.py:20-37`, `src/bulat/api/routers/reports.py:39-48` и `src/bulat/api/routers/money.py:98-202` заменяют `current_actor` на именованные `human_action` и добавляют `reader` каждому GET с требуемой политикой доступа.
- ✅ `src/bulat/errors.py:171-193` содержит требуемые коды и статусы; `ActionNotForAgents` позволяет отдельно задать 422 для PUT ступени.
- ✅ `tests/test_registry.py:90-111` проверяет полноту маршрутов с рекурсивным обходом зависимостей и не проходит вхолостую: используется `iter_route_contexts`, а число найденных маршрутов ограничено снизу.

## Strengths

- `src/bulat/services/autonomy.py:16-26` защищает чтение «никогда» от подделанной ступени в БД, а не только валидирует штатный PUT; это непосредственно покрывает Review Focus 3.
- `src/bulat/api/deps.py:78-85` проверяет агентский токен и роль до вызова обработчика, поэтому невалидный для роли запрос не доходит до бизнес-операции.
- `tests/test_registry.py:118-202` покрывает роли, агентские запреты, доступ к GET, журналирование, границы валидации и неизменность `decision_ttl_days`; внешний прогон исполнителя сообщил `319 passed` и `sbom unchanged`.

## Issues

### Critical

None.

### Important

None.

### Minor

- `tests/test_registry.py:93-94` использует `route.original_route` и `iter_route_contexts`, что привязывает проверку к внутреннему представлению FastAPI 0.162. Это обоснованное исправление фактической проблемы буквального обхода `app.routes`, не дефект текущей реализации; при обновлении FastAPI следует повторно проверить API обхода и заменить адаптер, если он изменится.

## Assessment

Работа соответствует брифу и не ослабляет эталонные проверки. Отступление от буквального обхода `app.routes` оправдано поведением FastAPI 0.162 и усилено защитой от пустого набора маршрутов; заявленные 52 маршрута и зелёный прогон подтверждены отчётом исполнителя. Правки находятся в разрешённом списке, код и тесты задачи реализованы, Minor-находка приёмку не блокирует.

VERDICT KEEP | spec ✅ | quality Approved
