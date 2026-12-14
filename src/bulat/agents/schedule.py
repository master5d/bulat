"""Планировщик агента-диспетчера (план 7, D5): один процесс без cron, задания по расписанию в часовом поясе цеха."""

import sys
from collections.abc import Callable, Mapping, MutableMapping
from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import TextIO
from zoneinfo import ZoneInfo

JOBS = ("morning", "evening", "allocate", "expire", "elba")
CATCH_UP = timedelta(hours=6)
EXPIRE_EVERY = timedelta(hours=1)
TICK_SECONDS = 60


class ScheduleConfigInvalid(ValueError):
    """Неверное расписание в окружении; CLI печатает schedule_config_invalid (код CLI, в API не уходит)."""


@dataclass(frozen=True)
class ScheduleConfig:
    morning_at: time
    allocate_every: int
    tz: ZoneInfo
    elba_every: int = 60
    elba_enabled: bool = False
    evening_at: time = time(17, 30)


def config_from_env(env: Mapping[str, str], tz: ZoneInfo) -> ScheduleConfig:
    raw_morning = env.get("BULAT_MORNING_AT") or "06:30"
    raw_evening = env.get("BULAT_EVENING_AT") or "17:30"
    raw_every = env.get("BULAT_ALLOCATE_EVERY") or "30"
    raw_elba_every = env.get("BULAT_ELBA_POLL_EVERY") or "60"
    try:
        hours, minutes = raw_morning.split(":")
        morning_at = time(int(hours), int(minutes))
        evening_hours, evening_minutes = raw_evening.split(":")
        evening_at = time(int(evening_hours), int(evening_minutes))
        every = int(raw_every)
        elba_every = int(raw_elba_every)
    except ValueError:
        raise ScheduleConfigInvalid() from None
    if (len(hours) != 2 or len(minutes) != 2 or len(evening_hours) != 2 or len(evening_minutes) != 2
            or not 5 <= every <= 720 or not 1 <= elba_every <= 1440):
        raise ScheduleConfigInvalid()
    elba_enabled = bool((env.get("BULAT_ELBA_KEY") or "").strip())
    return ScheduleConfig(
        morning_at=morning_at,
        allocate_every=every,
        tz=tz,
        elba_every=elba_every,
        elba_enabled=elba_enabled,
        evening_at=evening_at,
    )


def due_jobs(now: datetime, last: Mapping[str, datetime | None], cfg: ScheduleConfig) -> list[str]:
    """Какие задания пора запускать в момент ``now`` (aware). Порядок — как в JOBS."""
    local = now.astimezone(cfg.tz)
    morning_at = datetime.combine(local.date(), cfg.morning_at, tzinfo=cfg.tz)
    last_morning = last.get("morning")
    morning = (morning_at <= local < morning_at + CATCH_UP
               and (last_morning is None or last_morning.astimezone(cfg.tz) < morning_at))
    due = []
    if morning:
        due.append("morning")
    evening_at = datetime.combine(local.date(), cfg.evening_at, tzinfo=cfg.tz)
    last_evening = last.get("evening")
    if (evening_at <= local < evening_at + CATCH_UP
            and (last_evening is None or last_evening.astimezone(cfg.tz) < evening_at)):
        due.append("evening")
    last_allocate = last.get("allocate")
    if not morning and (last_allocate is None or now - last_allocate >= timedelta(minutes=cfg.allocate_every)):
        due.append("allocate")
    last_expire = last.get("expire")
    if last_expire is None or now - last_expire >= EXPIRE_EVERY:
        due.append("expire")
    if cfg.elba_enabled:
        last_elba = last.get("elba")
        if last_elba is None or now - last_elba >= timedelta(minutes=cfg.elba_every):
            due.append("elba")
    return due


def run_forever(cfg: ScheduleConfig, *, run_job: Callable[[str], int], clock: Callable[[], datetime],
                sleep: Callable[[float], None], stderr: TextIO | None = None, ticks: int | None = None) -> None:
    """Цикл раз в минуту. Исключение задания не роняет цикл; rc 2 (API или база недоступны) — повтор на следующем
    шаге. ``ticks`` ограничивает число шагов для тестов; None — бесконечно."""
    stderr = sys.stderr if stderr is None else stderr
    last: MutableMapping[str, datetime | None] = {job: None for job in JOBS}
    done = 0
    while ticks is None or done < ticks:
        now = clock()
        for job in due_jobs(now, last, cfg):
            try:
                rc = run_job(job)
            except Exception as err:
                code = getattr(err, "code", None)
                label = code if isinstance(code, str) and code else "unexpected_error"
                print(f"schedule: {job}: {label}", file=stderr, flush=True)
                last[job] = now
                continue
            if rc == 2:
                print(f"schedule: {job}: unavailable", file=stderr, flush=True)
                continue
            last[job] = now
        done += 1
        if ticks is None or done < ticks:
            sleep(TICK_SECONDS)


__all__ = ["JOBS", "ScheduleConfig", "ScheduleConfigInvalid", "config_from_env", "due_jobs", "run_forever"]
