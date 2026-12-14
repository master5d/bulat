from datetime import date

from sqlalchemy import func, select

from bulat.db.models import TimeEntry, WorkTask
from bulat.demo import seed_demo
from bulat.demo.tasks import seed_tasks
from bulat.domain import TaskStatus
from bulat.journal import Actor

TODAY = date(2026, 11, 20)
ACTOR = Actor("system", "demo-tasks")


def _tasks(session):
    return list(session.scalars(select(WorkTask).where(WorkTask.task_date == TODAY)))


def test_seed_gives_tasks_in_every_working_status(session, monkeypatch):
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    seed_demo(session, today=TODAY)
    tasks = _tasks(session)
    assert {task.status for task in tasks} == {
        TaskStatus.ISSUED, TaskStatus.STARTED, TaskStatus.SUBMITTED, TaskStatus.ACCEPTED,
        TaskStatus.BLOCKED, TaskStatus.RETURNED,
    }
    assert sum(task.order_id is None for task in tasks) == 1
    blocked = [task for task in tasks if task.status == TaskStatus.BLOCKED]
    assert len(blocked) == 1 and blocked[0].blocked_reason_id is not None
    assert sum(task.status == TaskStatus.SUBMITTED for task in tasks) == 1
    # Сданное и принятое задания оставили отметки времени.
    marked = set(session.scalars(select(TimeEntry.task_id).where(TimeEntry.task_id.is_not(None))))
    assert {task.id for task in tasks if task.status in {TaskStatus.SUBMITTED, TaskStatus.ACCEPTED}} <= marked


def test_second_seed_does_not_duplicate(session, monkeypatch):
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    seed_demo(session, today=TODAY)
    before = session.scalar(select(func.count()).select_from(WorkTask))
    assert seed_tasks(session, ACTOR, today=TODAY) == 0
    assert session.scalar(select(func.count()).select_from(WorkTask)) == before
