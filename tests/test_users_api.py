import json
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import select

from bulat.api.deps import now
from bulat.autonomy.registry import ACTIONS, JOURNAL_ONLY, OWNER
from bulat.db.models import ApiToken, JournalEntry, User
from bulat.domain import TokenKind, UserRole
from bulat.errors import BulatError
from bulat.journal import Actor, acting
from bulat.services.users import deactivate_user


PASSWORD = "demo-password-1"
NEW_PASSWORD = "demo-password-2"
FIELDS = {"id", "login", "display_name", "role", "active", "locked", "created_at"}
ACTIONS_NAMES = {"user.add", "user.passwd", "user.deactivate", "user.unlock"}


def _payload(**overrides):
    return {"login": "demo.staff", "display_name": "Сотрудник Демо", "role": "staff",
            "password": PASSWORD, **overrides}


def _login(client, login="demo.staff", password=PASSWORD):
    return client.post("/api/v1/auth/login", json={"login": login, "password": password})


def _assert_error(response, status, error):
    assert (response.status_code, response.json()) == (status, {"error": error})


@pytest.mark.parametrize("role", ["owner", "staff", "technologist"])
def test_owner_creates_and_lists_users(client, role):
    response = client.post("/api/v1/users", json=_payload(role=role))
    assert response.status_code == 201
    user = response.json()
    assert set(user) == FIELDS
    assert {key: user[key] for key in ("login", "display_name", "role", "active", "locked")} == {
        "login": "demo.staff", "display_name": "Сотрудник Демо", "role": role, "active": True, "locked": False,
    }
    assert user["id"] and datetime.fromisoformat(user["created_at"]).tzinfo is not None
    response = client.get("/api/v1/users")
    assert response.status_code == 200
    rows = response.json()
    assert [row["login"] for row in rows] == ["demo.staff", "test"]
    assert rows[0] == user
    assert all(set(row) == FIELDS for row in rows)


def test_duplicate_login_is_conflict(client):
    assert client.post("/api/v1/users", json=_payload()).status_code == 201
    _assert_error(client.post("/api/v1/users", json=_payload(login=" DEMO.STAFF ")), 409, "login_taken")


@pytest.mark.parametrize("length", [0, 11, 257])
@pytest.mark.parametrize("route", ["create", "password"])
def test_invalid_password_has_bounds(client, length, route):
    if route == "create":
        response = client.post("/api/v1/users", json=_payload(password="x" * length))
    else:
        response = client.put("/api/v1/users/test/password", json={"password": "x" * length})
    assert (response.status_code, response.json()) == (
        422, {"error": "invalid_password", "detail": {"min": 12, "max": 256}},
    )


@pytest.mark.parametrize("length", [12, 256])
def test_password_boundaries_are_accepted(client, length):
    assert client.post("/api/v1/users", json=_payload(password="x" * length)).status_code == 201
    assert client.put("/api/v1/users/demo.staff/password", json={"password": "y" * length}).status_code == 200


def test_invalid_login(client):
    _assert_error(client.post("/api/v1/users", json=_payload(login="Bad Login")), 422, "invalid_login")


@pytest.mark.parametrize("changes", [{"role": "master"}, {"role": "agent"}, {"section_id": "secret-value"},
                                      {"password": None}, {"password": 123456789012}, {"display_name": "x" * 256}])
def test_invalid_create_schema_does_not_echo_input(client, changes):
    response = client.post("/api/v1/users", json=_payload(**changes))
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert PASSWORD not in response.text and "secret-value" not in response.text
    assert "123456789012" not in response.text


def test_password_schema_forbids_extra_fields(client):
    response = client.put("/api/v1/users/test/password", json={"password": PASSWORD, "secret": "secret-value"})
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"
    assert PASSWORD not in response.text and "secret-value" not in response.text


@pytest.mark.parametrize("kind", ["anonymous", "staff", "technologist", "master", "agent"])
def test_users_routes_require_owner(client_as, agent_client, anon_client, session, kind):
    from factories import make_section

    section = make_section(session) if kind == "master" else None
    denied = (anon_client if kind == "anonymous" else agent_client() if kind == "agent"
              else client_as(UserRole(kind), login="demo.denied", section=section))
    responses = [
        denied.get("/api/v1/users"),
        denied.post("/api/v1/users", json=_payload()),
        denied.put("/api/v1/users/missing/password", json={"password": PASSWORD}),
        denied.post("/api/v1/users/missing/deactivate"),
        denied.post("/api/v1/users/missing/unlock"),
    ]
    assert [r.status_code for r in responses] == [401 if kind == "anonymous" else 403] * 5


@pytest.mark.parametrize("suffix,method,body", [
    ("password", "put", {"password": PASSWORD}), ("deactivate", "post", None), ("unlock", "post", None),
])
def test_missing_user_is_not_found(client, suffix, method, body):
    _assert_error(getattr(client, method)(f"/api/v1/users/missing/{suffix}", json=body), 404, "not_found")


def test_password_change_revokes_all_target_sessions(client, client_as, anon_client, session, agent_client):
    target = client_as(UserRole.STAFF, login="demo.staff", password=PASSWORD)
    agent = agent_client()
    second = _login(anon_client).json()["token"]
    response = client.put("/api/v1/users/demo.staff/password", json={"password": NEW_PASSWORD})
    assert (response.status_code, response.json()) == (200, {"login": "demo.staff", "revoked": 2})
    assert target.get("/api/v1/auth/me").status_code == 401
    assert anon_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {second}"}).status_code == 401
    _assert_error(_login(anon_client), 401, "invalid_credentials")
    assert _login(anon_client, password=NEW_PASSWORD).status_code == 200
    assert client.get("/api/v1/users").status_code == 200
    assert agent.get("/api/v1/auth/me").status_code == 200
    assert all(token.revoked_at is None for token in session.scalars(select(ApiToken).where(ApiToken.kind == TokenKind.AGENT)))


def test_deactivation_revokes_tokens_and_prevents_login(client, client_as, anon_client, session):
    target = client_as(UserRole.STAFF, login="demo.staff", password=PASSWORD)
    second = _login(anon_client).json()["token"]
    response = client.post("/api/v1/users/demo.staff/deactivate")
    assert response.status_code == 200
    body = response.json()
    assert set(body) == FIELDS | {"revoked"}
    assert body["login"] == "demo.staff" and body["active"] is False and body["revoked"] == 2
    assert target.get("/api/v1/auth/me").status_code == 401
    assert anon_client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {second}"}).status_code == 401
    _assert_error(_login(anon_client), 401, "invalid_credentials")
    user = session.scalar(select(User).where(User.login == "demo.staff"))
    assert all(t.revoked_at is not None for t in session.scalars(select(ApiToken).where(ApiToken.user_id == user.id)))
    assert next(row for row in client.get("/api/v1/users").json() if row["login"] == "demo.staff")["active"] is False


def test_unlock_after_five_failures(client, client_as, anon_client, session):
    client_as(UserRole.STAFF, login="demo.staff", password=PASSWORD)
    for _ in range(5):
        _assert_error(_login(anon_client, password="wrong-password"), 401, "invalid_credentials")
    assert next(row for row in client.get("/api/v1/users").json() if row["login"] == "demo.staff")["locked"] is True
    _assert_error(_login(anon_client), 401, "invalid_credentials")
    response = client.post("/api/v1/users/demo.staff/unlock")
    assert response.status_code == 200 and set(response.json()) == FIELDS
    assert response.json()["locked"] is False
    user = session.scalar(select(User).where(User.login == "demo.staff"))
    assert user.login_failures == 0 and user.login_locked_until is None
    assert _login(anon_client).status_code == 200


def test_locked_flag_uses_request_clock(client, session):
    user = session.scalar(select(User).where(User.login == "test"))
    at = datetime(2030, 1, 1, tzinfo=timezone.utc)
    with acting(session, Actor("system", "test"), action="auth.login_locked"):
        user.login_locked_until = at
        session.flush()
    session.commit()
    # Keep authentication valid while independently fixing the serialization clock.
    from factories import make_human_token
    raw = make_human_token(session, user)
    token = session.scalar(select(ApiToken).where(ApiToken.user_id == user.id).order_by(ApiToken.created_at.desc()))
    with acting(session, Actor("system", "test"), action="auth.login"):
        token.expires_at = at + timedelta(days=1)
        session.flush()
    session.commit()
    client.headers["Authorization"] = f"Bearer {raw}"
    for clock, expected in [(at - timedelta(seconds=1), True), (at, False), (at + timedelta(seconds=1), False)]:
        client.app.dependency_overrides[now] = lambda: clock
        assert client.get("/api/v1/users").json()[0]["locked"] is expected


def test_last_owner_cannot_be_deactivated_in_service(client, session):
    with pytest.raises(BulatError) as caught:
        deactivate_user(session, Actor("system", "test"), "test")
    assert (caught.value.code, caught.value.http_status) == ("last_owner", 409)
    assert session.scalar(select(User).where(User.login == "test")).active is True


def test_self_deactivation_is_conflict_with_multiple_owners(client, client_as):
    client_as(UserRole.OWNER, login="other.owner")
    _assert_error(client.post("/api/v1/users/test/deactivate"), 409, "self_deactivate")
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post("/api/v1/users/other.owner/deactivate").status_code == 200
    _assert_error(client.post("/api/v1/users/test/deactivate"), 409, "last_owner")


def test_inactive_owner_does_not_count_towards_last_owner(client, client_as, session):
    other = client_as(UserRole.OWNER, login="other.owner", password=PASSWORD)
    assert client.post("/api/v1/users/other.owner/deactivate").status_code == 200
    assert other.get("/api/v1/auth/me").status_code == 401
    _assert_error(client.post("/api/v1/users/test/deactivate"), 409, "last_owner")
    with pytest.raises(BulatError) as caught:
        deactivate_user(session, Actor("system", "test"), "test")
    assert (caught.value.code, caught.value.http_status) == ("last_owner", 409)
    assert client.get("/api/v1/auth/me").status_code == 200


def test_each_user_action_is_journaled_without_secrets(client, session, anon_client):
    assert client.post("/api/v1/users", json=_payload()).status_code == 201
    user = session.scalar(select(User).where(User.login == "demo.staff"))
    hashes = [user.password_hash]
    assert client.put("/api/v1/users/demo.staff/password", json={"password": NEW_PASSWORD}).status_code == 200
    hashes.append(user.password_hash)
    _login(anon_client, password="wrong-password")
    assert client.post("/api/v1/users/demo.staff/unlock").status_code == 200
    assert client.post("/api/v1/users/demo.staff/deactivate").status_code == 200
    entries = session.scalars(select(JournalEntry).where(JournalEntry.entity_id == str(user.id))).all()
    assert {entry.action for entry in entries if entry.actor == "human:test"} == ACTIONS_NAMES
    dump = json.dumps([[entry.before, entry.after, entry.reason, entry.source_doc] for entry in entries])
    assert all(secret not in dump for secret in [PASSWORD, NEW_PASSWORD, *hashes])
    assert "scrypt$" not in dump


def test_user_actions_are_owner_only_and_not_journal_only():
    for name in ACTIONS_NAMES:
        spec = ACTIONS[name]
        assert spec.roles == OWNER and spec.agent is False
        assert name not in JOURNAL_ONLY


def test_assignable_users(session, client, client_as, agent_client):
    from bulat.services.users import add_user
    from factories import SYS, make_section, make_user

    tech = client_as("technologist", login="a-tech")
    twin = add_user(session, SYS, login="z-office", display_name="a-tech", role=UserRole.STAFF)
    staff = make_user(session, "b-staff", "staff")
    make_user(session, "c-deactivated", "owner")
    master = client_as("master", login="d-master", section=make_section(session))
    assert client.post("/api/v1/users/c-deactivated/deactivate").status_code == 200
    tech_id = session.scalar(select(User.id).where(User.login == "a-tech"))
    owner_id = session.scalar(select(User.id).where(User.login == "test"))
    expected = [
        *({"id": str(uid), "display_name": "a-tech"} for uid in sorted((tech_id, twin.id))),
        {"id": str(staff.id), "display_name": "b-staff"},
        {"id": str(owner_id), "display_name": "test"},
    ]
    route = "/api/v1/users/assignable"
    assert tech.get(route).json() == client.get(route).json() == expected
    assert master.get(route).status_code == agent_client().get(route).status_code == 403
