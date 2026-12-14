# Review: Task 5, Plan 3

## Spec Compliance

✅ Реализация покрывает требуемые интерфейсы `StaffScope` и `DayApproval` в `src/bulat/services/time_entries.py:44-55`, включая frozen dataclass.

✅ Ограничение мастера по участку и запрет собственных действий реализованы в `src/bulat/services/time_entries.py:62-65` и `src/bulat/services/time_entries.py:203-230`. Участок проверяется по участку отметки, что соответствует решению D11 о допустимой помощи работника соседнему участку.

✅ Утверждение возвращает обе величины и назначает `approved_by` из scope в `src/bulat/services/time_entries.py:212-223`; owner без worker scope получает `NULL`.

✅ Черновой заказ отклоняется как `order_not_active` до создания отметки в `src/bulat/services/time_entries.py:169-175`, а лимит сметы в 5 MiB читается как `MAX + 1` и отклоняется до разбора в `src/bulat/api/routers/orders.py:22,87-97`.

✅ `approver_id` удалён из API-схем в `src/bulat/api/schemas.py:128-137`, а маршруты получают пользователя токена и строят scope в `src/bulat/api/routers/time_entries.py:18-57`.

## Strengths

- Проверка section scope выполняется до изменения состояния и до записи журнала; отказ мастеру не создаёт частичного результата.
- Повторная отметка с тем же UUID сохраняет идемпотентность, при этом проверка доступа мастера остаётся перед повтором (`src/bulat/services/time_entries.py:157-167`).
- Обновлённые фабрики явно активируют заказы через `make_order(..., active=True)` (`tests/factories.py:113-132`), поэтому тесты не маскируют новое правило DRAFT.
- Демо-утверждение использует owner scope, но сохраняет прежнего системного актора журнала (`src/bulat/demo/seed.py:334-340`).

## Issues

### Critical

None.

### Important

None.

### Minor

- `src/bulat/imports/estimate_table.py` вне изменяемого списка по-прежнему может отдавать 500 для CSV с одним полем больше 128 KiB; это явно зафиксировано в отчёте исполнителя и не вызвано изменениями задачи 5. Исправление — отдельно обработать `_csv.Error` и вернуть машинную ошибку импорта, не расширяя этот пакет.

## Assessment

Изменения соответствуют брифу задачи 5 и решениям D11: новые права мастера серверные, `approver_id` не доверяется телу запроса, draft-заказ и oversized estimate имеют требуемые коды, а системные вызовы сохраняют `scope=None`. Найденный CSV-дефект находится вне границ задачи и не препятствует приёмке.

VERDICT KEEP | spec ✅ | quality Approved
