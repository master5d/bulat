# Образ Булата (план 7, D2): кабина собирается Node, ядро — Python 3.12 с uv. Один образ — сервисы core, agents, backup.

FROM node:22.23.4-bookworm-slim AS web
WORKDIR /src
COPY web/package.json web/package-lock.json web/
COPY web/vendor web/vendor
RUN npm --prefix web ci
COPY . .
RUN npm --prefix web run build

FROM ghcr.io/astral-sh/uv:0.11 AS uv

FROM postgres:16-bookworm AS pg

FROM python:3.12-slim-bookworm AS app
# libgl1 — системная зависимость OCP (чтение STEP): без неё import OCP падает на libGL.so.1.
# Клиент PostgreSQL 16 — из образа postgres:16-bookworm: pg_dump должен быть не старее сервера, без стороннего apt-репозитория.
RUN apt-get update \
 && apt-get install -y --no-install-recommends ca-certificates fonts-dejavu-core libgl1 libpq5 libreadline8 \
 && rm -rf /var/lib/apt/lists/*
COPY --from=pg /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /usr/lib/postgresql/16/bin/psql /usr/local/bin/
COPY --from=pg /usr/lib/x86_64-linux-gnu/libpq.so.5* /usr/lib/x86_64-linux-gnu/
RUN pg_dump --version && pg_restore --version && psql --version
COPY --from=uv /uv /usr/local/bin/uv
ENV UV_COMPILE_BYTECODE=1 UV_LINK_MODE=copy UV_PROJECT_ENVIRONMENT=/app/.venv
WORKDIR /app
COPY pyproject.toml uv.lock README.md LICENSE ./
RUN uv sync --frozen --no-dev --no-install-project
COPY src src
COPY migrations migrations
COPY alembic.ini ./
RUN uv sync --frozen --no-dev
COPY --from=web /src/web/dist /app/web/dist
COPY docker/entrypoint.sh /app/docker/entrypoint.sh
# Версия сборки (план 42, задача 3): VERSION из пакета поставки -> /app/VERSION. Шаблон VERSIO[N] не требует файла:
# дерево без него (сборка из git) тоже собирается, версия тогда unknown. LICENSE — опорный файл, чтобы COPY не был пустым.
COPY LICENSE VERSIO[N] /app/
RUN useradd --uid 10001 --create-home --shell /usr/sbin/nologin bulat \
 && mkdir -p /backups /run/bulat/agent \
 && chown bulat:bulat /backups /run/bulat/agent && chmod 700 /run/bulat/agent
# PYTHONUNBUFFERED: итог заданий на stdout сразу виден в `docker compose logs`, а не застревает в буфере.
ENV PATH=/app/.venv/bin:$PATH BULAT_WEB_DIST=/app/web/dist PYTHONUNBUFFERED=1
USER bulat
EXPOSE 8000
CMD ["sh", "/app/docker/entrypoint.sh"]
