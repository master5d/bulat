from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from bulat import cli
from bulat.db.models import JournalEntry, User
from bulat.domain import UserRole
from bulat.errors import InvalidCredentials
from bulat.services.users import login

T0 = datetime(2026, 11, 5, 9, 0, tzinfo=timezone.utc)


def _fail(session, name, times, *, at=T0):
    for _ in range(times):
        with pytest.raises(InvalidCredentials):
            login(session, name, "wrong-password-1", now=at)


def test_login_locked_after_five_failures(client_as, session):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    _fail(session, "staff1", 5)
    with pytest.raises(InvalidCredentials):
        login(session, "staff1", "demo-password-1", now=T0 + timedelta(minutes=14))
    raw, _, user = login(session, "staff1", "demo-password-1", now=T0 + timedelta(minutes=15, seconds=1))
    assert raw.startswith("bulat_h_")
    assert (user.login_failures, user.login_locked_until) == (0, None)


def test_login_success_resets_failures(client_as, session):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    _fail(session, "staff1", 4)
    login(session, "staff1", "demo-password-1", now=T0)
    _fail(session, "staff1", 4)
    login(session, "staff1", "demo-password-1", now=T0)


def test_login_unknown_and_locked_look_alike(client_as, anon_client):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    wrong = [anon_client.post("/api/v1/auth/login", json={"login": "staff1", "password": "wrong-password-1"})
             for _ in range(5)]
    locked = anon_client.post("/api/v1/auth/login", json={"login": "staff1", "password": "demo-password-1"})
    unknown = anon_client.post("/api/v1/auth/login", json={"login": "nobody", "password": "demo-password-1"})
    expected = (401, {"error": "invalid_credentials"})
    assert {(r.status_code, str(r.json())) for r in wrong} == {(401, str(expected[1]))}
    assert (locked.status_code, locked.json()) == expected
    assert (unknown.status_code, unknown.json()) == expected
    assert set(locked.headers) - {"content-length"} == set(unknown.headers) - {"content-length"}


def test_login_lock_journaled_without_password(client_as, session):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    _fail(session, "staff1", 5)
    user = session.scalars(select(User).where(User.login == "staff1")).one()
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.login_locked")).all()
    assert [e.entity_id for e in entries] == [str(user.id)]
    dumped = " ".join(f"{e.before} {e.after}" for e in session.scalars(select(JournalEntry)).all())
    assert "wrong-password-1" not in dumped
    assert user.password_hash not in dumped


def test_users_unlock_cli(pg_server, monkeypatch, capsys):
    from test_users import _cli_database, _session

    from bulat.services.users import CLI, add_user

    database_url = _cli_database(pg_server, "bulat_unlock")
    with _session(database_url) as s:
        add_user(s, CLI, login="owner", display_name="Владелец демо", role=UserRole.OWNER, password="demo-password-1")
        s.commit()
        _fail(s, "owner", 5)
        s.commit()
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert cli.main(["users", "unlock", "--login", "owner"]) == 0
    assert "login=owner" in capsys.readouterr().out
    with _session(database_url) as s:
        login(s, "owner", "demo-password-1", now=T0)
    assert cli.main(["users", "unlock", "--login", "nobody-here"]) == 2
    assert "user_not_found" in capsys.readouterr().err
