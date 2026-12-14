#!/bin/sh
# Старт ядра (план 7, D2): ждать базу, применить миграции, поднять API с кабиной на адресе контейнера.
set -eu
cd /app
bulat db wait --timeout 90
alembic upgrade head
exec bulat serve --host 0.0.0.0 --port 8000
