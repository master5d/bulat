from datetime import date, datetime, timezone
from decimal import Decimal as D
from uuid import uuid5

import pytest
from sqlalchemy import select

from bulat.autonomy.executors import EXECUTORS
from bulat.db.models import WorkTask
from bulat.domain import DecisionStatus, OrderStatus, PayScheme, TaskStatus, UserRole
from bulat.journal import Actor
from bulat.services import decisions as service
from bulat.services.orders import set_order_status
from factories import SYS, make_coefficients, make_order, make_section, make_shop, make_task, make_worker

AGENT = Actor("agent", "dispatcher")
DAY = date(2026, 11, 12)  # четверг


def _item(worker, section, order=None, text="Собрать раму", norm="2.00"):
    return {"worker_id": str(worker.id), "section_id": str(section.id), "order_id": str(order.id) if order else None,
            "text": text, "norm_hours": norm, "rationale": "остаток", "text_source": "template"}


def _propose(session, items, day=DAY):
    payload = EXECUTORS["task.plan_day"].payload.model_validate({"date": day.isoformat(), "items": items})
    decision = service.propose(session, AGENT, "task.plan_day", payload, reason="план дня",
                               source_doc=f"day_plan:{day}:abc", now=datetime.now(timezone.utc))
    session.commit()
    return decision


@pytest.fixture
def crew(session):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    session.commit()
    return section, worker, order


def test_propose_creates_pending_decision(session, crew):
    section, worker, order = crew
    decision = _propose(session, [_item(worker, section, order)])
    assert decision.status == DecisionStatus.PENDING
    assert decision.source_doc == f"day_plan:{DAY}:abc"
    assert session.scalars(select(WorkTask)).all() == []


def test_approve_creates_drafts_with_deterministic_ids(client, session, crew):
    section, worker, order = crew
    decision = _propose(session, [_item(worker, section, order), _item(worker, section, None, "Зачистка", "1.50")])
    response = client.post(f"/api/v1/decisions/{decision.id}/approve", json={})
    assert response.status_code == 200, response.text
    assert response.json()["result"] == {"created": 2, "skipped": []}
    first = session.get(WorkTask, uuid5(decision.id, "0"))
    second = session.get(WorkTask, uuid5(decision.id, "1"))
    assert first.status == TaskStatus.DRAFT and first.text == "Собрать раму"
    assert first.norm_hours == D("2.00") and first.order_id == order.id and first.task_date == DAY
    assert second.order_id is None and second.norm_hours == D("1.50")


def test_skips_stale_items(client, session, crew):
    section, worker, order = crew
    gone = make_worker(session, section, PayScheme.HOURLY, D("400"))
    closed = make_order(session, "T-2", active=True)
    weekend = make_section(session, "Окраска", workdays={0})
    off_worker = make_worker(session, weekend, PayScheme.HOURLY, D("400"))
    gone.archived_at = datetime.now(timezone.utc)
    set_order_status(session, SYS, closed.id, OrderStatus.CLOSED)
    session.commit()
    decision = _propose(session, [
        _item(gone, section), _item(worker, section, closed), _item(off_worker, weekend), _item(worker, section, order),
    ])
    result = client.post(f"/api/v1/decisions/{decision.id}/approve", json={}).json()["result"]
    assert result["created"] == 1
    assert [(x["index"], x["reason"]) for x in result["skipped"]] == [
        (0, "worker_archived"), (1, "order_closed"), (2, "section_not_working"),
    ]
    payload = EXECUTORS["task.plan_day"].payload.model_validate(decision.payload)
    session.info["bulat.decision_id"] = decision.id
    try:
        again = EXECUTORS["task.plan_day"].run(session, SYS, payload)
    finally:
        session.info.pop("bulat.decision_id")
    assert again["created"] == 0
    assert {x["reason"] for x in again["skipped"] if x["index"] == 3} == {"exists"}
    assert len(session.scalars(select(WorkTask).where(WorkTask.id == uuid5(decision.id, "3"))).all()) == 1


def test_new_proposal_expires_previous_pending_same_date(session, crew):
    section, worker, _ = crew
    first = _propose(session, [_item(worker, section)])
    other = _propose(session, [_item(worker, section)], day=date(2026, 11, 13))
    second = _propose(session, [_item(worker, section, text="Другое")])
    for row in (first, other, second):
        session.refresh(row)
    assert first.status == DecisionStatus.EXPIRED
    assert second.status == DecisionStatus.PENDING
    assert other.status == DecisionStatus.PENDING


def test_staff_cannot_approve(client_as, session, crew):
    section, worker, _ = crew
    decision = _propose(session, [_item(worker, section)])
    staff = client_as(UserRole.STAFF, login="staff1")
    assert staff.post(f"/api/v1/decisions/{decision.id}/approve", json={}).status_code == 403
    tech = client_as(UserRole.TECHNOLOGIST, login="tech1")
    assert tech.post(f"/api/v1/decisions/{decision.id}/approve", json={}).status_code == 200


def test_approve_skips_worker_over_limit_or_shift(client, session, crew):
    section, worker, order = crew
    busy = make_worker(session, section, PayScheme.HOURLY, D("400"))
    for _ in range(4):
        make_task(session, busy, section, task_date=DAY, norm_hours=D("0.5"))
    session.commit()
    decision = _propose(session, [_item(busy, section, order, norm="1.00"), _item(worker, section, order, norm="24.00")])
    result = client.post(f"/api/v1/decisions/{decision.id}/approve", json={}).json()["result"]
    assert result["created"] == 0
    assert [(x["index"], x["reason"]) for x in result["skipped"]] == [(0, "worker_busy"), (1, "worker_busy")]
