"""Бэкап базы и восстановление (план 7, D7): pg_dump -Fc с суммой sha256, ротация своих файлов, restore по флагу.

Пароль базы уходит дочернему процессу только через PGPASSWORD в окружении, не в argv.
"""

import hashlib
import os
import re
import shutil
import subprocess
import sys
import tempfile
from collections.abc import Callable
from datetime import datetime, time, timedelta, timezone
from pathlib import Path
from typing import TextIO

from sqlalchemy.engine import make_url

NAME = re.compile(r"^bulat-\d{8}-\d{6}\.dump$")
DEFAULT_TIMEOUT = 1800


class BackupError(Exception):
    """Отказ бэкапа или восстановления; .reason — код для stderr CLI (в API не уходит)."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _pg_env(url: str) -> dict[str, str]:
    parsed = make_url(url)
    env = dict(os.environ)
    # Адрес сокета стоит в параметрах: postgresql:///db?host=/run/postgresql. Без него pg_dump ушёл бы на сервер по умолчанию.
    host, port = (own or parsed.query.get(key) for own, key in ((parsed.host, "host"), (parsed.port, "port")))
    for key, value in (("PGHOST", host), ("PGPORT", port), ("PGUSER", parsed.username),
                       ("PGPASSWORD", parsed.password), ("PGDATABASE", parsed.database)):
        if value is not None:
            env[key] = str(value)
    return env


def _tool(pg_bin: Path | None, name: str) -> list[str]:
    pg_bin = pg_bin if pg_bin is not None else (Path(os.environ["BULAT_PG_BIN"]) if os.environ.get("BULAT_PG_BIN") else None)
    if pg_bin is not None:
        for candidate in (pg_bin / name, pg_bin / f"{name}.exe"):
            if candidate.is_file():
                return [str(candidate)]
    found = shutil.which(name)
    if found is None:
        raise BackupError(f"{name}_not_found")
    return [found]


def _timeout() -> float:
    return float(os.environ.get("BULAT_BACKUP_TIMEOUT") or DEFAULT_TIMEOUT)


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def list_backups(dir: Path) -> list[Path]:
    """Копии своего шаблона имени, новейшая первой (имя несёт время UTC)."""
    if not dir.is_dir():
        return []
    return sorted((p for p in dir.iterdir() if p.is_file() and NAME.match(p.name)), key=lambda p: p.name, reverse=True)


def rotate(dir: Path, keep: int) -> list[Path]:
    removed = []
    for dump in list_backups(dir)[keep:]:
        for path in (dump, dump.with_name(dump.name + ".sha256")):
            if path.exists():
                path.unlink()
                removed.append(path)
    return removed


def run_backup(url: str, dir: Path, *, now: datetime, keep: int, pg_bin: Path | None = None) -> Path:
    dir.mkdir(parents=True, exist_ok=True)
    name = f"bulat-{now.astimezone(timezone.utc):%Y%m%d-%H%M%S}.dump"
    final = dir / name
    checksum = dir / f"{name}.sha256"
    # Копия с этим именем уже есть (два запуска в одну секунду) — её и её сумму не трогаем.
    if final.exists() or checksum.exists():
        raise BackupError("backup_exists")
    partial = dir / f"{name}.partial"
    checksum_partial = dir / f"{name}.sha256.partial"
    command = [*_tool(pg_bin, "pg_dump"), "--format=custom", "--no-owner", f"--file={partial}"]
    try:
        result = subprocess.run(command, env=_pg_env(url), stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                timeout=_timeout(), check=False)
        if result.returncode != 0 or not partial.is_file():
            raise BackupError("pg_dump_failed")
        checksum_partial.write_text(f"{_sha256(partial)}  {name}\n", encoding="utf-8", newline="\n")
        os.replace(partial, final)
        os.replace(checksum_partial, checksum)
    except subprocess.TimeoutExpired:
        raise BackupError("pg_dump_failed") from None
    finally:
        partial.unlink(missing_ok=True)
        checksum_partial.unlink(missing_ok=True)
        if final.exists() and not checksum.exists():
            final.unlink()
    rotate(dir, keep)
    return final


def restore(url: str, file: Path, *, pg_bin: Path | None = None) -> None:
    if not file.is_file():
        raise BackupError("backup_not_found")
    if _expected_checksum(file) != _sha256(file):
        raise BackupError("checksum_mismatch")
    # Схема заменяется целиком одной транзакцией psql: объекты новее копии (таблицы поздних миграций) уходят вместе
    # со старой схемой, отказ на любом шаге оставляет базу как была. SQL копии — во временном каталоге, не в cwd.
    env = _pg_env(url)
    with tempfile.TemporaryDirectory(prefix="bulat-restore-") as work:
        sql = Path(work) / "restore.sql"
        to_sql = [*_tool(pg_bin, "pg_restore"), "--no-owner", f"--file={sql}", str(file)]
        apply = [*_tool(pg_bin, "psql"), "-X", "-q", "-v", "ON_ERROR_STOP=1", "--single-transaction",
                 f"--dbname={make_url(url).database}", "-c", "DROP SCHEMA public CASCADE", "-c", "CREATE SCHEMA public",
                 "-f", str(sql)]
        try:
            for command in (to_sql, apply):
                result = subprocess.run(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                                        stderr=subprocess.DEVNULL, timeout=_timeout(), check=False)
                if result.returncode != 0:
                    raise BackupError("pg_restore_failed")
        except subprocess.TimeoutExpired:
            raise BackupError("pg_restore_failed") from None


def _expected_checksum(file: Path) -> str | None:
    """Сумма из ``<файл>.sha256``; нет файла, пустой, не UTF-8 — ``None`` (это тоже «сумма не сошлась»)."""
    try:
        fields = file.with_name(file.name + ".sha256").read_text(encoding="utf-8").split()
    except (OSError, UnicodeDecodeError):
        return None
    return fields[0] if fields else None


def migrate_to_head(url: str, ini: Path = Path("alembic.ini")) -> None:
    """После восстановления: копия могла быть снята прежней версией — схема докатывается до текущих миграций."""
    from alembic import command
    from alembic.config import Config

    if not ini.is_file():
        raise BackupError("migrations_not_found")
    config = Config(str(ini))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    try:
        command.upgrade(config, "head")
    except Exception:
        raise BackupError("migrate_failed") from None


def backup_time(path: Path) -> datetime:
    """Время копии из её имени (UTC)."""
    return datetime.strptime(path.name, "bulat-%Y%m%d-%H%M%S.dump").replace(tzinfo=timezone.utc)


def backup_due(now: datetime, last: datetime | None, at: time) -> bool:
    """Копий нет — сразу; иначе раз в сутки, в первый шаг после ``at`` (UTC), если с тех пор копии не было."""
    if last is None:
        return True
    today_at = datetime.combine(now.astimezone(timezone.utc).date(), at, tzinfo=timezone.utc)
    return now >= today_at > last


def run_daemon(url: str, dir: Path, *, keep: int, at: time, clock: Callable[[], datetime],
               sleep: Callable[[float], None], stderr: TextIO | None = None, ticks: int | None = None) -> None:
    """Цикл раз в минуту; время последней копии берётся из каталога, поэтому перезапуск не делает лишних копий.
    Отказ печатается строкой ``backup: <код>`` и повторяется на следующем шаге."""
    stderr = sys.stderr if stderr is None else stderr
    done = 0
    while ticks is None or done < ticks:
        now = clock()
        copies = list_backups(dir)
        if backup_due(now, backup_time(copies[0]) if copies else None, at):
            try:
                path = run_backup(url, dir, now=now, keep=keep)
                print(f"backup={path.name}", file=stderr, flush=True)
            except BackupError as error:
                print(f"backup: {error.reason}", file=stderr, flush=True)
        done += 1
        if ticks is None or done < ticks:
            sleep(60)


def parse_at(raw: str | None) -> time:
    hours, minutes = (raw or "02:30").split(":")
    if len(hours) != 2 or len(minutes) != 2:
        raise ValueError(raw)
    return time(int(hours), int(minutes))


__all__ = ["BackupError", "backup_due", "backup_time", "list_backups", "parse_at", "restore", "rotate", "run_backup", "run_daemon"]
