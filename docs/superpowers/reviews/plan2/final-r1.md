# Финальное ревью плана 2 — повторное ревью волны починки (r1)

Ревьюер: Claude (другое семейство, чем у исполнителя волны). База волны — `312d9e7`, голова — рабочее дерево
(волна не закоммичена по правилу лаборатории; это не находка). Дифф
`.superpowers/sdd/2026-11-02-bulat-part1-money/review-final-r1-312d9e7..worktree.diff` (35 КБ) читал сам в два
прохода: код (`errors.py`, `matching.py`, `services/*`), затем тесты. Сверял с кодом рабочего дерева:
`services/allocation.py:79-107`, `errors.py:1-10`, `api/app.py:14-19`, и grep по `services/` на все пути, которые
пишут `position`, `number` и `due_date`. Сабагентов не запускал. Решения контроллера —
`.superpowers/sdd/2026-11-02-bulat-part1-money/final-r0-findings.md`. Minor 2, 3, 4, 8, 9 отложены и не оцениваются.

### Finding Verdicts

- **I1. Правило суммы срабатывает, хотя в назначении назван известный счёт, уже погашенный или отменённый.** —
  ADDRESSED.
  - `src/bulat/services/allocation.py:105-106`: `_context` собирает `known` — тройки (юрлицо, ИНН клиента, номер) для
    всех счетов, кроме черновиков: выставленных (открытых и погашенных) и отменённых. Это вариант «b» ревью.
  - `src/bulat/services/allocation.py` (`run_rules`, строка `known_numbers = frozenset(...)` в цикле): `known`
    фильтруется по юрлицу денежного счёта так же, как `candidates`. Для кассы без юрлица фильтра нет. Граница юрлица
    у кандидатов и известных номеров одна.
  - `src/bulat/matching.py:85-88`: если ни один открытый кандидат не назван по номеру, а назван известный номер этого
    же ИНН, функция возвращает `None`, и операция идёт в очередь. Правило суммы и правила пользователя при этом
    молчат, как требует спека §7.4 («неуверенное — в очередь»).
  - В одном прогоне: счёт, погашенный первым платежом, удаляется из `open_invoices`
    (`services/allocation.py`, ветка `del open_invoices[match.invoice_id]` в `run_rules`), а его номер остаётся в
    `known`. Поэтому второй платёж по этому номеру тоже попадает в очередь. Раньше он уходил в правило клиента.
  - Тесты: `tests/test_matching.py::test_named_settled_invoice_goes_to_queue` — сценарий из находки: № 15 погашен,
    № 16 открыт на ту же сумму, итог — очередь. Тот же тест проверяет номер чужого клиента и названный открытый
    номер. `tests/test_allocation.py::test_payment_naming_a_settled_invoice_goes_to_queue` проходит через базу: в одном
    прогоне, в следующей выписке, по отменённому счёту, а без номера — прежнее разнесение по сумме.
- **I2. Счёт по просроченному этапу без явного срока падает с 422 `invalid_due_date`.** — ADDRESSED.
  - `src/bulat/services/invoices.py:83-84` (`create_stage_invoice`: `if due_date is None and stage.due_date is not
    None: due_date = max(stage.due_date, issued_on)`). У этапа без срока счёт остаётся без срока. Явный срок раньше дня
    счёта по-прежнему отвергается в `_invoice_values` (`invoices.py:40-41`).
  - Тест: `tests/test_invoices.py::test_stage_invoice_after_stage_due_date` проверяет все три ветки.
- **I3. Пустой или пробельный ручной номер счёта принимается и потом совпадает почти с любым назначением.** —
  ADDRESSED.
  - `src/bulat/services/invoices.py:42-45` (`_invoice_values`): номер обрезается, пустой отвергается
    `InvalidInvoice(code="invalid_number")`. Через этот путь идут и `create_invoice`, и `create_stage_invoice`.
    Других путей, которые пишут `Invoice.number`, в `services/` нет (grep). Номер по умолчанию от
    `next_invoice_number` пустым быть не может.
  - Вторая линия защиты — `src/bulat/matching.py:51`: `invoice_number_found` с пустым номером возвращает `False`.
  - Отказ от правки схем API (`api/schemas.py:163`, `:210`) суть находки не ослабляет. `InvalidInvoice` наследует
    `http_status = 422` (`errors.py:3`), а `api/app.py:14-19` отдаёт его с машинным кодом. Пустой номер в базу не
    попадает ни одним путём. С решением контроллера согласен.
  - Тесты: `tests/test_invoices.py::test_manual_number_trimmed_and_not_blank` (`""`, `"  "`, `" 7 "` → `"7"`, этапный
    путь) и `tests/test_matching.py::test_blank_invoice_number_is_never_found`. Последний тест воспроизводит пробу
    ревью: «Оплата по счету № 77» с открытым счётом `""` даёт `None`.
- **Minor 1. `create_rule` не проверяет, занята ли позиция.** — ADDRESSED.
  - `src/bulat/services/allocation.py:63-66`: позиция, занятая активным правилом, отвергается `RulePositionTaken`,
    HTTP 409, код `rule_position_taken` (`errors.py`, новый класс в конце файла). Снятое правило позицию освобождает.
  - Других путей, которые меняют `AllocationRule.position` или возвращают правило в работу, нет. В `services/`
    только `create_rule` и `deactivate_rule` (grep). Обойти проверку через сервис нельзя.
  - Код ошибки `rule_position_taken` вместо `position_taken` — вопрос имени, суть находки он закрывает.
  - Тест: `tests/test_allocation.py::test_rule_position_must_be_free`.
- **Minor 5. Банковский счёт с номером `""` проходит проверку «номер обязателен».** — ADDRESSED.
  - `src/bulat/services/accounts.py:83-84`: номер обрезается, пустой считается отсутствующим, и проверка `:85-86`
    даёт `bank_requires_entity_and_number`. Других путей записи `MoneyAccount.number` в `services/` нет.
  - Тест: `tests/test_accounts.py::test_bank_account_number_not_blank`.
- **Minor 6. Номера в `list_invoices` сортируются как строки («10» раньше «9»).** — ADDRESSED.
  - `src/bulat/services/invoices.py:22-25` (`_number_key`) и `:138-143`: в один день номера из ASCII-цифр идут по
    числу, остальные — после них по строке, последний ключ — `id`. Порядок полный и детерминированный.
  - Тест: `tests/test_invoices.py::test_list_invoices_numbers_in_numeric_order` — десять номеров подряд, «9» раньше
    «10», «Д-7» последним.
- **Minor 7. Ручное разнесение не проверяет, что юрлицо счёта клиенту совпадает с юрлицом денежного счёта.** —
  ADDRESSED.
  - `src/bulat/services/accounts.py:235-236` (`allocate_operation`): денежный счёт берётся до цикла строк. Строка со счётом
    клиенту другого юрлица отвергается `InvalidAllocation(code="invoice_entity_mismatch")` раньше, чем что-либо
    пишется. У кассы без юрлица ограничения нет — так же, как у правил (`run_rules`, фильтр `candidates`).
  - Тот же объект `account` переиспользуется в `account_vat_payer(s, account)`, поведение НДС прежнее.
  - Тест: `tests/test_accounts.py::test_manual_invoice_line_stays_within_entity`. Он проверяет и то, что после отказа
    строк разнесения нет.

### New Breakage in the Fix Diff

Critical и Important нет. Есть одна Minor:

- **Minor — `known_numbers` пересобирается для каждой операции.** `src/bulat/services/allocation.py:120`: в `run_rules`
  строка `known_numbers = frozenset(... for entity_id, tax_id, number in known if ...)` стоит внутри цикла по
  операциям.
  - Почему важно: стоимость прогона — O(операций × счетов). На демо (112 операций, 8 счетов) это незаметно. На импорте
    «Клиент-банк» за несколько лет — тысячи операций на сотни счетов — работа будет лишней.
  - Как чинить: один раз до цикла собрать словарь `юрлицо → frozenset((ИНН, номер))` плюс полный набор для кассы.
  - На корректность не влияет, волну не блокирует.

Что проверил и где поломки не нашёл:

- Порядок проверок в `match_operation` прежний. Если по номеру найден ровно один открытый счёт, но платёж больше
  остатка, управление по-прежнему уходит к правилам пользователя (`test_rule_precedence`). Новая ветка срабатывает
  только при `not by_number`.
- Отменённый счёт с платежами невозможен (`cancel_invoice` → `invoice_has_payments`). Поэтому то, что отменённые
  есть в `known`, ничего не ломает.
- Тройка в `known` с `tax_id = None` (контрагент без ИНН) не совпадёт ни с одной операцией: ветка счетов требует
  непустой `tax_id`.
- В `run_rules` вместо записи остатка 0 теперь удаление. Переплата правилом невозможна: правило номера требует
  `amount <= outstanding`, правило суммы — равенства. Отрицательный остаток не возникает.
- `RulePositionTaken()` без аргументов совместим с `BulatError.__init__` (`errors.py:5-9`).
- Персональных данных в диффе нет: в тестах только `00702810000000000002` (начинается с `00`) и вымышленные
  строки назначений.

### Out-of-Scope Observations

- `AllocationRule.position` не защищена на уровне базы: нет частичного уникального индекса по активным правилам.
  Два одновременных `create_rule` с одной позицией оба пройдут проверку `allocation.py:63-66`. В однопользовательском
  контуре плана 2 это не проявляется. Как чинить: частичный уникальный индекс `(position) WHERE active` миграцией в
  плане с доступом.
- Касса без юрлица видит открытые счета всех юрлиц. Если у двух юрлиц совпали номера (№ 1 юрлица A погашен, № 1
  юрлица B открыт, клиент один), платёж «по счёту № 1» в кассу уйдёт на № 1 юрлица B по правилу номера. Это
  поведение было и до волны: коллизия номеров между юрлицами для кассы. Пусть его оценит план с импортом.

### Итог раунда

**Fix round:** All findings addressed, no new Critical/Important breakage. Закрыты I1, I2, I3, а также Minor 1, 5, 6
и 7. Новая поломка только одна, Minor: `known_numbers` пересобирается в цикле. Открытых находок нет.

VERDICT KEEP | fixes ✅
