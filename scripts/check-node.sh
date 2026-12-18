#!/usr/bin/env bash
# Проверка дерева на узле флота: у каждого плана свой изолированный каталог, чужие прогоны не мешают.
# Локально (Windows ARM64) нативные тесты не идут, поэтому гоняем на узле.
#
#   bash scripts/check-node.sh <узел> <slug> pytest [аргументы pytest]
#   bash scripts/check-node.sh <узел> <slug> sh '<команда>' [путь …]   # путь после команды забирается обратно
#   bash scripts/check-node.sh <узел> <slug> skipped                    # список node id, которые узел не оценивает
#   bash scripts/check-node.sh complement <slug>                        # на хабе прогнать то, что другие узлы не оценивают
#
# Узлы:
#   hetzner  Linux x86_64 в контейнере bulat-check:py312. ЭТАЛОН: оценивает всё, на нём последнее слово.
#   studio   macOS arm64, нативный Python 3.12 от uv. Самый быстрый; список узла — scripts/check-node-skip/studio.txt.
#   ultra    этот ноутбук, x64-Python 3.12 под эмуляцией (Smart App Control выключен); список — .../ultra.txt.
#
# Дерево на узле = HEAD рабочего дерева + его незакоммиченные правки (изменённые, новые, удалённые файлы).
# Последняя строка вывода — REMOTE_RC=<код>; код выхода скрипта тот же.
# Коды: 90 push, 91 checkout, 92 overlay, 93 delete, 94 fetch, 95 lock, 75 мало памяти на hetzner, 2 неверный вызов.
# hetzner: CHECK_MIN_MEM_MB (по умолчанию 3584) — минимум MemAvailable для старта; после прогона каталог и том плана снимаются.
# На studio и ultra в режиме pytest каждый id из списка узла добавляется как --deselect (CHECK_NO_SKIP=1 отключает).
set -u
TREE="$(git rev-parse --show-toplevel)" || exit 2
cd "$TREE" || exit 2
# Списки лежат рядом со скриптом, а не в проверяемом дереве: у ветки плана их может не быть.
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)/check-node-skip"

node="${1:-}"; shift || true
usage() { sed -n '2,10p' "${BASH_SOURCE[0]}" >&2; exit 2; }

skip_args() {  # --deselect <id> по списку узла
  local f="$HERE/$1.txt" line
  [ "${CHECK_NO_SKIP:-0}" = 1 ] && return 0
  [ -f "$f" ] || return 0
  while IFS= read -r line; do
    line="${line%%#*}"; line="${line%"${line##*[![:space:]]}"}"
    [ -n "$line" ] && printf '%s\0' --deselect "$line"
  done < "$f"
}

if [ "$node" = complement ]; then
  slug="${1:?нужен slug}"
  ids=()
  for n in studio ultra; do
    f="$HERE/$n.txt"; [ -f "$f" ] || continue
    while IFS= read -r line; do
      line="${line%%#*}"; line="${line%"${line##*[![:space:]]}"}"
      # Ветка плана может быть старше списка: теста, которого в её дереве нет, не запрашиваем (иначе pytest rc 4).
      [ -n "$line" ] && [ -e "${line%%::*}" ] && ids+=("$line")
    done < "$f"
  done
  [ "${#ids[@]}" -gt 0 ] || { echo "REMOTE_RC=0 (пусто: другие узлы оценивают всё)"; exit 0; }
  mapfile -t ids < <(printf '%s\n' "${ids[@]}" | sort -u)
  exec bash "${BASH_SOURCE[0]}" hetzner "$slug" pytest "${ids[@]}"
fi

slug="${1:-}"; shift || true
mode="${1:-}"; shift || true
[[ "$slug" =~ ^[a-z0-9][a-z0-9-]{0,40}$ ]] || { echo "slug: строчные латинские буквы, цифры, дефис" >&2; usage; }
case "$node" in hetzner|studio|ultra) ;; *) usage ;; esac

if [ "$mode" = skipped ]; then
  f="$HERE/$node.txt"
  [ -f "$f" ] && sed -E 's/#.*//; s/[[:space:]]+$//; /^$/d' "$f"
  exit 0
fi
case "$mode" in
  pytest) fetch=() ; user_cmd="" ;;
  sh)     user_cmd="${1:?нужна команда}"; shift; fetch=("$@") ;;
  *) usage ;;
esac

head_sha="$(git rev-parse HEAD)"
mapfile -d '' overlay < <(git ls-files -m -o --exclude-standard -z)
mapfile -d '' deleted < <(git ls-files -d -z)

# ---------------------------------------------------------------- hetzner
# Диск хаба мал (38 ГБ), память тоже (7,6 ГБ): кэш uv/pip — один общий том на все планы, а домашний том плана
# (venv) и каталог плана снимаются после каждого прогона при любом исходе. Остаются bare-репо, общий кэш и файл замка.
# Перед docker run хаб проверяет MemAvailable: меньше CHECK_MIN_MEM_MB (по умолчанию 3584 МБ) — отказ с кодом 75. Прогоны на хабе идут по одному: общий замок `/root/bulat-check-host.lock`, у контейнера `--memory-swap` = `--memory`.
run_hetzner() {
  local HOST=hetzner BARE=/root/bulat-check.git WORK=/root/bulat-check-$slug
  local SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 "$HOST")
  local HOMEVOL=bulat-check-$slug-home CACHEVOL=bulat-check-uv-cache
  local min_mb="${CHECK_MIN_MEM_MB:-3584}"
  [[ "$min_mb" =~ ^[0-9]+$ ]] || { echo "CHECK_MIN_MEM_MB: нужно целое число МБ" >&2; return 2; }
  local rc
  hetzner_steps "$@"; rc=$?
  # Уборка под тем же замком, что и прогон: не снимать дерево, пока тот же план гоняется в другом сеансе.
  "${SSH[@]}" "exec 9>/root/bulat-check-$slug.lock; flock -w 3600 9; docker volume rm -f $HOMEVOL >/dev/null 2>&1; rm -rf $WORK" \
    || echo "check-node: уборка на $HOST не удалась — снять вручную том $HOMEVOL и каталог $WORK" >&2
  return "$rc"
}

hetzner_steps() {
  local inner
  if [ "$mode" = pytest ]; then inner="uv sync -q && uv run pytest $(printf '%q ' "$@")"; else inner="uv sync -q && $user_cmd"; fi
  git push -q -f "ssh://$HOST$BARE" "HEAD:refs/heads/check-$slug" || { echo "REMOTE_RC=90 (push)"; return 90; }
  "${SSH[@]}" "set -e; mkdir -p $WORK; exec 9>/root/bulat-check-$slug.lock; flock -w 1800 9; cd $WORK; g() { git -c safe.directory=$WORK \"\$@\"; }; [ -d .git ] || g clone -q $BARE .; g reset -q --hard; g clean -fdq; g fetch -q origin; g checkout -q --detach $head_sha; g reset -q --hard $head_sha; g clean -fdq" \
    || { echo "REMOTE_RC=91 (checkout)"; return 91; }
  if [ "${#overlay[@]}" -gt 0 ]; then
    printf '%s\0' "${overlay[@]}" | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
      | tar --null -T - -cf - | "${SSH[@]}" "tar -xf - -C $WORK" || { echo "REMOTE_RC=92 (overlay)"; return 92; }
  fi
  if [ "${#deleted[@]}" -gt 0 ]; then
    printf '%s\0' "${deleted[@]}" | "${SSH[@]}" "cd $WORK && xargs -0 -r rm -f --" || { echo "REMOTE_RC=93 (delete)"; return 93; }
  fi
  # Общий кэш — в /home/tester/.cache (uv и pip по умолчанию пишут туда); venv остаётся там, где его кладёт образ.
  # Корень нового тома принадлежит root — отдаём его пользователю контейнера (uid 1000, как и $WORK).
  # Замок на ветку не мешает трём веткам идти разом: 2026-12-07 три прогона по 3 ГБ на 7,6 ГБ RAM дали
  # семь global OOM на хабе. Общий замок хоста — не больше одного контейнера тестов за раз.
  "${SSH[@]}" "exec 9>/root/bulat-check-$slug.lock; flock -w 3600 9; exec 8>/root/bulat-check-host.lock; flock -w 3600 8; \
avail=\$(awk '/^MemAvailable:/ {print \$2}' /proc/meminfo); \
if [ \"\${avail:-0}\" -lt $((min_mb * 1024)) ]; then echo \"check-node: на $HOST MemAvailable \$((\${avail:-0} / 1024)) МБ < $min_mb МБ (CHECK_MIN_MEM_MB) — прогон не запущен\" >&2; exit 75; fi; \
chown -R 1000:1000 $WORK; docker image inspect bulat-check:py312 >/dev/null 2>&1 || docker build -q -t bulat-check:py312 - < /root/bulat-check.Dockerfile >/dev/null; \
docker volume create $CACHEVOL >/dev/null && chown 1000:1000 \"\$(docker volume inspect -f '{{.Mountpoint}}' $CACHEVOL)\"; \
trap 'docker volume rm -f $HOMEVOL >/dev/null 2>&1' EXIT; \
docker run --rm --cpus 2 --memory 3g --memory-swap 3g ${REMOTE_ENV_FILE:+--network host --env-file $REMOTE_ENV_FILE} -v $HOMEVOL:/home/tester -v $CACHEVOL:/home/tester/.cache -v $WORK:/work -w /work bulat-check:py312 sh -c $(printf '%q' "$inner")"
  local rc=$?
  for path in "${fetch[@]:-}"; do
    [ -n "$path" ] || continue
    "${SSH[@]}" "tar -cf - -C $WORK $(printf '%q' "$path")" | tar -xf - -C "$TREE" || { echo "REMOTE_RC=94 (fetch $path)"; return 94; }
  done
  echo "REMOTE_RC=$rc"; return "$rc"
}

# ---------------------------------------------------------------- studio
run_studio() {
  local HOST=studio
  local SSH=(ssh -o BatchMode=yes -o ConnectTimeout=15 -o ServerAliveInterval=30 -o ServerAliveCountMax=6 "$HOST")
  # ssh на studio отдаёт код 0 при любом коде удалённой команды (login(1) его теряет): код берём из маркера __RC=.
  srun() {
    local out rc; out="$(mktemp)"
    "${SSH[@]}" "$1; echo __RC=\$?" 2>&1 | tee "$out" | grep -v '^__RC='
    rc="$(grep -o '^__RC=[0-9]*' "$out" | tail -1 | cut -d= -f2)"; rm -f "$out"
    [ -n "$rc" ] || return 97
    return "$rc"
  }
  local H; H="$("${SSH[@]}" 'echo $HOME' 2>/dev/null | tail -1)"
  [ -n "$H" ] || { echo "REMOTE_RC=90 (studio недоступна)"; return 90; }
  local ROOT="$H/bulat-check" BARE="$H/bulat-check/repo.git" WORK="$H/bulat-check/$slug"
  local pre='export PATH=$HOME/.local/bin:$PATH; export UV_PROJECT_ENVIRONMENT='"$WORK"'/.venv;'
  local inner args=()
  if [ "$mode" = pytest ]; then
    while IFS= read -r -d '' a; do args+=("$a"); done < <(skip_args studio)
    inner="uv sync -q --python 3.12 --group dev && uv run --python 3.12 pytest $(printf '%q ' "${args[@]}" "$@")"
  else inner="uv sync -q --python 3.12 --group dev && $user_cmd"; fi
  srun "mkdir -p $ROOT; [ -d $BARE ] || git init -q --bare $BARE" || { echo "REMOTE_RC=90 (init)"; return 90; }
  git push -q -f "ssh://$HOST$BARE" "HEAD:refs/heads/check-$slug" || { echo "REMOTE_RC=90 (push)"; return 90; }
  # lockf ждёт замок до 1800 с; один план = один прогон за раз
  srun "mkdir -p $WORK; cd $WORK; lockf -t 1800 $ROOT/$slug.lock sh -c 'g() { git \"\$@\"; }; [ -d .git ] || g clone -q $BARE .; g reset -q --hard; g clean -fdq -e .venv; g fetch -q origin; g checkout -q --detach $head_sha; g reset -q --hard $head_sha; g clean -fdq -e .venv'" \
    || { echo "REMOTE_RC=91 (checkout)"; return 91; }
  if [ "${#overlay[@]}" -gt 0 ]; then
    printf '%s\0' "${overlay[@]}" | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
      | tar --null -T - -cf - | srun "tar -xf - -C $WORK" || { echo "REMOTE_RC=92 (overlay)"; return 92; }
  fi
  if [ "${#deleted[@]}" -gt 0 ]; then
    printf '%s\0' "${deleted[@]}" | srun "cd $WORK && xargs -0 -n1 rm -f --" || { echo "REMOTE_RC=93 (delete)"; return 93; }
  fi
  srun "$pre cd $WORK && lockf -t 3600 $ROOT/$slug.lock sh -c $(printf '%q' "$inner")"
  local rc=$?
  for path in "${fetch[@]:-}"; do
    [ -n "$path" ] || continue
    "${SSH[@]}" "tar -cf - -C $WORK $(printf '%q' "$path")" | tar -xf - -C "$TREE" || { echo "REMOTE_RC=94 (fetch $path)"; return 94; }
  done
  echo "REMOTE_RC=$rc"; return "$rc"
}

# ---------------------------------------------------------------- ultra (локально, без ssh)
run_ultra() {
  local ROOT=/c/agents/bulat-check WORK=/c/agents/bulat-check/$slug
  local lock="$ROOT/$slug.lock.d" waited=0
  mkdir -p "$ROOT" "$WORK" || { echo "REMOTE_RC=91 (каталог)"; return 91; }
  until mkdir "$lock" 2>/dev/null; do
    sleep 5; waited=$((waited+5))
    [ "$waited" -ge 1800 ] && { echo "REMOTE_RC=95 (замок $lock)"; return 95; }
  done
  trap 'rmdir "$lock" 2>/dev/null' RETURN
  # Дерево заменяется целиком, кроме .venv (он дорог): каталог — собственный, имя прошло проверку slug.
  find "$WORK" -mindepth 1 -maxdepth 1 ! -name .venv -exec rm -rf {} + || { echo "REMOTE_RC=91 (очистка)"; return 91; }
  git archive "$head_sha" | tar -x -C "$WORK" || { echo "REMOTE_RC=91 (archive)"; return 91; }
  if [ "${#overlay[@]}" -gt 0 ]; then
    printf '%s\0' "${overlay[@]}" | while IFS= read -r -d '' f; do [ -e "$f" ] && printf '%s\0' "$f"; done \
      | tar --null -T - -cf - | tar -xf - -C "$WORK" || { echo "REMOTE_RC=92 (overlay)"; return 92; }
  fi
  for f in "${deleted[@]:-}"; do [ -n "$f" ] && rm -f -- "$WORK/$f"; done
  cd "$WORK" || return 91
  export UV_PROJECT_ENVIRONMENT="$WORK/.venv"
  uv sync --locked -q --python cpython-3.12-windows-x86_64-none --group dev || { echo "REMOTE_RC=96 (uv sync)"; return 96; }
  export PATH="$WORK/.venv/Scripts:$PATH"
  # Mandatory: pytest must exercise the real time zone and CAD geometry on this node.
  python -I "$HERE/../prepare-ultra-tests.py" || { echo "REMOTE_RC=96 (ULTRA test environment)"; return 96; }
  local rc args=()
  if [ "$mode" = pytest ]; then
    while IFS= read -r -d '' a; do args+=("$a"); done < <(skip_args ultra)
    python -m pytest "${args[@]}" "$@"; rc=$?
  else
    bash -c "$user_cmd"; rc=$?
  fi
  for path in "${fetch[@]:-}"; do
    [ -n "$path" ] || continue
    mkdir -p "$TREE/$(dirname "$path")" && cp -r "$WORK/$path" "$TREE/$path" || { echo "REMOTE_RC=94 (fetch $path)"; return 94; }
  done
  echo "REMOTE_RC=$rc"; return "$rc"
}

case "$node" in
  hetzner) run_hetzner "$@" ;;
  studio)  run_studio "$@" ;;
  ultra)   run_ultra "$@" ;;
esac
exit $?
