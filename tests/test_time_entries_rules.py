import threading
import time as clock
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select

from bulat.api.deps import now as now_dep
from bulat.db.models import TimeEntry
from bulat.db.session import BulatSession
from bulat.domain import EntrySource, EntryStatus, PayScheme, UserRole
from bulat.errors import SectionForbidden, TimeEntryOverlap
from bulat.journal import Actor
from bulat.services.settings import add_piece_rate
from bulat.services.time_entries import StaffScope, TimeEntryInput, approve_day, submit_time_entry
from factories import SYS, make_coefficients, make_order, make_section, make_user, make_worker


DEFAULT_NOW = datetime(2026, 11, 4, 18, 0, tzinfo=timezone.utc)


def _at(client, moment=DEFAULT_NOW):
    client.app.dependency_overrides[now_dep] = lambda: moment
    return client


def _fresh_database(pg_server, name):
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def _setup(session, *, auto_approve=False):
    make_coefficients(session)
    section = make_section(session, auto_approve=auto_approve)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    session.commit()
    return section, worker, order


def test_overlap_same_worker_409(client, session):
    _at(client)
    section, worker, order = _setup(session)
    first_id = uuid4()
    first_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(first_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T08:00:00Z",
            "ended_at": "2026-11-04T12:00:00Z",
        },
    )
    assert first_resp.status_code == 201

    second_id = uuid4()
    second_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(second_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T11:00:00Z",
            "ended_at": "2026-11-04T13:00:00Z",
        },
    )
    assert (second_resp.status_code, second_resp.json()) == (
        409,
        {"error": "time_entry_overlap", "detail": {"entry_id": str(first_id)}},
    )
    assert len(session.scalars(select(TimeEntry)).all()) == 1


def test_touching_intervals_ok(client, session):
    _at(client)
    section, worker, order = _setup(session)
    first_id = uuid4()
    first_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(first_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T08:00:00Z",
            "ended_at": "2026-11-04T12:00:00Z",
        },
    )
    assert first_resp.status_code == 201

    second_id = uuid4()
    second_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(second_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T12:00:00Z",
            "ended_at": "2026-11-04T13:00:00Z",
        },
    )
    assert second_resp.status_code == 201
    assert len(session.scalars(select(TimeEntry)).all()) == 2


def test_overlap_ignores_rejected_and_other_workers(client, session):
    _at(client)
    section, worker, order = _setup(session)
    other_worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    first_id = uuid4()
    first_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(first_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T08:00:00Z",
            "ended_at": "2026-11-04T12:00:00Z",
        },
    )
    assert first_resp.status_code == 201

    rej_resp = client.post(f"/api/v1/time-entries/{first_id}/reject", json={"reason": "ошибка"})
    assert rej_resp.status_code == 200

    second_id = uuid4()
    second_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(second_id),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T11:00:00Z",
            "ended_at": "2026-11-04T13:00:00Z",
        },
    )
    assert second_resp.status_code == 201

    third_id = uuid4()
    third_resp = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(third_id),
            "worker_id": str(other_worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T11:00:00Z",
            "ended_at": "2026-11-04T13:00:00Z",
        },
    )
    assert third_resp.status_code == 201


def test_replay_same_id_not_overlap(client, session):
    _at(client)
    section, worker, order = _setup(session)
    entry_id = uuid4()
    payload = {
        "id": str(entry_id),
        "worker_id": str(worker.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "source": "phone",
        "started_at": "2026-11-04T08:00:00Z",
        "ended_at": "2026-11-04T12:00:00Z",
    }
    first_resp = client.post("/api/v1/time-entries", json=payload)
    assert first_resp.status_code == 201
    second_resp = client.post("/api/v1/time-entries", json=payload)
    assert second_resp.status_code == 200
    assert len(session.scalars(select(TimeEntry)).all()) == 1


def test_entry_in_future_422(client, session):
    _at(client, datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc))
    section, worker, order = _setup(session)
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 1, 1), unit="шт", rate=D("10"))
    session.commit()

    # ended_at 10:06Z -> (422, {"error": "entry_in_future", "detail": {"now": "2026-11-04T10:00:00+00:00"}})
    resp_late = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(uuid4()),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T08:00:00Z",
            "ended_at": "2026-11-04T10:06:00Z",
        },
    )
    assert (resp_late.status_code, resp_late.json()) == (
        422,
        {"error": "entry_in_future", "detail": {"now": "2026-11-04T10:00:00+00:00"}},
    )

    # ended_at 10:04Z -> 201
    resp_ok = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(uuid4()),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "started_at": "2026-11-04T08:00:00Z",
            "ended_at": "2026-11-04T10:04:00Z",
        },
    )
    assert resp_ok.status_code == 201

    # отметка количества с work_date 2026-11-05 -> 422
    resp_future_qty = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(uuid4()),
            "worker_id": str(worker.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "phone",
            "work_date": "2026-11-05",
            "quantity": "2",
        },
    )
    assert resp_future_qty.status_code == 422
    assert resp_future_qty.json() == {
        "error": "entry_in_future",
        "detail": {"now": "2026-11-04T10:00:00+00:00"},
    }


def test_master_own_entry_pending_on_auto_approve(client, client_as, session):
    _at(client)
    section, worker_w, order = _setup(session, auto_approve=True)
    worker_v = make_worker(session, section, PayScheme.HOURLY, D("400"))
    session.commit()
    master_client = _at(client_as(UserRole.MASTER, login="master-w", section=section, worker=worker_w))

    # 1. своя отметка мастера -> pending
    id1 = uuid4()
    resp1 = master_client.post(
        "/api/v1/time-entries",
        json={
            "id": str(id1),
            "worker_id": str(worker_w.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "master",
            "work_date": "2026-11-04",
            "hours": "8",
        },
    )
    assert resp1.status_code == 201
    assert resp1.json()["status"] == "pending"

    # 2. его отметка за V -> approved
    id2 = uuid4()
    resp2 = master_client.post(
        "/api/v1/time-entries",
        json={
            "id": str(id2),
            "worker_id": str(worker_v.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "master",
            "work_date": "2026-11-04",
            "hours": "8",
        },
    )
    assert resp2.status_code == 201
    assert resp2.json()["status"] == "approved"

    # 3. отметка владельца за W -> pending
    id3 = uuid4()
    resp3 = client.post(
        "/api/v1/time-entries",
        json={
            "id": str(id3),
            "worker_id": str(worker_w.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "tablet",
            "work_date": "2026-11-03",
            "hours": "8",
        },
    )
    assert resp3.status_code == 201
    assert resp3.json()["status"] == "pending"

    # 4. submit_time_entry(..., scope=None) за W -> pending
    id4 = uuid4()
    entry4, created4 = submit_time_entry(
        session,
        Actor("system", "test"),
        TimeEntryInput(
            id=id4,
            worker_id=worker_w.id,
            order_id=order.id,
            section_id=section.id,
            source=EntrySource.TABLET,
            work_date=date(2026, 11, 2),
            hours=D("8"),
        ),
        scope=None,
    )
    assert created4 is True
    assert entry4.status == EntryStatus.PENDING


def test_owner_approves_master_own(client, client_as, session):
    _at(client)
    section, worker_w, order = _setup(session, auto_approve=True)
    master_client = _at(client_as(UserRole.MASTER, login="master-w", section=section, worker=worker_w))

    entry_id = uuid4()
    resp = master_client.post(
        "/api/v1/time-entries",
        json={
            "id": str(entry_id),
            "worker_id": str(worker_w.id),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "source": "master",
            "work_date": "2026-11-04",
            "hours": "8",
        },
    )
    assert resp.status_code == 201
    assert resp.json()["status"] == "pending"

    app_resp = client.post(
        "/api/v1/time-entries/approve",
        json={"section_id": str(section.id), "work_date": "2026-11-04"},
    )
    assert app_resp.status_code == 200
    assert app_resp.json() == {"approved": 1, "skipped_own": 0}

    entry = session.get(TimeEntry, entry_id)
    assert entry.status == EntryStatus.APPROVED
    assert entry.approved_by is None


def test_master_scope_on_time_entries_routes(client_as, session):
    section_a, worker_a, order = _setup(session)
    section_b = make_section(session, name="Участок Б")
    worker_b = make_worker(session, section_b, PayScheme.HOURLY, D("400"))
    session.commit()

    master_a = _at(client_as(UserRole.MASTER, login="master-a", section=section_a, worker=worker_a))
    staff = _at(client_as(UserRole.STAFF, login="staff-user"))

    # POST на свой участок -> 201
    entry_id = uuid4()
    post_own = master_a.post(
        "/api/v1/time-entries",
        json={
            "id": str(entry_id),
            "worker_id": str(worker_a.id),
            "order_id": str(order.id),
            "section_id": str(section_a.id),
            "source": "master",
            "work_date": "2026-11-04",
            "hours": "8",
        },
    )
    assert post_own.status_code == 201

    # POST на чужой участок -> (403, {"error": "section_forbidden"}), отметки нет
    foreign_id = uuid4()
    post_foreign = master_a.post(
        "/api/v1/time-entries",
        json={
            "id": str(foreign_id),
            "worker_id": str(worker_b.id),
            "order_id": str(order.id),
            "section_id": str(section_b.id),
            "source": "master",
            "work_date": "2026-11-04",
            "hours": "8",
        },
    )
    assert (post_foreign.status_code, post_foreign.json()) == (403, {"error": "section_forbidden"})
    assert session.get(TimeEntry, foreign_id) is None

    # GET свой участок -> 200 и строки дня
    get_own = master_a.get(f"/api/v1/time-entries?section_id={section_a.id}&work_date=2026-11-04")
    assert get_own.status_code == 200
    rows = get_own.json()
    assert len(rows) == 1
    assert rows[0]["id"] == str(entry_id)

    # GET чужой участок -> section_forbidden
    get_foreign = master_a.get(f"/api/v1/time-entries?section_id={section_b.id}&work_date=2026-11-04")
    assert (get_foreign.status_code, get_foreign.json()) == (403, {"error": "section_forbidden"})

    # GET staff -> role_forbidden
    get_staff = staff.get(f"/api/v1/time-entries?section_id={section_a.id}&work_date=2026-11-04")
    assert (get_staff.status_code, get_staff.json()) == (403, {"error": "role_forbidden"})


def test_overlap_concurrent_two_sessions(pg_server):
    database_url = _fresh_database(pg_server, "bulat_overlap")
    engine_a, engine_b = create_engine(database_url), create_engine(database_url)
    try:
        with BulatSession(bind=engine_a) as s:
            section, worker, order = _setup(s)
            worker_id = worker.id
            order_id = order.id
            section_id = section.id
            s.commit()

        a_inserted = threading.Event()
        release = threading.Event()
        outcome = {}

        id_a = uuid4()
        id_b = uuid4()

        def run_a():
            with BulatSession(bind=engine_a) as s:
                try:
                    data = TimeEntryInput(
                        id=id_a,
                        worker_id=worker_id,
                        order_id=order_id,
                        section_id=section_id,
                        source=EntrySource.PHONE,
                        started_at=datetime(2026, 11, 4, 8, 0, tzinfo=timezone.utc),
                        ended_at=datetime(2026, 11, 4, 12, 0, tzinfo=timezone.utc),
                    )
                    entry, created = submit_time_entry(s, Actor("human", "test"), data)
                    outcome["a"] = created
                    a_inserted.set()
                    release.wait(timeout=10)
                    s.commit()
                except Exception as error:  # noqa: BLE001
                    outcome["a"] = error
                    a_inserted.set()

        def run_b():
            with BulatSession(bind=engine_b) as s:
                try:
                    data = TimeEntryInput(
                        id=id_b,
                        worker_id=worker_id,
                        order_id=order_id,
                        section_id=section_id,
                        source=EntrySource.PHONE,
                        started_at=datetime(2026, 11, 4, 10, 0, tzinfo=timezone.utc),
                        ended_at=datetime(2026, 11, 4, 11, 0, tzinfo=timezone.utc),
                    )
                    submit_time_entry(s, Actor("human", "test"), data)
                    s.commit()
                    outcome["b"] = "inserted"
                except Exception as error:  # noqa: BLE001
                    outcome["b"] = error

        thread_a = threading.Thread(target=run_a)
        thread_a.start()
        assert a_inserted.wait(timeout=10)

        thread_b = threading.Thread(target=run_b)
        thread_b.start()
        clock.sleep(0.5)
        release.set()

        thread_a.join(timeout=10)
        thread_b.join(timeout=10)

        assert not thread_a.is_alive() and not thread_b.is_alive()
        assert outcome["a"] is True
        assert isinstance(outcome["b"], TimeEntryOverlap)
        assert outcome["b"].detail == {"entry_id": str(id_a)}

        with BulatSession(bind=engine_a) as s:
            entries = s.scalars(select(TimeEntry)).all()
            assert len(entries) == 1
            assert entries[0].id == id_a
    finally:
        engine_a.dispose()
        engine_b.dispose()
