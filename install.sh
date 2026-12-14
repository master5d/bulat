#!/bin/sh
# Установка и обновление Булата: sh install.sh [--today ГГГГ-ММ-ДД] [--empty] [--demo]
# --empty — пустой цех без демо-данных; владельца после установки создают через bulat users add.
# Нужен root на Debian 12 / Ubuntu 24.04. Повторный запуск — обновление: .env не трогается, бэкап до миграции.
# Коды: 0 — готово; 1 — сбой шага; 2 — ошибка настройки или отказ. Каждый отказ — строка «install: <код>» в stderr.
set -eu
unset COMPOSE_PROJECT_NAME COMPOSE_FILE COMPOSE_PROFILES COMPOSE_PROJECT_DIRECTORY
case "$0" in
    */*) cd "${0%/*}/" ;;
esac

fail() {
    echo "install: $1" >&2
    exit "$2"
}

TODAY=""
EMPTY=""
DEMO=""
while [ $# -gt 0 ]; do
    case "$1" in
        --today)
            [ $# -ge 2 ] || fail arguments_invalid 2
            TODAY=$2
            shift 2
            ;;
        --empty)
            EMPTY=--empty
            shift
            ;;
        --demo)
            DEMO=1
            shift
            ;;
        *) fail arguments_invalid 2 ;;
    esac
done

[ "$(id -u)" = 0 ] || fail root_required 2
# Сначала отказ для неподдерживаемой ОС: в урезанном PATH может не быть даже date.
if ! command -v docker >/dev/null 2>&1 && ! command -v apt-get >/dev/null 2>&1; then
    fail unsupported_os 2
fi

[ -n "$TODAY" ] || TODAY=$(date +%F)
case "$TODAY" in
    [0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]) ;;
    *) fail today_invalid 2 ;;
esac

install_docker() {
    . /etc/os-release
    apt-get update -q
    apt-get install -y -q ca-certificates curl
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL --max-time 60 "https://download.docker.com/linux/$ID/gpg" -o /etc/apt/keyrings/docker.asc
    chmod a+r /etc/apt/keyrings/docker.asc
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.asc] https://download.docker.com/linux/$ID $VERSION_CODENAME stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update -q
    apt-get install -y -q docker-ce docker-ce-cli containerd.io docker-compose-plugin
}

if ! command -v docker >/dev/null 2>&1; then
    install_docker >/dev/null || fail docker_install_failed 1
fi
docker compose version >/dev/null 2>&1 || fail compose_missing 2

random_password() {
    od -An -tx1 -N24 /dev/urandom | tr -d ' \n'
}

# .env — один раз: пароль базы генерируется здесь и в argv дочерних процессов не попадает (printf — встроенная команда).
if [ ! -f .env ]; then
    umask 077
    PASSWORD=$(random_password)
    [ ${#PASSWORD} -eq 48 ] || fail password_generation_failed 1
    {
        grep -v '^POSTGRES_PASSWORD=' env.example
        printf 'POSTGRES_PASSWORD=%s\n' "$PASSWORD"
    } > .env.new
    mv .env.new .env
    unset PASSWORD
    umask 022
fi

mkdir -p backups
chown 10001:10001 backups

# Установка уже стояла — бэкап прежней версией до сборки и миграции новой.
if docker volume inspect bulat_pgdata >/dev/null 2>&1; then
    docker compose up -d --wait db || fail db_start_failed 1
    docker compose run --rm --no-deps backup bulat backup run --dir /backups || fail backup_before_upgrade_failed 1
fi

if [ -f demo.env ] || [ -n "$DEMO" ]; then
    # Два обновления пары не должны одновременно проверить пустоту демо и сбросить его дважды.
    exec 9<.
    flock -x 9 || fail demo_start_failed 1
fi
docker compose build || fail build_failed 1
docker compose up -d --wait db core backup || fail start_failed 1
docker compose exec -T core bulat demo bootstrap --today "$TODAY" --agent-token-out /run/bulat/agent/dispatcher.token ${EMPTY:+"$EMPTY"} \
    || fail bootstrap_failed 1
docker compose up -d agents || fail start_failed 1

demo_compose() (
    limit=$1
    shift
    unset POSTGRES_PASSWORD
    timeout "$limit" docker compose --env-file demo.env -f compose.demo.yaml -p bulat-demo "$@"
)

health_version() {
    expected_mode=$1
    shift
    "$@" exec -T core python -c '
import json, sys, urllib.request
with urllib.request.urlopen("http://127.0.0.1:8000/api/v1/health", timeout=5) as response:
    health = json.load(response)
if health.get("demo") is not (sys.argv[1] == "true"):
    raise SystemExit(1)
version = health["version"]
if not isinstance(version, str) or not version.strip():
    raise SystemExit(1)
print(version)' "$expected_mode"
}

NEW_DEMO=""
if [ -n "$DEMO" ] && [ ! -f demo.env ]; then
    umask 077
    db_password=$(random_password)
    demo_password=$(random_password)
    # Шесть десятичных цифр; ведущие нули сохраняются.
    demo_pin=$(random_password | tr -cd '0-9' | cut -c1-6)
    [ "${#db_password}" -eq 48 ] && [ "${#demo_password}" -eq 48 ] && [ "${#demo_pin}" -eq 6 ] \
        || fail demo_start_failed 1
    demo_tmp=$(mktemp .env.demo.XXXXXXXX) || fail demo_start_failed 1
    trap 'rm -f "$demo_tmp"' EXIT
    printf 'POSTGRES_PASSWORD=%s\nBULAT_DEMO_PASSWORD=%s\nBULAT_DEMO_PIN=%s\n' \
        "$db_password" "$demo_password" "$demo_pin" > "$demo_tmp" || fail demo_start_failed 1
    ln -T "$demo_tmp" demo.env || fail demo_start_failed 1
    rm -f "$demo_tmp"
    trap - EXIT
    unset db_password
    umask 022
    NEW_DEMO=1
fi

if [ -f demo.env ]; then
    demo_compose 610 up -d --wait --force-recreate --wait-timeout 600 || fail demo_start_failed 1
    prod_version=$(health_version false timeout 10 docker compose) || fail demo_start_failed 1
    demo_version=$(health_version true demo_compose 10) || fail demo_start_failed 1
    shop_exists=$(demo_compose 60 exec -T db psql -qXAt -v ON_ERROR_STOP=1 -U bulat -d bulat \
        -c "SET statement_timeout = '30s'" \
        -c 'SELECT EXISTS (SELECT 1 FROM shop_settings)') || fail demo_start_failed 1
    case "$shop_exists" in
        f) demo_compose 900 exec -T core bulat demo reset --today "$TODAY" || fail demo_start_failed 1 ;;
        t) ;;
        *) fail demo_start_failed 1 ;;
    esac
    [ "$prod_version" = "$demo_version" ] || fail demo_version_mismatch 1
fi

PORT=$(sed -n 's/^BULAT_PORT=//p' .env)
PORT=${PORT:-8080}
cat <<EOF
Булат установлен: http://127.0.0.1:$PORT на этой ВМ (наружу порт не открыт).
С рабочей машины: ssh -L $PORT:127.0.0.1:$PORT <пользователь>@<адрес ВМ>, затем http://localhost:$PORT
EOF
case "$EMPTY" in
    --empty)
        cat <<EOF
Владельца заводит команда (пароль — только через stdin):
  docker compose exec -T core bulat users add --login owner --display-name <имя> --role owner --password-stdin
EOF
        ;;
    *)
        cat <<EOF
Пароль владельца демо (логин owner) — только через stdin:
  docker compose exec -T core bulat users passwd --login owner --password-stdin
EOF
        ;;
esac
echo 'Бэкап сейчас: docker compose run --rm backup bulat backup run --dir /backups'
if [ -n "$NEW_DEMO" ]; then
    if [ -t 1 ]; then
        printf 'Демо-копия. Пароль пользователей: %s\nПИН рабочих: %s\n' "$demo_password" "$demo_pin"
    else
        printf 'Учётные данные демо (BULAT_DEMO_PASSWORD и BULAT_DEMO_PIN) лежат в %s/demo.env\n' "$PWD"
    fi
fi
