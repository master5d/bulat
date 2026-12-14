"""Сквозной сценарий заданий на день по HTTP: офис выдаёт, планшет участка работает, мастер принимает, владелец читает отчёт."""

from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from sqlalchemy import select

from bulat.db.models import TimeEntry
from bulat.domain import EntryStatus, PayScheme, TaskStatus, UserRole
from factories import (
    make_coefficients, make_order, make_section, make_shop, make_tablet_token, make_worker,
)

DAY = date(2026, 11, 12)
START = datetime(2026, 11, 12, 8, tzinfo=timezone.utc)  # 11:00 по Москве
END = START + timedelta(hours=3)  # 14:00: обеденный перерыв 12–13 вычитается, оплачиваемых 2 ч
FLOOR = "/api/v1/worker"
TASKS = "/api/v1/tasks"


def ok(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def test_day_tasks_from_issue_to_report(session, client, client_as, _clients):
    make_shop(session)
    make_coefficients(session)
    section = make_section(session, auto_approve=False)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    master_worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, active=True)
    tablet = _clients(make_tablet_token(session, section))
    technologist = client_as(UserRole.TECHNOLOGIST, login="tech")
    master = client_as(UserRole.MASTER, login="master", section=section, worker=master_worker)
    reason = next(r["id"] for r in ok(tablet.get(f"{FLOOR}/block-reasons")) if r["code"] == "no_parts")

    # 1. Технолог создаёт два задания (с заказом и без) и выдаёт их.
    first, second = uuid4(), uuid4()
    for task_id, order_id, text, norm in ((first, str(order.id), "Собрать раму", "2.00"),
                                          (second, None, "Прибрать участок", "1.00")):
        ok(technologist.post(TASKS, json={
            "id": str(task_id), "worker_id": str(worker.id), "section_id": str(section.id),
            "order_id": order_id, "task_date": str(DAY), "text": text, "norm_hours": norm,
        }), 201)
    issued = ok(technologist.post(f"{TASKS}/issue", json={"ids": [str(first), str(second)]}))
    assert {row["status"] for row in issued} == {"issued"}

    # 2. Планшет участка начинает и сдаёт первое.
    who = {"worker_id": str(worker.id)}
    ok(tablet.post(f"{FLOOR}/tasks/{first}/start", json={"at": START.isoformat(), **who}), 201)
    entry_id = uuid4()
    submitted = ok(tablet.post(f"{FLOOR}/tasks/{first}/submit", json={
        "ended_at": END.isoformat(), "entry_id": str(entry_id), **who,
    }), 201)
    assert (submitted["status"], submitted["hours"]) == ("submitted", "2.00")

    # 3. Второе без заказа: начал и не смог, причина «Нет деталей».
    ok(tablet.post(f"{FLOOR}/tasks/{second}/start", json={"at": END.isoformat(), **who}), 201)
    blocked_entry = uuid4()
    blocked = ok(tablet.post(f"{FLOOR}/tasks/{second}/block", json={
        "at": (END + timedelta(hours=1)).isoformat(), "reason_id": reason, "entry_id": str(blocked_entry), **who,
    }), 201)
    assert (blocked["status"], blocked["hours"]) == ("blocked", "1.00")

    # 4. Мастер участка принимает первое; его отметка утверждается.
    accepted = ok(master.post(f"{TASKS}/{first}/accept"))
    assert accepted["status"] == "accepted"
    assert session.get(TimeEntry, entry_id).status == EntryStatus.APPROVED
    entry = session.get(TimeEntry, blocked_entry)
    assert entry.order_id is None and entry.task_id == second
    statuses = {t["id"]: t["status"] for t in ok(technologist.get(TASKS, params={"date": str(DAY)}))["tasks"]}
    assert statuses == {str(first): TaskStatus.ACCEPTED.value, str(second): TaskStatus.BLOCKED.value}

    # 5. Владелец читает отчёт: числа сходятся с отметками.
    params = {"from": str(DAY), "to": str(DAY)}
    report = ok(client.get("/api/v1/reports/tasks", params=params))
    assert report["counts"] == {"issued": 2, "accepted": 1, "cancelled": 0, "blocked": 1}
    row, = report["workers"]
    assert (row["worker_id"], row["worked_hours"], row["idle_hours"]) == (str(worker.id), "3.00", "5.00")
    assert (row["norm_hours"], row["fact_hours"], row["awaiting_hours"]) == ("2.00", "2.00", None)
    marked = sum(e.hours for e in session.scalars(select(TimeEntry).where(TimeEntry.worker_id == worker.id)))
    assert marked == Decimal("3.00")
    reasons_row, = report["reasons"]
    assert (reasons_row["name"], reasons_row["count"], reasons_row["share"]) == ("Нет деталей или материала", 1, "1.0000")
    assert report["no_order"]["hours"] == "1.00" and report["no_order"]["wages"] is not None

    # Зарплату без заказа видит только владелец.
    assert ok(technologist.get("/api/v1/reports/tasks", params=params))["no_order"]["wages"] is None
