from datetime import date, datetime, time, timezone
from decimal import Decimal as D
from uuid import uuid4

import pytest
from sqlalchemy import select

from bulat.api.deps import now
from bulat.db.models import ApiToken, JournalEntry, OrderSection, PieceRate, TimeEntry, WorkerCredential
from bulat.domain import EntrySource, EntryStatus, OrderStatus, PayScheme, TokenKind, UserRole
from bulat.journal import Actor, acting
from bulat.services.orders import OrderSectionInput, replace_order_sections, set_order_status
from bulat.services.settings import add_pay_rate, add_piece_rate
from bulat.services.time_entries import StaffScope, TimeEntryInput, submit_time_entry
from bulat.services.worker_auth import issue_badge, set_pin
from factories import (
    make_coefficients,
    make_order,
    make_section,
    make_shop,
    make_tablet_token,
    make_worker,
    make_worker_token,
)

SYS = Actor("system", "test")
NOW_DEFAULT = datetime(2026, 11, 4, 18, 0, tzinfo=timezone.utc)


def _collect_keys(data):
    keys = set()
    if isinstance(data, dict):
        for k, v in data.items():
            keys.add(k)
            keys.update(_collect_keys(v))
    elif isinstance(data, list):
        for item in data:
            keys.update(_collect_keys(item))
    return keys


def test_phone_submit_own_and_replay(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-PH-1", active=True)

    worker_client = _clients(make_worker_token(session, worker))
    worker_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    entry_id = uuid4()
    payload = {
        "id": str(entry_id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T08:00:00Z",
        "ended_at": "2026-11-04T10:00:00Z",
    }
    resp = worker_client.post("/api/v1/worker/time-entries", json=payload)
    assert resp.status_code == 201, resp.text
    data = resp.json()
    assert data["worker_id"] == str(worker.id)
    assert data["source"] == "phone"

    j_entry = session.scalars(
        select(JournalEntry)
        .where(JournalEntry.action == "time_entry.submit")
        .order_by(JournalEntry.id.desc())
    ).first()
    assert j_entry is not None
    assert j_entry.actor == f"worker:{worker.personnel_no}"

    resp_replay = worker_client.post("/api/v1/worker/time-entries", json=payload)
    assert resp_replay.status_code == 200, resp_replay.text

    other_id = uuid4()
    other_payload = {
        "id": str(other_id),
        "worker_id": str(worker.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T13:00:00Z",
        "ended_at": "2026-11-04T14:00:00Z",
    }
    resp_other = worker_client.post("/api/v1/worker/time-entries", json=other_payload)
    assert resp_other.status_code == 201, resp_other.text

    other_worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    foreign_payload = {
        "id": str(uuid4()),
        "worker_id": str(other_worker.id),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T14:00:00Z",
        "ended_at": "2026-11-04T15:00:00Z",
    }
    resp_foreign = worker_client.post("/api/v1/worker/time-entries", json=foreign_payload)
    assert resp_foreign.status_code == 403
    assert resp_foreign.json() == {"error": "role_forbidden"}


def test_tablet_submit_rules(_clients, session):
    make_shop(session)
    make_coefficients(session)
    sb_section = make_section(session, name="Сборка")
    rez_section = make_section(session, name="Резка", position=2)
    worker = make_worker(session, sb_section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-TAB-1", active=True)

    raw_token = make_tablet_token(session, sb_section)
    token_row = session.scalars(select(ApiToken).where(ApiToken.section_id == sb_section.id)).first()
    tablet_client = _clients(raw_token)
    tablet_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    no_worker = {
        "id": str(uuid4()),
        "order_id": str(order.id),
        "section_id": str(sb_section.id),
        "started_at": "2026-11-04T08:00:00Z",
        "ended_at": "2026-11-04T10:00:00Z",
    }
    resp_no_worker = tablet_client.post("/api/v1/worker/time-entries", json=no_worker)
    assert resp_no_worker.status_code == 422
    assert resp_no_worker.json() == {"error": "missing_worker"}

    wrong_section = {
        "id": str(uuid4()),
        "worker_id": str(worker.id),
        "order_id": str(order.id),
        "section_id": str(rez_section.id),
        "started_at": "2026-11-04T08:00:00Z",
        "ended_at": "2026-11-04T10:00:00Z",
    }
    resp_wrong_sec = tablet_client.post("/api/v1/worker/time-entries", json=wrong_section)
    assert resp_wrong_sec.status_code == 403
    assert resp_wrong_sec.json() == {"error": "section_forbidden"}

    valid_payload = {
        "id": str(uuid4()),
        "worker_id": str(worker.id),
        "order_id": str(order.id),
        "section_id": str(sb_section.id),
        "started_at": "2026-11-04T08:00:00Z",
        "ended_at": "2026-11-04T10:00:00Z",
    }
    resp_valid = tablet_client.post("/api/v1/worker/time-entries", json=valid_payload)
    assert resp_valid.status_code == 201, resp_valid.text
    assert resp_valid.json()["source"] == "tablet"

    j_entry = session.scalars(
        select(JournalEntry)
        .where(JournalEntry.action == "time_entry.submit")
        .order_by(JournalEntry.id.desc())
    ).first()
    assert j_entry is not None
    assert j_entry.actor == f"tablet:{token_row.id}"


def test_device_submit_keeps_core_rules(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-CORE-1", active=True)

    worker_client = _clients(make_worker_token(session, worker))
    worker_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    first_payload = {
        "id": str(uuid4()),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T05:00:00Z",
        "ended_at": "2026-11-04T07:00:00Z",
    }
    assert worker_client.post("/api/v1/worker/time-entries", json=first_payload).status_code == 201

    overlap_payload = {
        "id": str(uuid4()),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T06:30:00Z",
        "ended_at": "2026-11-04T08:00:00Z",
    }
    resp_overlap = worker_client.post("/api/v1/worker/time-entries", json=overlap_payload)
    assert resp_overlap.status_code == 409
    assert resp_overlap.json()["error"] == "time_entry_overlap"

    future_payload = {
        "id": str(uuid4()),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T18:00:00Z",
        "ended_at": "2026-11-04T19:00:00Z",
    }
    resp_future = worker_client.post("/api/v1/worker/time-entries", json=future_payload)
    assert resp_future.status_code == 422
    assert resp_future.json()["error"] == "entry_in_future"

    lunch_payload = {
        "id": str(uuid4()),
        "order_id": str(order.id),
        "section_id": str(section.id),
        "started_at": "2026-11-04T11:00:00+03:00",
        "ended_at": "2026-11-04T15:00:00+03:00",
    }
    resp_lunch = worker_client.post("/api/v1/worker/time-entries", json=lunch_payload)
    assert resp_lunch.status_code == 201, resp_lunch.text
    assert resp_lunch.json()["hours"] == "3.00"


def test_worker_orders_active_only_and_status(_clients, session):
    make_shop(session)
    section1 = make_section(session, name="Заготовка", position=1)
    section2 = make_section(session, name="Сборка", position=2)
    worker = make_worker(session, section1, PayScheme.HOURLY, D("400"))

    order_draft = make_order(session, number="T-ORD-DRAFT")
    order_active = make_order(session, number="T-ORD-ACTIVE", active=True)
    order_closed = make_order(session, number="T-ORD-CLOSED", active=True)

    replace_order_sections(
        session,
        SYS,
        order_closed.id,
        [
            OrderSectionInput(section1.id, 1, D("10"), D("400"), D("5"), "т", None, None),
            OrderSectionInput(section2.id, 2, D("20"), D("450"), D("10"), "т", None, None),
        ],
    )
    # Complete section 1
    with acting(session, SYS, action="test"):
        session.scalars(
            select(OrderSection).where(OrderSection.order_id == order_closed.id, OrderSection.section_id == section1.id)
        ).first().completed_at = datetime(2026, 11, 3, 10, 0, tzinfo=timezone.utc)
        session.flush()

    set_order_status(session, SYS, order_closed.id, OrderStatus.CLOSED)

    worker_client = _clients(make_worker_token(session, worker))

    resp_list = worker_client.get("/api/v1/worker/orders")
    assert resp_list.status_code == 200
    orders_list = resp_list.json()
    numbers = [o["number"] for o in orders_list]
    assert "T-ORD-ACTIVE" in numbers
    assert "T-ORD-DRAFT" not in numbers
    assert "T-ORD-CLOSED" not in numbers

    resp_closed = worker_client.get(f"/api/v1/worker/orders/{order_closed.id}")
    assert resp_closed.status_code == 200
    closed_data = resp_closed.json()
    assert closed_data["status"] == "closed"
    assert len(closed_data["sections"]) == 2
    assert closed_data["sections"][0]["position"] == 1
    assert closed_data["sections"][1]["position"] == 2
    assert closed_data["sections"][0]["completed"] is True
    assert closed_data["sections"][1]["completed"] is False
    assert isinstance(closed_data["sections"][0]["completed"], bool)


def test_worker_routes_no_shop_money(_clients, session):
    make_shop(session)
    section = make_section(session, name="Сборка")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, number="T-MONEY-1", active=True)

    worker_token = make_worker_token(session, worker)
    tablet_token = make_tablet_token(session, section)

    worker_client = _clients(worker_token)
    tablet_client = _clients(tablet_token)
    worker_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT
    tablet_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    resp_me = worker_client.get("/api/v1/worker/me").json()
    resp_orders = worker_client.get("/api/v1/worker/orders").json()
    resp_order = worker_client.get(f"/api/v1/worker/orders/{order.id}").json()
    resp_roster = tablet_client.get("/api/v1/worker/tablet/roster").json()

    forbidden = {
        "price_net", "vat_rate", "planned_rate", "norm_hours", "rate",
        "amount", "margin", "profit", "estimate", "fact", "forecast", "pin_hash"
    }

    all_keys = (
        _collect_keys(resp_me)
        | _collect_keys(resp_orders)
        | _collect_keys(resp_order)
        | _collect_keys(resp_roster)
    )
    assert not (all_keys & forbidden), (all_keys & forbidden)


def test_summary_hours_and_piece_pay(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка")
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 1, 1), unit="т", rate=D("1200"))
    worker = make_worker(session, section, PayScheme.PIECE, D("1200"), valid_from=date(2026, 1, 1))
    order = make_order(session, number="T-SUMM-1", active=True)

    # Approved entries for today (Nov 4): 1.5 t and 4 h interval
    entry1, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            work_date=date(2026, 11, 4),
            quantity=D("1.5"),
        ),
    )

    entry2, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            started_at=datetime(2026, 11, 4, 5, 0, tzinfo=timezone.utc),
            ended_at=datetime(2026, 11, 4, 9, 0, tzinfo=timezone.utc),
        ),
    )

    # Pending entries for today: 0.5 t and 2 h interval
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            work_date=date(2026, 11, 4),
            quantity=D("0.5"),
        ),
    )
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            started_at=datetime(2026, 11, 4, 13, 0, tzinfo=timezone.utc),
            ended_at=datetime(2026, 11, 4, 15, 0, tzinfo=timezone.utc),
        ),
    )

    # Rejected entry for today: 3 t
    entry_rej, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            work_date=date(2026, 11, 4),
            quantity=D("3.0"),
        ),
    )

    # Approved entry on Nov 2 (earlier in the month)
    entry_nov2, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            work_date=date(2026, 11, 2),
            quantity=D("1.0"),
        ),
    )
    with acting(session, SYS, action="test"):
        entry1.status = EntryStatus.APPROVED
        entry2.status = EntryStatus.APPROVED
        entry_rej.status = EntryStatus.REJECTED
        entry_nov2.status = EntryStatus.APPROVED
        session.flush()

    worker_client = _clients(make_worker_token(session, worker))
    worker_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    resp = worker_client.get(f"/api/v1/worker/summary?on=2026-11-04")
    assert resp.status_code == 200, resp.text
    summary = resp.json()

    assert summary["day"] == {
        "hours": "4.00",
        "hours_pending": "2.00",
        "piece_pay": "1800.00",
        "piece_pay_pending": "600.00",
    }
    # Month includes Nov 2 entry (1.0 t = 1200.00) + Nov 4 (1.5 t = 1800.00) = 3000.00
    assert summary["month"]["piece_pay"] == "3000.00"
    assert summary["month"]["hours"] == "4.00"
    assert summary["month"]["hours_pending"] == "2.00"
    assert summary["month"]["piece_pay_pending"] == "600.00"

    rej_entries = [e for e in summary["entries"] if e["status"] == "rejected"]
    assert len(rej_entries) == 1
    assert rej_entries[0]["quantity"] == "3.000"


def test_summary_tablet_no_pay(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    other_worker = make_worker(session, section, PayScheme.HOURLY, D("400"))

    tablet_client = _clients(make_tablet_token(session, section))
    worker_client = _clients(make_worker_token(session, worker))
    tablet_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT
    worker_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    resp_tab = tablet_client.get(f"/api/v1/worker/summary?worker_id={worker.id}&on=2026-11-04")
    assert resp_tab.status_code == 200, resp_tab.text
    data = resp_tab.json()
    assert data["day"]["piece_pay"] is None
    assert data["day"]["piece_pay_pending"] is None
    assert data["month"]["piece_pay"] is None
    assert data["month"]["piece_pay_pending"] is None

    resp_forbid = worker_client.get(f"/api/v1/worker/summary?worker_id={other_worker.id}&on=2026-11-04")
    assert resp_forbid.status_code == 403
    assert resp_forbid.json() == {"error": "role_forbidden"}


def test_summary_humans_forbidden(client):
    resp = client.get("/api/v1/worker/summary")
    assert resp.status_code == 403
    assert resp.json() == {"error": "role_forbidden"}


def test_roster_shape_and_order(_clients, session):
    make_shop(session)
    sec_a = make_section(session, name="Сборка", position=1)
    sec_b = make_section(session, name="Резка", position=2)

    w1 = make_worker(session, sec_a, PayScheme.HOURLY, D("400"))
    w2 = make_worker(session, sec_b, PayScheme.HOURLY, D("400"))
    w3 = make_worker(session, sec_a, PayScheme.HOURLY, D("400"))
    w_archived = make_worker(session, sec_a, PayScheme.HOURLY, D("400"))

    with acting(session, SYS, action="test"):
        w1.personnel_no = "P-10"
        w2.personnel_no = "P-05"
        w3.personnel_no = "P-02"
        w_archived.personnel_no = "P-01"
        w_archived.archived_at = datetime.now(timezone.utc)
        session.flush()

    set_pin(session, SYS, scope=StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None), worker_id=w1.id, pin="1234", now=datetime.now(timezone.utc))

    _, cred = issue_badge(session, SYS, scope=StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None), worker_id=w1.id, now=datetime.now(timezone.utc))
    saved_badge_hash = cred.badge_hash

    tablet_client = _clients(make_tablet_token(session, sec_a))
    resp = tablet_client.get("/api/v1/worker/tablet/roster")
    assert resp.status_code == 200, resp.text
    roster = resp.json()

    # Archived w_archived must not be in roster
    pnos = [item["personnel_no"] for item in roster]
    assert "P-01" not in pnos

    # Sec A workers first (P-02, P-10), then Sec B (P-05)
    assert pnos == ["P-02", "P-10", "P-05"]

    item_w1 = next(item for item in roster if item["personnel_no"] == "P-10")
    assert item_w1["badge_hash"] == saved_badge_hash
    assert item_w1["has_pin"] is True
    assert isinstance(item_w1["has_pin"], bool)

    item_w3 = next(item for item in roster if item["personnel_no"] == "P-02")
    assert item_w3["badge_hash"] is None
    assert item_w3["has_pin"] is False


def test_worker_me_kinds(_clients, client_as, session):
    make_shop(session)
    section = make_section(session, name="Сборка", planned_rate=D("450"))
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    raw_tablet = make_tablet_token(session, section, label="Планшет-1")

    worker_client = _clients(make_worker_token(session, worker))
    tablet_client = _clients(raw_tablet)
    master_client = client_as(UserRole.MASTER, login="master-1", section=section)

    mock_moment = datetime(2026, 11, 3, 21, 30, tzinfo=timezone.utc)
    for c in (worker_client, tablet_client, master_client):
        c.app.dependency_overrides[now] = lambda: mock_moment

    w_me = worker_client.get("/api/v1/worker/me").json()
    assert w_me["kind"] == "worker"
    assert w_me["today"] == "2026-11-04"
    assert w_me["worker"]["scheme"] == "hourly"
    assert w_me["tablet"] is None

    t_me = tablet_client.get("/api/v1/worker/me").json()
    assert t_me["kind"] == "tablet"
    assert t_me["today"] == "2026-11-04"
    assert t_me["tablet"]["label"] == "Планшет-1"
    assert t_me["worker"] is None

    m_me = master_client.get("/api/v1/worker/me").json()
    assert m_me["kind"] == "human"
    assert m_me["today"] == "2026-11-04"
    assert m_me["worker"] is None
    assert m_me["tablet"] is None

    for sec in w_me["sections"]:
        assert "planned_rate" not in sec


def test_pin_response_has_summary_with_pay(_clients, session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, name="Сборка")
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 1, 1), unit="т", rate=D("1200"))
    worker = make_worker(session, section, PayScheme.PIECE, D("1200"), valid_from=date(2026, 1, 1))
    set_pin(session, SYS, scope=StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None), worker_id=worker.id, pin="1234", now=datetime.now(timezone.utc))
    order = make_order(session, number="T-PIN-SUMM", active=True)

    entry, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            section.id,
            EntrySource.PHONE,
            work_date=date(2026, 11, 4),
            quantity=D("1.5"),
        ),
    )
    with acting(session, SYS, action="test"):
        entry.status = EntryStatus.APPROVED
        session.flush()

    tablet_client = _clients(make_tablet_token(session, section))
    tablet_client.app.dependency_overrides[now] = lambda: NOW_DEFAULT

    resp = tablet_client.post(
        "/api/v1/worker/tablet/pin",
        json={"personnel_no": worker.personnel_no, "pin": "1234"},
    )
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert "summary" in data
    assert data["summary"]["day"]["piece_pay"] == "1800.00"
    assert data["worker"]["scheme"] == "piece"
