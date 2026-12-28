import io
import sys
from datetime import date, datetime, time, timedelta, timezone
from pathlib import Path

import pgserver
import pytest
from sqlalchemy import delete, func, select

from bulat import backup
from bulat.backup import BackupError, backup_due, list_backups, restore, rotate, run_backup, run_daemon
from bulat.db.models import Order

PG_BIN = Path(pgserver.__file__).parent / "pginstall" / "bin"
NOW = datetime(2026, 11, 5, 2, 30, tzinfo=timezone.utc)


@pytest.fixture(scope="module")
def demo_db(pg_server):
    from test_users import _cli_database, _session

    from bulat.demo import seed_demo

    url = _cli_database(pg_server, "bulat_backup")
    with _session(url) as s:
        seed_demo(s, today=date(2026, 11, 5))
        s.commit()
    return url


def _orders(url):
    from test_users import _session

    with _session(url) as s:
        return s.scalar(select(func.count()).select_from(Order))


def test_backup_creates_dump_and_checksum(demo_db, tmp_path):
    path = run_backup(demo_db, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    assert path.name == "bulat-20261105-023000.dump"
    digest, name = (tmp_path / "bulat-20261105-023000.dump.sha256").read_text(encoding="utf-8").split()
    assert name == path.name and digest == backup._sha256(path)
    assert not list(tmp_path.glob("*.partial"))


def test_restore_round_trip(demo_db, tmp_path):
    from test_users import _session

    before = _orders(demo_db)
    assert before > 0
    path = run_backup(demo_db, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    with _session(demo_db) as s:
        s.connection().exec_driver_sql("SET session_replication_role = replica")
        s.execute(delete(Order))
        s.commit()
    assert _orders(demo_db) == 0
    restore(demo_db, path, pg_bin=PG_BIN)
    assert _orders(demo_db) == before


def _fake_tool(monkeypatch, tmp_path, rc, record=None):
    fake = tmp_path / "fake_pg.py"
    fake.write_text(
        "import os, sys\n"
        f"record = {str(record) if record else ''!r}\n"
        "if record:\n"
        "    open(record, 'w', encoding='utf-8').write(repr(sys.argv) + '\\n' + os.environ.get('PGPASSWORD', ''))\n"
        "for arg in sys.argv[1:]:\n"
        "    if arg.startswith('--file='):\n"
        "        open(arg[7:], 'wb').write(b'half')\n"
        f"sys.exit({rc})\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(backup, "_tool", lambda pg_bin, name: [sys.executable, str(fake)])


def test_backup_failed_dump_leaves_no_file(monkeypatch, tmp_path):
    out = tmp_path / "backups"
    _fake_tool(monkeypatch, tmp_path, rc=1)
    with pytest.raises(BackupError) as error:
        run_backup("postgresql+psycopg://bulat:pw@127.0.0.1:5432/bulat", out, now=NOW, keep=14)
    assert error.value.reason == "pg_dump_failed"
    assert list(out.iterdir()) == []


def test_backup_password_not_in_argv(monkeypatch, tmp_path):
    record = tmp_path / "argv.txt"
    _fake_tool(monkeypatch, tmp_path, rc=0, record=record)
    run_backup("postgresql+psycopg://bulat:s3cret-pw@127.0.0.1:5432/bulat", tmp_path / "b", now=NOW, keep=14)
    argv, password = record.read_text(encoding="utf-8").split("\n", 1)
    assert "s3cret-pw" not in argv
    assert password == "s3cret-pw"


def test_backup_rotation_keeps_newest_and_ignores_foreign(tmp_path):
    names = [f"bulat-202611{day:02d}-023000.dump" for day in range(1, 17)]
    for name in names:
        (tmp_path / name).write_bytes(b"x")
        (tmp_path / f"{name}.sha256").write_text("x", encoding="utf-8")
    (tmp_path / "notes.txt").write_text("keep me", encoding="utf-8")
    removed = rotate(tmp_path, 14)
    assert sorted(p.name for p in removed) == sorted([names[0], f"{names[0]}.sha256", names[1], f"{names[1]}.sha256"])
    assert [p.name for p in list_backups(tmp_path)] == list(reversed(names[2:]))
    assert (tmp_path / "notes.txt").exists()


def _cli(args, monkeypatch, url):
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", url)
    monkeypatch.setenv("BULAT_PG_BIN", str(PG_BIN))
    return main(["backup", *args])


def test_restore_requires_flag(demo_db, tmp_path, monkeypatch, capsys):
    path = run_backup(demo_db, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    before = _orders(demo_db)
    assert _cli(["restore", str(path)], monkeypatch, demo_db) == 2
    assert "restore_flag_required" in capsys.readouterr().err
    assert _orders(demo_db) == before


def test_restore_rejects_bad_checksum(demo_db, tmp_path, monkeypatch, capsys):
    path = run_backup(demo_db, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    (tmp_path / f"{path.name}.sha256").write_text("0" * 64 + f"  {path.name}\n", encoding="utf-8")
    assert _cli(["restore", str(path), "--replace-all-data"], monkeypatch, demo_db) == 2
    assert "checksum_mismatch" in capsys.readouterr().err


def test_backup_cli_run_and_list(demo_db, tmp_path, monkeypatch, capsys):
    assert _cli(["run", "--dir", str(tmp_path)], monkeypatch, demo_db) == 0
    printed = capsys.readouterr().out.strip()
    assert printed.startswith("backup=bulat-") and printed.endswith(".dump")
    assert _cli(["list", "--dir", str(tmp_path)], monkeypatch, demo_db) == 0
    assert capsys.readouterr().out.strip() == printed.removeprefix("backup=")


def test_backup_due():
    at = time(2, 30)
    assert backup_due(NOW, None, at)
    assert not backup_due(NOW + timedelta(hours=1), NOW, at)
    assert backup_due(NOW + timedelta(days=1), NOW, at)
    assert not backup_due(NOW + timedelta(days=1) - timedelta(minutes=1), NOW, at)


def test_daemon_backs_up_once_and_reports_failure(monkeypatch, tmp_path):
    calls = []

    def fake_run(url, dir, *, now, keep):
        calls.append(now)
        if len(calls) == 1:
            raise BackupError("pg_dump_failed")
        path = dir / f"bulat-{now:%Y%m%d-%H%M%S}.dump"
        path.write_bytes(b"x")
        return path

    monkeypatch.setattr(backup, "run_backup", fake_run)
    clock = iter(NOW + timedelta(minutes=i) for i in range(10))
    err = io.StringIO()
    run_daemon("u", tmp_path, keep=14, at=time(2, 30), clock=lambda: next(clock), sleep=lambda _: None,
               stderr=err, ticks=4)
    assert len(calls) == 2
    assert "backup: pg_dump_failed" in err.getvalue()


# --- финальное ревью плана 7 -----------------------------------------------------------------------------------------

def _fresh_db(pg_server, name, revision="head"):
    from alembic import command
    from alembic.config import Config
    from test_users import _cli_database

    url = _cli_database(pg_server, name)
    if revision != "head":
        config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
        config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
        command.downgrade(config, revision)
    return url


def _scalar(url, sql):
    from sqlalchemy import text
    from test_users import _session

    with _session(url) as s:
        return s.execute(text(sql)).scalar()


def test_restore_drops_objects_newer_than_dump(pg_server, tmp_path):
    from sqlalchemy import text
    from test_users import _session

    url = _fresh_db(pg_server, "bulat_restore_newer")
    path = run_backup(url, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    with _session(url) as s:
        s.execute(text("CREATE TABLE later_table AS SELECT id FROM users"))
        s.execute(text("ALTER TABLE later_table ADD FOREIGN KEY (id) REFERENCES users(id)"))
        s.commit()
    restore(url, path, pg_bin=PG_BIN)
    assert _scalar(url, "SELECT to_regclass('public.later_table') IS NULL") is True


def test_restore_cli_old_backup_lands_on_head_schema(pg_server, tmp_path, monkeypatch, capsys):
    from alembic import command
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    url = _fresh_db(pg_server, "bulat_restore_old", revision="0005")
    path = run_backup(url, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    assert _cli(["restore", str(path), "--replace-all-data"], monkeypatch, url) == 0
    assert capsys.readouterr().out.strip() == f"restored={path.name}"
    assert _scalar(url, "SELECT version_num FROM alembic_version") == ScriptDirectory.from_config(config).get_current_head()
    assert _scalar(url, "SELECT count(*) FROM information_schema.columns "
                        "WHERE table_name = 'users' AND column_name = 'login_failures'") == 1


@pytest.mark.parametrize("content", [b"", b"\xff\xfe\x00", b"   \n"])
def test_restore_corrupt_checksum_file_rc2(demo_db, tmp_path, monkeypatch, capsys, content):
    path = run_backup(demo_db, tmp_path, now=NOW, keep=14, pg_bin=PG_BIN)
    (tmp_path / f"{path.name}.sha256").write_bytes(content)
    before = _orders(demo_db)
    assert _cli(["restore", str(path), "--replace-all-data"], monkeypatch, demo_db) == 2
    assert "checksum_mismatch" in capsys.readouterr().err
    assert _orders(demo_db) == before


def test_backup_same_second_keeps_previous_copy(monkeypatch, tmp_path):
    url = "postgresql+psycopg://bulat:pw@127.0.0.1:5432/bulat"
    _fake_tool(monkeypatch, tmp_path, rc=0)
    first = run_backup(url, tmp_path / "b", now=NOW, keep=14)
    checksum = (tmp_path / "b" / f"{first.name}.sha256").read_bytes()
    _fake_tool(monkeypatch, tmp_path, rc=1)
    with pytest.raises(BackupError) as error:
        run_backup(url, tmp_path / "b", now=NOW, keep=14)
    assert error.value.reason == "backup_exists"
    assert first.is_file()
    assert (tmp_path / "b" / f"{first.name}.sha256").read_bytes() == checksum


def test_bad_backup_keep_env_only_fails_backup(monkeypatch, tmp_path, capsys):
    from bulat.cli import main

    monkeypatch.setenv("BULAT_BACKUP_KEEP", "14д")
    with pytest.raises(SystemExit) as parsed:
        main(["serve", "--port", "0"])  # парсер собирается; отказ — по --port, не по BULAT_BACKUP_KEEP
    assert parsed.value.code == 2
    assert "port must be" in capsys.readouterr().err
    assert _cli(["run", "--dir", str(tmp_path)], monkeypatch, "postgresql+psycopg://u:p@127.0.0.1:1/x") == 2
    assert "backup: keep_invalid" in capsys.readouterr().err


@pytest.mark.parametrize("url,host,port", [
    ("postgresql+psycopg://u:p@db:5433/bulat", "db", "5433"),
    ("postgresql+psycopg://u:p@/bulat?host=/run/postgresql&port=5434", "/run/postgresql", "5434"),
])
def test_pg_env_takes_host_and_socket(url, host, port):
    env = backup._pg_env(url)
    assert (env["PGHOST"], env["PGPORT"], env["PGDATABASE"]) == (host, port, "bulat")
