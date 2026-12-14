import io
import json
import os
import stat
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from bulat.db.models import ApiToken, JournalEntry, User
from bulat.domain import PayScheme, TokenKind, UserRole
from bulat.errors import InvalidAgentName, InvalidCredentials, InvalidLogin, InvalidPassword, InvalidUser, LoginTaken
from bulat.journal import Actor, acting
from bulat.security import DUMMY_HASH, hash_password, token_hash, verify_password
from bulat.services import users
from bulat.services.users import (
    HUMAN_TOKEN_TTL,
    add_user,
    check_password,
    deactivate_user,
    issue_agent_token,
    login,
    logout,
    normalize_login,
    resolve_token,
    set_password,
)
from decimal import Decimal as D

from factories import make_section, make_worker


SYS = Actor("system", "test")
PASSWORD = "correct horse 1"
NOW = datetime(2026, 11, 2, 9, 0, tzinfo=timezone.utc)


def _owner(s, login_="owner", password=PASSWORD):
    return add_user(s, SYS, login=login_, display_name="Владелец демо", role=UserRole.OWNER, password=password)


def _cli_database(pg_server, name):
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


@contextmanager
def _session(database_url):
    # Сессия на свой engine: закрывается вместе с ним, соединение не остаётся в пуле до сборки мусора.
    from bulat.db.session import make_session_factory
    session = make_session_factory(database_url)()
    try:
        yield session
    finally:
        session.close()
        session.get_bind().dispose()


def test_password_hash_format_and_verify():
    stored = hash_password(PASSWORD)
    assert stored.startswith("scrypt$16384$8$1$")
    assert len(stored.split("$")) == 6
    assert verify_password(PASSWORD, stored) is True
    assert verify_password("wrong horse 1", stored) is False
    assert verify_password(PASSWORD, None) is False
    assert hash_password(PASSWORD) != stored


def test_password_length_bounds():
    for raw in ("x" * 11, "x" * 257):
        with pytest.raises(InvalidPassword) as caught:
            check_password(raw)
        assert caught.value.detail == {"min": 12, "max": 256}
    check_password("x" * 12)
    check_password("x" * 256)


def test_login_normalized_and_validated(session):
    assert normalize_login("  Owner.Main ") == "owner.main"
    for raw in ("a", "-x", "ив"):
        with pytest.raises(InvalidLogin):
            normalize_login(raw)
    user = add_user(session, SYS, login="  Owner.Main ", display_name="Владелец", role=UserRole.OWNER)
    assert user.login == "owner.main"


def test_login_taken(session):
    _owner(session, "owner")
    with pytest.raises(LoginTaken):
        _owner(session, "OWNER")


def test_master_requires_section(session):
    section = make_section(session)
    with pytest.raises(InvalidUser) as caught:
        add_user(session, SYS, login="master1", display_name="Мастер", role=UserRole.MASTER)
    assert caught.value.code == "master_requires_section"
    with pytest.raises(InvalidUser) as caught:
        add_user(session, SYS, login="staff1", display_name="Сотрудник", role=UserRole.STAFF, section_id=section.id)
    assert caught.value.code == "master_requires_section"


def test_login_issues_human_token(session):
    _owner(session)
    raw, token, user = login(session, "Owner", PASSWORD, now=NOW)
    assert raw.startswith("bulat_h_")
    assert user.login == "owner"
    assert token.kind == TokenKind.HUMAN
    assert token.expires_at - token.created_at == timedelta(hours=12) == HUMAN_TOKEN_TTL
    stored = session.scalars(select(ApiToken.token_hash)).all()
    assert stored == [token_hash(raw)]
    assert raw not in stored
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.login")).one()
    assert entry.actor == "human:owner"


def test_login_failures_are_uniform(session, monkeypatch):
    _owner(session)
    add_user(session, SYS, login="nopass", display_name="Без пароля", role=UserRole.STAFF)
    _owner(session, "gone")
    deactivate_user(session, SYS, "gone")
    seen = []
    real = users.verify_password

    def spy(password, stored):
        seen.append(stored)
        return real(password, stored)

    monkeypatch.setattr(users, "verify_password", spy)
    codes = set()
    for login_, password in (("stranger", PASSWORD), ("owner", "wrong horse 1"), ("nopass", PASSWORD), ("gone", PASSWORD)):
        with pytest.raises(InvalidCredentials) as caught:
            login(session, login_, password, now=NOW)
        codes.add(caught.value.code)
    assert codes == {"invalid_credentials"}
    assert seen[0] == DUMMY_HASH


def test_resolve_token_rejects_dead_tokens(session):
    _owner(session)
    _owner(session, "other")
    _owner(session, "rotated")

    raw_revoked, revoked, _ = login(session, "owner", PASSWORD, now=NOW)
    logout(session, revoked, now=NOW)
    assert resolve_token(session, raw_revoked, now=NOW) is None

    raw_live, live, _ = login(session, "owner", PASSWORD, now=NOW)
    assert resolve_token(session, raw_live, now=NOW) is live
    assert resolve_token(session, raw_live, now=live.expires_at) is None

    raw_other, _, other = login(session, "other", PASSWORD, now=NOW)
    with acting(session, SYS, action="user.deactivate"):
        other.active = False
        session.flush()
    assert resolve_token(session, raw_other, now=NOW) is None

    raw_rotated, _, _ = login(session, "rotated", PASSWORD, now=NOW)
    _, revoked_count = set_password(session, SYS, "rotated", "another horse 2")
    assert revoked_count == 1
    assert resolve_token(session, raw_rotated, now=NOW) is None

    assert resolve_token(session, "bulat_h_unknown", now=NOW) is None


def test_agent_name_format(session):
    for name in ("1bad", "a", "Agent"):
        with pytest.raises(InvalidAgentName):
            issue_agent_token(session, SYS, name)
    raw, token = issue_agent_token(session, SYS, "dispatcher")
    assert raw.startswith("bulat_a_")
    assert token.kind == TokenKind.AGENT
    assert token.agent_name == "dispatcher"
    assert token.expires_at is None


def test_cli_users_add_passwd_deactivate(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_users")
    from bulat.cli import main

    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)
    assert main(["users", "deactivate", "--login", "owner"]) == 2
    assert "BULAT_DATABASE_URL is not set" in capsys.readouterr().err
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)

    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert main(["users", "add", "--login", "owner", "--display-name", "Владелец демо", "--role", "owner", "--password-stdin"]) == 0
    out = capsys.readouterr().out
    assert "user_id=" in out and "login=owner" in out

    # Технолога заводит та же команда: без неё проверять предрасчёт в цехе некому.
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert main(["users", "add", "--login", "tech1", "--display-name", "Технолог демо", "--role", "technologist",
                 "--password-stdin"]) == 0
    assert "login=tech1" in capsys.readouterr().out

    monkeypatch.setattr("sys.stdin", io.StringIO("another horse 2\n"))
    assert main(["users", "passwd", "--login", "owner", "--password-stdin"]) == 0
    assert "login=owner tokens_revoked=0" in capsys.readouterr().out

    with _session(database_url) as s:
        login(s, "owner", "another horse 2", now=datetime.now(timezone.utc))
        s.commit()
    assert main(["users", "deactivate", "--login", "owner"]) == 2
    assert "last_owner" in capsys.readouterr().err
    with _session(database_url) as s:
        user = s.scalar(select(User).where(User.login == "owner"))
        assert user.active is True
        assert s.scalar(select(ApiToken).where(ApiToken.user_id == user.id)).revoked_at is None
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert main(["users", "add", "--login", "owner.backup", "--display-name", "Второй владелец демо",
                 "--role", "owner", "--password-stdin"]) == 0
    assert "login=owner.backup" in capsys.readouterr().out
    assert main(["users", "deactivate", "--login", "owner"]) == 0
    assert "login=owner tokens_revoked=1" in capsys.readouterr().out
    with _session(database_url) as s:
        with pytest.raises(InvalidCredentials):
            login(s, "owner", "another horse 2", now=datetime.now(timezone.utc))
        section = make_section(s, name="Сварка")
        worker = make_worker(s, section, PayScheme.HOURLY, D("400"))
        personnel_no = worker.personnel_no
        s.commit()

    assert main(["users", "add", "--login", "master.svarka", "--display-name", "Мастер сварки", "--role", "master",
                 "--section", "Сварка", "--worker", personnel_no]) == 0
    assert "login=master.svarka" in capsys.readouterr().out
    with _session(database_url) as s:
        master = s.scalars(select(User).where(User.login == "master.svarka")).one()
        assert master.section_id is not None and master.worker_id is not None
        assert master.password_hash is None

    assert main(["users", "add", "--login", "master2", "--display-name", "Мастер", "--role", "master",
                 "--section", "Нет такого"]) == 2
    assert "not_found" in capsys.readouterr().err


def test_cli_agents_token_file(pg_server, tmp_path, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_agents_token")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    out_file = tmp_path / "dispatcher.token"
    assert main(["agents", "token", "--agent", "dispatcher", "--out", str(out_file)]) == 0
    captured = capsys.readouterr()
    assert "token_id=" in captured.out and "agent=dispatcher" in captured.out and "file=" in captured.out
    raw = out_file.read_text(encoding="utf-8")
    assert raw.startswith("bulat_a_")
    assert raw not in captured.out and raw not in captured.err
    if os.name == "posix":
        assert stat.S_IMODE(out_file.stat().st_mode) == 0o600

    assert main(["agents", "token", "--agent", "dispatcher", "--out", str(out_file)]) == 2
    captured = capsys.readouterr()
    assert "file_exists" in captured.err
    assert out_file.read_text(encoding="utf-8") == raw
    with _session(database_url) as s:
        assert s.scalars(select(ApiToken.token_hash)).all() == [token_hash(raw)]


def test_cli_agents_revoke(pg_server, tmp_path, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_agents_revoke")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    for index in range(2):
        assert main(["agents", "token", "--agent", "dispatcher", "--out", str(tmp_path / f"t{index}")]) == 0
    capsys.readouterr()
    assert main(["agents", "revoke", "--agent", "dispatcher"]) == 0
    assert "revoked=2" in capsys.readouterr().out
    assert main(["agents", "revoke", "--agent", "dispatcher"]) == 0
    assert "revoked=0" in capsys.readouterr().out


def test_cli_journal_hides_hashes(pg_server, tmp_path, monkeypatch):
    database_url = _cli_database(pg_server, "bulat_journal_hashes")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
    assert main(["users", "add", "--login", "owner", "--display-name", "Владелец демо", "--role", "owner", "--password-stdin"]) == 0
    assert main(["agents", "token", "--agent", "dispatcher", "--out", str(tmp_path / "token")]) == 0

    with _session(database_url) as s:
        hashes = [s.scalars(select(User.password_hash)).one(), s.scalars(select(ApiToken.token_hash)).one()]
        entries = s.scalars(select(JournalEntry)).all()
        assert {entry.action for entry in entries} == {"user.add", "agent_token.issue"}
        assert {entry.actor for entry in entries} == {"system:cli"}
        dumped = json.dumps([[entry.before, entry.after, entry.reason, entry.source_doc] for entry in entries], ensure_ascii=False)
        for secret in hashes:
            assert secret
            for offset in range(len(secret) - 7):
                assert secret[offset:offset + 8] not in dumped


def _staff_worker(s, name="Сварка"):
    section = make_section(s, name=name)
    return make_worker(s, section, PayScheme.HOURLY, D("400"))


def _main_safe(main, argv):
    # Необработанное исключение CLI превращается в имя класса: его текст (параметры SQL) не попадает в вывод pytest.
    try:
        return main(argv)
    except Exception as error:  # noqa: BLE001 — на HEAD до правки здесь IntegrityError с хэшем в тексте
        return type(error).__name__


def test_worker_taken(session):
    from bulat.errors import WorkerTaken

    worker = _staff_worker(session)
    add_user(session, SYS, login="staff1", display_name="Сотрудник", role=UserRole.STAFF, worker_id=worker.id)
    with pytest.raises(WorkerTaken) as caught:
        add_user(session, SYS, login="staff2", display_name="Сотрудник 2", role=UserRole.STAFF, worker_id=worker.id)
    assert (caught.value.code, caught.value.http_status) == ("worker_taken", 409)
    assert session.scalar(select(func.count()).select_from(User).where(User.worker_id == worker.id)) == 1


def test_worker_taken_race_is_translated(session, monkeypatch):
    from bulat.errors import WorkerTaken

    worker = _staff_worker(session)
    add_user(session, SYS, login="staff1", display_name="Сотрудник", role=UserRole.STAFF, worker_id=worker.id)
    # Проверка «работник занят» пропущена, как в гонке двух запросов: нарушение индекса переводится в WorkerTaken.
    monkeypatch.setattr(users, "_worker_taken", lambda s, worker_id: False)
    with pytest.raises(WorkerTaken):
        add_user(session, SYS, login="staff2", display_name="Сотрудник 2", role=UserRole.STAFF, worker_id=worker.id)
    # Откатилась только точка сохранения: сессия жива, первый пользователь на месте.
    other = add_user(session, SYS, login="staff3", display_name="Сотрудник 3", role=UserRole.STAFF)
    assert other.worker_id is None
    assert session.scalars(select(User.login).order_by(User.login)).all() == ["staff1", "staff3"]


def test_engine_hides_sql_parameters(pg_server):
    database_url = _cli_database(pg_server, "bulat_hide_params")
    with _session(database_url) as s:
        add_user(s, SYS, login="owner", display_name="Владелец демо", role=UserRole.OWNER)
        with pytest.raises(IntegrityError) as caught:
            with acting(s, SYS, action="user.add"):
                s.add(User(login="owner", display_name="Дубль", role=UserRole.OWNER,
                           password_hash=hash_password(PASSWORD), active=True))
                s.flush()
        # Признак, а не печать: при провале pytest покажет только булево значение.
        leaked = "scrypt$" in str(caught.value)
        assert not leaked


def test_cli_users_add_worker_taken(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_worker_taken")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    with _session(database_url) as s:
        personnel_no = _staff_worker(s).personnel_no
        s.commit()
    results = []
    for login_ in ("staff1", "staff2"):
        monkeypatch.setattr("sys.stdin", io.StringIO(PASSWORD + "\n"))
        code = _main_safe(main, ["users", "add", "--login", login_, "--display-name", "Сотрудник", "--role", "staff",
                                 "--worker", personnel_no, "--password-stdin"])
        results.append((code, capsys.readouterr()))
    assert [code for code, _ in results] == [0, 2]
    assert "worker_taken" in results[1][1].err
    leaked = [marker for marker in ("scrypt$", "Traceback") for _, captured in results
              if marker in captured.out or marker in captured.err]
    assert leaked == []


def test_cli_disposes_engine(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_cli_dispose")
    import bulat.db.session as db_session
    from bulat.cli import main

    real_create_engine = db_session.create_engine
    engines = []

    def recording_create_engine(*args, **kwargs):
        engine = real_create_engine(*args, **kwargs)
        engines.append(engine)
        return engine

    monkeypatch.setattr(db_session, "create_engine", recording_create_engine)
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    add_probe = ["users", "add", "--login", "probe", "--display-name", "Проба", "--role", "staff"]
    calls = [(["demo", "seed", "--today", "2026-11-20"], 0), (add_probe, 0), (add_probe, 2), (["decisions", "expire"], 0)]
    try:
        for argv, expected in calls:
            created = len(engines)
            assert _main_safe(main, argv) == expected
            captured = capsys.readouterr()
            if argv is add_probe and expected == 2:
                assert "login_taken" in captured.err
            assert len(engines) == created + 1
            assert [engine.pool.checkedin() for engine in engines] == [0] * len(engines)
    finally:
        for engine in engines:
            engine.dispose()
