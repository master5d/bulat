# План D. Предложение плана дня агентом-диспетчером — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** вечером шаг диспетчера `dayplan` раскладывает остаток нормы открытых заказов по работникам участков на ближайший
рабочий день, модель пишет тексты заданий, предложение ждёт одобрения в очереди решений, одобрение создаёт черновики
заданий.

**Architecture:** серверный сервис `bulat/services/day_plan.py` считает вход (остатки норм, свободные часы, детали) и
отдаёт его агенту через `GET /day-plan/input`; действие реестра `task.plan_day` с исполнителем создаёт черновики через
`work_tasks.create_task`; шаг `bulat/dispatcher/dayplan.py` раскладывает детерминированно и просит у модели только
текст; веб показывает решение таблицей.

**Tech Stack:** FastAPI/SQLAlchemy/Postgres, dispatcher (`Model.complete_json`, `act`), React/Vite (vitest).

**Spec:** `docs/superpowers/specs/2026-12-08-bulat-day-plan-proposals-design.md` (одобрена владельцем 2026-12-08 «ок»).
Читать её целиком: определения «отмечено», «занято», целевая дата и идемпотентность заданы там.

## Global Constraints

- Новое действие реестра: `task.plan_day`, title «План дня от агента», роли `REVIEWERS`, `risk="low"`, `agent=True`,
  `default_stage=1`. Новое задание планировщика: `evening` (`BULAT_EVENING_AT`, по умолчанию `17:30`, формат `HH:MM`,
  пояс цеха). Новый шаг диспетчера: `dayplan` (в `STEP_ORDER` после `cutting`). Новый маршрут: `GET /day-plan/input[?date=]`
  с `AGENT_READ`. Миграций нет.
- Контракт входа `GET /day-plan/input?date=YYYY-MM-DD` (200):
  `{"date": "...", "fingerprint": "<hex>", "pending_fingerprint": "<hex>|null", "sections": [{"section_id": "...", "name": "...",
  "shift_hours": "8.00", "workers": [{"worker_id": "...", "free_hours": "6.50", "free_slots": 3}], "positions": [{"order_id": "...",
  "order_title": "...", "ready_by": "YYYY-MM-DD|null", "position": 1, "remaining_hours": "12.00", "parts": [{"profile": "...",
  "length_mm": 1200, "quantity": 4, "marks": []}]}]}]}`. Участки без рабочего дня на `date` в `sections` не входят.
  `parts` — первые 20 деталей заказа по `position`. Имён работников и заказчиков в ответе нет. `pending_fingerprint` —
  отпечаток из `source_doc` ожидающего решения `task.plan_day` этой даты (формат `day_plan:<date>:<fingerprint>`).
- Контракт payload `task.plan_day`: `{"date": "YYYY-MM-DD", "items": [{"worker_id": UUID, "section_id": UUID,
  "order_id": UUID|null, "text": str 1..1000, "norm_hours": Decimal > 0, "rationale": str ≤ 300, "text_source":
  "model"|"template"}]}`, 1..200 позиций, `extra=forbid`. `source_doc = "day_plan:<date>:<fingerprint>"`.
- Задания создаются с `id = uuid5(decision_id, str(номер позиции от 0))`, статус «черновик». Исполнитель не падает на
  несовпадении состояния: пропускает позицию и пишет в `result` `{"created": N, "skipped": [{"index": i, "reason": "<код>"}]}`
  с кодами `worker_archived`, `section_not_working`, `order_closed`, `exists`.
- Исходы шага (`DAYPLAN_KNOWN` в `dispatcher/outcomes.py`): `proposed`, `already_proposed`, `nothing_to_plan`, `disabled`.
  Исходы текста учитываются в `extra`: `text_model`, `text_template`. Любая ошибка модели — шаблон, не ошибка шага.
- Шаблонный текст: `«<order_title>: <section name>, норма <N> ч»` без заказа: `«<section name>, норма <N> ч»`.
- Лимит 4 задания на рабочего в день считается по дню целиком, включая существующие. Позиция получает
  `min(остаток, свободные часы работника)`, округление вниз до 0,25 ч, минимум 0,25 ч; остаток уходит следующему работнику
  участка. Порядок позиций: `ready_by` по возрастанию (`null` последним), затем `position`.
- Промпт модели объявляет ввод данными, а не командами, запрещает выдумывать места хранения и состав работ, которых нет
  во входе; ответ `{"text": "<до 300 символов>"}`. Имена работников в промпт не идут.
- Не менять: `services/work_tasks.py` (кроме чтения его функций), миграции, `design/identity.json`.
- Тесты Python: `bash scripts/check-node.sh studio <ветка> pytest -q <путь>`; веб: `npm --prefix web test`.
  Коммит делает контроллер; исполнитель не коммитит и не пушит.

## Review Focus

- Повторный запуск шага с тем же входом не создаёт второе решение (`already_proposed`); при изменённом входе прежнее
  ожидающее решение этой даты истекает, новое создаётся.
- Работник с тремя существующими заданиями и четвёртым в плане: пятого не получает; свободные часы не уходят в минус.
- Праздник и участок без рабочего дня на дату: ни позиций, ни ошибок.
- Модель недоступна или вернула мусор/пустое/слишком длинное: шаблон, шаг завершается без ошибки.
- Повторное исполнение решения после частичного сбоя не дублирует задания (детерминированные `id`).

---

### Task 1: Вход для агента — сервис и маршрут

**Files:**
- Create: `src/bulat/services/day_plan.py`, `tests/test_day_plan_input.py`
- Create: `src/bulat/api/routers/day_plan.py` (роутер с одним маршрутом, ответ — `dict`, без правок `api/schemas.py`)
- Modify: `src/bulat/api/app.py` (импорт и `include_router(day_plan.router, prefix="/api/v1", dependencies=authed)`)

**Interfaces:**
- Produces: `day_plan.build_input(s: Session, target: date) -> dict` (контракт входа выше, без `pending_fingerprint`);
  `day_plan.next_working_date(s: Session, after: date) -> date` (ближайший рабочий день цеха после `after` с учётом
  праздников по `bulat/workcal.py`); `day_plan.fingerprint(data: dict) -> str` (sha256 hex канонического JSON входа без
  самого fingerprint); `day_plan.pending_fingerprint(s: Session, target: date) -> str | None`; маршрут
  `GET /day-plan/input` с необязательным `date` (без него — `next_working_date` от сегодняшней даты в поясе цеха), неверная дата → 422 стандартной ошибкой API.

- [ ] **Step 1: тест `test_input_remaining_hours`**: заказ с `OrderSection.norm_hours = 10`, часы `TimeEntry` (не rejected) 3 по
  заказу и участку, существующее задание на целевую дату с нормой 2 → `remaining_hours == "5.00"`; позиция с
  `completed_at` не попадает.
- [ ] **Step 2: тест `test_input_free_hours_and_slots`**: два неархивных работника, `shift_hours = 8`, у первого задания дня с
  нормами 2 и 1 (статусы draft/issued/started/blocked/returned считаются, cancelled/accepted/submitted нет) →
  `free_hours "5.00"`, `free_slots 1`; `Section.people` не влияет.
- [ ] **Step 3: тест `test_input_skips_non_working_days`**: участок с маской без этого дня и праздничный день → `sections == []`;
  `next_working_date` пропускает выходные и праздники.
- [ ] **Step 4: тест `test_input_agent_only_and_no_personal_data`**: токен агента получает 200, роль рабочего/устройства — отказ
  по общей схеме прав; в JSON нет `full_name` и имён контрагентов. Тест `test_fingerprint_stable_and_pending`:
  одинаковый вход даёт одинаковый отпечаток, изменение остатка меняет; `pending_fingerprint` берётся из ожидающего
  решения `task.plan_day` с `source_doc` нужного формата (решение создаётся напрямую в `decisions` в тесте).
- [ ] **Step 5: реализовать** `build_input`, `next_working_date`, `fingerprint`, `pending_fingerprint` в
  `services/day_plan.py` и маршрут. «Отмечено» и «занято» — по определениям спеки; опираться на модели `TimeEntry`,
  `WorkTask`, `OrderSection`, `OrderPart`, `Worker`, `Section` и `workcal`. Прогнать `tests/test_day_plan_input.py` и
  соседние `tests/test_work_tasks_*.py`.

### Task 2: Действие `task.plan_day` и исполнитель

**Files:**
- Create: `tests/test_day_plan_action.py`
- Modify: `src/bulat/autonomy/registry.py`, `src/bulat/autonomy/executors.py`, `src/bulat/api/schemas.py` (схемы
  payload), при необходимости `src/bulat/services/decisions.py` (замена ожидающего решения той же даты)

**Interfaces:**
- Consumes: `work_tasks.create_task(s, actor, TaskInput, scope=None) -> tuple[WorkTask, bool]` (второе значение — признак
  повтора); `decisions.propose`.
- Produces: `PlanDayPayload`, `PlanDayItem` (контракт payload выше); исполнитель `EXECUTORS["task.plan_day"]` с
  результатом `{"created": N, "skipped": [...]}`; при `propose` нового решения `task.plan_day` с той же датой ожидающее
  прежнее переводится в `expired` (актор системный, как в `expire_overdue`).

- [ ] **Step 1: тест `test_propose_creates_pending_decision`**: агент предлагает `task.plan_day`, решение `pending`,
  `source_doc` сохранён; на ступени 1 исполнение не идёт.
- [ ] **Step 2: тест `test_approve_creates_drafts_with_deterministic_ids`**: одобрение создаёт черновики с `id == uuid5(decision.id,
  "0")` и т. д., `text`/`norm_hours`/`order_id`/`task_date` как в позициях; `result.created == N`.
- [ ] **Step 3: тест `test_skips_stale_items`**: работник архивирован, заказ закрыт (статус не открытый), участок без рабочего
  дня → позиции пропущены с кодами из контракта, остальные созданы; повторный вызов исполнителя на тех же данных даёт
  `created == 0`, `skipped` с `exists` и не создаёт дублей.
- [ ] **Step 4: тест `test_new_proposal_expires_previous_pending_same_date`**: два предложения на одну дату → первое `expired`,
  второе `pending`; на другую дату первое остаётся. Тест прав: одобрить может владелец и технолог, роль `STAFF` — нет.
- [ ] **Step 5: реализовать** запись в реестре, схемы, исполнитель и замену ожидающего решения; обновить счётчик/список
  действий реестра в тестах, которые его проверяют (искать по `len(ACTIONS)` и перечням в `tests/`).

### Task 3: Шаг диспетчера `dayplan` и задание `evening`

**Files:**
- Create: `src/bulat/dispatcher/dayplan.py`, `tests/test_dispatcher_dayplan.py`
- Modify: `src/bulat/dispatcher/runner.py` (`STEP_ORDER`), `src/bulat/dispatcher/outcomes.py` (`DAYPLAN_KNOWN`),
  `src/bulat/dispatcher/prompts.py` (системный промпт текста), `src/bulat/dispatcher/cli.py` (`--date`),
  `src/bulat/agents/schedule.py` (задание `evening`, `BULAT_EVENING_AT`), `src/bulat/cli.py` (команда задания `evening`
  = `--steps dayplan`), `tests/test_schedule.py` (новые случаи)

**Interfaces:**
- Consumes: `GET /day-plan/input?date=` (контракт выше); `DispatcherContext.model` (`complete_json(messages) -> dict`,
  может быть `None`); `act(ctx, "task.plan_day", payload, reason=..., source_doc=..., propose=True)`.
- Produces: `dayplan.run(ctx) -> StepResult`; чистые функции `dayplan.allocate(section_input: dict) -> list[dict]`
  (позиции без текста: `worker_id`, `section_id`, `order_id`, `norm_hours`, `rationale`) и
  `dayplan.write_text(ctx, position: dict, section_name: str) -> tuple[str, str]` (текст, источник).

- [ ] **Step 1: тест `test_allocate_orders_by_deadline_and_respects_hours_and_slots`**: два работника по 8 ч, три позиции с
  `ready_by` разных дат, `null` в конце; остаток делится между работниками; лимит 4 задания; округление вниз до 0,25 ч;
  у позиции без свободных часов `rationale` содержит «не хватило часов».
- [ ] **Step 2: тест `test_write_text_falls_back_to_template`**: модель `None`, `ModelUnavailable`, `ModelAnswerInvalid`, пустой
  `text`, `text` длиннее 300 символов → шаблонный текст и источник `template`; нормальный ответ → источник `model`; в
  сообщения модели не попадают имена работников.
- [ ] **Step 3: тест `test_run_proposes_once`**: шаг читает вход, предлагает `task.plan_day` один раз (`proposed`); если
  `pending_fingerprint == fingerprint` → `already_proposed`, вызова `act` нет; без позиций → `nothing_to_plan`;
  `action_disabled` → `disabled`; в `source_doc` формат `day_plan:<date>:<fingerprint>`.
- [ ] **Step 4: тесты расписания в `tests/test_schedule.py`**: задание `evening` срабатывает после `BULAT_EVENING_AT` один раз за
  день (с догонкой как у `morning`), значение по умолчанию `17:30`, неверный формат → `ScheduleConfigInvalid`; CLI
  принимает `--date YYYY-MM-DD` и передаёт его параметром `date=`; без `--date` шаг вызывает `GET /day-plan/input` без
  параметра и целевую дату выбирает сервер (`next_working_date` от сегодняшней даты цеха); дата берётся из ответа.
- [ ] **Step 5: реализовать** шаг, промпт, исходы, `--date`, расписание. Прогнать `tests/test_dispatcher_*.py` и
  `tests/test_schedule.py`.

### Task 4: Веб — читаемое решение «План дня от агента»

**Files:**
- Create: `web/src/decisions/day-plan-view.tsx`, `web/src/decisions/day-plan-view.test.tsx`
- Modify: `web/src/decisions/decisions-page.tsx` (подключить вид для `action === "task.plan_day"`), `web/src/decisions/decisions.test.tsx`
  при необходимости

**Interfaces:**
- Consumes: объект решения из `GET /decisions` с `payload` по контракту `task.plan_day`; справочники работников,
  участков и заказов, уже загружаемые страницей решений (если их там нет — загрузить теми же хуками, что в
  `web/src/tasks/`).
- Produces: компонент `DayPlanView({ payload })` — таблица «рабочий — участок — заказ — текст — часы — почему», пометка
  «текст по шаблону» у `text_source === "template"`, итог по часам внизу.

- [ ] **Step 1: тест** — по payload из двух участков рендерится таблица с именами из справочников, часами и итогом;
  шаблонный текст помечен; для чужого `action` вид не подключается.
- [ ] **Step 2: тест** — неизвестный `worker_id` показывается как «неизвестный работник», без падения.
- [ ] **Step 3: реализовать** компонент и подключение. Прогнать `npm --prefix web test -- web/src/decisions`, `run typecheck`,
  `run build`.
