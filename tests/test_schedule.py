import io
from datetime import datetime, time, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from bulat.agents.schedule import ScheduleConfig, ScheduleConfigInvalid, config_from_env, due_jobs, run_forever

MSK = ZoneInfo("Europe/Moscow")
CFG = ScheduleConfig(morning_at=time(6, 30), allocate_every=30, tz=MSK)


def at(h, m, day=5):
    return datetime(2026, 11, day, h, m, tzinfo=MSK)


def none(**over):
    last = {"morning": None, "allocate": None, "expire": None, "elba": None}
    last.update(over)
    return last


def test_morning_once_per_day():
    assert "morning" in due_jobs(at(6, 30), none(), CFG)
    assert "morning" not in due_jobs(at(6, 31), none(morning=at(6, 30)), CFG)
    assert "morning" in due_jobs(at(6, 30, day=6), none(morning=at(6, 30)), CFG)
    assert "morning" not in due_jobs(at(6, 29), none(), CFG)


def test_morning_catch_up_within_6h():
    assert "morning" in due_jobs(at(11, 0), none(morning=at(6, 30, day=4)), CFG)
    assert "morning" not in due_jobs(at(13, 0), none(morning=at(6, 30, day=4)), CFG)


def test_allocate_every_30_not_with_morning():
    assert due_jobs(at(6, 30), none(expire=at(6, 0)), CFG) == ["morning"]
    assert "allocate" in due_jobs(at(7, 0), none(morning=at(6, 30), allocate=at(6, 30)), CFG)
    assert "allocate" not in due_jobs(at(6, 59), none(morning=at(6, 30), allocate=at(6, 30)), CFG)


def test_expire_hourly():
    assert "expire" in due_jobs(at(9, 0), none(), CFG)
    assert "expire" not in due_jobs(at(9, 59), none(expire=at(9, 0)), CFG)
    assert "expire" in due_jobs(at(10, 0), none(expire=at(9, 0)), CFG)


def test_dst_free_zone_and_utc_input():
    utc = datetime(2026, 11, 5, 3, 30, tzinfo=timezone.utc)  # 06:30 по Москве
    assert "morning" in due_jobs(utc, none(), CFG)


def _loop(results, ticks):
    calls = []
    clock_values = iter(at(9, 0) + timedelta(minutes=i) for i in range(1000))

    def run_job(job):
        calls.append(job)
        outcome = results.get(job, 0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    err = io.StringIO()
    late_cfg = ScheduleConfig(morning_at=time(0, 0), allocate_every=30, tz=MSK)  # 09:00 — вне догона утра
    run_forever(late_cfg, run_job=run_job, clock=lambda: next(clock_values), sleep=lambda _: None, stderr=err, ticks=ticks)
    return calls, err.getvalue()


def test_scheduler_job_error_keeps_running():
    calls, err = _loop({"allocate": RuntimeError("boom")}, ticks=1)
    assert calls == ["allocate", "expire"]
    assert "schedule: allocate: unexpected_error" in err
    assert "boom" not in err


def test_scheduler_api_unreachable_keeps_running():
    calls, err = _loop({"allocate": 2}, ticks=3)
    assert calls == ["allocate", "expire", "allocate", "allocate"]
    assert err.count("schedule: allocate: unavailable") == 3


def test_schedule_config_invalid_rc2():
    for env in ({"BULAT_MORNING_AT": "25:00"}, {"BULAT_MORNING_AT": "6:30"}, {"BULAT_ALLOCATE_EVERY": "1"},
                {"BULAT_ALLOCATE_EVERY": "x"}):
        with pytest.raises(ScheduleConfigInvalid):
            config_from_env(env, MSK)
    assert config_from_env({}, MSK) == CFG


def test_agents_schedule_cli_bad_config_rc2(monkeypatch, capsys, tmp_path):
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@127.0.0.1:1/bulat")
    monkeypatch.setenv("BULAT_MORNING_AT", "25:00")
    token = tmp_path / "t.token"
    token.write_text("bulat_a_x", encoding="ascii")
    assert main(["agents", "schedule", "--token-file", str(token), "--timezone", "Europe/Moscow"]) == 2
    assert "schedule_config_invalid" in capsys.readouterr().err


def test_allocate_job_runs_allocate_and_intake_steps(monkeypatch, tmp_path):
    import bulat.agents.schedule as schedule
    import bulat.cli as bulat_cli

    seen = []
    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@127.0.0.1:1/bulat")
    monkeypatch.setattr(schedule, "run_forever", lambda *a, **kw: kw["run_job"]("allocate"))
    monkeypatch.setattr(bulat_cli, "_dispatcher", lambda argv: seen.append(argv) or 0)
    token = tmp_path / "t.token"
    token.write_text("bulat_a_x", encoding="ascii")
    assert bulat_cli.main(["agents", "schedule", "--token-file", str(token), "--timezone", "Europe/Moscow"]) == 0
    (argv,) = seen
    assert argv[argv.index("--steps") + 1] == "allocate,intake"


def test_shop_timezone_waits_for_db_and_shop():
    import io
    from zoneinfo import ZoneInfo

    from sqlalchemy.exc import OperationalError

    from bulat.cli import _wait_shop_timezone

    answers = iter([OperationalError("SELECT 1", {}, Exception("down")), None, ZoneInfo("Europe/Moscow")])

    def lookup():
        answer = next(answers)
        if isinstance(answer, Exception):
            raise answer
        return answer

    sleeps, err = [], io.StringIO()
    assert _wait_shop_timezone(lookup, sleep=sleeps.append, stderr=err) == ZoneInfo("Europe/Moscow")
    assert sleeps == [60, 60]
    assert err.getvalue().splitlines() == ["schedule: config: db_unavailable", "schedule: config: shop_not_found"]
    assert "down" not in err.getvalue()


def test_schedule_elba_job():
    from bulat.country.ru.elba.client import ElbaError

    cfg_off = config_from_env({}, MSK)
    assert cfg_off.elba_enabled is False
    assert "elba" not in due_jobs(at(9, 0), none(), cfg_off)

    cfg_on = config_from_env({"BULAT_ELBA_KEY": "test-key", "BULAT_ELBA_POLL_EVERY": "15"}, MSK)
    assert cfg_on.elba_enabled is True
    assert cfg_on.elba_every == 15
    assert "elba" in due_jobs(at(9, 0), none(), cfg_on)
    assert "elba" not in due_jobs(at(9, 14), none(elba=at(9, 0)), cfg_on)
    assert "elba" in due_jobs(at(9, 15), none(elba=at(9, 0)), cfg_on)

    for bad_env in ({"BULAT_ELBA_POLL_EVERY": "0"}, {"BULAT_ELBA_POLL_EVERY": "x"}):
        with pytest.raises(ScheduleConfigInvalid):
            config_from_env(bad_env, MSK)

    calls = []
    clock_values = iter(at(9, 0) + timedelta(minutes=15 * i) for i in range(10))

    def run_job(job):
        calls.append(job)
        if job == "elba" and calls.count("elba") == 1:
            raise ElbaError("elba_unavailable")
        return 0

    err = io.StringIO()
    late_cfg = ScheduleConfig(morning_at=time(0, 0), allocate_every=30, tz=MSK, elba_every=15, elba_enabled=True)
    run_forever(late_cfg, run_job=run_job, clock=lambda: next(clock_values), sleep=lambda _: None, stderr=err, ticks=2)
    assert calls.count("elba") == 2
    assert "schedule: elba: elba_unavailable" in err.getvalue()


def test_evening_once_per_day_after_evening_at():
    assert "evening" not in due_jobs(at(17, 29), none(), CFG)
    assert "evening" in due_jobs(at(17, 30), none(), CFG)
    assert "evening" in due_jobs(at(19, 0), none(), CFG)
    assert "evening" not in due_jobs(at(19, 0), none(evening=at(17, 30)), CFG)
    assert "evening" in due_jobs(at(17, 30, day=6), none(evening=at(17, 30)), CFG)


def test_evening_default_and_bad_format():
    assert config_from_env({}, MSK).evening_at == time(17, 30)
    assert config_from_env({"BULAT_EVENING_AT": "18:05"}, MSK).evening_at == time(18, 5)
    with pytest.raises(ScheduleConfigInvalid):
        config_from_env({"BULAT_EVENING_AT": "6pm"}, MSK)


def test_evening_job_runs_dayplan_step(monkeypatch, tmp_path):
    import bulat.agents.schedule as schedule
    import bulat.cli as bulat_cli

    seen = []
    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@127.0.0.1:1/bulat")
    monkeypatch.setattr(schedule, "run_forever", lambda *a, **kw: kw["run_job"]("evening"))
    monkeypatch.setattr(bulat_cli, "_dispatcher", lambda argv: seen.append(argv) or 0)
    token = tmp_path / "t.token"
    token.write_text("bulat_a_x", encoding="ascii")
    assert bulat_cli.main(["agents", "schedule", "--token-file", str(token), "--timezone", "Europe/Moscow"]) == 0
    (argv,) = seen
    assert argv[argv.index("--steps") + 1] == "dayplan"


def test_dispatcher_cli_date_option():
    from bulat.dispatcher.cli import ConfigError, _parse

    assert _parse(["--date", "2026-12-09"]).date.isoformat() == "2026-12-09"
    assert _parse([]).date is None
    with pytest.raises(ConfigError):
        _parse(["--date", "bad"])
