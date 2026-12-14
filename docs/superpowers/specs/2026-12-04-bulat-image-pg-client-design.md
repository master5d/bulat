# Образ Булата: клиент PostgreSQL 16 из образа `postgres:16-bookworm`

Дата: 2026-12-04. Размер: малое изменение (`Dockerfile` и один тест), короткий дизайн.

## Зачем

Установка на машину цеха (пилот, план 36) трижды упала на сборке образа: из сети цеха не отвечает `apt.postgresql.org` (IP 146.75.119.52, зеркала `ftp.postgresql.org` и `download.postgresql.org` тоже), а `deb.debian.org` и Docker Hub работают.
Строки 14–22 `Dockerfile` ставят `postgresql-client-16` именно из этого репозитория PGDG (нужен `pg_dump` не старее сервера 16, в Debian 12 клиент 15).
Владелец принял решение 2026-12-04 («да») обойти этот хост.

## Цели и не-цели

- Цель: образ собирается без обращения к `apt.postgresql.org`; `pg_dump`, `pg_restore` и `psql` версии 16 лежат в `/usr/local/bin` и работают (`backup run` и восстановление).
- Цель: сборка падает сразу, если библиотек не хватает (проверка `--version` прямо в `Dockerfile`).
- Не-цель: менять версию сервера, `compose.yaml` или код бэкапа.
- Анти-цель: потерять версию клиента 16 (клиент 15 из Debian не годится для дампа сервера 16).

## Подходы

1. Копировать `pg_dump`, `pg_restore`, `psql` и `libpq` из `postgres:16-bookworm` (выбран, «да» 2026-12-04): тот же образ уже закреплён в `compose.yaml`, Docker Hub доступен, хост PGDG не нужен.
2. Скачать три `.deb` на ноутбуке и устанавливать внутрь образа: обновление `install.sh` снова упрётся в закрытый хост, файлы надо носить руками.

## Решения

- Новая ступень `FROM postgres:16-bookworm AS pg` (образ уже в `PINNED` и в `compose.yaml`).
- В ступени `app`: убрать PGDG (ключ, `pgdg.list`, `postgresql-client-16`); `apt-get install --no-install-recommends fonts-dejavu-core libpq5 libreadline8` (из Debian; тянут `libssl3`, `libgssapi-krb5-2`, `libldap-2.5-0`); `COPY --from=pg /usr/lib/postgresql/16/bin/pg_dump /usr/lib/postgresql/16/bin/pg_restore /usr/lib/postgresql/16/bin/psql /usr/local/bin/`; `COPY --from=pg /usr/lib/x86_64-linux-gnu/libpq.so.5* /usr/lib/x86_64-linux-gnu/` (версия `libpq` 16 перекрывает Debian-ую); `RUN pg_dump --version && pg_restore --version && psql --version`.
- `curl` в образе больше не нужен (ключа нет): не ставить и не удалять.
- Что остаётся строителю: точный набор копируемых файлов `libpq`, если в `postgres:16-bookworm` их имена отличаются (проверка — `--version` в сборке).

## Проверка

`tests/test_delivery.py` (`remote.sh pytest`): обновлённые `test_images_pinned_no_latest` (набор `FROM` теперь содержит `postgres:16-bookworm`) и `test_dockerfile_runs_as_non_root` (вместо `postgresql-client-16` — наличие `COPY --from=pg` и `pg_dump --version`).
Приёмка на машине цеха: `sh install.sh --empty` собирает образ, `docker compose run --rm backup bulat backup run --dir /backups` создаёт копию.
