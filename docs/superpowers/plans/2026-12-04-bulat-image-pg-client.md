# План 37. Клиент PostgreSQL 16 из образа `postgres:16-bookworm`

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development (recommended) or
> superpowers:executing-plans to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** образ Булата собирается без `apt.postgresql.org`: `pg_dump`, `pg_restore`, `psql` версии 16 копируются из `postgres:16-bookworm`.

**Architecture:** новая ступень `pg` в `Dockerfile`; ступень `app` ставит из Debian только `fonts-dejavu-core libpq5 libreadline8`, копирует бинарники и `libpq` из `pg`, проверяет `--version`.

**Tech Stack:** Docker (multi-stage), Debian 12, pytest.

**Spec:** `docs/superpowers/specs/2026-12-04-bulat-image-pg-client-design.md`.

## Global Constraints

- Клиент PostgreSQL в образе — версии 16 (не 15): `pg_dump`, `pg_restore`, `psql` в `/usr/local/bin`.
- Образ собирается без обращения к `apt.postgresql.org`; других сторонних репозиториев не добавлять.
- Все `FROM` закреплены (`PINNED`), `latest` не используется; пользователь контейнера по-прежнему `bulat` (последний `USER`).
- Права и существующие тесты не ослаблять. Тесты Python: `remote.sh pytest <путь>`. Исполнитель не коммитит; `git add` поимённо. README и BACKLOG корня правит контроллер.
- Известные красные вне пакета: `tests/test_backup.py`, `tests/test_web_fixtures.py::test_every_fixture_has_route`.
- Сборка образа в песочнице исполнителя невозможна: приёмка сборки — контроллером на машине цеха.

## Review Focus

1. Не осталось ни одной ссылки на `apt.postgresql.org` и `pgdg` в `Dockerfile`.
2. Копируются все три бинарника (`pg_dump`, `pg_restore`, `psql`: их зовёт `src/bulat/backup.py`) и `libpq.so.5*`; `RUN` с `--version` для всех трёх стоит после копирования.
3. `ca-certificates` остаётся в образе (HTTPS из приложения), `curl` не ставится.
4. `test_images_pinned_no_latest` и `test_dockerfile_runs_as_non_root` проверяют новое содержимое, а не пустую оболочку.
5. Порядок `COPY`/`RUN` сохраняет кэш слоёв установки зависимостей `uv sync` (изменения в `src` их не сбрасывают).

---

### Task 1: Ступень `pg` в Dockerfile

**Files:**
- Modify: `{Dockerfile,.dockerignore}`
- Test: `tests/test_delivery.py`

**Interfaces:**
- Consumes: `PINNED` (набор закреплённых образов) и `_compose()` в `tests/test_delivery.py`.
- Produces: `Dockerfile` со ступенями `web`, `uv`, `pg`, `app`; в образе `/usr/local/bin/{pg_dump,pg_restore,psql}` версии 16.

- [ ] **Step 1: Тесты** в `tests/test_delivery.py`: `test_images_pinned_no_latest` — множество `FROM` равно `{"node:22.23.4-bookworm-slim", "ghcr.io/astral-sh/uv:0.11", "postgres:16-bookworm", "python:3.12-slim-bookworm"}`; `test_dockerfile_runs_as_non_root` — вместо `"postgresql-client-16" in text` проверки: `"COPY --from=pg"` в тексте, `"pg_dump --version"` в тексте, `"apt.postgresql.org"` и `"pgdg"` в тексте отсутствуют; новый `test_dockerfile_copies_all_pg_tools` — в тексте есть `pg_dump`, `pg_restore`, `psql`, `libpq.so.5`.
- [ ] **Step 2: Прогон** `remote.sh pytest tests/test_delivery.py` — новые проверки красные.
- [ ] **Step 3: Реализация** в `Dockerfile` по разделу «Решения» спеки: ступень `FROM postgres:16-bookworm AS pg`; в `app` — один `RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core libpq5 libreadline8 && rm -rf /var/lib/apt/lists/*` вместо блока PGDG, затем `COPY --from=pg` бинарников и `libpq.so.5*`, затем `RUN pg_dump --version && pg_restore --version && psql --version`; комментарий над блоком обновить (почему клиент берётся из образа). Остальное не менять.
- [ ] **Step 4: Прогон** `remote.sh pytest tests/test_delivery.py` — новые зелёные, красных кроме известных вне пакета нет. Не коммитить.
