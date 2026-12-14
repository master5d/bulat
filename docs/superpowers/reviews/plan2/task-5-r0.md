# Ревью задачи 5 плана 2 «Счета клиентам и этапы оплаты», раунд 0

Ревьюер: Claude (другое семейство, не исполнитель). База `7af6355`, голова — рабочее дерево (не закоммичено по правилу
лаборатории, это не находка). Вход: бриф `task-5-brief.md`, `global-constraints.md`, отчёт `task-5-report.md` (с отчётом
раунда починки 1), разбор `task-5-r1-findings.md`, пакет `review-task-5-r0.diff` (536 строк, прочитан целиком, в один
проход).

### Spec Compliance

- ✅ Spec compliant. Файл за файлом по списку брифа:
  - `src/bulat/errors.py:74-80` — `InvalidInvoice` (`invalid_invoice`, статус по умолчанию 422 из `BulatError`, код
    передаётся при вызове) и `StageHasInvoice` (`stage_has_invoice`, 409) — как в брифе.
  - `src/bulat/services/invoices.py:22-26` — `next_invoice_number`: только номера из ASCII-цифр, максимум + 1, первый `"1"`;
    `"Д-7"` в счёт не идёт.
  - `src/bulat/services/invoices.py:29-55` — `create_invoice`: юрлицо и клиент из заказа, `vat = q2(amount × r ÷ (1 + r))`,
    статус `draft`, `due_date < issued_on` → `invalid_due_date`, действие `invoice.create`.
  - `src/bulat/services/invoices.py:58-77` — `create_stage_invoice`: `stage_already_invoiced` при живом счёте, срок по
    умолчанию — срок этапа (`:73`), формула `gross`/последний этап по наибольшей `position` (`:67-72`) — дословно по брифу.
  - `src/bulat/services/invoices.py:80-101` — `issue_invoice` (`invoice_not_draft`), `cancel_invoice`
    (`invoice_has_payments`, повторная отмена → `invalid_status_transition`), действия `invoice.issue`/`invoice.cancel`.
  - `src/bulat/services/invoices.py:104-123` — `invoice_paid` (приход `+`, расход `−`, нет строк → 0) и `payment_state`
    (четыре ветки брифа).
  - `src/bulat/services/invoices.py:126-130` — `list_invoices` с фильтром по заказу, порядок `issued_on`, `number`.
  - `src/bulat/services/orders.py:168-216` — `replace_payment_stages`: сопоставление по позиции с сохранением `id`, лишние
    удаляются, новые добавляются, смена доли / удаление этапа с действующим счётом → `StageHasInvoice`, у отменённых счетов
    удаляемого этапа `payment_stage_id = None` через ORM внутри `acting` (идёт в журнал — тест
    `tests/test_services_orders.py:66-68` это проверяет).
  - Тесты: все восемь функций брифа есть в `tests/test_invoices.py` (`:54`, `:69`, `:81`, `:99`, `:130`, `:143`, `:153`,
    `:172`) с числами брифа (`399.96/399.96/400.08`, НДС `66.66/66.66/66.68`, `usn` 500 → `0.00`, номера `1,2,15,16,Д-7,17`,
    `IntegrityError` на повтор `"15"`, юрлицо B → `"1"`, оплаты 500/700/−100/300 → partial/paid/partial (1100)/overpaid);
    `test_payment_stages_edit_in_place` в `tests/test_services_orders.py:40-68`; `test_payment_stages_sum` (`:31`) не тронут.
- Сверх брифа (оценено по существу, не находки):
  - `tests/test_invoices.py:121` — девятая функция `test_list_invoices_order_and_filter` и доп. проверки (обратный порядок
    выставления этапных счетов, `stage_already_invoiced` при выставленном первом, `paid < 0 → unpaid`, журнал жизненного
    цикла). Решение контроллера верное: у `list_invoices` и у правила «срок этапа по умолчанию» иначе не было бы теста,
    а проверка «отказ не записал ничего» (`tests/test_services_orders.py:61`) — единственное, что ловит ошибку п. 2 разбора.
  - `src/bulat/services/invoices.py:32-33` — отказ `invalid_amount` при сумме ≤ 0. В брифе нет, но это защитный инвариант
    той же формы, что ручная затрата ≤ 0 → 422 (Review Focus 5); оставить.
- ⚠️ Нельзя проверить из диффа: что журнал (`bulat.journal.acting`) пишет `s.delete(item)` удаляемых этапов
  (`src/bulat/services/orders.py:198`) — механизм не менялся с задачи 1 плана 1, контроллеру достаточно ночного прогона.
- Названная проверка вне диффа (одна): риск — гонка «проверил, что живого счёта нет → вставил» в `create_stage_invoice`.
  Проверено `src/bulat/db/models.py:309` — частичный уникальный индекс `uq_invoices_active_stage`
  (`payment_stage_id IS NOT NULL AND status <> 'cancelled'`) закрывает гонку на уровне базы. Риск снят.
- Ещё одна точечная проверка: `complete_inn("0012345678")` в `tests/test_invoices.py:72` даёт 12-значный ИНН
  (`src/bulat/country/ru.py:17-20`), так что ИП без КПП в тесте корректен и начинается с «00».

### Strengths

- `replace_payment_stages` после раунда 1 следует «сначала все проверки, потом записи»
  (`src/bulat/services/orders.py:178-190`): удаляемые и сменившие долю этапы собраны до первой правки, одна выборка
  `IN (...)` проверяет все сразу; отказ не оставляет в сессии изменённых соседей. Сравнение `item.share != stage.share` —
  по `Decimal`, поэтому `0.70` против `0.7` верно не считается сменой доли (тест `tests/test_services_orders.py:49-50`).
- Отвязка отменённых счетов идёт ORM-присваиванием внутри `acting`, без `update()` — глобальное правило журнала соблюдено, и
  это закреплено тестом на запись журнала (`tests/test_services_orders.py:66-68`).
- Валидация в `_invoice_values` (`src/bulat/services/invoices.py:29-47`) выполняется до `acting` — неудачный вызов не
  открывает действие и не пишет журнал.
- `invoice_paid` одной выборкой с `JOIN` и `IN`, словарь заранее заполнен нулями — «нет строк → 0» без отдельной ветки.
- Тесты проверяют поведение через настоящие сервисы (`import_statement` → `allocate_operation` → `invoice_paid`, помощник
  `_pay` в `tests/test_invoices.py:47-51`), без моков; состояние оплаты сверяется после каждого платежа, а не на литералах.

### Issues

#### Critical (Must Fix)

Нет.

#### Important (Should Fix)

Нет.

#### Minor (Nice to Have)

1. `src/bulat/services/invoices.py:73` вместе с `:34-35` — срок этапа по умолчанию проходит ту же проверку
   `due_date < issued_on`. Счёт по просроченному этапу (срок этапа 10.11, выставляем 15.11) без явного `due_date` получит
   `invalid_due_date`, хотя пользователь срок не задавал. По букве брифа поведение верное (оба правила в нём есть), поэтому
   это вопрос к плану, а не к исполнителю. Как чинить, если контроллер согласен: для срока по умолчанию брать
   `max(stage.due_date, issued_on)` или не ставить срок; явный `due_date` проверять как сейчас.
2. `src/bulat/services/invoices.py:130` — `order_by(Invoice.number)` сортирует строку: при одной дате `"10"` идёт раньше
   `"2"`. Бриф говорит «по `number`», тест (`tests/test_invoices.py:121-127`) различает только даты. Как чинить: вторичный
   ключ `func.length(Invoice.number), Invoice.number` или оставить и уточнить в плане, что порядок номеров лексический.
3. `src/bulat/services/invoices.py:69-72` — остаток последнего этапа считается по текущим долям остальных этапов в момент его
   выставления. Если последний этап выставлен первым, а затем два ещё не выставленных этапа перераспределили доли между собой
   (сумма долей та же — `replace_payment_stages` это разрешает), сумма `q2` по ним может сдвинуться на копейку, и итог счетов
   разойдётся с ценой. Сценарий редкий, формула — дословно бриф. Как чинить, если нужно: в `create_stage_invoice` для
   последнего этапа брать `gross − Σ amount` уже выставленных живых счетов по этапам плюс `q2(gross × share)` невыставленных,
   либо зафиксировать ограничение в плане.
4. `src/bulat/services/invoices.py:92-95` — две подряд проверки с одинаковым исходом `invalid_status_transition`; первая
   полностью покрыта второй. Оставить одну: `if invoice.status not in {DRAFT, ISSUED}: raise ...`.
5. `src/bulat/services/invoices.py:29-41` — ручной `number` не проверяется: пустая строка или `"015"` при существующем `"15"`
   примутся (уникальность — по строке). Как чинить: `number.strip()` и отказ `invalid_number` на пустой; ведущие нули — на
   усмотрение плана.
6. `src/bulat/services/orders.py:19` — `Invoice` добавлен в конец алфавитного списка импортов моделей. Косметика: поставить
   по алфавиту.
7. Отчёт исполнителя (`task-5-report.md`) — полный прогон и проверка SBOM исполнителем не выполнены (PostgreSQL
   `pg_ctl ... error code 87`, `uv` — `Access is denied` на кэш). Зелёный прогон `226 passed` есть только в замере
   контроллера и обёртке раунда 1. Это пробел среды исполнителя, не кода; контроллеру — держать в уме при приёмке.
8. Вывод полного прогона не чистый: `226 passed, 1 warning` — `StarletteDeprecationWarning` из
   `.venv/Lib/site-packages/fastapi/testclient.py:1` (`httpx` с `starlette.testclient`). Задача 5 его не вносит (её файлы
   не трогают API), это долг окружения; завести в BACKLOG или заглушить фильтром в `pyproject.toml` отдельной задачей.

### Assessment

**Task quality:** Approved

**Reasoning:** Все интерфейсы и тесты брифа реализованы дословно, ошибка «отказ оставлял правку соседнего этапа» исправлена
порядком «проверки до записей» и закреплена тестом, журнал не обходится; оставшиеся находки — Minor: уточнения плана
(срок по умолчанию у просроченного этапа, лексический порядок номеров, копейка при перераспределении долей) и косметика.

VERDICT KEEP | spec ✅ | quality Approved
