# Spec Compliance

- ✅ Spec compliant: новые шаги и шаблоны имеют требуемые интерфейсы и файлы; константы и множества исходов добавлены в `src/bulat/dispatcher/outcomes.py:14-22`, а `run(ctx)` реализован в `src/bulat/dispatcher/invoices.py:30-64` и `src/bulat/dispatcher/reminders.py:32-66`.
- ✅ Для счетов активные заказы отбираются диспетчером, этапы неактивных заказов не читаются, проверяются неотменённый счёт, отсутствие срока, окно в 5 дней и собственное pending-решение; стадии 1/2 и гонка `stage_already_invoiced` отображаются в требуемые исходы (`src/bulat/dispatcher/invoices.py:19-60`).
- ✅ Для напоминаний учитываются только выставленные счета с положительным остатком и сроком до сегодня; собственное pending-решение проверяется до cooldown, а шаблонный payload и причина формируются по брифу (`src/bulat/dispatcher/reminders.py:25-62`).
- ✅ Повторный запуск не создаёт новые решения или outbox: pending читается один раз на шаг, а для стадии 2 cooldown берётся из `last_reminder_on`, предоставленного API (`src/bulat/dispatcher/invoices.py:33-36`, `src/bulat/dispatcher/reminders.py:34-45`).
- ✅ Общие HTTP-чтение и отчёт об ошибке вынесены в `runner.py`, а `allocate.py` переведён на них без изменения внешнего поведения (`src/bulat/dispatcher/runner.py:49-60`, `src/bulat/dispatcher/allocate.py:227-282`).
- ✅ Форматы рублей, доли, причины, темы и тела напоминаний соответствуют брифу, включая округление `ROUND_HALF_UP` и отсутствие завершающего перевода строки (`src/bulat/dispatcher/templates.py:12-36`).
- ✅ Изменения ограничены заявленным diff: три существующих файла и четыре новых файла задачи; границы пакета и контракт «только вымышленные данные» не нарушены.

# Strengths

- Идемпотентность реализована на обоих путях: pending-решения для стадии 1 и состояние API/outbox для стадии 2 (`src/bulat/dispatcher/invoices.py:34-56`, `src/bulat/dispatcher/reminders.py:36-58`).
- Ошибки действий не теряются: неизвестный результат превращается в ошибку позиции и безопасный код в stderr, тогда как `disabled` остаётся известным неошибочным исходом (`src/bulat/dispatcher/runner.py:57-60`, `src/bulat/dispatcher/invoices.py:57-60`).
- Тесты используют настоящий API/БД и проверяют стадии, отменённый счёт, cooldown, шаблонный текст, повторный запуск и отключение действий (`tests/test_dispatcher_steps.py:72-215`).

# Issues

## Critical

Нет.

## Important

Нет.

## Minor

- `tests/test_dispatcher_steps.py:72-215`: нет отдельного теста на ответ `409 stage_already_invoiced` от `act`; реализация корректно обрабатывает этот исход в `src/bulat/dispatcher/invoices.py:15-16`, но тест стоит добавить для защиты гонки, явно указанной в глобальном фокусе ревью.
- `tests/test_dispatcher_steps.py:72-215`: нет отдельного теста на прочие ошибки API позиции (например, `invoice_not_open`/`unexpected_status`) и проверку `errors`/stderr; обработка в `src/bulat/dispatcher/invoices.py:57-60` и `src/bulat/dispatcher/reminders.py:59-62` соответствует контракту, поэтому это пробел покрытия, а не дефект реализации.

# Assessment

Работа соответствует брифу и обязательным решениям контроллера. Найденные пункты — minor-пробелы тестового покрытия; текущая реализация их сценарии обрабатывает, поэтому качество одобрено.

VERDICT KEEP | spec ✅ | quality Approved
