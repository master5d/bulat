from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select

from bulat.db.models import JournalEntry, TimeEntry, User, WorkTask
from bulat.demo import seed_demo
from bulat.domain import EntrySource, EntryStatus, OrderStatus, PayScheme, TaskStatus, UserRole
from bulat.services.orders import set_order_status
from bulat.services.reports import order_economics_on
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from factories import (
    SYS, make_coefficients, make_order, make_section, make_shop, make_tablet_token,
    make_task, make_worker, make_worker_token,
)


DAY = date(2026, 11, 12)
START = datetime(2026, 11, 12, 8, tzinfo=timezone.utc)
END = START + timedelta(hours=3)
FLOOR = "/api/v1/worker"
TASKS = "/api/v1/tasks"
ENTRIES = "/api/v1/time-entries"


@pytest.fixture
def floor(session, _clients):
    def setup(*, auto_approve=False, scheme=PayScheme.HOURLY, with_order=False):
        make_shop(session)
        make_coefficients(session)
        section = make_section(session, auto_approve=auto_approve)
        worker = make_worker(session, section, scheme, Decimal("400"))
        order = make_order(session, active=True) if with_order else None
        task = make_task(session, worker, section, order=order, task_date=DAY)
        phone = _clients(make_worker_token(session, worker))
        return section, worker, task, phone
    return setup


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def error(response, status, code):
    assert ok(response, status)["error"] == code


def action(device, task, action_name, **body):
    return device.post(f"{FLOOR}/tasks/{task.id}/{action_name}", json=body)


def start(device, task, *, at=START, **body):
    return action(device, task, "start", at=at.isoformat(), **body)


def submit(device, task, entry_id, *, end=END, **body):
    return action(device, task, "submit", ended_at=end.isoformat(), entry_id=str(entry_id), **body)


def list_tasks(device, *, day=DAY, **params):
    return ok(device.get(f"{FLOOR}/tasks", params={"date": day.isoformat(), **params}))


@pytest.mark.parametrize("auto", [False, True])
def test_phone_start_submit_creates_entry_with_break_deducted(floor, session, auto):
    _, _, task, phone = floor(auto_approve=auto, with_order=True)
    assert ok(start(phone, task), 201)["status"] == "started"
    entry_id = uuid4()
    submitted = ok(submit(phone, task, entry_id), 201)
    assert submitted["status"] == "submitted" and submitted["hours"] == "2.00"
    entry = session.get(TimeEntry, entry_id)
    assert (entry.task_id, entry.order_id, entry.section_id, entry.hours, entry.source, entry.status) == (
        task.id, task.order_id, task.section_id, Decimal("2.00"), EntrySource.PHONE,
        EntryStatus.APPROVED if auto else EntryStatus.PENDING,
    )


@pytest.mark.parametrize("status", [TaskStatus.ISSUED, TaskStatus.RETURNED])
@pytest.mark.parametrize("closed", [False, True])
def test_start_requires_active_order(floor, session, status, closed):
    section, worker, _, phone = floor()
    order = make_order(session, active=closed)
    task = make_task(session, worker, section, order=order, task_date=DAY, status=status)
    if closed:
        set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    error(start(phone, task), 422 if closed else 409, "order_closed" if closed else "order_not_active")
    assert task.status == status and task.started_at is None


def test_review_1_previous_started_task_and_duration_limit(floor, session):
    _, _, task, phone = floor()
    ok(start(phone, task), 201)
    assert [row["id"] for row in list_tasks(phone, day=DAY + timedelta(days=1))] == [str(task.id)]
    entry_id = uuid4()
    error(submit(phone, task, entry_id, end=START + timedelta(hours=26)), 422, "too_many_hours")
    assert task.status == TaskStatus.STARTED and session.get(TimeEntry, entry_id) is None
    ok(submit(phone, task, entry_id, end=START + timedelta(hours=14)), 201)
    assert session.get(TimeEntry, entry_id).work_date == DAY


def test_review_2_offline_replay_and_one_started(floor, session):
    section, worker, task, phone = floor()
    second = make_task(session, worker, section, task_date=DAY, position=2)
    session.commit()
    started = ok(start(phone, task), 201)
    assert ok(start(phone, task, at=START.astimezone(timezone(timedelta(hours=3))))) == started
    for target in (task, second):
        response = start(phone, target, at=START + timedelta(minutes=1))
        assert ok(response, 409) == {"error": "task_already_started", "detail": {"task_id": str(task.id)}}
    entry_id = uuid4()
    submitted = ok(submit(phone, task, entry_id), 201)
    assert ok(submit(phone, task, entry_id)) == submitted
    error(submit(phone, task, uuid4()), 409, "task_transition_invalid")
    error(submit(phone, task, entry_id, end=END + timedelta(minutes=1)), 409, "task_transition_invalid")
    assert [e.id for e in session.scalars(select(TimeEntry).where(TimeEntry.task_id == task.id))] == [entry_id]
    journal = list(session.scalars(select(JournalEntry.action).where(JournalEntry.entity_id == str(task.id))))
    assert journal.count("task.start") == journal.count("task.submit") == 1


def test_review_3_orderless_approval_rejection_and_salary(floor, client, session):
    section, worker, task, phone = floor(scheme=PayScheme.SALARY)
    order = make_order(session, active=True)
    second = make_task(session, worker, section, task_date=DAY, position=2)
    session.commit()
    ok(start(phone, task), 201)
    entry_id = uuid4()
    ok(submit(phone, task, entry_id), 201)
    row, = ok(phone.get(f"{FLOOR}/summary", params={"on": str(DAY)}))["entries"]
    assert (row["order_id"], row["hours"]) == (None, "2.00")
    day_args = {"section_id": str(section.id), "work_date": str(DAY)}
    master_rows = ok(client.get(ENTRIES, params=day_args))
    assert master_rows[0]["order_id"] is None and master_rows[0]["task_id"] == str(task.id)
    ok(start(phone, second, at=END), 201)
    rejected_id = uuid4()
    ok(submit(phone, second, rejected_id, end=END + timedelta(hours=1)), 201)
    ok(client.post(f"{ENTRIES}/{rejected_id}/reject", json={"reason": "Демо"}))
    assert session.get(WorkTask, second.id).status == TaskStatus.SUBMITTED
    assert ok(client.post(f"{ENTRIES}/approve", json=day_args))["approved"] == 1
    assert session.get(TimeEntry, entry_id).status == EntryStatus.APPROVED
    assert order_economics_on(session, order.id, DAY).fact_total is None
    # Переводим общее время выше нормы месяца, чтобы часы без заказа изменили долю оклада заказа.
    for offset in range(1, 9):
        day = DAY + timedelta(days=offset)
        extra = make_task(session, worker, section, task_date=day)
        submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, None, section.id, EntrySource.MASTER,
                                                       work_date=day, hours=Decimal(24), task_id=extra.id))
    ordered = submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.MASTER,
                                                            work_date=DAY, hours=Decimal(8)))[0]
    session.commit()
    assert ok(client.post(f"{ENTRIES}/approve", json=day_args))["approved"] == 1
    for offset in range(1, 9):
        ok(client.post(f"{ENTRIES}/approve", json={**day_args, "work_date": str(DAY + timedelta(days=offset))}))
    assert ordered.status == EntryStatus.APPROVED
    assert order_economics_on(session, order.id, DAY + timedelta(days=8)).sections[0].fact.wages == (
        Decimal(400) * Decimal(8) / Decimal(202)
    )


def test_demo_seed_still_works(session):
    assert seed_demo(session, today=DAY).orders == 8


def test_review_4_overlap_across_devices(floor, _clients, session):
    section, worker, task, phone = floor(with_order=True)
    tablet = _clients(make_tablet_token(session, section))
    ok(start(tablet, task, worker_id=str(worker.id)), 201)
    timer_id = uuid4()
    ok(phone.post(f"{FLOOR}/time-entries", json={
        "id": str(timer_id), "order_id": str(task.order_id), "section_id": str(section.id),
        "started_at": START.isoformat(), "ended_at": END.isoformat(),
    }), 201)
    entry_id = uuid4()
    assert ok(submit(tablet, task, entry_id, worker_id=str(worker.id)), 409) == {
        "error": "time_entry_overlap", "detail": {"entry_id": str(timer_id)},
    }
    assert task.status == TaskStatus.STARTED and session.get(TimeEntry, entry_id) is None


def test_review_5_role_boundaries(floor, _clients, client_as, session):
    section, worker, task, phone = floor()
    other = make_section(session, "Гибка")
    colleague = make_worker(session, other, PayScheme.HOURLY, Decimal(400))
    foreign_section = make_task(session, worker, other, task_date=DAY, status=TaskStatus.SUBMITTED, position=2)
    foreign_worker = make_task(session, colleague, section, task_date=DAY)
    draft = make_task(session, worker, section, task_date=DAY, status=TaskStatus.DRAFT)
    own_to_accept = make_task(session, worker, section, task_date=DAY, status=TaskStatus.SUBMITTED, position=3)
    tablet = _clients(make_tablet_token(session, section))
    master = client_as(UserRole.MASTER, login="master-floor", section=section, worker=worker)
    assert [t["id"] for t in list_tasks(phone)] == [str(task.id), str(foreign_section.id), str(own_to_accept.id)]
    assert [t["id"] for t in list_tasks(tablet, worker_id=str(worker.id))] == [str(task.id), str(own_to_accept.id)]
    error(start(phone, foreign_worker), 403, "role_forbidden")
    error(start(tablet, foreign_section, worker_id=str(worker.id)), 403, "section_forbidden")
    error(start(phone, draft), 409, "task_transition_invalid")
    assert str(foreign_section.id) not in {t["id"] for t in ok(master.get(TASKS, params={"date": str(DAY)}))["tasks"]}
    for verb, data in (("accept", {}), ("return", {"note": "Доработать"})):
        error(master.post(f"{TASKS}/{foreign_section.id}/{verb}", json=data), 403, "section_forbidden")
        error(master.post(f"{TASKS}/{own_to_accept.id}/{verb}", json=data), 403, "task_own_acceptance")
    ok(start(tablet, task, worker_id=str(worker.id)), 201)


def test_block_validation_and_closes_only_started(floor, client, session):
    section, worker, task, phone = floor()
    second = make_task(session, worker, section, task_date=DAY)
    session.commit()
    reasons = {r["code"]: r["id"] for r in ok(phone.get(f"{FLOOR}/block-reasons"))}
    args = {"reason_id": reasons["other"], "at": END.isoformat()}
    for note in (None, "  "):
        error(action(phone, task, "block", **args, note=note), 422, "block_note_required")
    disabled = reasons["drawing_error"]
    ok(client.patch(f"/api/v1/block-reasons/{disabled}", json={"active": False}))
    assert disabled not in {r["id"] for r in ok(phone.get(f"{FLOOR}/block-reasons"))}
    assert action(phone, task, "block", **{**args, "reason_id": disabled}).status_code == 422
    blocked = ok(action(phone, task, "block", **args, note="Демо-причина"), 201)
    assert blocked["status"] == "blocked" and blocked["hours"] == "0.00"
    assert ok(action(phone, task, "block", **args, note="Демо-причина")) == blocked
    ok(start(phone, second), 201)
    error(action(phone, second, "block", **args, note="Демо-причина"), 422, "task_end_required")
    entry_id = uuid4()
    args = {**args, "reason_id": reasons["no_parts"], "entry_id": str(entry_id)}
    blocked = ok(action(phone, second, "block", **args), 201)
    assert blocked["status"] == "blocked" and blocked["hours"] == "2.00"
    assert ok(action(phone, second, "block", **args)) == blocked
    assert session.get(TimeEntry, entry_id).task_id == second.id
    assert session.scalar(select(TimeEntry).where(TimeEntry.task_id == task.id)) is None


def test_return_and_accept_separate_from_time_approval(floor, client, session):
    _, _, task, phone = floor()
    first, second = uuid4(), uuid4()
    ok(start(phone, task), 201)
    ok(submit(phone, task, first), 201)
    assert client.post(f"{TASKS}/{task.id}/return", json={"note": ""}).status_code == 422
    ok(client.post(f"{TASKS}/{task.id}/return", json={"note": "Доработать кромку"}))
    returned, = list_tasks(phone)
    assert (returned["status"], returned["return_note"]) == ("returned", "Доработать кромку")
    assert session.get(TimeEntry, first).status == EntryStatus.PENDING
    ok(start(phone, task, at=END), 201)
    ok(submit(phone, task, second, end=END + timedelta(hours=1)), 201)
    accepted = ok(client.post(f"{TASKS}/{task.id}/accept"))
    user_id = session.scalar(select(User.id).where(User.login == "test"))
    assert (accepted["status"], accepted["accepted_by"], accepted["hours"]) == ("accepted", str(user_id), "3.00")
    assert accepted["accepted_at"]
    assert all(session.get(TimeEntry, key).status == EntryStatus.APPROVED for key in (first, second))


@pytest.mark.parametrize("quantity", [None, "2.125"])
def test_zero_paid_hours_submits_without_entry(floor, session, quantity):
    _, _, task, phone = floor(scheme=PayScheme.PIECE)
    at = START + timedelta(hours=1)  # 12:00 в цехе; весь интервал — в неоплачиваемом перерыве.
    ok(start(phone, task, at=at), 201)
    entry_id = uuid4()
    result = ok(submit(phone, task, entry_id, end=at + timedelta(minutes=30), quantity=quantity), 201)
    assert result["status"] == "submitted" and result["hours"] == "0.00"
    assert ok(submit(phone, task, entry_id, end=at + timedelta(minutes=30), quantity=quantity)) == result
    assert session.get(TimeEntry, entry_id) is None


def test_piece_quantity(floor, session):
    _, _, task, phone = floor(scheme=PayScheme.PIECE)
    ok(start(phone, task), 201)
    entry_id = uuid4()
    ok(submit(phone, task, entry_id, quantity="2.125"), 201)
    assert session.get(TimeEntry, entry_id).quantity == Decimal("2.125")


def test_start_future(floor):
    _, _, task, phone = floor()
    error(start(phone, task, at=datetime.now(timezone.utc) + timedelta(hours=1)), 422, "entry_in_future")


@pytest.mark.parametrize("role", [UserRole.STAFF, UserRole.TECHNOLOGIST])
def test_accept_by_office_role_leaves_entries_pending(floor, client_as, session, role):
    # Офис принимает работу, но часы утверждает только тот, у кого есть право time_entry.approve.
    _, _, task, phone = floor()
    entry_id = uuid4()
    ok(start(phone, task), 201)
    ok(submit(phone, task, entry_id), 201)
    office = client_as(role, login=f"office-{role.value}")
    assert ok(office.post(f"{TASKS}/{task.id}/accept"))["status"] == "accepted"
    entry = session.get(TimeEntry, entry_id)
    session.refresh(entry)
    assert (entry.status, entry.approved_at) == (EntryStatus.PENDING, None)


def test_negative_quantity_rejected_inside_break(floor, session):
    _, _, task, phone = floor(scheme=PayScheme.PIECE)
    at = START + timedelta(hours=1)
    ok(start(phone, task, at=at), 201)
    error(submit(phone, task, uuid4(), end=at + timedelta(minutes=30), quantity="-1"), 422, "negative_amount")
    session.refresh(task)
    assert task.status == TaskStatus.STARTED


def test_tablet_section_check_runs_after_worker_lock(floor, _clients, session):
    # Планшет не берёт строку задания до блокировки рабочего: иначе взаимный захват с подачей отметки.
    from sqlalchemy import event
    from sqlalchemy.engine import Engine

    section, worker, task, _ = floor()
    tablet = _clients(make_tablet_token(session, section))
    session.commit()
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        text = " ".join(statement.split()).lower()
        if "pg_advisory_xact_lock" in text and "hashtext" not in text:
            seen.append("worker")
        elif "from work_tasks" in text and "for update" in text:
            seen.append("task")

    event.listen(Engine, "before_cursor_execute", record)
    try:
        ok(start(tablet, task, worker_id=str(worker.id)), 201)
    finally:
        event.remove(Engine, "before_cursor_execute", record)
    assert seen and seen[0] == "worker" and "task" in seen


def test_submit_replay_with_other_quantity_is_a_conflict(floor, session):
    _, _, task, phone = floor(scheme=PayScheme.PIECE)
    entry_id = uuid4()
    ok(start(phone, task), 201)
    first = ok(submit(phone, task, entry_id, quantity="2"), 201)
    assert ok(submit(phone, task, entry_id, quantity="2")) == first
    assert submit(phone, task, entry_id, quantity="3").status_code == 409
