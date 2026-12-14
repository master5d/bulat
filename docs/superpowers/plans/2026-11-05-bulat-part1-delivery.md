# Булат, часть 1, план 7 из 8: поставка демо-цеха — Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** демо-цех ставится на чистую ВМ одной командой `sh install.sh` из распакованного пакета поставки. Пакет — архив `bulat-<sha>.tar.gz` из `git archive`. Ставятся:
- PostgreSQL 16;
- ядро — API, кабина и приложение рабочего одним процессом;
- планировщик агента-диспетчера;
- ночной бэкап с проверенным восстановлением.

Повторный запуск — обновление: ставит новую версию, данных не теряет и делает бэкап до миграции. Пункт приёмки §7.8 п. 7 принимается на чистой ВМ.

**Architecture:**
- Один образ `bulat` (Dockerfile в два этапа: Node собирает `web/dist`, Python 3.12 с `uv sync --frozen --no-dev`) служит трём сервисам Compose: `core`, `agents`, `backup`. Четвёртый сервис — `db` (`postgres:16`).
- Порт ядра наружу публикуется только на `127.0.0.1` ВМ. Владелец демо ходит через SSH-туннель: `localhost` — защищённый контекст, поэтому service worker и камера работают без TLS.
- Секреты — в `.env` установки (права 600), его создаёт `install.sh` при первом запуске и больше не трогает.
- Бэкап — `bulat backup run` (`pg_dump -Fc`) раз в сутки в каталог `backups/` установки, хранится 14 копий. Восстановление — `bulat backup restore` с явным флагом.

**Tech Stack:** Python 3.12, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16 (pgserver 16.2 в тестах, его `pg_dump`/`pg_restore` — в тестах бэкапа), pytest. Docker Engine + Compose v2 на ВМ (Debian 12 / Ubuntu 24.04). Образы:
- `node:22-bookworm-slim` — этап сборки кабины;
- `python:3.12-slim-bookworm` и `ghcr.io/astral-sh/uv:0.11` — этап ядра;
- `postgres:16-bookworm` — база.

Клиент `postgresql-client-16` — из репозитория PGDG, лицензия PostgreSQL.

Новая dev-зависимость Python — `pyyaml` (MIT), только для тестов Compose. Runtime-зависимостей нет, новых npm-пакетов нет.

**Spec:** `docs/superpowers/specs/2026-11-01-bulat-design.md`:
- §6 п. 5 — демо-цех ставится уже в части 1, установка у чужого цеха — часть 5;
- §7.8 п. 7 — приёмка;
- §10 п. 5 — свой шлюз LLM в поставке, режим (а) без модели на минимальной ВМ без GPU;
- §10 п. 10 — Compose на одной ВМ, одна копия на организацию, образы в собственном реестре, бэкапы в юрисдикции базы, секреты в env-файле установки;
- §11 — лицензии без GPL/AGPL; SBOM;
- §13 — CI и стратегия тестов оставлены строителю.

Долг прошлых планов, который закрывает этот план (BACKLOG, «План 7 (поставка)» у плана 3):
- ограничение частоты входа `POST /auth/login` (D3);
- «без строки цеха `propose` отвечает 404»: установка заводит цех засевом (D4).

TLS и CORS остаются долгом: API наружу ВМ не открывается (D1).

Решения владельца 2026-11-05: исполнение — контроллер сам в сессии, затем финальное ревью ветки (Codex + совещательный Opus); ВМ приёмки — облачная ВМ CX22. Лицензия проприетарная, `LICENSE` в корне (`9e6a0fa`), архив поставки несёт его.

## Место плана в части 1

| План | Что | Статус |
|---|---|---|
| 1–5 | Ядро, деньги, решения, диспетчер, кабина | приняты |
| 6 | Приложение рабочего | принят 2026-11-05, `main` 0d74238 |
| **7** | **Поставка демо-цеха (этот)** | ветка `plan7-delivery` |
| 8 | Российские адаптеры: импорт «Клиент-банк», адаптер Эльбы | впереди |

Чего план 7 не делает и кто это сделает:

- **TLS, адрес установки в сети цеха, CORS** — часть 5 (поставка чужому цеху) или пилот. Без них порт ядра на ВМ слушает только `127.0.0.1`. Это проверяют `test_compose_publishes_loopback_only` и живая приёмка.
- **Собственный реестр образов** — часть 5. Демо-ВМ лаборатории тянет базовые образы с Docker Hub и GHCR и собирает `bulat` у себя. Образы с Docker Hub ограничены для российских IP; для установок в РФ это решается при поставке.
- **Контейнер шлюза LLM** — часть 5, после проверки лицензии образа: в образе LiteLLM есть каталог `enterprise/` под отдельной лицензией. Демо работает в режиме (а) без модели: `BULAT_LLM_POOL` пуст, разноска даёт `no_model`, неразнесённое ждёт человека. Адрес внешнего шлюза задаётся в `.env` (`BULAT_LLM_URL`, `BULAT_LLM_POOL`, `BULAT_LLM_KEY`) без правки кода (D6).
- **Копия бэкапа вне ВМ** — часть 5. Бэкап лежит в `backups/` установки, на той же ВМ. Демо-данные вымышленные, ПДн нет.
- **Обработка `no_effective_rate` в утренней сводке, планировщик по событиям (новая выписка, конец смены)** — BACKLOG. Планировщик плана 7 работает только по расписанию.
- **Сборка образа в CI** — BACKLOG. Docker на ноутбуке лаборатории не стоит. Образ и Compose проверяются статическими тестами и живой приёмкой на ВМ (задача 7).

## Global Constraints

- Данные только вымышленные: засев демо-цеха (`bulat demo seed`) — единственный источник данных установки; ИНН и счета начинаются с `00`.
- LLM — только шлюз по алиасу пула из окружения (`BULAT_LLM_*`). В Compose, образе и скриптах нет имён моделей, адресов провайдеров и ключей. По умолчанию `BULAT_LLM_POOL` пуст.
- **Секреты:**
  - не попадают в argv, вывод `install.sh`, логи контейнеров, слои образа и архив поставки;
  - пароль базы генерирует `install.sh` (`od -An -tx1 -N24 /dev/urandom`) прямо в `.env` под `umask 077`;
  - пароль владельца демо задаётся только через stdin: `docker compose exec -T core bulat users passwd --login owner --password-stdin`;
  - токен агента пишется только в файл на томе `agent-token` (права 600).
- `.dockerignore` и `git archive` не берут: `.env*`, `*.token`, `backups/`, `node_modules/`, `.venv/`, `web/dist/`, `.superpowers/`, `.git/`.
- Порт ядра публикуется только как `127.0.0.1:${BULAT_PORT:-8080}:8000`. Адрес `0.0.0.0` разрешён только внутри сети Compose.
- Теги образов зафиксированы до минорной версии (`postgres:16-bookworm`, `node:22-bookworm-slim`, `python:3.12-slim-bookworm`, `ghcr.io/astral-sh/uv:0.11`); `latest` запрещён (тест).
- Скрипты — POSIX `sh`, `set -eu`. Честные коды выхода: `0` — сделано, `1` — сбой шага, `2` — ошибка настройки или отказ. Каждый отказ печатает строку `install: <код>` в stderr.
- Лицензии: Docker Engine и Compose (Apache-2.0) ставит `install.sh` на ВМ, они не входят в пакет. `pyyaml` — dev. `uv run bulat sbom --write` — в задаче, которая меняет `uv.lock`.
- Русский текст о владельце цеха — без рода. Строки CLI и скриптов — по-русски там, где их читает человек; коды отказов — латиницей.
- `git add` поимённо, коммиты делает контроллер; push — только по слову владельца.
- Проверка — из корня, полный прогон: `uv run --offline pytest -q` (отсчёт от 807, `main` 9e6a0fa), `npm --prefix web test` (от 228), `npm --prefix web run typecheck`, `npm --prefix web run build`. Тесты скриптов `sh` идут через `bash` из PATH (Git Bash на Windows, `/bin/sh` на Linux) и пропускаются с причиной, если его нет.

## Review Focus

1. **Повторный запуск поверх живой установки.** Владелец запускает `install.sh` второй раз или ставит новую версию. Ожидание: `.env` не переписан (иначе база не пустит ядро со старым паролем); засев не повторён; бэкап сделан до миграции. Тесты: `test_install_second_run_keeps_env`, `test_install_upgrade_backs_up_before_up`, `test_bootstrap_second_run_noop`.
2. **Обрыв посреди бэкапа и мусор в каталоге.** `pg_dump` упал, диск кончился, в `backups/` лежит чужой файл. Ожидание: недописанный файл не становится копией, ротация не удаляет чужие файлы и последнюю удачную копию, код выхода 1. Тесты: `test_backup_failed_dump_leaves_no_file`, `test_backup_rotation_keeps_newest_and_ignores_foreign`.
3. **Восстановление «не туда».** Восстановление без флага, в базу с данными, из файла с неверной суммой. Ожидание: отказ с кодом 2 до любой записи. Тесты: `test_restore_requires_flag`, `test_restore_rejects_bad_checksum`, `test_restore_round_trip`.
4. **База ещё не поднялась.** Ядро стартует раньше PostgreSQL, планировщик — раньше ядра. Ожидание: ожидание с таймаутом и понятный отказ, без цикла падений с трассировкой. Тесты: `test_db_wait_times_out_rc2`, `test_scheduler_api_unreachable_keeps_running`.
5. **Перебор пароля владельца.** На ВМ API доступен через туннель, но вход по паролю — единственная защита кабины. Ожидание: после 5 неверных попыток вход закрыт на 15 минут, ответ не выдаёт, существует ли логин. Тесты: `test_login_locked_after_five_failures`, `test_login_unknown_and_locked_look_alike`.

## Решения плана (решения составителя D1–D8; строитель может предложить иначе — через контроллера)

**D1. Граница сети.** Наружу ВМ публикуется только `127.0.0.1:${BULAT_PORT:-8080}`, база не публикуется совсем. Доступ владельца демо — `ssh -L 8080:127.0.0.1:8080 <вм>`, затем `http://localhost:8080`. Цена ошибки: телефон в сети цеха не откроет `/w/` — для демо это не нужно; адрес в сети цеха с TLS — часть 5.

**D2. Один образ, три роли.** `bulat:<sha>` собирается на ВМ из пакета (`docker compose build`). `core` запускает `docker/entrypoint.sh` (ожидание базы → `alembic upgrade head` → `bulat serve --host 0.0.0.0 --port 8000`). `agents` — `bulat agents schedule`, `backup` — `bulat backup daemon`. Процесс в контейнере — не root (`uid 10001`, пользователь `bulat`).

**D3. Ограничение входа.** `users` получает `login_failures SMALLINT NOT NULL DEFAULT 0` и `login_locked_until TIMESTAMPTZ NULL` (миграция `0006_login_lockout`), правило — как у ПИН (`PIN_MAX_FAILURES = 5`, `PIN_LOCK = 15 минут`, `services/worker_auth.py`). Пока вход закрыт, верный пароль тоже не проходит. Ответ на закрытый вход — 401 `invalid_credentials`, тот же, что на неверный пароль и неизвестный логин: ответ не выдаёт ни существования логина, ни замка. В журнал пишется `auth.login_locked` без пароля. Цена ошибки: злоумышленник с доступом к туннелю может закрыть вход владельцу на 15 минут; снять замок — `bulat users unlock --login`.

**D4. Засев при установке.** `bulat demo bootstrap --today ГГГГ-ММ-ДД --agent-token-out <путь>`:
- база пуста → засев, демо-выписка, токен агента в файл; печатает `bootstrap=seeded`, rc 0;
- в базе демо-цех (`Демо-цех`) → только токен, если файла нет; печатает `bootstrap=present`, rc 0;
- в базе другие данные → `demo_refused`, rc 2, ничего не пишет.

Попутно закрывает долг плана 3 «засев на базе с пользователями без заказов падает `LoginTaken`»: такая база — «другие данные», ответ `demo_refused`.

**D5. Планировщик.** `bulat agents schedule` — один процесс без cron. Раз в минуту он спрашивает чистую функцию `due_jobs`, какие задания пора запускать, и выполняет их в процессе:
- `morning` — `dispatcher run` всеми шагами в `BULAT_MORNING_AT` (по умолчанию `06:30`) по часовому поясу цеха, раз в сутки;
- `allocate` — `dispatcher run --steps allocate` каждые `BULAT_ALLOCATE_EVERY` минут (по умолчанию 30), не в минуту `morning`;
- `expire` — `decisions expire` раз в час.

Пропущенный из-за простоя `morning` выполняется при старте, если с его времени прошло меньше 6 часов. Исключение задания не останавливает цикл: в stderr уходит строка `schedule: <задание>: <код>`. Цена ошибки: сводка приходит в другое время — на демо это видно в журнале и не опасно.

**D6. Шлюз LLM.** Контейнера шлюза нет (см. «Чего план 7 не делает»). `.env.example` несёт пустые `BULAT_LLM_URL`, `BULAT_LLM_POOL`, `BULAT_LLM_KEY` с комментарием «пусто — режим без модели». Отступление от §10 п. 10 («шлюз» в списке Compose) — решение составителя, оно вынесено владельцу в отчёте плана. Цена ошибки: одна задача части 5 — сервис `gateway` в Compose.

**D7. Бэкап.**
- Имя файла `bulat-ГГГГММДД-ЧЧММСС.dump` (UTC) и рядом `.sha256`.
- Запись идёт в `*.partial` с переименованием после успешного `pg_dump` и подсчёта суммы.
- Ротация оставляет `BULAT_BACKUP_KEEP` новейших (по умолчанию 14), трогает только файлы своего шаблона имени.
- `daemon` делает бэкап в `BULAT_BACKUP_AT` (по умолчанию `02:30` UTC) и при старте, если копий нет.
- `restore <файл> --replace-all-data` сверяет сумму, затем `pg_restore --clean --if-exists --no-owner --single-transaction`. Без флага — rc 2 `restore_flag_required`.

Пароль базы `pg_dump` получает только через `PGPASSWORD` в окружении дочернего процесса, не в argv. Цена ошибки: потеря данных демо, которые засев восстанавливает.

**D8. Пакет поставки.** `scripts/make-bundle.sh` → `dist/bulat-<короткий sha>.tar.gz` из `git archive --prefix=bulat/ HEAD`. Грязное дерево — отказ rc 2 `dirty_tree`. Архив несёт `install.sh` в корне, `LICENSE`, `compose.yaml`, `Dockerfile`, `docker/`, `.env.example`. `dist/` в `.gitignore`. Установка: `scp` архива на ВМ, `tar xzf`, `cd bulat`, `sh install.sh` (нужен root, это делает агент по SSH). Цена ошибки: нет.

## Карта файлов

| Файл | Задача | Что |
|---|---|---|
| `src/bulat/cli.py` | 1, 2, 3, 4, 5 | `serve --host --port`, `db wait`, `users unlock`, `demo bootstrap`, `agents schedule`, `backup run/daemon/list/restore` |
| `src/bulat/api/routers/health.py` | 1 | `GET /api/v1/health` |
| `src/bulat/services/users.py`, `migrations/versions/0006_login_lockout.py`, `src/bulat/db/models.py` | 2 | замок входа |
| `src/bulat/demo/bootstrap.py` | 3 | засев при установке |
| `src/bulat/agents/schedule.py` | 4 | `due_jobs`, цикл |
| `src/bulat/backup.py` | 5 | бэкап, ротация, восстановление |
| `Dockerfile`, `.dockerignore`, `docker/entrypoint.sh`, `compose.yaml`, `.env.example` | 6 | образ и Compose |
| `install.sh`, `scripts/make-bundle.sh`, `.gitignore`, `README.md` | 6 | установка и пакет |
| `docs/superpowers/reviews/plan7/live-acceptance.md` | 7 | живая приёмка |

---

### Task 1: `serve` на адресе контейнера, ожидание базы и проверка здоровья

**Files:**
- Modify: `src/bulat/cli.py` (подкоманда `serve`, новая `db wait`)
- Create: `src/bulat/api/routers/health.py`; подключить в `src/bulat/api/app.py`
- Modify: `web/src/i18n/ru.ts` (ключ `errors.db_unavailable`)
- Test: `tests/test_cli_serve.py`, `tests/test_health.py`; правка разрешённого списка анонимных маршрутов в `tests/test_read_roles.py`

**Interfaces:**
- Produces: `bulat serve [--host H] [--port P]` (по умолчанию `127.0.0.1`, `8000`); `bulat db wait [--timeout S]` (по умолчанию 60), rc 0 — база ответила `SELECT 1`, rc 2 и `db_unavailable` в stderr — таймаут; `GET /api/v1/health` без токена → 200 `{"status": "ok"}`, база не отвечает → 503 `{"error": "db_unavailable"}`.

- [ ] **Step 1: тесты.**
  - `test_serve_passes_host_and_port` — `uvicorn.run` подменён: `main(["serve", "--host", "0.0.0.0", "--port", "8001"])` зовёт его с `host="0.0.0.0", port=8001`; без флагов — `"127.0.0.1", 8000`;
  - `test_serve_rejects_bad_port` — `--port 0` и `--port 70000` → rc 2;
  - `test_db_wait_ok` — на `database_url` rc 0;
  - `test_db_wait_times_out_rc2` — URL на закрытый порт, `--timeout 1`, rc 2, в stderr `db_unavailable`, в stderr нет пароля из URL;
  - `test_health_ok_anonymous` — `anon_client.get("/api/v1/health")` → 200 `{"status": "ok"}`, заголовки безопасности на месте;
  - `test_health_db_down_503` — сессия с `execute`, бросающим `OperationalError` → 503 `{"error": "db_unavailable"}`.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. `db wait` пробует подключиться раз в секунду до таймаута, текст ошибки драйвера не печатает. `health` — единственный анонимный GET, кроме входа: он объявлен в списке анонимных маршрутов теста ролей.
- [ ] **Step 4:** полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 1 — serve на адресе контейнера, db wait, /health`.

### Task 2: Замок входа после пяти неверных паролей (D3)

**Files:**
- Create: `migrations/versions/0006_login_lockout.py`
- Modify: `src/bulat/db/models.py` (`User`), `src/bulat/services/users.py` (`login`, новая `unlock`), `src/bulat/cli.py` (`users unlock --login`)
- Test: `tests/test_auth_api.py`, `tests/test_users.py`, `tests/test_migrations.py`

**Interfaces:**
- Consumes: `PIN_MAX_FAILURES`, `PIN_LOCK` из `bulat.services.worker_auth` (те же значения, импортом, не копией).
- Produces: `login(s, login, password, *, now)` — прежняя сигнатура; `unlock(s, actor, login) -> None`; запись журнала `auth.login_locked` (`entity="user"`, `entity_id`, `payload={"until": …}`).

- [ ] **Step 1: тесты.**
  - `test_login_locked_after_five_failures` — 5 неверных паролей → шестой вход с верным паролем 401 `invalid_credentials`; через 15 минут (`now` сдвинут) верный пароль проходит и счётчик обнулён;
  - `test_login_success_resets_failures` — 4 неверных, верный, ещё 4 неверных → вход не закрыт;
  - `test_login_unknown_and_locked_look_alike` — тело и код ответа для неизвестного логина, неверного пароля и закрытого входа совпадают;
  - `test_login_lock_journaled_without_password` — запись `auth.login_locked` есть, в журнале нет ни пароля, ни хэша;
  - `test_users_unlock_cli` — `bulat users unlock --login owner` снимает замок, rc 0; неизвестный логин — rc 2 `user_not_found`;
  - `test_migration_0006_round_trip` — upgrade/downgrade на пустой базе по образцу соседних тестов миграций.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. Неверный пароль увеличивает `login_failures` в той же транзакции, что и ответ 401: сессия коммитит счётчик и отдаёт отказ. На пятом отказе ставится `login_locked_until = now + PIN_LOCK` и пишется журнал.
- [ ] **Step 4:** полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 2 — замок входа после пяти неверных паролей`.

### Task 3: Засев при установке — `demo bootstrap` (D4)

**Files:**
- Create: `src/bulat/demo/bootstrap.py`
- Modify: `src/bulat/cli.py` (`demo bootstrap`), `src/bulat/demo/seed.py` (отказ `DemoRefused` при пользователях без заказов — долг плана 3)
- Test: `tests/test_demo_bootstrap.py`, `tests/test_demo_seed.py`

**Interfaces:**
- Consumes: `seed_demo(s, *, today, seed)`, `load_statement(s, today, seed=)`, выпуск токена агента той же функцией, что `bulat agents token`.
- Produces: `bootstrap(s, *, today: date, token_out: Path) -> Literal["seeded", "present"]`, бросает `DemoRefused`; CLI печатает `bootstrap=<исход>`.

- [ ] **Step 1: тесты.**
  - `test_bootstrap_empty_db_seeds_and_writes_token` — пустая база → `seeded`; заказы и выписка есть; файл токена существует, содержит токен, который `resolve_token` узнаёт как агента `dispatcher`; на POSIX права файла `0o600`;
  - `test_bootstrap_second_run_noop` — второй вызов → `present`, число заказов, операций и токенов агента не изменилось, файл токена не переписан;
  - `test_bootstrap_present_rewrites_missing_token` — файл удалён → `present` и новый файл, старый токен агента отозван;
  - `test_bootstrap_foreign_data_refused` — база с цехом «Цех Б» → `DemoRefused`, ничего не записано;
  - `test_seed_refuses_users_without_orders` — база с пользователем `owner` без заказов: `seed_demo` бросает `DemoRefused`, а не `LoginTaken`;
  - `test_bootstrap_cli_output` — rc 0 и строка `bootstrap=seeded`; токена в выводе нет.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. Файл токена пишется через `os.open(..., O_WRONLY|O_CREAT|O_EXCL, 0o600)` во временное имя рядом и переименовывается.
- [ ] **Step 4:** полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 3 — demo bootstrap для установки`.

### Task 4: Планировщик агента — `agents schedule` (D5)

**Files:**
- Create: `src/bulat/agents/__init__.py`, `src/bulat/agents/schedule.py`
- Modify: `src/bulat/cli.py` (`agents schedule`)
- Test: `tests/test_schedule.py`

**Interfaces:**
- Consumes: `bulat.dispatcher.cli.main(argv, *, transport=None, model=None)`; функция `decisions expire` из CLI плана 3.
- Produces:
  - `ScheduleConfig(morning_at: time, allocate_every: int, tz: ZoneInfo)`;
  - `due_jobs(now: datetime, last: Mapping[str, datetime | None], cfg: ScheduleConfig) -> list[str]` — подмножество `["morning", "allocate", "expire"]` в этом порядке;
  - `run_forever(cfg, *, api_url, token_file, clock, sleep, run_job) -> NoReturn`.

  Конфиг берётся из `BULAT_MORNING_AT` (`ЧЧ:ММ`), `BULAT_ALLOCATE_EVERY` (минуты 5–720) и часового пояса цеха, который читается через `GET /api/v1/shop` при старте. Неверное значение — rc 2 `schedule_config_invalid` до цикла.

- [ ] **Step 1: тесты `due_jobs`** (время цеха `Europe/Moscow`, `morning_at=06:30`, `allocate_every=30`):
  - `test_morning_once_per_day` — 06:30 → `morning`; повтор в 06:31 при `last["morning"]=06:30` → нет;
  - `test_morning_catch_up_within_6h` — старт в 11:00 без `morning` за сегодня → `morning`; старт в 13:00 → нет;
  - `test_allocate_every_30_not_with_morning` — `allocate` через 30 минут после прошлого; в минуту `morning` — только `morning`;
  - `test_expire_hourly`;
  - `test_dst_free_zone_and_utc_input` — `now` в UTC переводится в пояс цеха.

  Тесты цикла с подменёнными `clock`, `sleep` и `run_job`:
  - `test_scheduler_job_error_keeps_running` — исключение в `allocate` даёт строку `schedule: allocate: unexpected_error` в stderr, следующее задание выполняется;
  - `test_scheduler_api_unreachable_keeps_running` — `run_job` отвечает rc 2 `api_unreachable`: цикл не падает, задание повторяется на следующем шаге расписания;
  - `test_schedule_config_invalid_rc2` — `BULAT_MORNING_AT=25:00` → rc 2 до первого задания.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. Токен и тексты операций в stderr не попадают: печатаются только код задания и код исхода.
- [ ] **Step 4:** полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 4 — планировщик агента-диспетчера`.

### Task 5: Бэкап и восстановление — `bulat backup` (D7)

**Files:**
- Create: `src/bulat/backup.py`
- Modify: `src/bulat/cli.py` (`backup run|daemon|list|restore`)
- Test: `tests/test_backup.py` (настоящие `pg_dump`/`pg_restore` из pgserver; путь к каталогу bin — `BULAT_PG_BIN`, в тестах — `pgserver/pginstall/bin`)

**Interfaces:**
- Produces:
  - `run_backup(url: str, dir: Path, *, now: datetime, keep: int, pg_bin: Path | None) -> Path`;
  - `rotate(dir: Path, keep: int) -> list[Path]` — удалённые;
  - `list_backups(dir) -> list[Path]` — новейший первым;
  - `restore(url, file: Path, *, pg_bin) -> None`, бросает `BackupError(code)`. Коды: `pg_dump_failed`, `pg_restore_failed`, `checksum_mismatch`, `restore_flag_required`, `backup_not_found`.

  CLI: `backup run` печатает `backup=<имя файла>`, rc 0 / 1; `backup restore <файл> --replace-all-data` → rc 0 / 2.

- [ ] **Step 1: тесты.**
  - `test_backup_creates_dump_and_checksum` — файл по шаблону D7 и `.sha256` с верной суммой, `*.partial` нет;
  - `test_restore_round_trip` — засев → бэкап → `DELETE` заказов → restore → число заказов как до удаления;
  - `test_backup_failed_dump_leaves_no_file` — `pg_bin` с подложным `pg_dump`, выходящим с кодом 1 → `BackupError("pg_dump_failed")`, в каталоге нет ни `.dump`, ни `.partial`;
  - `test_backup_rotation_keeps_newest_and_ignores_foreign` — 16 копий и `notes.txt`, `keep=14` → удалены 2 старейшие пары, `notes.txt` на месте;
  - `test_restore_requires_flag` — CLI без `--replace-all-data` → rc 2 `restore_flag_required`, база не тронута;
  - `test_restore_rejects_bad_checksum` — испорченная `.sha256` → rc 2 `checksum_mismatch`, база не тронута;
  - `test_backup_password_not_in_argv` — подложный `pg_dump` пишет свой argv в файл: пароля из URL там нет, а `PGPASSWORD` в окружении есть.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. URL SQLAlchemy (`postgresql+psycopg://`) разбирается в `PGHOST/PGPORT/PGUSER/PGDATABASE/PGPASSWORD`. Подпроцессы — с таймаутом (`BULAT_BACKUP_TIMEOUT`, по умолчанию 1800 с). `daemon` — цикл тех же `clock`/`sleep`, что у задачи 4.
- [ ] **Step 4:** полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 5 — бэкап, ротация и восстановление`.

### Task 6: Образ, Compose, `install.sh` и пакет поставки (D1, D2, D6, D8)

**Files:**
- Create: `Dockerfile`, `.dockerignore`, `docker/entrypoint.sh`, `compose.yaml`, `.env.example`, `install.sh`, `scripts/make-bundle.sh`
- Modify: `.gitignore` (`dist/`, `.env`, `backups/`), `pyproject.toml` (dev `pyyaml`), `uv.lock`, `docs/sbom.md`, `README.md` (раздел «Установка демо-цеха»)
- Test: `tests/test_delivery.py`

**Interfaces:**
- Consumes: CLI задач 1–5.
- Produces:
  - сервисы `db`, `core`, `agents`, `backup`;
  - тома `pgdata`, `agent-token`; bind `./backups:/backups`;
  - `install.sh [--today ГГГГ-ММ-ДД]`.

  Порядок `install.sh`:
  1. Проверка root и ОС: нет `apt-get` и нет `docker` → rc 2 `unsupported_os`.
  2. Docker Engine и плагин Compose ставятся из официального apt-репозитория Docker, если их нет.
  3. `.env` создаётся только если его нет: копия `.env.example` и сгенерированный `POSTGRES_PASSWORD`, `umask 077`.
  4. Установка уже стояла (том `pgdata` есть, `db` здоров) → `docker compose run --rm backup bulat backup run`, при rc ≠ 0 — стоп, rc 1 `backup_before_upgrade_failed`.
  5. `docker compose up -d --build --wait`.
  6. `docker compose exec -T core bulat demo bootstrap --today <дата> --agent-token-out /run/bulat/agent/dispatcher.token`.
  7. Итог в stdout: адрес `http://127.0.0.1:${BULAT_PORT}`, команда туннеля, команда пароля владельца через stdin. Пароля и секретов в выводе нет.

- [ ] **Step 1: статические тесты** (`yaml.safe_load(compose.yaml)`):
  - `test_compose_publishes_loopback_only` — у `core` ровно один порт `127.0.0.1:${BULAT_PORT:-8080}:8000`, у `db` портов нет;
  - `test_compose_services_and_healthchecks` — четыре сервиса; у `db` и `core` есть `healthcheck` (`pg_isready`; `/api/v1/health`); `core` ждёт `db: service_healthy`, `agents` ждёт `core: service_healthy`; `restart: unless-stopped` у всех;
  - `test_compose_no_secrets_inline` — в `compose.yaml` нет значений `POSTGRES_PASSWORD`, только `env_file: .env` и `${…}`;
  - `test_images_pinned_no_latest` — каждый `FROM` и `image:` из списка Tech Stack, ни одного `latest`;
  - `test_dockerfile_runs_as_non_root` — последний `USER` — `bulat`, `uv sync --frozen --no-dev`;
  - `test_dockerignore_and_archive_exclude_secrets` — `.dockerignore` содержит каждый шаблон из Global Constraints; `git check-attr`/`git archive --list` по HEAD не даёт `.env`, `*.token`, `backups/`;
  - `test_env_example_llm_empty` — `BULAT_LLM_URL=`, `BULAT_LLM_POOL=`, `BULAT_LLM_KEY=` пустые; в файле нет `:4000` с адресом хоста лаборатории и имён моделей.

  Тесты скриптов (`bash`, подложные `docker` и `apt-get` в PATH пишут вызовы в журнал):
  - `test_install_first_run_creates_env_once` — `.env` создан, права 600, `POSTGRES_PASSWORD` — 48 hex; вызовы: `compose up -d --build --wait`, затем `exec -T core bulat demo bootstrap`; бэкапа нет;
  - `test_install_second_run_keeps_env` — второй запуск: `.env` побайтно тот же;
  - `test_install_upgrade_backs_up_before_up` — при «стоявшей установке» вызов `backup run` идёт раньше `up`; подложный бэкап с rc 1 → `install.sh` rc 1, `up` не вызван;
  - `test_install_output_has_no_secret` — stdout и stderr не содержат значение `POSTGRES_PASSWORD`;
  - `test_install_unsupported_os_rc2`;
  - `test_make_bundle_refuses_dirty_tree` и `test_make_bundle_contents` — в архиве есть `bulat/install.sh`, `bulat/LICENSE`, `bulat/compose.yaml` и нет `bulat/.env`.
- [ ] **Step 2:** прогон — FAIL.
- [ ] **Step 3:** реализация. `entrypoint.sh`: `bulat db wait --timeout 90 && alembic upgrade head && exec bulat serve --host 0.0.0.0 --port 8000`, `BULAT_WEB_DIST=/app/web/dist`. Этап Node — `npm ci` и `npm run build` (с `check-dist`). README — раздел «Установка демо-цеха»: пакет, туннель, пароль владельца через stdin, бэкап и восстановление, обновление, коды отказов.
- [ ] **Step 4:** `uv lock`, `uv run bulat sbom --write` (runtime-таблица не меняется: `pyyaml` — dev), полный прогон — PASS.
- [ ] **Step 5:** коммит `feat(plan7): задача 6 — образ, Compose, install.sh и пакет поставки`.

### Task 7: Живая приёмка на чистой ВМ (§7.8 п. 7)

Задачу ведёт контроллер. Исполнитель пишет только отчёт; правки по находкам — новыми задачами.

**Files:**
- Create: `docs/superpowers/reviews/plan7/live-acceptance.md`

ВМ — чистая Debian 12 или Ubuntu 24.04: только базовая система и SSH, не меньше 2 vCPU, 4 ГБ RAM и 20 ГБ диска. ВМ — Oracle Cloud Always Free, Ampere A1 Flex (arm64), Ubuntu 24.04, отдельный новый аккаунт (решение владельца 2026-11-07, заменило облачная ВМ CX22 от 2026-11-05). Регистрирует аккаунт владелец; ВМ создаёт контроллер по API-ключу, закрытая часть которого не покидает ноутбук. После приёмки ВМ не удаляется: на ней остаётся демо-цех с вымышленными данными, доступ только через SSH-туннель. Реальный цех на эту ВМ не переезжает. A1 в домашнем регионе не нашлось («Out of host capacity», 2026-11-07), поэтому приёмка идёт на временной x86-ВМ `VM.Standard.E5.Flex` 2 OCPU / 8 ГБ, Ubuntu 24.04, за счёт пробных кредитов Free Trial; после приёмки она удаляется (решение владельца 2026-11-07, вариант 1). Постоянную A1 под демо-цех контроллер пытается создать раз в 10 минут, не дольше суток; когда она появится, на неё ставится тот же пакет, и на arm64 повторяются шаги 1 и 3.

- [ ] **Step 1:** `scripts/make-bundle.sh` на чистом дереве → архив; `scp` на ВМ; `tar xzf`; `sh install.sh`. Записать время установки (замер) и rc.
- [ ] **Step 2:** через туннель — вход владельца после `passwd` через stdin, «Утро», карточка заказа, `/w/` на `localhost` (service worker зарегистрирован), режим мастера. Скриншоты — в отчёт.
- [ ] **Step 3:** `docker compose ps` — все сервисы `healthy`/`running`; в логах `agents` есть выполненное задание `allocate` с исходом `no_model`.
- [ ] **Step 4:** `backup run` → удалить заказ в кабине → `backup restore … --replace-all-data` → заказ на месте.
- [ ] **Step 5:** повторный `sh install.sh` — `.env` тот же, бэкап до `up`, данные на месте. `reboot` ВМ — сервисы поднялись сами.
- [ ] **Step 6:** проверка границы: с другой машины порт 8080 ВМ закрыт, порт 5432 закрыт; 6 неверных паролей — замок.
- [ ] **Step 7:** отчёт: что прогнано → вывод, находки с номерами, «не проверено». Коммит `docs(plan7): живая приёмка на чистой ВМ`.
