from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from bulat.db.models import TimeEntry, WorkTask
from bulat.domain import EntrySource, OrderStatus, PayScheme, TaskStatus, UserRole
from bulat.services.orders import set_order_status
from bulat.services.time_entries import TimeEntryInput, reject_entry, submit_time_entry
from factories import SYS, make_coefficients, make_order, make_section, make_shop, make_task, make_worker


DAY = date(2026, 11, 12)
START = datetime(2026, 11, 12, 8, tzinfo=timezone.utc)
TASKS = "/api/v1/tasks"
REASONS = "/api/v1/block-reasons"


@pytest.fixture
def crew(session):
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    return section, worker


def body(section, worker, **kw):
    return {"id": str(uuid4()), "section_id": str(section.id), "worker_id": str(worker.id),
            "task_date": DAY.isoformat(), "text": "Собрать раму", "norm_hours": "2.5", **kw}


def task_path(task):
    return f"{TASKS}/{task.id}"


def test_create_retry_issue_cancel(client, session, crew):
    data = body(*crew)
    session.commit()
    response = client.post(TASKS, json=data)
    assert response.status_code == 201, response.text
    task = response.json()
    assert task["status"] == "draft" and task["position"] == 1
    assert task["order_id"] is None and task["order_number"] is None
    assert task["hours"] == "0.00" and task["norm_hours"] == "2.50"
    assert task["worker_name"] == crew[1].full_name and task["section_name"] == crew[0].name
    response = client.post(TASKS, json=data)
    assert response.status_code == 200 and response.json() == task
    response = client.post(TASKS, json={**data, "text": "Другая работа"})
    assert response.status_code == 409 and response.json()["error"] == "task_conflict"
    response = client.post(TASKS, json=body(*crew))
    assert response.status_code == 201 and response.json()["position"] == 2
    response = client.post(f"{TASKS}/issue", json={"ids": [task["id"]]})
    assert response.status_code == 200, response.text
    issued, = response.json()
    assert issued["status"] == "issued" and issued["issued_at"] and issued["issued_by"]
    response = client.patch(f"{TASKS}/{task['id']}", json={"norm_hours": None, "position": 4})
    assert response.status_code == 200 and response.json()["norm_hours"] is None
    assert response.json()["position"] == 4
    response = client.post(f"{TASKS}/{task['id']}/cancel", json={})
    assert response.status_code == 200 and response.json()["status"] == "cancelled"


ALLOWED = {
    "issue": {TaskStatus.DRAFT},
    "unblock": {TaskStatus.BLOCKED},
    "cancel": set(TaskStatus) - {TaskStatus.ACCEPTED, TaskStatus.CANCELLED},
    "carry": {TaskStatus.ISSUED, TaskStatus.STARTED, TaskStatus.BLOCKED, TaskStatus.RETURNED},
    "update": {TaskStatus.DRAFT, TaskStatus.ISSUED},
}


@pytest.mark.parametrize(("action", "status"), [
    (action, status) for action, allowed in ALLOWED.items() for status in TaskStatus if status not in allowed
])
def test_invalid_transitions(client, session, crew, action, status):
    section, worker = crew
    task = make_task(session, worker, section, task_date=DAY, status=status)
    path = task_path(task)
    task_id = str(task.id)
    session.commit()
    if action == "update":
        response = client.patch(path, json={"text": "Правка"})
    elif action == "issue":
        response = client.post(f"{TASKS}/issue", json={"ids": [task_id]})
    elif action == "carry":
        response = client.post(f"{path}/carry", json={"id": str(uuid4()), "task_date": "2026-11-13"})
    else:
        response = client.post(f"{path}/{action}", json={})
    assert response.status_code == 409, response.text
    assert response.json() == {"error": "task_transition_invalid", "detail": {"status": status.value}}


def test_master_section_and_atomic_issue(client_as, session, crew):
    section, worker = crew
    other = make_section(session, "Сварка")
    foreign = make_task(session, worker, other, task_date=DAY, status=TaskStatus.DRAFT)
    make_task(session, worker, other, task_date=DAY - timedelta(days=1))
    make_task(session, worker, other, task_date=DAY, status=TaskStatus.SUBMITTED)
    master = client_as(UserRole.MASTER, login="master", section=section)
    response = master.post(TASKS, json=body(section, worker))
    assert response.status_code == 201, response.text
    own_id = response.json()["id"]
    response = master.post(TASKS, json=body(other, worker))
    assert response.status_code == 403 and response.json()["error"] == "section_forbidden"
    response = master.patch(f"{TASKS}/{own_id}", json={"section_id": str(other.id)})
    assert response.status_code == 403
    response = master.post(f"{TASKS}/issue", json={"ids": [own_id, str(foreign.id)]})
    assert response.status_code == 403
    assert session.get(WorkTask, UUID(own_id)).status == TaskStatus.DRAFT
    assert foreign.status == TaskStatus.DRAFT
    result = master.get(TASKS, params={"date": DAY.isoformat()}).json()
    assert [task["id"] for task in result["tasks"]] == [own_id]
    assert result["tails"] == result["awaiting"] == []
    assert master.get(TASKS, params={"date": DAY.isoformat(), "section_id": str(other.id)}).status_code == 403


@pytest.mark.parametrize("role", [UserRole.STAFF, UserRole.TECHNOLOGIST])
def test_office_roles(client_as, session, crew, role):
    client = client_as(role, login=role.value)
    assert client.post(TASKS, json=body(*crew)).status_code == 201


@pytest.mark.parametrize("closed", [False, True])
def test_order_must_be_active(client, session, crew, closed):
    order = make_order(session, active=closed)
    if closed:
        set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    response = client.post(TASKS, json=body(*crew, order_id=str(order.id)))
    assert response.status_code == (422 if closed else 409)
    assert response.json()["error"] == ("order_closed" if closed else "order_not_active")


@pytest.mark.parametrize("closed", [False, True])
def test_unblock_requires_active_order(client, session, crew, closed):
    section, worker = crew
    order = make_order(session, active=closed)
    task = make_task(session, worker, section, order=order, task_date=DAY, status=TaskStatus.BLOCKED)
    if closed:
        set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    session.commit()
    response = client.post(f"{task_path(task)}/unblock", json={})
    assert response.status_code == (422 if closed else 409), response.text
    assert response.json()["error"] == ("order_closed" if closed else "order_not_active")
    assert task.status == TaskStatus.BLOCKED


def test_task_patch_position_limit(client, session, crew):
    task = make_task(session, crew[1], crew[0], task_date=DAY)
    session.commit()
    path = task_path(task)
    for position in (1, 100000):
        response = client.patch(path, json={"position": position})
        assert response.status_code == 200 and response.json()["position"] == position
    for position in (0, 100001):
        response = client.patch(path, json={"position": position})
        assert response.status_code == 422, response.text
    response = client.post(TASKS, json=body(*crew))
    assert response.status_code == 201 and response.json()["position"] == 100001


def test_reason_patch_position_limit(client):
    response = client.post(REASONS, json={"code": "position_test", "name": "Демо"})
    assert response.status_code == 201, response.text
    path = f"{REASONS}/{response.json()['id']}"
    for position in (1, 100000):
        response = client.patch(path, json={"position": position})
        assert response.status_code == 200 and response.json()["position"] == position
    for position in (0, 100001):
        response = client.patch(path, json={"position": position})
        assert response.status_code == 422, response.text


def test_carry_issued(client, session, crew):
    section, worker = crew
    task = make_task(session, worker, section, task_date=DAY, norm_hours=Decimal("3.50"))
    session.commit()
    new_id = str(uuid4())
    response = client.post(f"{task_path(task)}/carry", json={"id": new_id, "task_date": "2026-11-13"})
    assert response.status_code == 201, response.text
    carried = response.json()
    assert (carried["id"], carried["status"], carried["task_date"]) == (new_id, "issued", "2026-11-13")
    assert carried["carried_from"] == str(task.id) and task.status == TaskStatus.CANCELLED
    assert carried["text"] == task.text and carried["norm_hours"] == "3.50"
    assert carried["issued_at"] and carried["issued_by"]


@pytest.mark.parametrize("action", ["carry", "cancel"])
def test_started_closes_interval(client, session, crew, action):
    section, worker = crew
    make_shop(session)
    make_coefficients(session)
    task = make_task(session, worker, section, task_date=DAY, status=TaskStatus.STARTED, started_at=START)
    path = f"{task_path(task)}/{action}"
    args = {"id": str(uuid4()), "task_date": "2026-11-13"} if action == "carry" else {}
    entry_id = uuid4()
    end = (START + timedelta(hours=26)).isoformat()  # оплачиваемых после перерывов ровно 24, но прошло более суток
    session.commit()
    for closure in ({"entry_id": str(entry_id)}, {"ended_at": START.isoformat()}):
        response = client.post(path, json={**args, **closure})
        assert response.status_code == 422 and response.json()["error"] == "task_end_required"
    response = client.post(path, json={**args, "entry_id": str(entry_id), "ended_at": end})
    assert response.status_code == 422 and response.json()["error"] == "too_many_hours"
    assert task.status == TaskStatus.STARTED and session.get(TimeEntry, entry_id) is None
    # День отметки — день начала в цехе, даже когда окончание за полночь.
    end = START + timedelta(hours=15)
    response = client.post(path, json={**args, "ended_at": end.isoformat(), "entry_id": str(entry_id)})
    assert response.status_code == (201 if action == "carry" else 200), response.text
    assert task.status == TaskStatus.CANCELLED
    entry = session.get(TimeEntry, entry_id)
    assert (entry.task_id, entry.order_id, entry.work_date, entry.started_at, entry.ended_at) == (
        task.id, None, DAY, START, end,
    )
    assert entry.hours == Decimal("14.00")
    result = client.get(TASKS, params={"date": DAY.isoformat()}).json()
    assert result["tasks"][0]["hours"] == "14.00"
    reject_entry(session, SYS, scope=None, entry_id=entry_id, reason="Демо")
    session.commit()
    result = client.get(TASKS, params={"date": DAY.isoformat()}).json()
    assert result["tasks"][0]["hours"] == "0.00"


def test_worker_lock_precedes_task_row_lock(session, crew):
    # Порядок тот же, что у отметки времени: блокировка рабочего, затем строка задания. Обратный порядок даёт
    # взаимный захват со вставкой отметки по тому же заданию.
    from bulat.services.work_tasks import cancel_task

    section, worker = crew
    make_shop(session)
    make_coefficients(session)
    task = make_task(session, worker, section, task_date=DAY, status=TaskStatus.STARTED, started_at=START)
    session.commit()
    seen = []

    def record(conn, cursor, statement, parameters, context, executemany):
        text = " ".join(statement.split()).lower()
        if "pg_advisory_xact_lock" in text and "hashtext" not in text:
            seen.append("worker")
        elif "from work_tasks" in text and "for update" in text:
            seen.append("task")

    bind = session.get_bind()
    event.listen(bind, "before_cursor_execute", record)
    try:
        cancel_task(session, SYS, task.id, START + timedelta(hours=2), uuid4())
    finally:
        event.remove(bind, "before_cursor_execute", record)
    assert seen[:2] == ["worker", "task"], seen
    assert task.status == TaskStatus.CANCELLED


def test_cancel_break_only_creates_no_entry(client, session, crew):
    section, worker = crew
    make_shop(session)
    start = START + timedelta(hours=1)  # 12:00 цеха
    task = make_task(session, worker, section, task_date=DAY, status=TaskStatus.STARTED, started_at=start)
    session.commit()
    response = client.post(f"{task_path(task)}/cancel", json={
        "entry_id": str(uuid4()), "ended_at": (start + timedelta(minutes=15)).isoformat(),
    })
    assert response.status_code == 200, response.text
    assert task.status == TaskStatus.CANCELLED
    assert session.scalar(select(TimeEntry).where(TimeEntry.task_id == task.id)) is None


def test_carry_overlap_does_not_change_either_task(client, session, crew):
    section, worker = crew
    make_shop(session)
    make_coefficients(session)
    order = make_order(session, active=True)
    task = make_task(session, worker, section, task_date=DAY, status=TaskStatus.STARTED, started_at=START)
    submit_time_entry(session, SYS, TimeEntryInput(
        uuid4(), worker.id, order.id, section.id, EntrySource.PHONE,
        started_at=START, ended_at=START + timedelta(minutes=30),
    ))
    session.commit()
    new_id = uuid4()
    response = client.post(f"{task_path(task)}/carry", json={
        "id": str(new_id), "task_date": "2026-11-13", "entry_id": str(uuid4()),
        "ended_at": (START + timedelta(hours=2)).isoformat(),
    })
    assert response.status_code == 409 and response.json()["error"] == "time_entry_overlap"
    assert task.status == TaskStatus.STARTED and session.get(WorkTask, new_id) is None


def test_reasons(client, client_as):
    body = {"code": "demo", "name": "Демо-причина", "requires_note": True}
    staff = client_as(UserRole.STAFF, login="staff")
    assert staff.post(REASONS, json=body).status_code == 403
    response = client.post(REASONS, json=body)
    assert response.status_code == 201, response.text
    reason = response.json()
    path = f"{REASONS}/{reason['id']}"
    assert staff.patch(path, json={"active": False}).status_code == 403
    assert client.patch(path, json={"code": "changed"}).status_code == 422
    disabled = client.patch(path, json={"active": False, "name": "Демо", "position": 1}).json()
    assert disabled["code"] == "demo" and disabled["requires_note"] is True
    assert disabled["name"] == "Демо" and disabled["position"] == 1 and disabled["active"] is False
    assert reason["id"] not in {r["id"] for r in staff.get(REASONS).json()}
    assert disabled in staff.get(REASONS, params={"all": 1}).json()


def test_tails_and_awaiting(client, session, crew):
    section, worker = crew
    previous = DAY - timedelta(days=1)
    for status in TaskStatus:
        make_task(session, worker, section, task_date=previous, status=status)
    today = make_task(session, worker, section, task_date=DAY)
    make_task(session, worker, section, task_date=DAY + timedelta(days=1))
    session.commit()
    result = client.get(TASKS, params={"date": DAY.isoformat(), "section_id": str(section.id)}).json()
    assert result["date"] == DAY.isoformat()
    assert [task["id"] for task in result["tasks"]] == [str(today.id)]
    assert {task["status"] for task in result["tails"]} == {"issued", "started", "blocked", "returned"}
    assert [task["task_date"] for task in result["tails"]] == [previous.isoformat()] * 4
    assert [task["status"] for task in result["awaiting"]] == ["submitted"]


def test_agent_cannot_access(agent_client):
    client = agent_client()
    assert client.get(TASKS, params={"date": DAY.isoformat()}).status_code == 403
    assert client.get(REASONS).status_code == 403
