"""Сквозной поток отметок рабочего, планшета и мастера (§7.8 п. 3)."""

from datetime import date, datetime, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import select

from bulat.api.deps import now
from bulat.db.models import ApiToken, JournalEntry, TimeEntry
from bulat.domain import EntryStatus, PayScheme, UserRole
from bulat.journal import Actor
from bulat.security import token_hash
from bulat.services.settings import add_piece_rate
from factories import (
    SYS,
    make_coefficients,
    make_human_token,
    make_order,
    make_section,
    make_shop,
    make_tablet_token,
    make_user,
    make_worker,
    make_worker_token,
)

NOW_DEFAULT = datetime(2026, 11, 4, 18, 0, tzinfo=timezone.utc)


def _at(client, moment=NOW_DEFAULT):
    client.app.dependency_overrides[now] = lambda: moment
    return client


def test_offline_phone_marks_arrive_once(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка", auto_approve=True)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-PH-FLOW", active=True)

    worker_client = _at(_clients(make_worker_token(session, worker)))

    id1 = uuid4()
    id2 = uuid4()
    id3 = uuid4()

    payload1 = {
        "id": str(id1),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T05:00:00Z",
        "ended_at": "2026-11-04T07:00:00Z",
    }
    payload2 = {
        "id": str(id2),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T07:00:00Z",
        "ended_at": "2026-11-04T09:00:00Z",
    }
    payload3 = {
        "id": str(id3),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T13:00:00Z",
        "ended_at": "2026-11-04T15:00:00Z",
    }

    # Первая отправка — 201 у каждой
    resp1 = worker_client.post("/api/v1/worker/time-entries", json=payload1)
    assert resp1.status_code == 201, resp1.text
    resp2 = worker_client.post("/api/v1/worker/time-entries", json=payload2)
    assert resp2.status_code == 201, resp2.text
    resp3 = worker_client.post("/api/v1/worker/time-entries", json=payload3)
    assert resp3.status_code == 201, resp3.text

    # Повтор всех трёх — 200 у каждой
    rep1 = worker_client.post("/api/v1/worker/time-entries", json=payload1)
    assert rep1.status_code == 200, rep1.text
    rep2 = worker_client.post("/api/v1/worker/time-entries", json=payload2)
    assert rep2.status_code == 200, rep2.text
    rep3 = worker_client.post("/api/v1/worker/time-entries", json=payload3)
    assert rep3.status_code == 200, rep3.text

    # В базе ровно три
    entries = session.scalars(select(TimeEntry).where(TimeEntry.worker_id == worker.id)).all()
    assert len(entries) == 3
    assert {e.id for e in entries} == {id1, id2, id3}

    # Четвёртая — с UUID первой и другим концом → (409, {"error": "time_entry_conflict"})
    payload4 = dict(payload1, ended_at="2026-11-04T07:30:00Z")
    resp4 = worker_client.post("/api/v1/worker/time-entries", json=payload4)
    assert resp4.status_code == 409
    assert resp4.json() == {"error": "time_entry_conflict"}


def test_tablet_marks_for_two_workers_arrive_once(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка", auto_approve=True)
    worker1 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    worker2 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-TAB-FLOW", active=True)

    raw_token = make_tablet_token(session, section)
    token_row = session.scalars(select(ApiToken).where(ApiToken.token_hash == token_hash(raw_token))).first()
    tablet_client = _at(_clients(raw_token))

    id1_a = uuid4()
    id1_b = uuid4()
    id2_a = uuid4()
    id2_b = uuid4()

    payload_w1_a = {
        "id": str(id1_a),
        "worker_id": str(worker1.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T05:00:00Z",
        "ended_at": "2026-11-04T07:00:00Z",
    }
    payload_w1_b = {
        "id": str(id1_b),
        "worker_id": str(worker1.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T07:00:00Z",
        "ended_at": "2026-11-04T09:00:00Z",
    }
    payload_w2_a = {
        "id": str(id2_a),
        "worker_id": str(worker2.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T05:00:00Z",
        "ended_at": "2026-11-04T07:00:00Z",
    }
    payload_w2_b = {
        "id": str(id2_b),
        "worker_id": str(worker2.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T07:00:00Z",
        "ended_at": "2026-11-04T09:00:00Z",
    }

    # Повторы вперемешку
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w1_a).status_code == 201
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w2_a).status_code == 201
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w1_a).status_code == 200
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w2_a).status_code == 200
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w1_b).status_code == 201
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w1_a).status_code == 200
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w2_b).status_code == 201
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w2_b).status_code == 200
    assert tablet_client.post("/api/v1/worker/time-entries", json=payload_w1_b).status_code == 200

    # По одной отметке на UUID
    all_uids = [id1_a, id1_b, id2_a, id2_b]
    for uid in all_uids:
        entries = session.scalars(select(TimeEntry).where(TimeEntry.id == uid)).all()
        assert len(entries) == 1

    # Автор журнала — tablet:<id>
    all_uid_strs = [str(uid) for uid in all_uids]
    j_entries = session.scalars(
        select(JournalEntry).where(
            JournalEntry.action == "time_entry.submit",
            JournalEntry.entity_id.in_(all_uid_strs),
        )
    ).all()
    assert len(j_entries) == len(all_uids)
    for j in j_entries:
        assert j.actor == f"tablet:{token_row.id}"


def test_master_marks_whole_brigade(client, _clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка", auto_approve=False)
    worker_m = make_worker(session, section, PayScheme.HOURLY, D("400"))
    worker_1 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    worker_2 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    worker_3 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    worker_4 = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-BRIGADE-FLOW", active=True)

    master_user = make_user(
        session, "master-b-flow", UserRole.MASTER, section_id=section.id, worker_id=worker_m.id
    )
    master_client = _at(_clients(make_human_token(session, master_user)))
    owner_client = _at(client)

    # Мастер (привязан к работнику) подаёт часы за четырёх работников и за себя с source = "master" на участке без автоутверждения
    entry_m_id = uuid4()
    brigade = [
        (worker_1, uuid4()),
        (worker_2, uuid4()),
        (worker_3, uuid4()),
        (worker_4, uuid4()),
        (worker_m, entry_m_id),
    ]
    for w, entry_id in brigade:
        resp = master_client.post(
            "/api/v1/time-entries",
            json={
                "id": str(entry_id),
                "worker_id": str(w.id),
                "order_id": str(order.id),
                "section_id": str(section.id),
                "source": "master",
                "work_date": "2026-11-04",
                "hours": "8",
            },
        )
        assert resp.status_code == 201, resp.text
        assert resp.json()["status"] == "pending"

    # approve_day мастера → {"approved": 4, "skipped_own": 1}
    resp_approve = master_client.post(
        "/api/v1/time-entries/approve",
        json={"section_id": str(section.id), "work_date": "2026-11-04"},
    )
    assert resp_approve.status_code == 200, resp_approve.text
    assert resp_approve.json() == {"approved": 4, "skipped_own": 1}

    # затем approve_day владельца → своя отметка мастера утверждена
    resp_owner_approve = owner_client.post(
        "/api/v1/time-entries/approve",
        json={"section_id": str(section.id), "work_date": "2026-11-04"},
    )
    assert resp_owner_approve.status_code == 200, resp_owner_approve.text
    assert resp_owner_approve.json() == {"approved": 1, "skipped_own": 0}

    entry_m = session.get(TimeEntry, entry_m_id)
    assert entry_m.status == EntryStatus.APPROVED


def test_flow_summary_after_approval(client, _clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Заготовка", auto_approve=False)
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 1, 1), unit="т", rate=D("1200"))
    worker = make_worker(session, section, PayScheme.PIECE, D("1200"), valid_from=date(2026, 1, 1))
    order = make_order(session, number="T-SUMM-FLOW", active=True)

    worker_client = _at(_clients(make_worker_token(session, worker)))
    owner_client = _at(client)

    # Рабочий подаёт интервал (часы) и сдельную выработку (тонны)
    id_interval = uuid4()
    id_piece = uuid4()

    resp_interval = worker_client.post(
        "/api/v1/worker/time-entries",
        json={
            "id": str(id_interval),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "started_at": "2026-11-04T05:00:00Z",
            "ended_at": "2026-11-04T09:00:00Z",
        },
    )
    assert resp_interval.status_code == 201, resp_interval.text

    resp_piece = worker_client.post(
        "/api/v1/worker/time-entries",
        json={
            "id": str(id_piece),
            "order_id": str(order.id),
            "section_id": str(section.id),
            "work_date": "2026-11-04",
            "quantity": "2.0",
        },
    )
    assert resp_piece.status_code == 201, resp_piece.text

    # До утверждения — в pending
    before = worker_client.get("/api/v1/worker/summary?on=2026-11-04").json()
    assert before["day"]["hours"] == "0.00"
    assert before["day"]["hours_pending"] == "4.00"
    assert before["day"]["piece_pay"] == "0.00"
    assert before["day"]["piece_pay_pending"] == "2400.00"

    # Утверждение дня
    resp_app = owner_client.post(
        "/api/v1/time-entries/approve",
        json={"section_id": str(section.id), "work_date": "2026-11-04"},
    )
    assert resp_app.status_code == 200, resp_app.text
    assert resp_app.json() == {"approved": 2, "skipped_own": 0}

    # Итог рабочего после утверждения: часы и сдельная — в hours и piece_pay, hours_pending == "0.00"
    resp = worker_client.get("/api/v1/worker/summary?on=2026-11-04")
    assert resp.status_code == 200, resp.text
    summary = resp.json()
    assert summary["day"]["hours"] == "4.00"
    assert summary["day"]["hours_pending"] == "0.00"
    assert summary["day"]["piece_pay"] == "2400.00"
    assert summary["day"]["piece_pay_pending"] == "0.00"
