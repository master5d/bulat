"""Поставка отдельной демо-копии и обновление уже установленной пары."""

import re
import shlex
import stat

import pytest
import yaml

from test_delivery import ROOT, _install, install_dir, needs_install_sh

DEMO_GLOBAL_ARGS = ["--env-file", "demo.env", "-f", "compose.demo.yaml", "-p", "bulat-demo"]
DEMO_COMPOSE = shlex.join(["docker", "compose", *DEMO_GLOBAL_ARGS])


def test_demo_compose_isolation():
    compose = yaml.safe_load((ROOT / "compose.demo.yaml").read_text(encoding="utf-8"))
    production = yaml.safe_load((ROOT / "compose.yaml").read_text(encoding="utf-8"))
    assert compose["name"] == "bulat-demo"
    services = compose["services"]
    assert set(services) == {"db", "core"}
    for service in services.values():
        assert "build" not in service
        assert service["env_file"] == "demo.env"
    db, core = services["db"], services["core"]
    assert db["image"] == production["services"]["db"]["image"]
    assert "ports" not in db
    mount, = db["volumes"]
    volume, target = mount.split(":")
    assert target == "/var/lib/postgresql/data"
    assert volume not in {"pgdata", "bulat_pgdata"}
    assert compose["volumes"] == {volume: None}
    assert core["image"] == "bulat:local"
    assert core["environment"]["BULAT_DEMO"] == "1"
    assert re.fullmatch(r"\$\{POSTGRES_PASSWORD(?::\?[^}]*)?\}", core["environment"]["PGPASSWORD"])
    assert core["ports"] == ["127.0.0.1:${BULAT_DEMO_PORT:-8081}:8000"]
    assert core["healthcheck"] == production["services"]["core"]["healthcheck"]
    assert core["depends_on"] == {"db": {"condition": "service_healthy"}}


def test_installer_demo_steps():
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert "--demo)" in script
    assert "umask 077" in script
    after_agents = script.split("docker compose up -d agents", 1)[1]
    assert "-f compose.demo.yaml" in script
    assert after_agents.index("up -d --wait --force-recreate") < after_agents.index("bulat demo reset")
    assert "/api/v1/health" in script and '["version"]' in script
    assert "fail demo_start_failed 1" in after_agents
    assert "fail demo_version_mismatch 1" in after_agents


def test_build_uses_permanent_demo_env_exclusions():
    for name in (".dockerignore", ".gitignore"):
        assert "demo.env" in (ROOT / name).read_text(encoding="utf-8").splitlines(), name
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    assert "-f -" not in script
    assert "Dockerfile" not in script


def assert_demo_routing(calls):
    agents_started = False
    for call in calls:
        if call == "docker compose up -d agents":
            agents_started = True
        demo = any(marker in call for marker in ("compose.demo.yaml", "demo.env", "bulat-demo"))
        argv = shlex.split(call)
        if argv[:1] == ["timeout"]:
            argv = argv[2:]
        if argv[:2] != ["docker", "compose"]:
            assert not demo, call
            continue
        command = 2
        while command < len(argv) and argv[command].startswith("-"):
            assert argv[command] in ("--env-file", "-f", "-p"), call
            command += 2
        assert command < len(argv), call
        assert argv[2:command] == (DEMO_GLOBAL_ARGS if demo else []), call
        if demo:
            assert agents_started, call


@pytest.mark.parametrize("call", [
    f"{DEMO_COMPOSE} -p bulat up -d",
    "docker compose --env-file demo.env -f compose.demo.yaml -p bulat up -d",
    "docker compose --env-file demo.env -f compose.demo.yaml up -d",
    "docker compose -f compose.demo.yaml up -d",
    "docker compose --project-name bulat up -d",
])
def test_demo_routing_rejects_global_overrides(call):
    with pytest.raises(AssertionError) as error:
        assert_demo_routing(["docker compose up -d agents", call])
    assert call in str(error.value)


def assert_pair_update(calls, *, expect_reset):
    assert_demo_routing(calls)
    assert sum("demo reset" in call for call in calls) == int(expect_reset)
    assert "docker compose build" in calls
    after_agents = calls[calls.index("docker compose up -d agents") + 1:]
    up, prod, demo, probe, *remainder = after_agents
    assert up == f"timeout 610 {DEMO_COMPOSE} up -d --wait --force-recreate --wait-timeout 600"
    assert probe.startswith(f"timeout 60 {DEMO_COMPOSE} exec -T db psql -qXAt ")
    assert shlex.split(probe)[-4:] == [
        "-c", "SET statement_timeout = '30s'", "-c", "SELECT EXISTS (SELECT 1 FROM shop_settings)",
    ]
    if expect_reset:
        assert remainder.pop(0) == f"timeout 900 {DEMO_COMPOSE} exec -T core bulat demo reset --today 2026-11-05"
    assert not remainder
    assert prod.startswith("timeout 10 docker compose exec -T core python -c ")
    assert "/api/v1/health" in prod and '["version"]' in prod
    health_reader = shlex.split(prod)[-2]
    for call, compose, mode in ((prod, "docker compose", "false"), (demo, DEMO_COMPOSE, "true")):
        assert shlex.split(call) == [
            "timeout", "10", *shlex.split(compose), "exec", "-T", "core", "python", "-c", health_reader, mode,
        ]


@needs_install_sh
def test_installer_clears_inherited_compose_settings(install_dir, tmp_path):
    env_log = tmp_path / "compose-env.log"
    result, calls = _install(
        install_dir, "--demo", FAKE_PGDATA="0", FAKE_COMPOSE_ENV_LOG=str(env_log),
        COMPOSE_PROJECT_NAME="bulat-demo", COMPOSE_FILE="compose.demo.yaml",
        COMPOSE_PROFILES="demo", COMPOSE_PROJECT_DIRECTORY=str(tmp_path),
    )
    assert result.returncode == 0, result.stderr
    assert "docker compose build" in calls
    assert_demo_routing(calls)
    assert env_log.read_text().splitlines() == ["unset|unset|unset|unset"] * len(calls)


@needs_install_sh
def test_demo_install_and_update(install_dir):
    work, _, log = install_dir
    first, calls = _install(install_dir, "--empty", "--demo", REAL_SHOP="1")
    assert first.returncode == 0, first.stderr
    assert_pair_update(calls, expect_reset=True)
    path = work / "demo.env"
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    original = path.read_bytes()
    env = dict(line.split("=", 1) for line in original.decode().splitlines() if "=" in line)
    db = env["POSTGRES_PASSWORD"]
    password, pin = env["BULAT_DEMO_PASSWORD"], env["BULAT_DEMO_PIN"]
    assert db != password and db not in (work / ".env").read_text()
    assert re.fullmatch("[0-9a-f]{48}", db) and re.fullmatch("[0-9a-f]{48}", password)
    assert re.fullmatch("[0-9]{4,6}", pin)
    assert all(value not in first.stdout + first.stderr + log.read_text() for value in (db, password, pin))
    with path.open("ab") as demo_env:
        demo_env.write(b"COMPOSE_PROJECT_NAME=bulat\n")
    original = path.read_bytes()
    log.unlink()
    update, calls = _install(install_dir, "--empty", REAL_SHOP="1", FAKE_PGDATA="0", SHOP_EXISTS="t")
    assert update.returncode == 0, update.stderr
    assert original == path.read_bytes()
    assert_pair_update(calls, expect_reset=False)
    assert all(value not in update.stdout + update.stderr + log.read_text() for value in (db, password, pin))


@needs_install_sh
def test_redirected_install_only_prints_credential_location(install_dir):
    result, _ = _install(install_dir, "--empty", "--demo")
    assert result.returncode == 0
    env = dict(line.split("=", 1) for line in (install_dir[0] / "demo.env").read_text().splitlines())
    assert all(value not in result.stdout + result.stderr for value in env.values())
    assert all(label in result.stdout for label in (str(install_dir[0] / "demo.env"), "BULAT_DEMO_PASSWORD", "BULAT_DEMO_PIN"))


@needs_install_sh
def test_real_shop_refuses_bootstrap_without_empty(install_dir):
    result, calls = _install(install_dir, "--demo", REAL_SHOP="1")
    assert result.returncode == 1
    assert "demo_refused" in result.stderr and "install: bootstrap_failed" in result.stderr
    assert "bulat demo bootstrap" in calls[-1]
    assert_demo_routing(calls)
    assert not any("compose.demo.yaml" in call for call in calls)
    assert not (install_dir[0] / "demo.env").exists()


@needs_install_sh
@pytest.mark.parametrize(("env", "error"), [
    ({"DEMO_UP_RC": "1"}, "demo_start_failed"),
    ({"RESET_RC": "1"}, "demo_start_failed"),
    ({"PROBE_RC": "124"}, "demo_start_failed"),
    ({"RESET_RC": "124"}, "demo_start_failed"),
    ({"PROD_MODE": "true"}, "demo_start_failed"),
    ({"DEMO_MODE": "false"}, "demo_start_failed"),
    ({"DEMO_MODE": "\"true\""}, "demo_start_failed"),
    ({"DEMO_VERSION": "old-build"}, "demo_version_mismatch"),
])
def test_demo_failure_after_production_start(install_dir, env, error):
    result, calls = _install(install_dir, "--demo", **env)
    assert result.returncode == 1
    assert f"install: {error}" in result.stderr
    assert "docker compose up -d agents" in calls
    assert_demo_routing(calls)
    assert not any(" down" in call or " stop" in call for call in calls)
    if "DEMO_MODE" in env or "PROD_MODE" in env:
        assert not any("demo reset" in call for call in calls)
