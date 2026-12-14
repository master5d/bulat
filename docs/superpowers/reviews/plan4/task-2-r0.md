# Ревью задачи 2 плана 4 — раунд 0

## Spec Compliance

✅ Реализован `StageAlreadyInvoiced` с кодом `stage_already_invoiced` и HTTP 409 (`src/bulat/errors.py:78-80`).

✅ Вынесены `_active_stage_invoice` и `stage_amounts`; расчёт брутто, округление промежуточных долей и остаток последнего этапа соответствуют брифу (`src/bulat/services/invoices.py:72-95`).

✅ `create_stage_invoice` делает предпроверку и обрабатывает только ограничение `uq_invoices_active_stage` внутри nested transaction; прочие `IntegrityError` пробрасываются (`src/bulat/services/invoices.py:98-116`).

✅ Добавлен агентский маршрут с 404 для неизвестного заказа, сортировкой по `position` и полями `id`, `position`, `name`, `share`, `due_date`, `amount` (`src/bulat/api/routers/orders.py:72-83`).

✅ Путь добавлен в `AGENT_READABLE`, а MCP-инструмент — в `READ_TOOLS` (`src/bulat/autonomy/registry.py:84`, `src/bulat/mcp/server.py:46-47`).

✅ Добавлены пять тестов задачи и обновлён счётчик MCP (`tests/test_payment_stages.py:16-80`, `tests/test_mcp.py:83-84`).

## Strengths

- Обработка гонки использует точное имя ограничения и сохраняет исходную ошибку для остальных ограничений, поэтому диагностический код не маскирует посторонние ошибки (`src/bulat/services/invoices.py:78-80`, `112-115`).
- Расчёт сумм вынесен в общий помощник и используется одновременно созданием счёта и новым read-маршрутом (`src/bulat/services/invoices.py:83-95`, `src/bulat/api/routers/orders.py:77`).
- Тест проверяет, что после конфликта остаётся ровно один активный счёт этапа (`tests/test_payment_stages.py:26-31`).
- Исполнитель явно указал, что настоящая многопоточная гонка не запускалась; утверждение ограничено monkeypatch-моделью из брифа.

## Issues

### Critical

Нет.

### Important

Нет.

### Minor

- Тест `test_second_stage_decision_fails_with_code` не был красным до реализации: прежняя предпроверка уже возвращала тот же код ошибки, а тест не проверяет HTTP 409 (`tests/test_payment_stages.py:34-47`, отчёт исполнителя, шаг RED). Это снижает ценность именно RED-сигнала, но итоговая реализация и остальные проверки покрывают требуемое поведение; исправление не блокирует приёмку.

## Assessment

По diff соответствие брифу полное: обязательные интерфейсы, маршрут, агентская доступность, MCP-реестр, обработка конфликта и тесты присутствуют. Предоставленный исполнителем полный прогон сообщает `477 passed` и `sbom unchanged`; в текущей песочнице этот прогон повторно не выполнен из-за отказа доступа к локальному кэшу `uv` (`Access is denied` до запуска pytest). Проверка формата этого файла выполняется после создания.

VERDICT KEEP | spec ✅ | quality Approved
