"""Поставка (план 7, задача 6): статические проверки образа и Compose, install.sh и пакета на подложных docker/apt."""

import os
import re
import shlex
import shutil
import stat
import subprocess
import tarfile
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
PINNED = {"node:22.23.4-bookworm-slim", "ghcr.io/astral-sh/uv:0.11", "python:3.12-slim-bookworm", "postgres:16-bookworm",
          "bulat:local"}
SH = shutil.which("sh")
needs_sh = pytest.mark.skipif(SH is None, reason="нет sh в PATH")
needs_install_sh = pytest.mark.skipif(
    SH is None or os.name != "posix", reason="install.sh требует POSIX sh и Unix-права",
)


def _compose():
    return yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))


def test_compose_publishes_loopback_only():
    services = _compose()["services"]
    assert services["core"]["ports"] == ["127.0.0.1:${BULAT_PORT:-8080}:8000"]
    for name, service in services.items():
        if name != "core":
            assert "ports" not in service, name


def test_compose_services_and_healthchecks():
    services = _compose()["services"]
    assert set(services) == {"db", "core", "agents", "backup"}
    assert "pg_isready" in " ".join(services["db"]["healthcheck"]["test"])
    assert "/api/v1/health" in " ".join(services["core"]["healthcheck"]["test"])
    assert services["core"]["depends_on"] == {"db": {"condition": "service_healthy"}}
    assert services["agents"]["depends_on"] == {"core": {"condition": "service_healthy"}}
    assert services["backup"]["depends_on"] == {"db": {"condition": "service_healthy"}}
    assert {service["restart"] for service in services.values()} == {"unless-stopped"}
    assert services["agents"]["volumes"] == ["agent-token:/run/bulat/agent:ro"]


def test_compose_no_secrets_inline():
    text = (ROOT / "compose.yaml").read_text(encoding="utf-8")
    assert not re.search(r"^\s*POSTGRES_PASSWORD\s*:", text, flags=re.M)
    assert "${POSTGRES_PASSWORD:?" in text
    for service in _compose()["services"].values():
        assert service["env_file"] == ".env"


def test_images_pinned_no_latest():
    froms = re.findall(r"^FROM\s+(\S+)", (ROOT / "Dockerfile").read_text(encoding="utf-8"), flags=re.M)
    images = {service["image"] for service in _compose()["services"].values()}
    assert set(froms) | images <= PINNED
    assert set(froms) == {"node:22.23.4-bookworm-slim", "ghcr.io/astral-sh/uv:0.11", "postgres:16-bookworm",
                         "python:3.12-slim-bookworm"}
    assert "latest" not in (ROOT / "Dockerfile").read_text(encoding="utf-8") + (ROOT / "compose.yaml").read_text(encoding="utf-8")


def test_dockerfile_runs_as_non_root():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.findall(r"^USER\s+(\S+)", text, flags=re.M)[-1] == "bulat"
    assert "uv sync --frozen --no-dev" in text
    assert "COPY --from=pg" in text
    assert "pg_dump --version" in text
    assert "apt.postgresql.org" not in text
    assert "pgdg" not in text


def test_dockerfile_copies_all_pg_tools():
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    for name in ("pg_dump", "pg_restore", "psql", "libpq.so.5"):
        assert name in text, name


def test_image_python_output_unbuffered():
    # Живая приёмка 2026-11-07: без этого итог планировщика (JSON на stdout) застревал в буфере, и `docker compose
    # logs agents` показывал только отказы — оператор видел пустой лог у работающих агентов.
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^ENV\s.*\bPYTHONUNBUFFERED=1\b", text, flags=re.M)


def test_dockerignore_and_archive_exclude_secrets():
    ignored = set((ROOT / ".dockerignore").read_text(encoding="utf-8").split())
    assert {".env", ".env.*", "*.token", "backups/", "node_modules/", ".venv/", "web/dist/", ".superpowers/", ".git/"} <= ignored
    tracked = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split()
    assert not [p for p in tracked if p == ".env" or p.endswith(".token") or p.startswith("backups/")]


def test_env_example_llm_empty():
    lines = (ROOT / "env.example").read_text(encoding="utf-8").splitlines()
    for key in ("BULAT_LLM_URL", "BULAT_LLM_POOL", "BULAT_LLM_KEY", "POSTGRES_PASSWORD"):
        assert f"{key}=" in lines, key
    assert not re.search(r"\b4000\b", "\n".join(lines))  # ни порта, ни адреса шлюза в образце


def test_env_example_elba_empty():
    lines = (ROOT / "env.example").read_text(encoding="utf-8").splitlines()
    for key in ("BULAT_ELBA_KEY", "BULAT_ELBA_URL"):
        assert f"{key}=" in lines, key


# --- install.sh на подложных командах -------------------------------------------------------------------------------

FAKE_DOCKER = """#!/bin/sh
if [ -n "${FAKE_COMPOSE_ENV_LOG:-}" ]; then
    printf '%s|%s|%s|%s\\n' "${COMPOSE_PROJECT_NAME-unset}" "${COMPOSE_FILE-unset}" \\
        "${COMPOSE_PROFILES-unset}" "${COMPOSE_PROJECT_DIRECTORY-unset}" >> "$FAKE_COMPOSE_ENV_LOG"
fi
{
    if [ -n "${FAKE_TIMEOUT:-}" ]; then printf '%s\\0' timeout "$FAKE_TIMEOUT"; fi
    printf '%s\\0' docker "$@"
    printf '\\0'
} >> "$FAKE_LOG"
previous=""
for arg in "$@"; do
    case "$previous" in
        -f|--env-file) [ -f "$arg" ] || exit 1 ;;
    esac
    previous=$arg
done
case "$*" in
  "volume inspect bulat_pgdata") exit "${FAKE_PGDATA:-1}" ;;
  *"backup run"*) exit "${FAKE_BACKUP_RC:-0}" ;;
  *"bulat demo bootstrap"*)
    if [ "${REAL_SHOP:-0}" = 1 ]; then
        case " $* " in *" --empty "*) exit 0 ;; esac
        echo demo_refused >&2
        exit 2
    fi ;;
  *"up -d --wait --force-recreate"*) exit "${DEMO_UP_RC:-0}" ;;
  *"psql "*) echo "${SHOP_EXISTS:-f}"; exit "${PROBE_RC:-0}" ;;
  *"bulat demo reset"*) exit "${RESET_RC:-0}" ;;
  *"core python "*)
    case "$*" in
      *"-f compose.demo.yaml"*) mode=${DEMO_MODE:-true}; version=${DEMO_VERSION:-demo-build} ;;
      *) mode=${PROD_MODE:-false}; version=demo-build ;;
    esac
    while [ "$1" != python ]; do shift; done
    shift 2
    # Run the installer's health reader against a synthetic HTTP response.
    MODE="$mode" VERSION="$version" exec python -c '
import io, json, os, sys, urllib.request
def urlopen(url, timeout):
    assert url.endswith("/api/v1/health") and timeout == 5
    return io.StringIO(json.dumps({"version": os.environ["VERSION"], "demo": json.loads(os.environ["MODE"])}))
urllib.request.urlopen = urlopen
sys.argv = sys.argv[1:]
exec(sys.argv[0])
' "$@" ;;
esac
exit 0
"""


def _shim(bin_dir: Path, name: str, body: str) -> None:
    path = bin_dir / name
    path.write_text(body, encoding="utf-8", newline="\n")
    path.chmod(path.stat().st_mode | stat.S_IEXEC)


@pytest.fixture
def install_dir(tmp_path):
    work = tmp_path / "bulat"
    work.mkdir()
    for name in ("install.sh", "env.example", "compose.yaml", "compose.demo.yaml", "Dockerfile", ".dockerignore"):
        shutil.copy(ROOT / name, work / name)
    bin_dir = tmp_path / "bin"
    bin_dir.mkdir()
    _shim(bin_dir, "docker", FAKE_DOCKER)
    _shim(bin_dir, "timeout", '#!/bin/sh\nexport FAKE_TIMEOUT="$1"\nshift\nexec "$@"\n')
    _shim(bin_dir, "id", "#!/bin/sh\necho 0\n")
    _shim(bin_dir, "chown", "#!/bin/sh\nexit 0\n")
    return work, bin_dir, tmp_path / "calls.log"


def _install(install_dir, *args, **env):
    work, _, log = install_dir
    full = dict(os.environ, FAKE_LOG=str(log), **env)
    # Git for Windows' sh launcher prepends its bin directory. Install the shims in
    # PATH inside the shell, and confirm all privileged commands resolve to them.
    wrapper = """
        mock=$(cd ../bin && pwd) || exit 90
        export PATH="$mock:$PATH"
        for tool in id docker chown timeout; do
            [ "$(command -v "$tool")" = "$mock/$tool" ] || { echo "missing mock: $tool" >&2; exit 90; }
        done
        . ./install.sh
    """
    result = subprocess.run(
        [SH, "-c", wrapper, "install.sh", "--today", "2026-11-05", *args],
        cwd=work, env=full, capture_output=True, text=True, encoding="utf-8", timeout=120,
    )
    calls = []
    if log.exists():
        for record in log.read_text(encoding="utf-8").removesuffix("\0\0").split("\0\0"):
            calls.append(shlex.join(record.split("\0")))
    return result, calls


def _password(work):
    return next(line.split("=", 1)[1] for line in (work / ".env").read_text(encoding="utf-8").splitlines()
                if line.startswith("POSTGRES_PASSWORD="))


@needs_install_sh
def test_install_first_run_creates_env_once(install_dir):
    result, calls = _install(install_dir)
    assert result.returncode == 0, result.stderr
    work = install_dir[0]
    assert re.fullmatch(r"[0-9a-f]{48}", _password(work))
    if os.name == "posix":
        assert stat.S_IMODE((work / ".env").stat().st_mode) == 0o600
    assert not any("backup run" in call for call in calls)
    up = calls.index("docker compose up -d --wait db core backup")
    bootstrap = next(i for i, call in enumerate(calls) if "demo bootstrap --today 2026-11-05" in call)
    assert up < bootstrap < calls.index("docker compose up -d agents")


@needs_install_sh
def test_install_second_run_keeps_env(install_dir):
    _install(install_dir)
    first = (install_dir[0] / ".env").read_bytes()
    result, _ = _install(install_dir, FAKE_PGDATA="0")
    assert result.returncode == 0, result.stderr
    assert (install_dir[0] / ".env").read_bytes() == first


@needs_install_sh
def test_install_upgrade_backs_up_before_up(install_dir):
    result, calls = _install(install_dir, FAKE_PGDATA="0")
    assert result.returncode == 0, result.stderr
    backup = next(i for i, call in enumerate(calls) if "backup run" in call)
    assert backup < calls.index("docker compose build") < calls.index("docker compose up -d --wait db core backup")
    install_dir[2].unlink()
    failed, calls = _install(install_dir, FAKE_PGDATA="0", FAKE_BACKUP_RC="1")
    assert failed.returncode == 1
    assert "install: backup_before_upgrade_failed" in failed.stderr
    assert "docker compose build" not in calls


@needs_install_sh
def test_install_output_has_no_secret(install_dir):
    result, _ = _install(install_dir)
    password = _password(install_dir[0])
    assert password not in result.stdout + result.stderr
    assert "--password-stdin" in result.stdout


@needs_install_sh
def test_install_empty_passes_flag_to_bootstrap(install_dir):
    result, calls = _install(install_dir, "--empty")
    assert result.returncode == 0, result.stderr
    assert ("docker compose exec -T core bulat demo bootstrap --today 2026-11-05 "
            "--agent-token-out /run/bulat/agent/dispatcher.token --empty") in calls


@needs_install_sh
def test_install_default_has_no_empty_flag(install_dir):
    result, calls = _install(install_dir)
    assert result.returncode == 0, result.stderr
    assert not any("--empty" in call for call in calls)
    assert ("docker compose exec -T core bulat demo bootstrap --today 2026-11-05 "
            "--agent-token-out /run/bulat/agent/dispatcher.token") in calls
    assert "Пароль владельца демо (логин owner)" in result.stdout
    assert "bulat users passwd --login owner --password-stdin" in result.stdout


@needs_install_sh
def test_install_empty_output_explains_owner_creation_without_secret(install_dir):
    result, _ = _install(install_dir, "--empty")
    assert result.returncode == 0, result.stderr
    assert ("docker compose exec -T core bulat users add --login owner "
            "--display-name <имя> --role owner --password-stdin") in result.stdout
    assert "демо" not in (result.stdout + result.stderr).lower()
    assert _password(install_dir[0]) not in result.stdout + result.stderr
    assert "http://127.0.0.1:8080" in result.stdout
    assert "ssh -L 8080:127.0.0.1:8080" in result.stdout
    assert "docker compose run --rm backup bulat backup run --dir /backups" in result.stdout


@needs_install_sh
def test_install_unknown_argument_rc2(install_dir):
    result, calls = _install(install_dir, "--bogus")
    assert result.returncode == 2
    assert "install: arguments_invalid" in result.stderr
    assert calls == []
    assert not (install_dir[0] / ".env").exists()


@needs_install_sh
def test_install_unsupported_os_rc2(install_dir):
    work, bin_dir, log = install_dir
    (bin_dir / "docker").unlink()
    # This early refusal requires only the synthetic id. The restricted PATH also
    # proves the check works on a minimal host without date, docker or apt-get.
    wrapper = """
        mock=$(cd ../bin && pwd) || exit 90
        export PATH="$mock"
        [ "$(command -v id)" = "$mock/id" ] || exit 90
        . ./install.sh
    """
    result = subprocess.run([SH, "-c", wrapper, "install.sh"], cwd=work, env=dict(os.environ, FAKE_LOG=str(log)),
                            capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert result.returncode == 2
    assert "install: unsupported_os" in result.stderr


# --- пакет поставки --------------------------------------------------------------------------------------------------

def _repo(tmp_path):
    repo = tmp_path / "repo"
    (repo / "scripts").mkdir(parents=True)
    for name in ("install.sh", "LICENSE", "compose.yaml", "env.example"):
        shutil.copy(ROOT / name, repo / name)
    shutil.copy(ROOT / "scripts" / "make-bundle.sh", repo / "scripts" / "make-bundle.sh")
    (repo / ".gitignore").write_text(".env\ndist/\n", encoding="utf-8")
    (repo / ".env").write_text("POSTGRES_PASSWORD=secret\n", encoding="utf-8")
    git = ["git", "-c", "user.name=t", "-c", "user.email=t@example.invalid", "-c", "commit.gpgsign=false"]
    subprocess.run(["git", "init", "-q"], cwd=repo, check=True)
    subprocess.run(["git", "add", "install.sh", "LICENSE", "compose.yaml", "env.example", "scripts/make-bundle.sh",
                    ".gitignore"], cwd=repo, check=True)
    subprocess.run([*git, "commit", "-q", "-m", "init"], cwd=repo, check=True)
    return repo


@needs_sh
def test_make_bundle_contents(tmp_path):
    repo = _repo(tmp_path)
    result = subprocess.run([SH, "scripts/make-bundle.sh"], cwd=repo, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    bundle = repo / result.stdout.strip().removeprefix("bundle=")
    with tarfile.open(bundle) as archive:
        names = set(archive.getnames())
    assert {"bulat/install.sh", "bulat/LICENSE", "bulat/compose.yaml"} <= names
    assert "bulat/.env" not in names


@needs_sh
def test_bundle_contains_version(tmp_path):
    # Пакет — git archive без .git: коммит сборки едет в архиве файлом bulat/VERSION (план 42, задача 3).
    repo = _repo(tmp_path)
    sha = subprocess.run(["git", "rev-parse", "--short", "HEAD"], cwd=repo, capture_output=True, text=True,
                         check=True).stdout.strip()
    result = subprocess.run([SH, "scripts/make-bundle.sh"], cwd=repo, capture_output=True, text=True, timeout=60)
    assert result.returncode == 0, result.stderr
    with tarfile.open(repo / f"dist/bulat-{sha}.tar.gz") as archive:
        assert archive.extractfile("bulat/VERSION").read().decode() == sha
    assert not (repo / "VERSION").exists()


def test_dockerfile_copies_optional_version_to_app():
    # Образ собирается из распакованного пакета (контекст `.`): VERSION — в /app; дерево без VERSION тоже собирается.
    text = (ROOT / "Dockerfile").read_text(encoding="utf-8")
    assert re.search(r"^COPY\s+\S+\s+VERSIO\[N\]\s+/app/\s*$", text, flags=re.M)
    assert "VERSION" not in (ROOT / ".dockerignore").read_text(encoding="utf-8")


@needs_sh
def test_make_bundle_refuses_dirty_tree(tmp_path):
    repo = _repo(tmp_path)
    (repo / "LICENSE").write_text("changed", encoding="utf-8")
    result = subprocess.run([SH, "scripts/make-bundle.sh"], cwd=repo, capture_output=True, text=True, timeout=60)
    assert result.returncode == 2
    assert "bundle: dirty_tree" in result.stderr
    assert not (repo / "dist").exists()
