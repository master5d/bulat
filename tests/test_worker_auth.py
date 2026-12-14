"""Бейдж, ПИН, планшеты и вход рабочего (W2, W3): секреты только хэшами, счётчик неудач ПИН переживает отказ."""

import hashlib
import json
import logging
import secrets
import threading
import time as clock
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select

from bulat.api.deps import now
from bulat.api.serialize import json_value
from bulat.db.models import ApiToken, JournalEntry, WorkerCredential
from bulat.db.session import BulatSession
from bulat.domain import PayScheme, UserRole
from bulat.journal import acting
from bulat.security import DUMMY_HASH, token_hash
from bulat.services import worker_auth
from bulat.services.time_entries import StaffScope
from factories import SYS, make_section, make_tablet_token, make_worker, make_worker_token


PIN = "4826"


def _body(response):
    return response.status_code, response.json()


def _at(client, moment):
    client.app.dependency_overrides[now] = lambda: moment
    return client


def _t():
    # Сейчас без микросекунд: человеческий токен фабрики живёт 12 ч от настоящего времени.
    return datetime.now(timezone.utc).replace(microsecond=0)


def _worker(session, section=None):
    return make_worker(session, section or make_section(session), PayScheme.HOURLY, D("400"))


def _credential(session, worker):
    session.expire_all()
    return session.get(WorkerCredential, worker.id)


def _issue(client, worker):
    response = client.post(f"/api/v1/workers/{worker.id}/badge")
    assert response.status_code == 201, response.text
    return response.json()["badge"]


def _journal_json(session) -> str:
    session.expire_all()
    rows = session.scalars(select(JournalEntry)).all()
    return json.dumps([[row.before, row.after] for row in rows], ensure_ascii=False)


def test_badge_issue_once_and_sign_in(client, anon_client, session, caplog):
    caplog.set_level(logging.DEBUG)
    t = _t()
    worker = _worker(session)
    response = _at(client, t).post(f"/api/v1/workers/{worker.id}/badge")
    assert response.status_code == 201, response.text
    body = response.json()
    badge = body["badge"]
    assert len(badge) == 43
    assert body["worker_id"] == str(worker.id)
    assert datetime.fromisoformat(body["issued_at"]) == t
    assert _credential(session, worker).badge_hash == hashlib.sha256(badge.encode()).hexdigest()

    signed = _at(anon_client, t).post("/api/v1/worker/sign-in", json={"badge": badge})
    assert signed.status_code == 201, signed.text
    data = signed.json()
    assert data["token"].startswith("bulat_w_")
    assert datetime.fromisoformat(data["expires_at"]) == t + timedelta(days=180)
    assert data["worker"] == {"id": str(worker.id), "full_name": worker.full_name,
                              "personnel_no": worker.personnel_no, "section_id": str(worker.section_id)}
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "worker.sign_in")).one()
    assert entry.actor == f"worker:{worker.personnel_no}"
    assert badge not in _journal_json(session)
    assert badge not in caplog.text


def test_badge_reissue_revokes_worker_tokens(client, anon_client, session):
    worker = _worker(session)
    old = _issue(client, worker)
    token_a = anon_client.post("/api/v1/worker/sign-in", json={"badge": old}).json()["token"]
    new = _issue(client, worker)
    assert new != old
    session.expire_all()
    row = session.scalars(select(ApiToken).where(ApiToken.token_hash == token_hash(token_a))).one()
    assert row.revoked_at is not None
    assert _body(anon_client.post("/api/v1/worker/sign-in", json={"badge": old})) == (403, {"error": "badge_rejected"})
    assert anon_client.post("/api/v1/worker/sign-in", json={"badge": new}).status_code == 201


def test_sign_in_unknown_or_archived_badge_403(client, anon_client, session):
    rejected = (403, {"error": "badge_rejected"})
    unknown = secrets.token_urlsafe(32)
    assert len(unknown) == 43
    assert _body(anon_client.post("/api/v1/worker/sign-in", json={"badge": unknown})) == rejected
    worker = _worker(session)
    badge = _issue(client, worker)
    with acting(session, SYS, action="test"):
        worker.archived_at = datetime.now(timezone.utc)
        session.flush()
    assert _body(anon_client.post("/api/v1/worker/sign-in", json={"badge": badge})) == rejected


def test_pin_format_422(client, session):
    worker = _worker(session)
    for pin in ("123", "1234567", "12a4", ""):
        response = client.put(f"/api/v1/workers/{worker.id}/pin", json={"pin": pin})
        assert _body(response) == (422, {"error": "invalid_pin"}), pin
    assert _credential(session, worker) is None


def test_pin_check_ok_and_rejected(client, _clients, session, monkeypatch):
    section = make_section(session)
    worker = _worker(session, section)
    without_pin = _worker(session, section)
    assert client.put(f"/api/v1/workers/{worker.id}/pin", json={"pin": PIN}).status_code == 200
    tablet = _clients(make_tablet_token(session, section))
    ok = tablet.post("/api/v1/worker/tablet/pin", json={"personnel_no": worker.personnel_no, "pin": PIN})
    assert ok.status_code == 200, ok.text
    assert ok.json()["worker"]["id"] == str(worker.id)

    real = worker_auth.verify_password
    calls: list[str] = []

    def spy(pin, stored):
        calls.append(stored)
        return real(pin, stored)

    monkeypatch.setattr(worker_auth, "verify_password", spy)
    stored = _credential(session, worker).pin_hash
    cases = [
        ({"personnel_no": worker.personnel_no, "pin": "0000"}, stored),
        ({"personnel_no": "NO-SUCH-1", "pin": PIN}, DUMMY_HASH),
        ({"personnel_no": without_pin.personnel_no, "pin": PIN}, DUMMY_HASH),
    ]
    bodies = []
    for payload, expected in cases:
        calls.clear()
        response = tablet.post("/api/v1/worker/tablet/pin", json=payload)
        assert _body(response) == (403, {"error": "pin_rejected"}), payload
        assert calls == [expected], payload
        bodies.append(response.content)
    assert bodies[0] == bodies[1] == bodies[2]


def test_pin_lockout_after_five_failures(client, _clients, session):
    t = _t()
    section = make_section(session)
    worker = _worker(session, section)
    assert client.put(f"/api/v1/workers/{worker.id}/pin", json={"pin": PIN}).status_code == 200
    tablet = _at(_clients(make_tablet_token(session, section)), t)
    wrong = {"personnel_no": worker.personnel_no, "pin": "1111"}
    right = {"personnel_no": worker.personnel_no, "pin": PIN}
    for _ in range(4):
        assert _body(tablet.post("/api/v1/worker/tablet/pin", json=wrong)) == (403, {"error": "pin_rejected"})
    assert _credential(session, worker).pin_failures == 4
    locked = (429, {"error": "pin_locked", "detail": {"until": json_value(t + timedelta(minutes=15))}})
    assert _body(tablet.post("/api/v1/worker/tablet/pin", json=wrong)) == locked
    credential = _credential(session, worker)
    assert credential.pin_failures == 0
    assert credential.pin_locked_until == t + timedelta(minutes=15)
    assert _body(tablet.post("/api/v1/worker/tablet/pin", json=right)) == locked
    _at(tablet, t + timedelta(minutes=15, seconds=1))
    response = tablet.post("/api/v1/worker/tablet/pin", json=right)
    assert response.status_code == 200, response.text
    assert _credential(session, worker).pin_failures == 0


def _fresh_database(pg_server, name):
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def test_pin_failures_concurrent_two_sessions(pg_server):
    # Финальное ревью I1: две неверные попытки одновременно не теряют друг друга, иначе параллельный перебор обходит блок W2.
    database_url = _fresh_database(pg_server, "bulat_pin_race")
    engine_a, engine_b = create_engine(database_url), create_engine(database_url)
    t = _t()
    try:
        with BulatSession(bind=engine_a) as s:
            section = make_section(s)
            worker = _worker(s, section)
            worker_id, personnel_no = worker.id, worker.personnel_no
            owner = StaffScope(UserRole.OWNER, None, None)
            worker_auth.set_pin(s, SYS, scope=owner, worker_id=worker_id, pin=PIN, now=t)
            _, tablet = worker_auth.enroll_tablet(s, SYS, scope=owner, section_id=section.id, label="Планшет", now=t)
            tablet_id = tablet.id
            s.commit()

        a_done, release = threading.Event(), threading.Event()
        outcome = {}

        def run_a():
            with BulatSession(bind=engine_a) as s:
                try:
                    outcome["a"] = worker_auth.check_pin(
                        s, s.get(ApiToken, tablet_id), personnel_no=personnel_no, pin="1111", now=t)
                    a_done.set()
                    release.wait(timeout=10)
                    s.commit()
                except Exception as error:  # noqa: BLE001 — поток передаёт ошибку проверке
                    outcome["a"] = error
                    a_done.set()

        def run_b():
            with BulatSession(bind=engine_b) as s:
                try:
                    outcome["b"] = worker_auth.check_pin(
                        s, s.get(ApiToken, tablet_id), personnel_no=personnel_no, pin="2222", now=t)
                    s.commit()
                except Exception as error:  # noqa: BLE001
                    outcome["b"] = error

        thread_a = threading.Thread(target=run_a)
        thread_a.start()
        assert a_done.wait(timeout=10)
        thread_b = threading.Thread(target=run_b)
        thread_b.start()
        # B упирается в блокировку строки, пока A держит транзакцию; без блокировки он прочёл бы 0 и записал 1.
        clock.sleep(0.5)
        release.set()
        thread_a.join(timeout=10)
        thread_b.join(timeout=10)
        assert not thread_a.is_alive() and not thread_b.is_alive()
        assert outcome == {"a": worker_auth.PinCheck(None, None), "b": worker_auth.PinCheck(None, None)}
        with BulatSession(bind=engine_a) as s:
            assert s.get(WorkerCredential, worker_id).pin_failures == 2
    finally:
        engine_a.dispose()
        engine_b.dispose()


def test_pin_check_only_for_tablets(client, _clients, session):
    worker = _worker(session)
    payload = {"personnel_no": worker.personnel_no, "pin": PIN}
    forbidden = (403, {"error": "role_forbidden"})
    worker_client = _clients(make_worker_token(session, worker))
    assert _body(worker_client.post("/api/v1/worker/tablet/pin", json=payload)) == forbidden
    assert _body(client.post("/api/v1/worker/tablet/pin", json=payload)) == forbidden


def test_master_badge_pin_only_own_section(client_as, session):
    own, other = make_section(session, "Уч-А"), make_section(session, "Уч-Б", position=2)
    stranger, mine = _worker(session, other), _worker(session, own)
    master = client_as(UserRole.MASTER, login="master-a", section=own)
    forbidden = (403, {"error": "section_forbidden"})
    assert _body(master.post(f"/api/v1/workers/{stranger.id}/badge")) == forbidden
    assert _body(master.put(f"/api/v1/workers/{stranger.id}/pin", json={"pin": PIN})) == forbidden
    assert master.post(f"/api/v1/workers/{mine.id}/badge").status_code == 201
    response = master.put(f"/api/v1/workers/{mine.id}/pin", json={"pin": PIN})
    assert response.status_code == 200, response.text
    assert response.json()["worker_id"] == str(mine.id)
    assert response.json()["pin_set_at"]


def test_tablet_enroll_and_revoke(client, client_as, _clients, session):
    own, other = make_section(session, "Уч-А"), make_section(session, "Уч-Б", position=2)
    master = client_as(UserRole.MASTER, login="master-a", section=own)
    response = master.post("/api/v1/tablets", json={"section_id": str(own.id), "label": "  Планшет у стенда  "})
    assert response.status_code == 201, response.text
    body = response.json()
    assert body["token"].startswith("bulat_t_")
    tablet = body["tablet"]
    assert set(tablet) == {"id", "label", "section_id", "created_at", "expires_at", "revoked_at"}
    assert tablet["label"] == "Планшет у стенда"
    assert tablet["section_id"] == str(own.id)
    assert tablet["revoked_at"] is None
    assert _body(master.post("/api/v1/tablets", json={"section_id": str(other.id), "label": "Чужой"})) == (
        403, {"error": "section_forbidden"})
    assert _body(master.post("/api/v1/tablets", json={"section_id": str(own.id), "label": "  "})) == (
        422, {"error": "invalid_label"})
    assert client.post("/api/v1/tablets", json={"section_id": str(other.id), "label": "Планшет Б"}).status_code == 201
    listed = master.get("/api/v1/tablets")
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [tablet["id"]]
    assert len(client.get("/api/v1/tablets").json()) == 2

    revoked = master.post(f"/api/v1/tablets/{tablet['id']}/revoke")
    assert revoked.status_code == 200, revoked.text
    assert revoked.json()["revoked_at"] is not None
    device = _clients(body["token"])
    response = device.post("/api/v1/worker/tablet/pin", json={"personnel_no": "NO-SUCH-1", "pin": PIN})
    assert response.status_code == 401


def test_workers_list_has_credential_flags(client, session):
    worker = _worker(session)

    def flags():
        row = next(row for row in client.get("/api/v1/workers").json() if row["id"] == str(worker.id))
        return row["has_badge"], row["has_pin"]

    assert flags() == (False, False)
    _issue(client, worker)
    assert client.put(f"/api/v1/workers/{worker.id}/pin", json={"pin": PIN}).status_code == 200
    assert flags() == (True, True)


def test_staff_cannot_issue_credentials(client_as, session):
    section = make_section(session)
    worker = _worker(session, section)
    staff = client_as(UserRole.STAFF, login="staff-1")
    forbidden = (403, {"error": "role_forbidden"})
    assert _body(staff.post(f"/api/v1/workers/{worker.id}/badge")) == forbidden
    assert _body(staff.put(f"/api/v1/workers/{worker.id}/pin", json={"pin": PIN})) == forbidden
    assert _body(staff.post("/api/v1/tablets", json={"section_id": str(section.id), "label": "Планшет"})) == forbidden


def test_pin_hash_redacted_and_pin_not_in_journal(client, session):
    worker = _worker(session)
    assert _at(client, _t()).put(f"/api/v1/workers/{worker.id}/pin", json={"pin": PIN}).status_code == 200
    session.expire_all()
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == "worker.pin.set")).one()
    assert entry.actor == "human:test"
    assert entry.after["pin_hash"] == "<redacted>"
    assert PIN not in json.dumps([entry.before, entry.after])
    assert f'"{PIN}"' not in _journal_json(session)
