import pytest
from datetime import timedelta, datetime, timezone
from sqlalchemy import select

from bulat.domain import TokenKind
from bulat.security import new_token, token_hash
from bulat.journal import parse_actor
from bulat.journal import Actor
from bulat.db.models import ApiToken, WorkerCredential
from bulat.services.users import resolve_token, WORKER_TOKEN_TTL

from factories import make_worker, make_section, make_shop, make_worker_token, make_tablet_token

def test_new_token_prefixes():
    assert new_token(TokenKind.WORKER).startswith("bulat_w_")
    assert new_token(TokenKind.TABLET).startswith("bulat_t_")
    assert len(new_token(TokenKind.WORKER)) == 8 + 43
    assert len(new_token(TokenKind.TABLET)) == 8 + 43

def test_worker_token_resolves_until_archived(session):
    shop = make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, "salary", 1000)
    
    raw = make_worker_token(session, worker)
    now = datetime.now(timezone.utc)
    
    token = resolve_token(session, raw, now=now)
    assert token is not None
    assert token.kind == TokenKind.WORKER
    assert token.worker_id == worker.id
    
    from bulat.journal import acting, Actor
    with acting(session, Actor('system', 'test'), action='test'):
        worker.archived_at = now
        session.flush()
    
    assert resolve_token(session, raw, now=now) is None

def test_worker_token_expiry(session):
    shop = make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, "salary", 1000)
    
    raw = make_worker_token(session, worker)
    now = datetime.now(timezone.utc)
    
    token = resolve_token(session, raw, now=now)
    assert token is not None
    assert token.expires_at is not None
    
    # Approx check for 180 days
    assert abs((token.expires_at - token.created_at).total_seconds() - WORKER_TOKEN_TTL.total_seconds()) < 5
    
    # Resolve at expiry
    assert resolve_token(session, raw, now=token.expires_at) is None

def test_tablet_token_resolves(session):
    shop = make_shop(session)
    section = make_section(session)
    
    raw = make_tablet_token(session, section, "Планшет участка 1")
    now = datetime.now(timezone.utc)
    
    token = resolve_token(session, raw, now=now)
    assert token is not None
    assert token.kind == TokenKind.TABLET
    assert token.section_id == section.id
    assert token.label == "Планшет участка 1"
    
    from bulat.journal import acting, Actor
    with acting(session, Actor('system', 'test'), action='test'):
        token.revoked_at = now
        session.flush()
    
    assert resolve_token(session, raw, now=now) is None

def test_parse_actor_device_kinds():
    assert parse_actor("worker:T-7") == Actor("worker", "T-7")
    assert parse_actor("tablet:x").kind == "tablet"
    with pytest.raises(ValueError):
        parse_actor("robot:x")

def test_logout_device_tokens_journal(client, session):
    from factories import make_agent_token
    shop = make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, "salary", 1000)
    
    w_raw = make_worker_token(session, worker)
    t_raw = make_tablet_token(session, section)
    session.commit()
    a_raw = make_agent_token(session, "test")
    session.commit()
    
    # Agent should fail
    resp = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {a_raw}"})
    assert resp.status_code == 403
    assert resp.json() == {"error": "humans_only"}
    
    # Worker logout
    resp = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {w_raw}"})
    assert resp.status_code == 204
    
    from bulat.db.models import JournalEntry
    w_entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.logout").order_by(JournalEntry.id.desc())).first()
    assert w_entry.actor == f"worker:{worker.personnel_no}"
    
    # Tablet logout
    resp = client.post("/api/v1/auth/logout", headers={"Authorization": f"Bearer {t_raw}"})
    assert resp.status_code == 204
    
    token = session.scalars(select(ApiToken).where(ApiToken.token_hash == token_hash(t_raw))).one()
    t_entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "auth.logout").order_by(JournalEntry.id.desc())).first()
    assert t_entry.actor == f"tablet:{token.id}"

def test_device_tokens_403_on_cockpit(client, session):
    shop = make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, "salary", 1000)
    
    w_raw = make_worker_token(session, worker)
    t_raw = make_tablet_token(session, section)
    session.commit()
    
    endpoints = [
        ("GET", "/api/v1/orders"),
        ("GET", "/api/v1/workers"),
        ("GET", "/api/v1/auth/me"),
        ("POST", "/api/v1/orders", {}),
        ("POST", "/api/v1/time-entries", {})
    ]
    
    for token in [w_raw, t_raw]:
        headers = {"Authorization": f"Bearer {token}"}
        for ep in endpoints:
            method = ep[0]
            path = ep[1]
            kwargs = {"headers": headers}
            if method == "POST":
                kwargs["json"] = ep[2]
            
            resp = client.request(method, path, **kwargs)
            assert resp.status_code == 403
            assert resp.json() == {"error": "role_forbidden"}

def test_credentials_redacted_in_journal(session):
    from bulat.journal import acting
    
    shop = make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, "salary", 1000)
    
    with acting(session, Actor("system", "test"), action="test"):
        cred = WorkerCredential(
            worker_id=worker.id,
            badge_hash="ab" * 32,
            badge_issued_at=datetime.now(timezone.utc),
            pin_hash="test",
            pin_set_at=datetime.now(timezone.utc)
        )
        session.add(cred)
        session.flush()
    
    from bulat.db.models import JournalEntry
    entry = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    
    after = entry.after
    assert after["badge_hash"] == "<redacted>"
    assert after["pin_hash"] == "<redacted>"
    assert after["pin_failures"] == 0
