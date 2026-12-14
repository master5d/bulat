# План 42. Виджет обратной связи — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** кнопка «Сообщить» на каждом экране кабины и приложения рабочего; отзывы хранятся в Булате, владелец ведёт их
статусы, лаборатория забирает новые по tailnet своим токеном.

**Architecture:** таблица `feedback` и новый вид токена `lab` (миграция 0018); маршруты для людей, устройств,
владельца и лаборатории; общий диалог в вебе (кабина — прямой POST, планшет — офлайн-очередь); сборщик на Linux-узле в
репо лаборатории с systemd-таймером.

**Tech Stack:** FastAPI, SQLAlchemy 2, Alembic, PostgreSQL; React 19 + react-router, `@desops/ui-kit`, IndexedDB-очередь
`web/src/worker/queue.ts`; Python 3 + systemd на Linux-узле.

**Spec:** `docs/superpowers/specs/2026-12-06-bulat-feedback-widget-design.md`

## Global Constraints

- `kind` ∈ `bug` «Ошибка», `inconvenience` «Неудобно», `idea` «Идея»; `text` 1–4000 символов после обрезки пробелов;
  `screen` ≤ 255, путь без query; `status` ∈ `new`, `in_progress`, `done` (по умолчанию `new`); `status_note` ≤ 2000.
- `app` ∈ `office`, `worker`, `master`; автор и роль берутся из принципала, не с клиента; `id` (UUID) приходит с клиента,
  повтор с тем же `id` возвращает ту же запись (200), не дубль.
- `/feedback`, `/lab/feedback` не в `AGENT_READABLE`, MCP их не видит; токен вида `lab` отказывает на всех путях,
  кроме `GET /lab/feedback`.
- В лабораторию уходят только новые отзывы (курсор `created_at` + `id`); статусы и заметки — нет.
- Уведомление владельцу из лаборатории — только счёт и типы, без текстов.
- Данные цеха вне git; тесты — на вымышленных текстах; новых зависимостей нет; запись — через `acting` (журнал).
- Кнопки нет на экранах до входа.

## Review Focus

1. Повтор отправки из офлайн-очереди (тот же `id`, тот же или другой текст) — одна запись, ответ с тем же `id`.
2. Токен `lab` на любом другом пути (`/orders`, `/feedback`, `/reports/morning`) — 403; агентский токен на `/feedback` и
   `/lab/feedback` — 403.
3. Текст из одних пробелов или длиннее 4000 — 422 у поля, набранный текст в диалоге не теряется.
4. Сбой сети при отправке из кабины — слова и «Повторить», черновик цел после перезагрузки страницы.
5. Сборщик при недоступном цехе — ненулевой код, курсор не сдвинут, следующий запуск забирает пропущенное.

---

### Task 1: Сервер — отзывы людей, устройств и владельца

**Files:**
- Create: `migrations/versions/0018_feedback.py`, `src/bulat/services/feedback.py`, `src/bulat/api/routers/feedback.py`
- Modify: `src/bulat/db/models.py` (класс `Feedback`), `src/bulat/domain.py` (`FeedbackKind`, `FeedbackStatus`,
  `FeedbackApp`), `src/bulat/autonomy/registry.py`, `src/bulat/api/schemas.py`, `src/bulat/api/app.py` (подключение
  роутера), `src/bulat/api/routers/worker.py`
- Test: `tests/test_feedback.py`

**Interfaces:**
- Produces: `create_feedback(s, actor, *, id: UUID, kind: FeedbackKind, text: str, screen: str, app: FeedbackApp,
  author_kind: str, author: str, role: str | None, version: str) -> tuple[Feedback, bool]` (bool — создана ли новая);
  `list_feedback(s, *, status: FeedbackStatus | None, limit: int = 200) -> list[Feedback]`;
  `set_feedback_status(s, actor, feedback_id: UUID, *, status: FeedbackStatus, note: str | None) -> Feedback`.
- Маршруты: `POST /feedback` (`human_action("feedback.create")`, `ANY_HUMAN`), `POST /worker/feedback`
  (`device_action("feedback.submit", DEVICES)`), `GET /feedback?status=&limit=` (`reader(False, roles=OWNER)`),
  `PUT /feedback/{id}/status` (`human_action("feedback.status")`, `OWNER`). Тело POST: `{id, kind, text, screen, app}`;
  ответ — запись с полями таблицы. `version` сервер берёт из `bulat.version.build_version()` (задача 3; до неё — `"unknown"`).
- Колонки `feedback`: `id`, `created_at`, `kind`, `text`, `screen`, `app`, `author_kind`, `author`, `role`, `version`,
  `status`, `status_note`, `lab_pulled_at`.

- [ ] **Step 1: Тесты** `tests/test_feedback.py`: `test_office_feedback_created_with_principal_author` (автор и роль из
  токена, `app` из тела, статус `new`, журнал `feedback.create`); `test_repeat_same_id_returns_same_record` (второй POST с
  тем же `id` — 200, одна строка); `test_worker_and_tablet_feedback` (токены worker/tablet через `/worker/feedback`);
  `test_text_blank_or_too_long_is_422` (`"   "`, 4001 символ); `test_owner_lists_and_sets_status` (фильтр `status`, новые
  сверху, `PUT` с заметкой, журнал `feedback.status`); `test_non_owner_cannot_list_or_set_status` (staff — 403);
  `test_agent_token_refused_on_feedback` (403 на GET и POST).
- [ ] **Step 2:** `remote.sh pytest tests/test_feedback.py -q` — падает (нет маршрутов).
- [ ] **Step 3:** реализовать модель, миграцию 0018 (таблица + индексы `(status, created_at)`, `(created_at, id)`),
  сервис, схемы, маршруты, `_spec("feedback.create", "Отзыв", ANY_HUMAN)`, `_spec("feedback.submit", "Отзыв с
  устройства", …)` по образцу `time_entry.submit`, `_spec("feedback.status", "Статус отзыва", OWNER)`.
- [ ] **Step 4:** `remote.sh pytest tests/test_feedback.py tests/test_registry.py tests/test_mcp.py tests/test_migrations.py -q` — PASS.
- [ ] **Step 5:** коммит `feat(feedback): план 42 задача 1 — …`.

### Task 2: Токен лаборатории и `GET /lab/feedback`

**Files:**
- Create: `migrations/versions/0019_lab_token.py`
- Modify: `src/bulat/domain.py` (`TokenKind.LAB = "lab"`), `src/bulat/db/models.py` (CHECK `owner` для `lab`: только
  `agent_name`, без срока), `src/bulat/api/deps.py` (`get_principal` для `lab`; `Principal.actor()` → `Actor("agent",
  "lab:<имя>")`), `src/bulat/services/users.py` (`issue_lab_token`), `src/bulat/cli.py` (`bulat lab token --name N --out F`,
  `bulat lab revoke --name N`), `src/bulat/services/feedback.py`, `src/bulat/api/routers/feedback.py`
- Test: `tests/test_lab_feedback.py`

**Interfaces:**
- Consumes: `Feedback`, `create_feedback` (задача 1).
- Produces: `pull_for_lab(s, actor, *, after: tuple[datetime, UUID] | None, limit: int = 500) -> list[Feedback]` (порядок
  `created_at, id`; ставит `lab_pulled_at`, если пусто); `GET /lab/feedback?after=<ISO>|<uuid>&limit=` →
  `{"items": [...], "next": "<ISO>|<uuid>" | null}`; доступ `reader(False, devices=frozenset({TokenKind.LAB}))`.
- Поля элемента: `id, created_at, kind, text, screen, app, author_kind, role, version` — без `author` (логин и имя
  человека в лабораторию не уходят) и без статуса.

- [ ] **Step 1: Тесты:** `test_lab_pull_pages_by_cursor` (3 отзыва, `limit=2` → `next`, второй вызов — остаток, `null`);
  `test_lab_pull_marks_pulled_once`; `test_lab_items_have_no_author_and_status`;
  `test_lab_token_refused_elsewhere` (`/orders`, `/feedback`, `/reports/morning`, `POST /feedback` — 403);
  `test_agent_and_human_refused_on_lab_feedback`; `test_cli_lab_token_writes_file_and_journal`; `test_lab_revoke`.
- [ ] **Step 2:** прогон — падает.
- [ ] **Step 3:** реализация.
- [ ] **Step 4:** `remote.sh pytest tests/test_lab_feedback.py tests/test_registry.py tests/test_mcp.py tests/test_migrations.py tests/test_feedback.py -q` — PASS.
- [ ] **Step 5:** коммит.

### Task 3: Версия сборки

**Files:**
- Create: `src/bulat/version.py`
- Modify: `scripts/make-bundle.sh` (`git archive --add-virtual-file=bulat/VERSION:<short sha>`), `Dockerfile` (копировать
  `VERSION`, если есть), `src/bulat/api/routers/health.py` (`{"status": "ok", "version": …}`)
- Test: `tests/test_version.py`, `tests/test_delivery.py` (пакет содержит `bulat/VERSION`)

**Interfaces:**
- Produces: `build_version() -> str` — содержимое `/app/VERSION` (или `BULAT_VERSION` из env, или файл `VERSION` в корне
  дерева), иначе `"unknown"`; читает один раз (кэш).

- [ ] **Step 1: Тесты:** `test_build_version_from_file`, `test_build_version_unknown`, `test_health_reports_version`,
  `test_bundle_contains_version` (по образцу тестов `test_delivery.py`).
- [ ] **Step 2–4:** падает → реализация → PASS (`remote.sh pytest tests/test_version.py tests/test_delivery.py tests/test_feedback.py -q`).
- [ ] **Step 5:** коммит.

### Task 4: Веб — кнопка и диалог в кабине и приложении рабочего

**Files:**
- Create: `web/src/feedback/feedback-dialog.tsx` (общий диалог), `web/src/feedback/feedback-button.tsx`,
  `web/src/feedback/version.ts` (чтение `/health` один раз), тесты `web/src/feedback/feedback.test.tsx`,
  `web/src/worker/feedback.test.tsx`
- Modify: `web/src/app/app-shell.tsx` (кнопка), `web/src/worker/worker-app.tsx` (кнопка поверх маршрутов после входа,
  включая мастера), `web/src/worker/queue.ts` (union `path` + `"/worker/feedback"` и `"/feedback"` для канала мастера),
  `web/src/i18n/ru.ts`

**Interfaces:**
- Consumes: `POST /feedback`, `POST /worker/feedback` (задача 1).
- Produces: `<FeedbackButton app="office" | "worker" | "master" send={(body) => Promise<void>} />`; кабина шлёт
  `apiFetch("/feedback", {method: "POST", json: body})`, планшет кладёт в очередь (`id` — `new-id.ts`).

- [ ] **Step 1: Тесты:** кабина — `button opens dialog on every office screen` (на `/`, `/orders`, `/settings`),
  `sends kind text screen and app` (тело запроса), `blank text blocks send with field error`,
  `network failure keeps text and offers retry`, `draft survives reload` (sessionStorage), `thank you after send`;
  планшет — `worker feedback goes to queue offline and shows will-send words`, `master feedback uses /feedback channel`,
  `no button before sign-in`.
- [ ] **Step 2–4:** падает → реализация → `npm --prefix web test`, `typecheck`, `build` — PASS.
- [ ] **Step 5:** коммит.

### Task 5: Веб — раздел владельца «Обратная связь»

**Files:**
- Create: `web/src/feedback/feedback-page.tsx`, `web/src/feedback/feedback-page.test.tsx`
- Modify: `web/src/app/routes.tsx` (`/feedback` под `RequireRole roles={["owner"]}`), `web/src/app/app-shell.tsx` (пункт
  `nav.feedback` только `owner`, счётчик новых), `web/src/i18n/ru.ts`

**Interfaces:**
- Consumes: `GET /feedback`, `PUT /feedback/{id}/status` (задача 1); `useApi(..., { refresh: true })` (план 41).

- [ ] **Step 1: Тесты:** `lists newest first with kind screen app author time version`, `filters by status`,
  `changes status with note`, `nav shows count of new for owner only`, `staff gets role refusal`.
- [ ] **Step 2–4:** падает → реализация → весь веб PASS.
- [ ] **Step 5:** коммит.

### Task 6: Сборщик лаборатории на Linux-узле (контроллер, вне репо Булата)

**Files (репо лаборатории):**
- Create: `scripts/bulat-feedback-pull.py`, `tests/test_bulat_feedback_pull.py`, `deploy/<узел>/bulat-feedback-pull.service`,
  `deploy/<узел>/bulat-feedback-pull.timer`

**Interfaces:**
- `python scripts/bulat-feedback-pull.py --state /var/lib/bulat-lab/bulat-feedback` — env `BULAT_LAB_TOKEN`,
  `BULAT_URL=https://<shop-host>`, `BULAT_RESOLVE=<shop-ip>`; пишет
  `<state>/YYYY-MM.jsonl` (дописывает), `<state>/cursor`; уведомление — «Булат: N новых отзывов (k ошибок, m неудобно,
  j идей)» каналом лаборатории на Linux-узле; коды: 0 — ок/нечего, 1 — сеть/HTTP (курсор не сдвинут), 2 — конфигурация.

- [ ] **Step 1: Тесты** (заглушка HTTP): страницы по курсору, курсор пишется после записи jsonl, сбой сети → rc 1 и
  курсор прежний, текст отзывов не попадает в уведомление.
- [ ] **Step 2–4:** падает → реализация → `python scripts/run-all-tests.py --changed` в репо лаборатории — PASS.
- [ ] **Step 5:** выдача токена на машине цеха (`bulat lab token --name lab-feedback`), env-файл на Linux-узле (0600),
  установка юнитов, `systemctl start` разово — новый отзыв с кабины доходит до jsonl и уведомления. Коммит в репо лаборатории.

## Итог исполнения (отклонения)

Задачи выше оставлены как планировались; исполнение разошлось с ними в четырёх местах:

- **Курсор забора** — `lab_pulled_at|id` (серверная отметка выдачи), а не `created_at` + `id`: поздно закоммиченный
  отзыв с ранним `created_at` не теряется, а потерянный ответ приходит снова при повторе с тем же `after`.
- **Env сборщика** — `BULAT_LAB_TOKEN_FILE` (путь к файлу токена; сам токен не в env) и `BULAT_RESOLVE_IP` вместо
  `BULAT_LAB_TOKEN` и `BULAT_RESOLVE`.
- **Юниты** — пользовательские юниты systemd хаба в репо лаборатории:
  `<конфиг узла>/systemd/user/bulat-feedback-pull.{service,timer}`, а не
  `deploy/<узел>/`.
- **Версия сборки** — файл `bulat/VERSION` из пакета поставки копирует в образ `Dockerfile` (`/app/VERSION`), env
  `BULAT_VERSION` её переопределяет; `install.sh` не менялся (build-arg не понадобился).
