from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal as D
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from bulat.db.models import JournalEntry, TimeEntry
from bulat.domain import EntrySource, EntryStatus, OrderStatus, PayScheme, UserRole
from bulat.errors import (
    InvalidEntry, InvalidInterval, InvalidState, NoEffectiveRate, OrderClosed, OrderNotActive, SectionForbidden,
    SelfApprovalForbidden, TimeEntryConflict,
)
from bulat.journal import Actor
from bulat.services.orders import set_order_status
from bulat.services.settings import add_piece_rate
from bulat.services.time_entries import DayApproval, StaffScope, TimeEntryInput, approve_day, reject_entry, submit_time_entry
from factories import make_coefficients, make_order, make_section, make_worker


ACTOR = Actor("human", "test")
MSK = ZoneInfo("Europe/Moscow")


def _setup(session, *, auto_approve=False, scheme=PayScheme.HOURLY, rate_from=date(2026, 1, 1)):
    make_coefficients(session)
    section = make_section(session, auto_approve=auto_approve)
    worker = make_worker(session, section, scheme, D("400"), valid_from=rate_from)
    order = make_order(session, active=True)
    return section, worker, order


def _interval(worker, order, section, entry_id=None, **kwargs):
    return TimeEntryInput(
        id=entry_id or uuid4(), worker_id=worker.id, order_id=order.id, section_id=section.id,
        source=EntrySource.PHONE,
        started_at=datetime(2026, 11, 10, 9, tzinfo=MSK),
        ended_at=datetime(2026, 11, 10, 17, tzinfo=MSK), **kwargs,
    )


def test_interval_entry(session):
    section, worker, order = _setup(session)
    entry, created = submit_time_entry(session, ACTOR, _interval(worker, order, section))
    assert created is True
    assert (entry.hours, entry.work_date, entry.status) == (D("7.00"), date(2026, 11, 10), EntryStatus.PENDING)


@pytest.mark.parametrize("minute", [0, 30])
def test_interval_limit_before_lunch_deduction(session, minute):
    section, worker, order = _setup(session)
    data = replace(_interval(worker, order, section), ended_at=datetime(2026, 11, 11, 9, minute, tzinfo=MSK))
    if minute:
        with pytest.raises(InvalidEntry) as exc:
            submit_time_entry(session, ACTOR, data)
        assert exc.value.code == "too_many_hours"
        assert session.get(TimeEntry, data.id) is None
    else:
        entry, created = submit_time_entry(session, ACTOR, data)
        assert created and entry.hours == D("23.00")


def test_auto_approve(session):
    section, worker, order = _setup(session, auto_approve=True)
    entry, _ = submit_time_entry(session, ACTOR, _interval(worker, order, section))
    journal = session.scalars(select(JournalEntry).where(JournalEntry.entity == "time_entries")).one()
    assert entry.status is EntryStatus.APPROVED and entry.approved_by is None and entry.approved_at is not None
    assert journal.reason == "auto_approve"


def test_same_uuid_twice(session):
    section, worker, order = _setup(session)
    data = _interval(worker, order, section)
    first, created = submit_time_entry(session, ACTOR, data)
    second, created_again = submit_time_entry(session, ACTOR, data)
    assert (second.id, created, created_again) == (first.id, True, False)
    assert len(session.scalars(select(TimeEntry)).all()) == 1
    assert session.query(JournalEntry).filter(JournalEntry.entity == "time_entries").count() == 1


def test_same_uuid_other_payload_conflicts(session):
    section, worker, order = _setup(session)
    entry_id = uuid4()
    first = TimeEntryInput(entry_id, worker.id, order.id, section.id, EntrySource.PHONE, work_date=date(2026, 11, 10), hours=D("8"))
    second = TimeEntryInput(entry_id, worker.id, order.id, section.id, EntrySource.PHONE, work_date=date(2026, 11, 10), hours=D("9"))
    submit_time_entry(session, ACTOR, first)
    with pytest.raises(TimeEntryConflict):
        submit_time_entry(session, ACTOR, second)
    assert session.get(TimeEntry, entry_id).hours == D("8")


def test_ambiguous_entry_rejected(session):
    section, worker, order = _setup(session)
    with pytest.raises(InvalidEntry) as exc:
        submit_time_entry(session, ACTOR, TimeEntryInput(
            uuid4(), worker.id, order.id, section.id, EntrySource.PHONE,
            datetime(2026, 11, 10, 9, tzinfo=MSK), datetime(2026, 11, 10, 17, tzinfo=MSK),
            work_date=date(2026, 11, 10),
        ))
    assert exc.value.code == "ambiguous_entry"


def test_date_mode_requires_amount(session):
    section, worker, order = _setup(session)
    data = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 10))
    with pytest.raises(InvalidEntry) as exc:
        submit_time_entry(session, ACTOR, data)
    assert exc.value.code == "missing_amount"


def test_bad_amounts(session):
    section, worker, order = _setup(session)
    common = dict(worker_id=worker.id, order_id=order.id, section_id=section.id, source=EntrySource.PHONE, work_date=date(2026, 11, 10))
    with pytest.raises(InvalidEntry) as negative:
        submit_time_entry(session, ACTOR, TimeEntryInput(uuid4(), **common, hours=D("-1")))
    assert negative.value.code == "negative_amount"
    short = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, datetime(2026, 11, 10, 12, 10, tzinfo=MSK), datetime(2026, 11, 10, 12, 50, tzinfo=MSK))
    with pytest.raises(InvalidEntry) as missing:
        submit_time_entry(session, ACTOR, short)
    assert missing.value.code == "missing_amount"
    long = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, datetime(2026, 11, 10, 9, tzinfo=MSK), datetime(2026, 11, 12, 17, tzinfo=MSK))
    with pytest.raises(InvalidEntry) as too_long:
        submit_time_entry(session, ACTOR, long)
    assert too_long.value.code == "too_many_hours"


def test_no_pay_rate_rejected(session):
    section, worker, order = _setup(session, rate_from=date(2026, 12, 1))
    with pytest.raises(NoEffectiveRate):
        submit_time_entry(session, ACTOR, _interval(worker, order, section))


def test_piece_quantity_needs_piece_rate(session):
    section, worker, order = _setup(session, scheme=PayScheme.PIECE)
    data = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 10), quantity=D("2"))
    with pytest.raises(NoEffectiveRate):
        submit_time_entry(session, ACTOR, data)
    add_piece_rate(session, ACTOR, section_id=section.id, valid_from=date(2026, 1, 1), unit="шт", rate=D("10"))
    assert submit_time_entry(session, ACTOR, data)[0].quantity == D("2.000")


def test_closed_order_rejects_entries(session):
    section, worker, order = _setup(session)
    set_order_status(session, ACTOR, order.id, OrderStatus.CLOSED)
    with pytest.raises(OrderClosed):
        submit_time_entry(session, ACTOR, _interval(worker, order, section))


def test_approve_day(session):
    section, worker, order = _setup(session)
    other_section = make_section(session, "Другой участок")
    other_worker = make_worker(session, other_section, PayScheme.HOURLY, D("400"))
    first = _interval(worker, order, section)
    second = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, work_date=date(2026, 11, 10), hours=D("2"))
    other_day = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, work_date=date(2026, 11, 11), hours=D("2"))
    submit_time_entry(session, ACTOR, first); submit_time_entry(session, ACTOR, second); submit_time_entry(session, ACTOR, other_day)
    assert approve_day(session, ACTOR, scope=None, section_id=section.id, work_date=date(2026, 11, 10)) == DayApproval(2, 0)
    assert session.query(JournalEntry).filter(JournalEntry.action == "time_entry.approve").count() == 2
    with pytest.raises(SectionForbidden):
        approve_day(session, ACTOR, scope=StaffScope(UserRole.MASTER, other_section.id, other_worker.id), section_id=section.id, work_date=date(2026, 11, 11))


def test_reject_only_pending(session):
    section, worker, order = _setup(session)
    entry, _ = submit_time_entry(session, ACTOR, _interval(worker, order, section))
    rejected = reject_entry(session, ACTOR, scope=None, entry_id=entry.id, reason="wrong shift")
    assert rejected.status is EntryStatus.REJECTED and rejected.approved_by is None
    journal = session.scalars(select(JournalEntry).where(JournalEntry.action == "time_entry.reject")).one()
    assert journal.reason == "wrong shift"
    with pytest.raises(InvalidState) as exc:
        reject_entry(session, ACTOR, scope=None, entry_id=entry.id, reason="again")
    assert exc.value.code == "entry_not_pending"


def test_reject_needs_section_member(session):
    section, worker, order = _setup(session)
    other_section = make_section(session, "Другой участок")
    other_worker = make_worker(session, other_section, PayScheme.HOURLY, D("400"))
    entry, _ = submit_time_entry(session, ACTOR, _interval(worker, order, section))
    with pytest.raises(SectionForbidden):
        reject_entry(session, ACTOR, scope=StaffScope(UserRole.MASTER, other_section.id, other_worker.id), entry_id=entry.id, reason="чужой участок")


def test_no_coefficients_rejected(session):
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    with pytest.raises(NoEffectiveRate):
        submit_time_entry(session, ACTOR, _interval(worker, order, section))


def test_interval_edges(session):
    section, worker, order = _setup(session)
    night = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, datetime(2026, 11, 10, 22, tzinfo=MSK), datetime(2026, 11, 11, 6, tzinfo=MSK))
    entry, _ = submit_time_entry(session, ACTOR, night)
    assert (entry.hours, entry.work_date) == (D("8.00"), date(2026, 11, 10))
    backwards = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, datetime(2026, 11, 10, 17, tzinfo=MSK), datetime(2026, 11, 10, 9, tzinfo=MSK))
    with pytest.raises(InvalidInterval):
        submit_time_entry(session, ACTOR, backwards)
    started_only = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, started_at=datetime(2026, 11, 10, 9, tzinfo=MSK))
    with pytest.raises(InvalidEntry) as incomplete:
        submit_time_entry(session, ACTOR, started_only)
    assert incomplete.value.code == "incomplete_interval"
    garbage = TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, work_date=date(2026, 11, 10), hours="восемь")
    with pytest.raises(InvalidEntry) as invalid:
        submit_time_entry(session, ACTOR, garbage)
    assert invalid.value.code == "invalid_amount"


def test_same_uuid_race_returns_existing(session, monkeypatch):
    # Два одновременных запроса с одним UUID: второй не увидел запись первого и упёрся в первичный ключ при вставке.
    section, worker, order = _setup(session)
    data = _interval(worker, order, section)
    first, _ = submit_time_entry(session, ACTOR, data)
    session.expunge(first)
    real_get = session.get
    missed = []

    def racing_get(model, key, *args, **kwargs):
        if model is TimeEntry and not missed:
            missed.append(key)
            return None
        return real_get(model, key, *args, **kwargs)

    monkeypatch.setattr(session, "get", racing_get)
    second, created = submit_time_entry(session, ACTOR, data)
    assert (missed, second.id, created) == ([first.id], first.id, False)
    assert len(session.scalars(select(TimeEntry)).all()) == 1
    assert session.query(JournalEntry).filter(JournalEntry.entity == "time_entries").count() == 1


def _hours(worker, order, section, day=date(2026, 11, 10)):
    return TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.PHONE, work_date=day, hours=D("8"))


def test_draft_order_rejects_entries(session):
    make_coefficients(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session)
    with pytest.raises(OrderNotActive) as exc:
        submit_time_entry(session, ACTOR, _interval(worker, order, section))
    assert (exc.value.code, exc.value.http_status) == ("order_not_active", 409)
    assert session.scalars(select(TimeEntry)).all() == []


def test_master_other_section_forbidden(session):
    # Мастер участка A не подаёт, не утверждает и не отклоняет отметки участка B.
    section_a, master_worker, order = _setup(session)
    section_b = make_section(session, "Участок Б")
    worker_b = make_worker(session, section_b, PayScheme.HOURLY, D("400"))
    entry_b, _ = submit_time_entry(session, ACTOR, _hours(worker_b, order, section_b))
    master = StaffScope(UserRole.MASTER, section_a.id, master_worker.id)
    with pytest.raises(SectionForbidden):
        submit_time_entry(session, ACTOR, _hours(worker_b, order, section_b), scope=master)
    with pytest.raises(SectionForbidden):
        approve_day(session, ACTOR, scope=master, section_id=section_b.id, work_date=date(2026, 11, 10))
    with pytest.raises(SectionForbidden):
        reject_entry(session, ACTOR, scope=master, entry_id=entry_b.id, reason="чужой участок")
    assert session.get(TimeEntry, entry_b.id).status is EntryStatus.PENDING


def test_master_skips_own_entries(session):
    # Работник другого участка помогает в участке мастера: проверка идёт по участку отметки, а не работника.
    section, master_worker, order = _setup(session)
    colleague = make_worker(session, section, PayScheme.HOURLY, D("400"))
    helper = make_worker(session, make_section(session, "Участок Б"), PayScheme.HOURLY, D("400"))
    master = StaffScope(UserRole.MASTER, section.id, master_worker.id)
    own, _ = submit_time_entry(session, ACTOR, _hours(master_worker, order, section), scope=master)
    others = [submit_time_entry(session, ACTOR, _hours(worker, order, section), scope=master)[0] for worker in (colleague, helper)]
    assert approve_day(session, ACTOR, scope=master, section_id=section.id, work_date=date(2026, 11, 10)) == DayApproval(approved=2, skipped_own=1)
    assert session.get(TimeEntry, own.id).status is EntryStatus.PENDING
    assert [(entry.status, entry.approved_by) for entry in others] == [(EntryStatus.APPROVED, master_worker.id)] * 2


def test_master_cannot_reject_own(session):
    section, master_worker, order = _setup(session)
    master = StaffScope(UserRole.MASTER, section.id, master_worker.id)
    own, _ = submit_time_entry(session, ACTOR, _hours(master_worker, order, section), scope=master)
    with pytest.raises(SelfApprovalForbidden):
        reject_entry(session, ACTOR, scope=master, entry_id=own.id, reason="своя")
    assert session.get(TimeEntry, own.id).status is EntryStatus.PENDING


def test_owner_has_no_limits(session):
    section, worker, order = _setup(session)
    other_section = make_section(session, "Участок Б")
    other_worker = make_worker(session, other_section, PayScheme.HOURLY, D("400"))
    entry, _ = submit_time_entry(session, ACTOR, _hours(other_worker, order, other_section))
    owner = StaffScope(UserRole.OWNER, None, None)
    assert approve_day(session, ACTOR, scope=owner, section_id=other_section.id, work_date=date(2026, 11, 10)) == DayApproval(1, 0)
    assert session.get(TimeEntry, entry.id).approved_by is None
    own, _ = submit_time_entry(session, ACTOR, _hours(worker, order, section))
    rejected = reject_entry(session, ACTOR, scope=StaffScope(UserRole.OWNER, None, worker.id), entry_id=own.id, reason="своя")
    assert rejected.status is EntryStatus.REJECTED


def _task(session, worker, section, day, order=None):
    from bulat.db.models import WorkTask
    from bulat.domain import TaskStatus
    from bulat.journal import acting

    with acting(session, ACTOR, action="task.create"):
        task = WorkTask(id=uuid4(), worker_id=worker.id, section_id=section.id,
                        task_date=day, position=1, text="Уборка", status=TaskStatus.ISSUED,
                        order_id=order.id if order is not None else None)
        session.add(task)
        session.flush()
    return task


def test_orderless_entry_reads_and_approval(session):
    from bulat.services.reports import order_economics_on
    from bulat.services.time_entries import list_day_entries
    from bulat.services.worker_app import worker_summary

    section, worker, order = _setup(session)
    day = date(2026, 11, 10)
    task = _task(session, worker, section, day)
    data = replace(_interval(worker, order, section), order_id=None, task_id=task.id)
    entry, created = submit_time_entry(session, ACTOR, data)
    assert created and entry.order_id is None and entry.task_id == task.id
    assert submit_time_entry(session, ACTOR, data) == (entry, False)
    second_task = _task(session, worker, section, day)
    with pytest.raises(TimeEntryConflict):
        submit_time_entry(session, ACTOR, replace(data, task_id=second_task.id))
    row, = worker_summary(session, worker.id, day, include_pay=True)["entries"]
    assert (row["order_id"], row["order_number"], row["hours"]) == (None, "", "7.00")
    assert list_day_entries(session, scope=None, section_id=section.id, work_date=day) == [entry]
    other = replace(_hours(worker, order, section, day), order_id=None, task_id=task.id)
    rejected = reject_entry(session, ACTOR, scope=None,
                            entry_id=submit_time_entry(session, ACTOR, other)[0].id, reason="ошибка")
    assert rejected.status is EntryStatus.REJECTED
    assert approve_day(session, ACTOR, scope=None, section_id=section.id, work_date=day) == DayApproval(1, 0)
    assert entry.status is EntryStatus.APPROVED
    assert order_economics_on(session, order.id, day).fact_total is None


@pytest.mark.parametrize("task_kind", ["absent", "missing", "with_order"])
def test_orderless_entry_requires_orderless_task(session, client, task_kind):
    section, worker, order = _setup(session)
    day = date(2026, 1, 10)
    task_id = None
    if task_kind == "missing":
        task_id = uuid4()
    elif task_kind == "with_order":
        task_id = _task(session, worker, section, day, order).id
    session.commit()
    response = client.post("/api/v1/time-entries", json={
        "id": str(uuid4()), "worker_id": str(worker.id), "order_id": None, "section_id": str(section.id),
        "source": "phone", "work_date": str(day), "hours": "1.00", "task_id": str(task_id) if task_id else None,
    })
    assert response.status_code == 422
    assert response.json()["error"] == "time_entry_order_required"


def test_orderless_hours_count_in_salary_denominator(session):
    from datetime import timedelta

    from bulat.services.reports import order_economics_on

    section, worker, order = _setup(session, auto_approve=True, scheme=PayScheme.SALARY)
    day = date(2026, 11, 10)
    data = _hours(worker, order, section, day)
    submit_time_entry(session, ACTOR, data)
    for offset in range(1, 9):
        task_day = day + timedelta(days=offset)
        task = _task(session, worker, section, task_day)
        submit_time_entry(session, ACTOR, replace(
            data, id=uuid4(), order_id=None, task_id=task.id, work_date=task_day, hours=D("24.00"),
        ))
    report = order_economics_on(session, order.id, task_day)
    # 200 отмеченных часов > нормы месяца; заказ получает только 8/200 оклада.
    assert report.sections[0].fact.wages == D("16.00")


def test_orderless_entry_does_not_require_piece_rate_or_earn_piece_pay(session):
    from bulat.services.worker_app import worker_summary

    section, worker, order = _setup(session, auto_approve=True, scheme=PayScheme.PIECE)
    day = date(2026, 11, 10)
    task = _task(session, worker, section, day)
    submit_time_entry(session, ACTOR, replace(
        _hours(worker, order, section, day), order_id=None, task_id=task.id, quantity=D("2"),
    ))
    add_piece_rate(session, ACTOR, section_id=section.id, valid_from=date(2026, 1, 1), unit="pcs", rate=D("50"))
    summary = worker_summary(session, worker.id, day, include_pay=True)
    assert summary["day"]["hours"] == "8.00"
    assert summary["day"]["piece_pay"] == "0.00"


def test_shift_start_api(client):
    body = {"name": "Демо", "timezone": "Europe/Moscow"}
    for value in ("08:05", None):
        response = client.put("/api/v1/shop", json={**body, "shift_start": value})
        assert response.status_code == 200, response.text
        assert response.json()["shift_start"] == value
        assert client.get("/api/v1/shop").json()["shift_start"] == value
    assert client.put("/api/v1/shop", json={**body, "shift_start": "08:05:30"}).status_code == 422
