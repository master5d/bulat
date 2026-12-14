# План 47. Демо-копия Булата рядом с боевой — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax.

**Goal:** на машине цеха рядом с боевой работает демо-копия с выдуманным цехом. У неё своя тема и полоса «ДЕМО».
Её сбрасывают командой или кнопкой владельца, а обновляется она тем же прогоном `install.sh`, что и боевая.

**Architecture:** тот же образ `bulat:local`, второй compose-проект `bulat-demo` (`compose.demo.yaml`: `db` + `core`,
порт `127.0.0.1:8081`, `env_file: demo.env`). Флаг `BULAT_DEMO=1` включает в сервере сброс и поле `demo` в `/health`,
а в вебе — тему и полосу. Засев — действующие `bulat demo …`.

**Tech Stack:** FastAPI/SQLAlchemy/Alembic, React/Vite (vitest), POSIX sh + docker compose.

**Spec:** `docs/superpowers/specs/2026-12-07-bulat-demo-instance-design.md` (одобрен владельцем 2026-12-07 «да»).

## Global Constraints

- Флаг: `BULAT_DEMO` — ровно `"1"` включает режим, любое другое значение или его отсутствие — выключает.
- Сброс отказывает (`demo_refused`, CLI rc 2, API 409 `demo_refused`) без флага **и** если `ShopSettings.name` в
  базе ≠ `DEMO_SHOP` («Демо-цех», `src/bulat/demo/bootstrap.py:17`). Оба условия — тестом на каждое.
- Демо-учётки: пароль всех пользователей засева = `BULAT_DEMO_PASSWORD`, ПИН рабочих = `BULAT_DEMO_PIN` (из env демо;
  без них — `demo_refused`, на боевой они не читаются). Значения не печатаются в логах и журнале.
- Агенты в демо не запускаются (в `compose.demo.yaml` нет сервиса `agents` и `backup`).
- Боевой проект `bulat`, его `.env`, том `bulat_pgdata` не меняются; `compose.yaml` не трогать.
- Python-тесты: `bash ".superpowers/sdd/2026-11-27-bulat-project-intake-model/remote.sh" pytest -q <пути>`
  из корня worktree (известные падения: 10 в `tests/test_backup.py`, `tests/test_web_fixtures.py::test_every_fixture_has_route`).
  Веб: `npm --prefix web test`, `typecheck`, `build`. UI — `desops-architect`, контраст темы AA. Данные тестов вымышленные.
- Коммиты делает контроллер: сообщение задачи — временный каталог `commit-msg-47-taskN.txt`. README — в задаче, меняющей поведение.

## Review Focus

1. Боевая база (цех не «Демо-цех») при выставленном по ошибке `BULAT_DEMO=1`: сброс отказывает, данные целы.
2. Сброс во время открытой сессии пользователя: старые токены не действуют после сброса (401), вход демо-паролем работает.
3. Повторный сброс подряд и сброс на пустой базе — успех, одинаковый итоговый засев.
4. `install.sh` при упавшем демо: боевая работает, rc ≠ 0, `demo_start_failed` в выводе; при разных версиях — `demo_version_mismatch`.
5. Полоса «ДЕМО» не перекрывает элементы на узком экране планшета рабочего (≥ 360 px) и не попадает в боевую сборку
   при `demo: false`.

---

### Task 1: Сервер — флаг, `/health`, сброс, демо-пароли

**Files:** `src/bulat/demo/reset.py` (новый), `src/bulat/demo/seed.py` (пароли/ПИН из env в демо), `src/bulat/cli.py`
(`demo reset`), `src/bulat/api/routers/health.py`, новый маршрут `POST /api/v1/demo/reset` (рядом с настройками),
`src/bulat/autonomy/registry.py` (`demo.reset`, OWNER), `README.md`;
тесты `tests/test_demo_reset.py`, `tests/test_health.py`, счётчики `tests/test_registry.py`, `tests/test_journal_completeness.py`.

**Interfaces — Produces:**
- `demo_enabled() -> bool` (`bulat/demo/reset.py`).
- `reset_demo(engine, *, today: date) -> None` — удаляет данные всех таблиц, кроме `alembic_version` (TRUNCATE … CASCADE в
  одной транзакции), затем `bootstrap` + `inquiries` + `offers` + `materials` в том же порядке, что `install.sh`; отказ
  `DemoRefused` по Global Constraints. Агентский токен не выпускается.
- `GET /health` → `{"status","version","demo": bool}`.
- `POST /api/v1/demo/reset` (OWNER, `acting(..., action="demo.reset")`) → 202, сброс; ответ отправляется до засева или
  после — на выбор строителя, но клиент после ответа должен войти заново.

- [ ] Тесты: `test_reset_refuses_without_flag`, `test_reset_refuses_foreign_shop`, `test_reset_twice_same_seed`,
  `test_old_token_401_after_reset`, `test_demo_password_logs_in`, `test_health_demo_flag`,
  `test_reset_route_owner_only` (staff, master, агент — 403) → FAIL через remote.sh → реализация → PASS + полный
  прогон → `commit-msg-47-task1.txt`.

### Task 2: Веб — тема, полоса, заголовок, кнопка сброса

**Files:** `web/src/styles/tokens.css` (`[data-theme="demo"]` — тёплая янтарная палитра семантических токенов),
`web/src/app/app-shell.tsx`, оболочка приложения рабочего (`web/src/worker/`), новый `web/src/app/demo-banner.tsx`,
вкладка настроек (кнопка «Сбросить демо» с подтверждением), `web/src/i18n/ru.ts`, тесты рядом.

**Interfaces — Consumes:** `GET /health.demo`, `POST /demo/reset` из задачи 1.

- [ ] Тесты: при `demo: true` — `document.documentElement.dataset.theme === "demo"`, полоса
  «ДЕМО — данные выдуманные» в кабине и в `/w`, `document.title` начинается с «ДЕМО ·»; при `demo: false` — ничего из
  этого; кнопка сброса видна только владельцу и только в демо, «Отмена» не шлёт запрос, после ответа — выход на
  страницу входа → FAIL → реализация → `npm --prefix web test`, `typecheck`, `build` PASS. Контраст текста и полосы в
  демо-теме ≥ 4.5:1 — посчитать и записать в сообщение коммита → `commit-msg-47-task2.txt`.

### Task 3: Поставка — `compose.demo.yaml`, `install.sh`, синхронное обновление

**Files:** `compose.demo.yaml` (новый, `name: bulat-demo`, `image: bulat:local` без `build`, `db` + `core`,
`127.0.0.1:${BULAT_DEMO_PORT:-8081}:8000`, `env_file: demo.env`, `BULAT_DEMO: "1"`), `install.sh`, `env.example`
(комментарий о `demo.env`), `README.md` (раздел «Демо-копия»: вход, сброс, `tailscale serve --https=8443`),
тест `tests/test_install_demo.py` (статический: разбор `compose.demo.yaml` и `install.sh`).

- [ ] `install.sh --demo` один раз создаёт `demo.env` (umask 077: свой `POSTGRES_PASSWORD`, `BULAT_DEMO_PASSWORD`,
  `BULAT_DEMO_PIN` — генерируются, печатаются один раз в конце, как пароль владельца). Каждый прогон `install.sh`,
  если `demo.env` есть: после подъёма боевой — `docker compose -f compose.demo.yaml up -d --wait --force-recreate`
  (тот же образ), на пустой базе — `bulat demo reset`; затем сверка `version` из `/health` обеих копий. Ошибки:
  `demo_start_failed`, `demo_version_mismatch` (rc 1, после того как боевая поднята).
- [ ] Тесты: проект называется `bulat-demo`, нет `build`, нет `agents`/`backup`, том не `bulat_pgdata`, порт только
  127.0.0.1; в `install.sh` шаг демо стоит после `up -d agents` боевой и содержит сверку версий → FAIL → реализация →
  PASS → `commit-msg-47-task3.txt`.

### Task 4 (контроллер): живая приёмка на машине цеха
После слова владельца на деплой: бэкап, бандл, `install.sh --demo`, `tailscale serve` для 8443, вход демо-владельцем,
сброс кнопкой, проверка, что боевая не изменилась (число заказов до/после), версии совпадают.
