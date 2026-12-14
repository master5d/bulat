# План 53. Задания рабочему на день и причины простоев — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** офис выдаёт рабочему задания на день (с заказом или без), рабочий на планшете участка или телефоне жмёт «Начал»,
«Сдал» или «Не могу» с причиной, офис или мастер принимает; отчёт показывает часы работы, простоя и ожидания приёмки и
распределение причин.

**Architecture:** новые таблицы `work_tasks` и `block_reasons`; `time_entries.order_id` становится необязательным, отметка
получает `task_id`; сервис `bulat/services/work_tasks.py` держит переходы статусов и создаёт отметки времени через
существующий `submit_time_entry`; рабочее окно дня считает чистый модуль `bulat/workwindow.py`; отчёт —
`bulat/services/task_report.py`. Веб: раздел кабины `web/src/tasks/`, блок заданий в приложении рабочего
(`web/src/worker/`), приёмка у мастера, справочник причин и начало смены в настройках.

**Tech Stack:** FastAPI/SQLAlchemy/Alembic/Postgres, React/Vite (vitest), `@desops/ui-kit`, IndexedDB-очередь рабочего.

**Spec:** `docs/superpowers/specs/2026-12-08-bulat-worker-day-tasks-design.md` (одобрен владельцем 2026-12-08 «да»).

## Global Constraints

- Имена контракта (не переименовывать, на них опираются соседние задачи): таблицы `work_tasks`, `block_reasons`; модели
  `WorkTask`, `BlockReason`; перечисление `TaskStatus` в `bulat/domain.py` со значениями `draft`, `issued`, `started`,
  `submitted`, `accepted`, `blocked`, `returned`, `cancelled`; сервисы `bulat/services/work_tasks.py`,
  `bulat/services/task_report.py`; модуль `bulat/workwindow.py`; веб-каталог `web/src/tasks/`.
- Поля `work_tasks`: `id` (UUID с клиента), `worker_id`, `section_id`, `order_id` (null), `task_date`, `position`, `text`
  (1–1000), `norm_hours` numeric(6,2) null и > 0, `status`, `issued_by` (FK users, null), `issued_at`, `started_at`,
  `submitted_at`, `accepted_by` (FK users, null), `accepted_at`, `blocked_reason_id` (FK block_reasons, null),
  `blocked_note` (≤ 1000), `blocked_at`, `return_note` (≤ 1000), `carried_from` (FK work_tasks, null), `created_at`.
  Поля `block_reasons`: `id`, `code` (уникальный, ≤ 64), `name` (≤ 255), `position`, `active`, `requires_note` (bool).
- Миграция одна: `migrations/versions/0025_work_tasks.py` (`revision = "0025"`, `down_revision = "0024"`), обратимая.
  Она же: `time_entries.order_id` nullable, `time_entries.task_id` (FK work_tasks, null),
  `CHECK (order_id IS NOT NULL OR task_id IS NOT NULL)`; `shop_settings.shift_start` (Time, null); засев пяти причин с
  кодами `no_parts` «Нет деталей или материала», `drawing_error` «Ошибка в чертеже», `wrong_task` «Неверное задание»,
  `equipment_busy` «Занято оборудование», `other` «Другое» (`requires_note = true` только у `other`). Существующие
  миграции не менять. При `downgrade` строки без заказа удаляются до возврата NOT NULL.
- Переходы статусов — только в `work_tasks.py`, недопустимый переход — ошибка `TaskTransitionInvalid`
  (`task_transition_invalid`, 409, `detail = {"status": "<текущий>"}`):
  `draft → issued`; `issued → started | blocked | cancelled`; `started → submitted | blocked | cancelled`;
  `submitted → accepted | returned | cancelled`; `returned → started | blocked | cancelled`; `blocked → issued | cancelled`;
  `draft → cancelled`. Перенос (`carry`) разрешён из `issued`, `started`, `blocked`, `returned`: старое задание становится
  `cancelled`, новое создаётся `issued` на новую дату с `carried_from`. Правка полей — только в `draft` и `issued`.
- У рабочего не больше одного задания в `started` (`TaskAlreadyStarted`, `task_already_started`, 409,
  `detail = {"task_id": "<id>"}`); проверка под той же advisory-блокировкой по рабочему, что в `submit_time_entry`.
- Время. Отрезок работы закрывается при `submit`, при `block` из `started`, при `carry` и `cancel` из `started`. Отметка
  создаётся вызовом `submit_time_entry` с `task_id`, `order_id` задания (может быть `None`), `section_id` задания,
  `started_at = task.started_at`, `ended_at` из запроса. Идентификатор отметки `entry_id` приходит в запросе. Ноль
  оплачиваемых часов после вычета перерывов — отметка не создаётся, переход выполняется. Любой другой отказ
  `submit_time_entry` (пересечение, будущее, больше 24 ч) отменяет переход целиком с той же ошибкой.
- Отметка без заказа допустима только со ссылкой на задание без заказа (`TimeEntryOrderRequired`,
  `time_entry_order_required`, 422). Отметки без задания работают как раньше.
- Приёмка `accept` утверждает ожидающие (`pending`) отметки задания, если принимающий вправе их утверждать (не свои
  отметки мастера); `return` отметки не трогает; `reject_entry` статус задания не меняет.
- Права. Чтение и изменение заданий — `ANY_HUMAN`; мастер ограничен своим участком через существующий `StaffScope`
  (`SectionForbidden`). Мастер не принимает и не возвращает задание, выданное ему самому как рабочему
  (`TaskOwnAcceptance`, `task_own_acceptance`, 403). Справочник причин — `OWNER`. Устройства: рабочий действует только за
  себя, планшет — только по заданиям своего участка (как в `submit_worker_time_entry`). Агент и MCP доступа не получают.
- Реестр: тринадцать действий, `risk="low"`, `agent=False`: `task.create`, `task.update`, `task.issue`, `task.carry`,
  `task.cancel`, `task.unblock`, `task.accept`, `task.return` — `ANY_HUMAN`; `block_reason.create`,
  `block_reason.update` — `OWNER`; `task.start`, `task.submit`, `task.block` — `FLOOR`, только устройства. Счётчик
  `len(ACTIONS)` в `tests/test_registry.py` — 102 → 110 после задачи 2 (восемь действий: `task.create`, `task.update`,
  `task.issue`, `task.carry`, `task.cancel`, `task.unblock`, `block_reason.create`, `block_reason.update`) → 115 после
  задачи 3 (остальные пять). Действие заносится в реестр в той же задаче, что его маршрут и сценарий. В
  `tests/test_journal_completeness.py` итогом десять сценариев в `SCENARIOS`, три действия устройств в `DEVICE_ONLY` и
  в `test_every_device_action_journaled`.
  `test_route_completeness` требует ровно одно действие на изменяющий маршрут.
- Числа и даты в JSON — через `entity()` / `fixed()` / `json_value()` из `bulat/api/serialize.py`, часы строкой с двумя
  знаками.
- Python-тесты на этой машине не идут. Из корня worktree:
  `bash scripts/check-node.sh studio day-tasks pytest -q <пути>`, успех — последняя строка
  `REMOTE_RC=0`. Веб: `npm --prefix web test`, `npm --prefix web run typecheck`, `npm --prefix web run build`.
- UI — по `DESIGN.md` и скиллу `desops-architect`: семантические токены, `@desops/ui-kit`, тексты только в
  `web/src/i18n/ru.ts`. Рабочие кнопки на планшете — крупные, как у таймера.
- Данные тестов и демо вымышленные; имён, сумм и порогов реального цеха в репозитории нет.
- README правится в той же задаче, что меняет поведение.
- Не цели: общий монитор цеха, печатный лист плана, рекомендации по заданиям, автоматическое планирование, новая схема
  оплаты, несколько смен, оплата сдельщика за задание без заказа (начисление 0, часы видны).

## Review Focus

1. Задание, начатое вчера и сданное сегодня: отрезок длиннее 24 ч отвергается целиком, статус остаётся `started`; с
   присланным временем окончания в пределах дня начала проходит и отметка ложится на день начала.
2. Повтор действия устройства из офлайн-очереди (тот же `entry_id`, то же время): второй ответ 200, задание и отметка
   не дублируются; повтор `start` с тем же временем — 200, с другим — 409.
3. Отметка без заказа нигде не роняет чтение: экономика заказа, сводка рабочего на устройстве, список дня у мастера,
   утверждение дня, отказ в отметке, демо-засев, расчёт зарплаты по окладу (часы входят в отмеченные).
4. Два устройства: рабочий начал задание на планшете и остановил таймер на телефоне с пересекающимся временем — вторая
   пришедшая отметка отвергается `time_entry_overlap`, статус задания при отказе не меняется, действие попадает в список
   отклонённого на устройстве.
5. Границы ролей: мастер не видит и не меняет задания чужого участка и не принимает своё; планшет не действует по
   заданию другого участка; рабочий не видит чужие задания и черновики.

---

### Task 1: Схема, отметка без заказа, начало смены

**Files:**
- Create: `migrations/versions/0025_work_tasks.py`, `src/bulat/workwindow.py`, `tests/test_work_tasks_schema.py`,
  `tests/test_workwindow.py`
- Modify: `src/bulat/domain.py`, `src/bulat/db/models.py`, `src/bulat/errors.py`, `src/bulat/services/time_entries.py`,
  `src/bulat/services/worker_app.py`, `src/bulat/services/reports.py`, `src/bulat/services/settings.py`,
  `src/bulat/api/schemas.py`, `src/bulat/api/routers/settings.py`, `src/bulat/api/routers/time_entries.py`,
  `src/bulat/costing.py`, `tests/test_time_entries.py`, `README.md`

**Interfaces — Produces:**
- `TaskStatus` (`StrEnum`) в `bulat/domain.py`; `Entry.order_id: UUID | None`.
- Модели `WorkTask`, `BlockReason` (стиль `OrderMaterialLine`: `uuid_col`, `active_history=True`, `enum_type`), поля из
  Global Constraints; `TimeEntry.order_id: Mapped[UUID | None]`, `TimeEntry.task_id: Mapped[UUID | None]`;
  `ShopSettings.shift_start: Mapped[time | None]`.
- `TimeEntryInput.order_id: UUID | None`, новое поле `task_id: UUID | None = None`. `submit_time_entry`: при
  `order_id is None` требует `task_id` задания без заказа, иначе `TimeEntryOrderRequired`; проверки статуса заказа
  выполняются только при заказе.
- `PUT /shop` принимает `shift_start` (`"HH:MM"` или `null`), `GET /shop` его отдаёт.
- `bulat/workwindow.py` (чистые функции, без сессии):
  `work_window(day: date, shift_start: time, shift_hours: Decimal, breaks: Sequence[tuple[time, time]], tz: ZoneInfo)
  -> tuple[datetime, datetime]` — конец = начало + `shift_hours` + сумма перерывов, попавших в окно;
  `working_hours_between(a: datetime, b: datetime, *, windows: Callable[[date], tuple[datetime, datetime] | None])
  -> Decimal` — сумма пересечений `[a, b]` с окнами дней, два знака; `windows` возвращает `None` для нерабочего дня.

- [ ] **Step 1: Тесты.** `tests/test_work_tasks_schema.py`: миграция вверх и вниз на базе с отметками; отметка без заказа
  и без задания — отказ ограничения; пять причин засеяны, `requires_note` только у `other`. `tests/test_time_entries.py`:
  отметка без заказа с заданием без заказа проходит; без задания — 422 `time_entry_order_required`; с заданием, у
  которого заказ есть, — 422. Чтение не падает на отметке без заказа: `worker_summary` (в строке `order_id: null`,
  `order_number: ""`), `list_day_entries`, `approve_day`, `reject_entry`, `order_economics_on` (отметка не входит ни в
  один заказ), расчёт оклада (часы входят в `month_marked_hours`). `tests/test_workwindow.py`: окно с обедом внутри;
  `working_hours_between` через ночь даёт только часы в окнах; через выходной — 0 за выходной; `a > b` — 0.
- [ ] **Step 2:** `bash scripts/check-node.sh studio day-tasks pytest -q tests/test_work_tasks_schema.py tests/test_workwindow.py` — FAIL.
- [ ] **Step 3:** реализация: домен, модели, миграция, ошибки, `submit_time_entry`, чтения, настройки цеха, `workwindow`.
- [ ] **Step 4:** те же тесты и `tests/test_time_entries.py`, `tests/test_api.py`, `tests/test_migrations.py`,
  `tests/test_costing.py`, `tests/test_economics.py` — PASS. README: абзац об отметке без заказа и о начале смены.
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 2: Сервис заданий, маршруты кабины, справочник причин

**Files:**
- Create: `src/bulat/services/work_tasks.py`, `src/bulat/api/routers/work_tasks.py`, `tests/test_work_tasks.py`
- Modify: `src/bulat/errors.py`, `src/bulat/api/schemas.py`, `src/bulat/api/app.py`, `src/bulat/autonomy/registry.py`,
  `tests/test_registry.py`, `tests/test_journal_completeness.py`, `tests/factories.py`, `README.md`

**Interfaces — Consumes:** модели и `TaskStatus` задачи 1, `StaffScope` и `scope_of` как в `routers/time_entries.py`.

**Interfaces — Produces** (все функции — `(s: Session, actor: Actor, …, scope: StaffScope | None = None)`):
- `create_task(…, data: TaskInput) -> tuple[WorkTask, bool]` — `TaskInput(id, worker_id, section_id, order_id | None,
  task_date, text, norm_hours | None)`; статус `draft`, `position` — следующий в дне рабочего; повтор того же `id` с теми
  же полями — `(task, False)`, с другими — `TaskConflict` (`task_conflict`, 409). Заказ — не черновик и не закрытый.
- `update_task(…, task_id, changes: dict) -> WorkTask` — ключи `worker_id`, `section_id`, `order_id`, `task_date`,
  `text`, `norm_hours`, `position`.
- `issue_tasks(…, task_ids: list[UUID], user_id: UUID, now: datetime) -> list[WorkTask]` — все или ни одного.
- `unblock_task`, `cancel_task(…, task_id, ended_at: datetime | None, entry_id: UUID | None)`,
  `carry_task(…, task_id, new_id: UUID, task_date: date, ended_at, entry_id) -> WorkTask` (возвращает новое задание).
  Для `started` `ended_at` и `entry_id` обязательны (`TaskEndRequired`, `task_end_required`, 422).
- `list_tasks(s, *, scope, task_date: date, section_id: UUID | None) -> list[WorkTask]`;
  `list_tails(s, *, scope, before: date, section_id: UUID | None) -> list[WorkTask]` — статусы `issued`, `started`,
  `blocked`, `returned` с `task_date < before`; `list_awaiting(s, *, scope, section_id: UUID | None)` — `submitted`.
- `list_reasons(s, *, active_only: bool)`, `create_reason(…, code, name, requires_note)`,
  `update_reason(…, reason_id, changes)` (ключи `name`, `position`, `active`, `requires_note`; `code` не меняется).
- Ошибки: `TaskTransitionInvalid`, `TaskAlreadyStarted`, `TaskConflict`, `TaskEndRequired`, `TaskOwnAcceptance`.
- Маршруты (`/api/v1`): `GET /tasks?date=&section_id=` → `{"date", "tasks": [...], "tails": [...], "awaiting": [...]}`;
  `POST /tasks` (201 / 200 на повтор, `task.create`); `PATCH /tasks/{id}` (`task.update`); `POST /tasks/issue`
  `{ids}` (`task.issue`); `POST /tasks/{id}/unblock` (`task.unblock`); `POST /tasks/{id}/cancel` `{ended_at?, entry_id?}`
  (`task.cancel`); `POST /tasks/{id}/carry` `{id, task_date, ended_at?, entry_id?}` (201, `task.carry`);
  `GET /block-reasons?all=` (чтение `ANY_HUMAN`); `POST /block-reasons` (201, `block_reason.create`);
  `PATCH /block-reasons/{id}` (`block_reason.update`). Задание в ответе: все поля модели плюс `worker_name`,
  `order_number` (или `null`), `section_name`, `blocked_reason_name`, `hours` (сумма неотклонённых отметок, два знака).
- `tests/factories.py`: `make_task(session, worker, section, *, order=None, task_date, status=TaskStatus.ISSUED, …)`.

- [ ] **Step 1: Тесты** `tests/test_work_tasks.py`: полный путь `draft → issued → cancelled`; каждый недопустимый переход
  из таблицы Global Constraints — 409 с текущим статусом; правка в `started` — 409; `issue` пачкой с одним чужим
  заданием у мастера — отказ всей пачки; перенос `issued` создаёт новое `issued` с `carried_from`, старое `cancelled`;
  перенос и снятие `started` без `ended_at` — 422, с ним — создаётся отметка; задание на закрытый заказ и на
  заказ-черновик — отказ; задание без заказа создаётся; мастер: свой участок — 201, чужой — 403, в `GET /tasks` чужих
  нет; `staff` и `technologist` — 201; причины: владелец создаёт и выключает, `staff` — 403, выключенная не отдаётся
  без `all=1`, `code` не меняется; хвосты — только прошлые дни и только четыре статуса. Счётчик реестра 110; восемь
  сценариев в `SCENARIOS`.
- [ ] **Step 2:** прогон `tests/test_work_tasks.py` — FAIL.
- [ ] **Step 3:** реализация. Действия `task.accept`, `task.return`, `task.start`, `task.submit`, `task.block` и их
  маршруты — в задаче 3, здесь их нет.
- [ ] **Step 4:** `tests/test_work_tasks.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py` — PASS
  (`test_route_completeness` живёт в `tests/test_registry.py`). README: раздел «Задания рабочему»
  (статусы, переходы, права, маршруты кабины).
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 3: Действия рабочего, приёмка, время

**Files:**
- Create: `tests/test_work_tasks_floor.py`
- Modify: `src/bulat/services/work_tasks.py`, `src/bulat/api/routers/work_tasks.py`, `src/bulat/api/routers/worker.py`,
  `src/bulat/api/schemas.py`, `src/bulat/services/worker_app.py`, `src/bulat/errors.py`,
  `src/bulat/autonomy/registry.py`, `tests/test_registry.py`, `tests/test_journal_completeness.py`,
  `README.md`

**Interfaces — Consumes:** сервис и ошибки задачи 2; `submit_time_entry` и `TimeEntryInput` задачи 1.

**Interfaces — Produces:**
- `start_task(s, actor, task_id, *, worker_id: UUID, at: datetime, now: datetime) -> tuple[WorkTask, bool]` — из
  `issued` или `returned`; повтор с тем же `at` — `(task, False)`; `at` не в будущем (тот же допуск, что у отметок).
- `submit_task(s, actor, task_id, *, worker_id, entry_id: UUID, ended_at: datetime, quantity: Decimal | None,
  source: EntrySource, now) -> tuple[WorkTask, bool]`.
- `block_task(s, actor, task_id, *, worker_id, reason_id: UUID, note: str | None, at: datetime, entry_id: UUID | None,
  source, now) -> tuple[WorkTask, bool]` — из `issued`, `started`, `returned`; причина активна; `requires_note` без
  текста — `BlockNoteRequired` (`block_note_required`, 422); из `started` закрывает отрезок (`entry_id` обязателен).
- `accept_task(s, actor, task_id, *, user_id: UUID, scope, now) -> WorkTask`;
  `return_task(s, actor, task_id, *, note: str, scope) -> WorkTask` (`note` 1–1000).
- `worker_tasks(s, *, worker_id: UUID, on: date, section_id: UUID | None) -> list[dict]` в `worker_app.py` — задания
  рабочего на день в статусах `issued`, `started`, `submitted`, `returned`, `blocked`, по `position`; для планшета —
  только его участка; плюс начатые задания прошлых дней.
- Маршруты устройств (в `routers/worker.py`, зависимость `device_action(<действие>, DEVICES)`):
  `GET /worker/tasks?worker_id=&date=`; `POST /worker/tasks/{id}/start` `{worker_id?, at}`;
  `POST /worker/tasks/{id}/submit` `{worker_id?, entry_id, ended_at, quantity?}`;
  `POST /worker/tasks/{id}/block` `{worker_id?, reason_id, note?, at, entry_id?}`. Ответ — задание; 201 на первое
  выполнение, 200 на повтор. `GET /worker/block-reasons` — активные причины для устройства.
- Маршруты людей: `POST /tasks/{id}/accept` (`task.accept`), `POST /tasks/{id}/return` `{note}` (`task.return`).

- [ ] **Step 1: Тесты** `tests/test_work_tasks_floor.py`: рабочий со своим токеном начинает, сдаёт — создана отметка с
  `task_id`, часы за вычетом перерыва цеха, статус по автоутверждению участка; планшет своего участка — проходит, чужого
  — 403; рабочий по чужому заданию — 403; черновик рабочему не виден и не начинается; второе `start` при начатом —
  409 `task_already_started`; пять пунктов Review Focus как отдельные тесты; `block` из `issued` без отметки, из
  `started` с отметкой, `other` без текста — 422, выключенная причина — 422; `accept` утверждает ожидающие отметки и
  пишет `accepted_by`; мастер не принимает своё задание — 403; `return` с текстом → рабочий видит текст, новое `start`
  и `submit` дают вторую отметку; `reject_entry` по отметке задания статус не меняет; сдача с нулём оплачиваемых часов —
  `submitted` без отметки; задание без заказа: отметка с `order_id: null`, в экономике заказов её нет; сдельщик вводит
  `quantity` при сдаче. Счётчик реестра 115. Сценарии `task.accept`, `task.return` в `SCENARIOS`; три действия устройств в `DEVICE_ONLY` и в
  `test_every_device_action_journaled`.
- [ ] **Step 2:** прогон `tests/test_work_tasks_floor.py` — FAIL.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `tests/test_work_tasks_floor.py`, `tests/test_work_tasks.py`, `tests/test_journal_completeness.py`,
  `tests/test_registry.py`, `tests/test_time_entries.py` — PASS. README: действия
  рабочего, приёмка, правила времени.
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 4: Отчёт по заданиям

**Files:**
- Create: `src/bulat/services/task_report.py`, `tests/test_task_report.py`
- Modify: `src/bulat/api/routers/reports.py`, `README.md`

**Interfaces — Consumes:** `workwindow` задачи 1, модели, `cost_entries` из `bulat/costing.py`.

**Interfaces — Produces:**
- `task_report(s, *, date_from: date, date_to: date, worker_id: UUID | None, section_id: UUID | None,
  include_pay: bool) -> dict` со структурой:
  `{"from", "to", "counts": {"issued", "accepted", "cancelled", "blocked"}, "workers": [{"worker_id", "worker_name",
  "idle_hours", "worked_hours", "awaiting_hours", "norm_hours", "fact_hours"}], "reasons": [{"reason_id", "name",
  "count", "share"}], "no_order": {"hours", "wages"}}`. `counts.issued` — задания периода, побывавшие выданными
  (`issued_at` не пуст); `blocked` — задания с непустым `blocked_at`.
- Правила: `idle_hours` = сумма по дням рабочего `max(0, section.shift_hours − оплачиваемые часы неотклонённых отметок
  дня)`, только дни с заданием или отметкой, участок — рабочего; `worked_hours` — часы неотклонённых отметок заданий;
  `awaiting_hours` — `working_hours_between(submitted_at, accepted_at)` по принятым заданиям, окна — по
  `shop.shift_start`, `section.shift_hours`, `section.workdays_mask`, праздникам и перерывам цеха; при пустом
  `shift_start` — `null` (в вебе «задайте начало смены»); `norm_hours` и `fact_hours` — только по принятым заданиям с
  нормой; `share` — доля от числа «не могу», четыре знака; `no_order.wages` — зарплата с начислениями по утверждённым
  отметкам без заказа через `cost_entries`, при `include_pay=False` — `null`.
- `GET /reports/tasks?from=&to=&worker_id=&section_id=` — чтение `OFFICE`; `include_pay` только владельцу. Период не
  длиннее 366 дней (`ReportPeriodTooLong`, `report_period_too_long`, 422), `from <= to`.

- [ ] **Step 1: Тесты** `tests/test_task_report.py`: день с двумя заданиями по 2 ч при смене 8 ч — `idle 4.00`; день без
  заданий и отметок в простой не входит; переработка не даёт отрицательный простой; ожидание приёмки через ночь считает
  только часы окон; без `shift_start` — `awaiting_hours: null`; доли причин в сумме 1; факт против нормы игнорирует
  задания без нормы и непринятые; зарплата без заказа видна владельцу и `null` для `staff`; мастеру — 403; период 367
  дней — 422; отклонённая отметка не входит в часы.
- [ ] **Step 2:** прогон — FAIL. **Step 3:** реализация. **Step 4:** PASS; README: раздел об отчёте и формулах.
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 5: Веб кабины — раздел «Задания», причины, начало смены

**Files:**
- Create: `web/src/tasks/tasks-api.ts`, `web/src/tasks/tasks-page.tsx`, `web/src/tasks/task-form.tsx`,
  `web/src/tasks/tails-block.tsx`, `web/src/tasks/awaiting-block.tsx`, `web/src/tasks/tasks.test.tsx`,
  `web/src/settings/block-reasons-block.tsx`, `web/src/settings/block-reasons.test.tsx`
- Modify: `web/src/app/routes.tsx`, `web/src/app/app-shell.tsx`, `web/src/settings/shop-tab.tsx`,
  `web/src/settings/settings.test.tsx`, `web/src/i18n/ru.ts`, `README.md`

**Interfaces — Consumes:** маршруты задач 2 и 3 (`/tasks…`, `/block-reasons`), `PUT /shop` с `shift_start`.

**Interfaces — Produces:** типы `Task`, `TaskStatus`, `BlockReason` и функции запросов в `tasks-api.ts` (их использует
задача 6 и 7); маршрут кабины `/tasks`, пункт навигации «Задания» для всех ролей кабины.

- [ ] **Step 1: Тесты** (vitest, по образцу `web/src/ledger/` и `settings.test.tsx`): день по умолчанию — завтра по дню
  цеха; задания сгруппированы по рабочим, у группы сумма норм; «+ Задание» шлёт `POST /tasks` с клиентским `id`,
  участок по умолчанию — участок рабочего, «без заказа» шлёт `order_id: null`; «Выдать все черновики» шлёт все id
  черновиков одним запросом; хвосты: «Перенести» шлёт `carry` с новым `id` и выбранной датой, для начатого требует
  время окончания; «Снять» — `cancel`; блок «Ждут приёмки»: «Принять», «Вернуть» с обязательным текстом; ошибка сервера
  показывается текстом через `errorText`, введённое не теряется; справочник причин: добавить, переименовать, выключить,
  виден только владельцу; поле «Начало смены» сохраняется в `PUT /shop`, панель «Разбить по часам» подставляет его как
  начало смены.
- [ ] **Step 2:** `npm --prefix web test -- src/tasks src/settings` — FAIL. **Step 3:** реализация по наброску экрана из
  дизайна. **Step 4:** те же тесты, `npm --prefix web run typecheck`, `npm --prefix web run build` — PASS. README: абзац о
  разделе «Задания».
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 6: Веб рабочего и мастера — «Мои задания», приёмка

**Files:**
- Create: `web/src/worker/tasks-block.tsx`, `web/src/worker/task-actions.ts`, `web/src/worker/block-dialog.tsx`,
  `web/src/worker/tasks-block.test.tsx`, `web/src/worker/task-actions.test.ts`,
  `web/src/worker/master/task-acceptance.tsx`
- Modify: `web/src/worker/home-page.tsx`, `web/src/worker/queue.ts`, `web/src/worker/offline-cache.ts`,
  `web/src/worker/timer-page.tsx`, `web/src/worker/rejected-format.ts`, `web/src/worker/master/master-app.tsx`,
  `web/src/worker/master/master.test.tsx`, `web/src/worker/shell.test.tsx`, `web/src/i18n/ru.ts`, `README.md`

**Interfaces — Consumes:** маршруты устройств задачи 3; типы `Task`, `BlockReason` из `web/src/tasks/tasks-api.ts`;
очередь `enqueueAll`, `QueueItem`.

**Interfaces — Produces:** в `QueueItem.path` добавлены `` `/worker/tasks/${string}/start` ``, `…/submit`, `…/block`;
`task-actions.ts`: `startTask(task, ctx, now)`, `submitTask(task, ctx, {endedAt, quantity}, now)`,
`blockTask(task, ctx, {reasonId, note}, now)` — кладут действие в очередь и сразу меняют кэш заданий.

- [ ] **Step 1: Тесты:** блок «Мои задания на сегодня» стоит первым на главном экране рабочего и на планшете после входа;
  без заданий блок не показывается, таймеры и заказы работают как раньше; «Начал» кладёт в очередь `start` со временем
  устройства и сразу показывает идущие часы; «Сдал» кладёт `submit` с новым `entry_id`, у сдельщика спрашивает
  количество; отрезок длиннее порога забытого таймера (тот же порог, что в `timers.ts`) — диалог времени окончания;
  «Не могу» — выбор причины крупными кнопками, для причины с `requires_note` текст обязателен; при идущем таймере на
  этом устройстве «Начал» предлагает «Остановить и начать», при начатом задании запуск таймера — то же; без сети список
  берётся из кэша, действия ждут в очереди; отказ сервера (409, 403, 422) попадает в список отклонённого с понятным
  текстом и откатывает статус в кэше; возвращённое задание показывает текст приёмщика и «Начал»; сданное — «сдано, ждёт
  приёмки»; у мастера блок «Ждут приёмки» по его участку с «Принять» и «Вернуть», своего задания там нет.
- [ ] **Step 2:** `npm --prefix web test -- src/worker` — FAIL. **Step 3:** реализация по наброску из дизайна.
  **Step 4:** `npm --prefix web test`, `typecheck`, `build` — PASS. README: абзац в разделе приложения рабочего.
- [ ] **Step 5:** сообщение коммита пишет контроллер.

### Task 7: Веб отчёта, демо-засев, сквозной тест

**Files:**
- Create: `web/src/tasks/tasks-report-page.tsx`, `web/src/tasks/tasks-report.test.tsx`, `src/bulat/demo/tasks.py`,
  `tests/test_demo_tasks.py`, `tests/test_work_tasks_e2e.py`
- Modify: `web/src/app/routes.tsx`, `web/src/tasks/tasks-page.tsx` (ссылка «Отчёт»), `web/src/tasks/tasks-api.ts`,
  `web/src/i18n/ru.ts`, `src/bulat/demo/seed.py`, `tests/test_demo_seed.py`, `README.md`

**Interfaces — Consumes:** `GET /reports/tasks` задачи 4; сервис задач 2–3; `factories.make_task`.

**Interfaces — Produces:** маршрут кабины `/tasks/report` (владелец, офис, технолог); `seed_tasks(s, actor, *, today)` в
`bulat/demo/tasks.py`, вызывается из демо-засева.

- [ ] **Step 1: Тесты.** Веб: период по умолчанию — текущая неделя; три колонки часов по рабочим; причины с долей в
  процентах; при `awaiting_hours: null` — подсказка «задайте начало смены» со ссылкой в настройки; зарплата без заказа
  видна только при непустом поле. `tests/test_demo_tasks.py`: после засева на сегодня есть задания во всех рабочих
  статусах, одно без заказа, одно «не могу», одно ждёт приёмки; повторный засев не дублирует. `tests/test_work_tasks_e2e.py`
  по HTTP: технолог создаёт и выдаёт два задания (с заказом и без), планшет участка начинает и сдаёт первое, блокирует
  второе, мастер принимает, владелец читает отчёт — числа сходятся с отметками.
- [ ] **Step 2:** прогон — FAIL. **Step 3:** реализация. **Step 4:** полный набор Python-тестов и веба — PASS; README:
  отчёт и демо-задания.
- [ ] **Step 5:** сообщение коммита пишет контроллер.
