import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from bulat.api.deps import now
from bulat.db.models import ApiToken, JournalEntry, User
from bulat.domain import UserRole
from bulat.security import token_hash
from bulat.services.users import CLI, deactivate_user
from factories import make_human_token, make_section


def _raw(client):
    return client.headers["Authorization"].removeprefix("Bearer ")


def _token(session, raw):
    return session.scalars(select(ApiToken).where(ApiToken.token_hash == token_hash(raw))).one()


def test_login_returns_token_and_user(client_as, anon_client):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    response = anon_client.post("/api/v1/auth/login", json={"login": "staff1", "password": "demo-password-1"})
    assert response.status_code == 200
    body = response.json()
    assert body["token"].startswith("bulat_h_")
    assert body["user"]["login"] == "staff1"
    assert body["user"]["role"] == "staff"
    assert set(body["user"]) == {"id", "login", "display_name", "role", "section_id", "worker_id"}
    assert anon_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {body['token']}"}).json()["login"] == "staff1"


def test_login_failure_is_401(anon_client, client_as):
    client_as(UserRole.STAFF, login="staff1", password="demo-password-1")
    wrong = anon_client.post("/api/v1/auth/login", json={"login": "staff1", "password": "wrong-password-1"})
    unknown = anon_client.post("/api/v1/auth/login", json={"login": "nobody", "password": "demo-password-1"})
    assert (wrong.status_code, wrong.json()) == (401, {"error": "invalid_credentials"})
    assert (unknown.status_code, unknown.json()) == (401, {"error": "invalid_credentials"})


def test_missing_token_401(anon_client):
    for headers in ({}, {"Authorization": "Basic eHg6eXk="}, {"Authorization": "Bearer мусор".encode()}):
        response = anon_client.get("/api/v1/orders", headers=headers)
        assert (response.status_code, response.json()) == (401, {"error": "auth_required"})
        assert response.headers["WWW-Authenticate"] == "Bearer"


def test_dead_token_is_401(client_as, session):
    # Review Focus 1: строка токена цела, но токен отозван, пользователь снят или срок вышел — 401.
    logged_out = client_as(UserRole.STAFF, login="staff1")
    assert logged_out.get("/api/v1/orders").status_code == 200
    assert logged_out.post("/api/v1/auth/logout").status_code == 204
    assert (logged_out.get("/api/v1/orders").status_code, logged_out.get("/api/v1/orders").json()) == (401, {"error": "auth_required"})

    deactivated = client_as(UserRole.STAFF, login="staff2")
    assert deactivated.get("/api/v1/orders").status_code == 200
    deactivate_user(session, CLI, "staff2")
    # Как CLI: деактивация зафиксирована до запроса, откат отказа 401 её не снимает.
    session.commit()
    assert (deactivated.get("/api/v1/orders").status_code, deactivated.get("/api/v1/orders").json()) == (401, {"error": "auth_required"})

    expired = client_as(UserRole.STAFF, login="staff3")
    token = _token(session, _raw(expired))
    expired.app.dependency_overrides[now] = lambda: token.expires_at
    assert (expired.get("/api/v1/orders").status_code, expired.get("/api/v1/orders").json()) == (401, {"error": "auth_required"})


def test_logout_revokes_and_journals(client, session):
    raw = _raw(client)
    token = _token(session, raw)
    assert client.post("/api/v1/auth/logout").status_code == 204
    assert client.get("/api/v1/auth/me").status_code == 401
    logout = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.logout")).one()
    assert logout.actor == "human:test" and logout.entity_id == str(token.id)
    assert logout.after["revoked_at"] is not None
    assert "token_hash" not in logout.after
    login = session.scalars(select(JournalEntry).where(
        JournalEntry.action == "auth.login", JournalEntry.entity_id == str(token.id))).one()
    assert login.after["token_hash"] == "<redacted>"
    for entry in session.scalars(select(JournalEntry)).all():
        dump = str(entry.before) + str(entry.after)
        assert raw not in dump and token_hash(raw) not in dump


def test_logout_agent_403(agent_client):
    response = agent_client().post("/api/v1/auth/logout")
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})


def test_me_human_and_agent(client, agent_client):
    human = client.get("/api/v1/auth/me")
    assert human.status_code == 200
    assert (human.json()["kind"], human.json()["login"], human.json()["role"]) == ("human", "test", "owner")
    agent = agent_client().get("/api/v1/auth/me")
    assert agent.status_code == 200
    assert (agent.json()["kind"], agent.json()["agent_name"]) == ("agent", "tester")
    assert agent.json()["role"] is None


def test_header_actor_is_ignored(client, session):
    response = client.post("/api/v1/holidays", headers={"X-Bulat-Actor": "human:evil"}, json={"day": "2026-11-01", "name": "x"})
    assert response.status_code == 201
    entry = session.scalars(select(JournalEntry).where(JournalEntry.entity == "holidays")).one()
    assert entry.actor == "human:test"


def test_422_detail_has_only_loc_type_msg(anon_client):
    # Review Focus 5: ответ 422 не возвращает присланные значения (input, ctx).
    response = anon_client.post("/api/v1/auth/login", json={"login": "staff1", "password": 123456789012345, "secret": "s3cr3t-value"})
    assert response.status_code == 422
    body = response.json()
    assert body["error"] == "invalid_request" and body["detail"]
    for item in body["detail"]:
        assert set(item) == {"loc", "type", "msg"}
    assert "123456789012345" not in response.text
    assert "s3cr3t-value" not in response.text


def test_open_routes(anon_client):
    assert anon_client.get("/api/v1/templates/estimate.xlsx").status_code == 200
    assert anon_client.get("/api/v1/openapi.json").status_code == 200


PASSWORD_CHANGE = {"current_password": "demo-password-1", "new_password": "demo-password-2"}


@pytest.mark.parametrize("role", list(UserRole))
def test_change_own_password_preserves_only_current_session(role, client_as, anon_client, session):
    section = make_section(session) if role == UserRole.MASTER else None
    http = client_as(role, login="password-user", password=PASSWORD_CHANGE["current_password"], section=section)
    other = client_as(UserRole.STAFF, login="other-user", password="other-password-1")
    current = _token(session, _raw(http))
    user = session.get(User, current.user_id)
    old_hash = user.password_hash
    spare_raws = [make_human_token(session, user) for _ in range(2)]
    session.commit()
    at = datetime.now(timezone.utc) + timedelta(minutes=1)
    http.app.dependency_overrides[now] = lambda: at

    response = http.put("/api/v1/auth/password", json=PASSWORD_CHANGE)
    assert (response.status_code, response.content) == (204, b"")
    assert http.get("/api/v1/auth/me").status_code == 200
    session.expire_all()
    assert _token(session, _raw(http)).revoked_at is None
    for raw in spare_raws:
        assert _token(session, raw).revoked_at == at
        assert anon_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {raw}"}).status_code == 401
    assert other.get("/api/v1/auth/me").status_code == 200

    password_entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.password")).all()
    assert password_entries
    assert {entry.actor for entry in password_entries} == {"human:password-user"}
    changed = [entry for entry in password_entries if entry.entity == "users"]
    assert len(changed) == 1
    assert changed[0].before["password_hash"] == changed[0].after["password_hash"] == "<redacted>"
    assert all(entry.entity_id != str(current.id) for entry in password_entries)
    journal = json.dumps([
        [entry.actor, entry.action, entry.before, entry.after, entry.reason, entry.source_doc]
        for entry in session.scalars(select(JournalEntry)).all()
    ])
    for secret in (*PASSWORD_CHANGE.values(), old_hash, user.password_hash):
        assert secret not in journal

    old = anon_client.post("/api/v1/auth/login", json={"login": user.login, "password": PASSWORD_CHANGE["current_password"]})
    assert (old.status_code, old.json()) == (401, {"error": "invalid_credentials"})
    new = anon_client.post("/api/v1/auth/login", json={"login": user.login, "password": PASSWORD_CHANGE["new_password"]})
    assert new.status_code == 200
    assert http.get("/api/v1/auth/me").status_code == 200


def test_change_own_password_failures_lock_login(client_as, anon_client, session):
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    user = session.get(User, _token(session, _raw(http)).user_id)
    old_hash = user.password_hash
    at = datetime.now(timezone.utc)
    http.app.dependency_overrides[now] = lambda: at
    anon_client.app.dependency_overrides[now] = lambda: at
    for failures in range(1, 6):
        response = http.put("/api/v1/auth/password", json={**PASSWORD_CHANGE, "current_password": "wrong-password-1"})
        assert (response.status_code, response.json()) == (401, {"error": "invalid_credentials"})
        session.expire_all()
        assert user.login_failures == failures % 5
        assert user.password_hash == old_hash
        assert user.login_locked_until == (at + timedelta(minutes=15) if failures == 5 else None)
    locked = anon_client.post("/api/v1/auth/login", json={"login": user.login, "password": PASSWORD_CHANGE["current_password"]})
    assert (locked.status_code, locked.json()) == (401, {"error": "invalid_credentials"})
    locked_change = http.put("/api/v1/auth/password", json=PASSWORD_CHANGE)
    assert (locked_change.status_code, locked_change.json()) == (401, {"error": "invalid_credentials"})
    assert http.get("/api/v1/auth/me").status_code == 200
    assert not session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.password")).all()


@pytest.mark.parametrize("length", [0, 11, 257])
def test_change_own_password_rejects_invalid_length(length, client_as, session):
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    user = session.get(User, _token(session, _raw(http)).user_id)
    old_hash = user.password_hash
    response = http.put("/api/v1/auth/password", json={**PASSWORD_CHANGE, "new_password": "x" * length})
    assert (response.status_code, response.json()) == (422, {"error": "invalid_password", "detail": {"min": 12, "max": 256}})
    session.expire_all()
    assert user.password_hash == old_hash
    assert user.login_failures == 0
    assert http.get("/api/v1/auth/me").status_code == 200


@pytest.mark.parametrize("length", [12, 256])
def test_change_own_password_accepts_length_boundaries(length, client_as):
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    assert http.put("/api/v1/auth/password", json={**PASSWORD_CHANGE, "new_password": "x" * length}).status_code == 204


def test_change_own_password_rejects_same_password(client_as, session):
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    response = http.put("/api/v1/auth/password", json={**PASSWORD_CHANGE, "new_password": PASSWORD_CHANGE["current_password"]})
    assert (response.status_code, response.json()) == (422, {"error": "invalid_password", "detail": {"reason": "same_password"}})
    assert http.get("/api/v1/auth/me").status_code == 200
    assert not session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.password")).all()


def test_change_own_password_forbidden_for_agent(agent_client):
    response = agent_client().put("/api/v1/auth/password", json=PASSWORD_CHANGE)
    assert (response.status_code, response.json()) == (403, {"error": "humans_only"})


def test_change_own_password_requires_live_human_token(anon_client, client_as, session):
    response = anon_client.put("/api/v1/auth/password", json=PASSWORD_CHANGE)
    assert (response.status_code, response.json()) == (401, {"error": "auth_required"})
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    deactivate_user(session, CLI, "password-user")
    session.commit()
    response = http.put("/api/v1/auth/password", json=PASSWORD_CHANGE)
    assert (response.status_code, response.json()) == (401, {"error": "auth_required"})


def test_change_own_password_validation_does_not_echo_secrets(client_as):
    http = client_as(UserRole.STAFF, login="password-user", password=PASSWORD_CHANGE["current_password"])
    response = http.put("/api/v1/auth/password", json={**PASSWORD_CHANGE, "extra": "private-value"})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert all(set(item) == {"loc", "type", "msg"} for item in response.json()["detail"])
    for secret in (*PASSWORD_CHANGE.values(), "private-value"):
        assert secret not in response.text
