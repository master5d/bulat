from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from uuid import uuid4
from zoneinfo import ZoneInfo

import pytest
from sqlalchemy import select

from bulat.db.models import BlockReason, Holiday, ShopSettings
from bulat.journal import acting
from bulat.domain import EntrySource, EntryStatus, PayScheme, TaskStatus, UserRole
from bulat.services.settings import add_holiday, upsert_shop
from bulat.services.time_entries import TimeEntryInput, approve_day, reject_entry, submit_time_entry
from factories import (
    SYS,
    make_coefficients,
    make_order,
    make_section,
    make_shop,
    make_task,
    make_worker,
)


MSK = ZoneInfo("Europe/Moscow")
REPORT = "/api/v1/reports/tasks"
MON = date(2026, 12, 7)
TUE = date(2026, 12, 8)
WED = date(2026, 12, 9)
THU = date(2026, 12, 10)
FRI = date(2026, 12, 11)


def msk(day: date, hour: int, minute: int = 0) -> datetime:
    return datetime.combine(day, time(hour, minute), tzinfo=MSK)


def _setup_shop(session, *, shift_start: time | None = time(9, 0)):
    make_coefficients(session)
    return upsert_shop(
        session,
        SYS,
        name="Тест-цех",
        timezone="Europe/Moscow",
        unpaid_breaks=[(time(12, 0), time(13, 0))],
        shift_start=shift_start,
    )


def _entry(session, worker, section, *, task=None, order=None, work_date=MON, hours=Decimal("2.00")):
    entry, _ = submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            id=uuid4(),
            worker_id=worker.id,
            order_id=order.id if order else None,
            section_id=section.id,
            source=EntrySource.TABLET,
            work_date=work_date,
            hours=hours,
            task_id=task.id if task else None,
        ),
    )
    return entry


def test_idle_hours_and_empty_days_and_overtime(client, session):
    _setup_shop(session)
    section = make_section(session, shift_hours=Decimal("8.00"))
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-1", active=True)

    # День MON: два задания по 2 ч при смене 8 ч -> простой 4.00, работал 4.00
    t1 = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.ACCEPTED,
                   issued_at=msk(MON, 8), submitted_at=msk(MON, 11), accepted_at=msk(MON, 11, 30))
    t2 = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.ACCEPTED,
                   issued_at=msk(MON, 8), submitted_at=msk(MON, 15), accepted_at=msk(MON, 15))
    _entry(session, worker, section, task=t1, order=order, work_date=MON, hours=Decimal("2.00"))
    _entry(session, worker, section, task=t2, order=order, work_date=MON, hours=Decimal("2.00"))

    # День TUE: пустой день (нет заданий и отметок) -> в простой не входит
    # День WED: переработка 10 ч при смене 8 ч -> простой 0.00 (не отрицательный)
    t3 = make_task(session, worker, section, order=order, task_date=WED, status=TaskStatus.ACCEPTED,
                   issued_at=msk(WED, 8), submitted_at=msk(WED, 19), accepted_at=msk(WED, 19))
    _entry(session, worker, section, task=t3, order=order, work_date=WED, hours=Decimal("10.00"))
    session.commit()

    resp = client.get(REPORT, params={"from": MON.isoformat(), "to": WED.isoformat()})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["from"] == MON.isoformat()
    assert data["to"] == WED.isoformat()
    assert data["counts"] == {"issued": 3, "accepted": 3, "cancelled": 0, "blocked": 0}
    assert len(data["workers"]) == 1
    row = data["workers"][0]
    assert row["worker_id"] == str(worker.id)
    assert row["worker_name"] == worker.full_name
    assert row["idle_hours"] == "4.00"
    assert row["worked_hours"] == "14.00"
    assert row["awaiting_hours"] == "0.50"


def test_rejected_entry_excluded_from_hours(client, session):
    _setup_shop(session)
    section = make_section(session, shift_hours=Decimal("8.00"))
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-REJ", active=True)

    task = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.ACCEPTED,
                     norm_hours=Decimal("3.00"), issued_at=msk(MON, 8),
                     submitted_at=msk(MON, 11), accepted_at=msk(MON, 11))
    _entry(session, worker, section, task=task, order=order, work_date=MON, hours=Decimal("2.00"))
    bad = _entry(session, worker, section, task=task, order=order, work_date=MON, hours=Decimal("5.00"))
    reject_entry(session, SYS, scope=None, entry_id=bad.id, reason="ошибка")

    no_order_task = make_task(session, worker, section, order=None, task_date=MON, status=TaskStatus.SUBMITTED,
                              issued_at=msk(MON, 8))
    bad_no_order = _entry(session, worker, section, task=no_order_task, order=None, work_date=MON, hours=Decimal("1.50"))
    reject_entry(session, SYS, scope=None, entry_id=bad_no_order.id, reason="дубль")
    session.commit()

    resp = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat()})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    row = data["workers"][0]
    assert row["worked_hours"] == "2.00"
    assert row["fact_hours"] == "2.00"
    assert row["idle_hours"] == "6.00"
    assert data["no_order"]["hours"] == "0.00"


def test_awaiting_hours_across_night_and_holiday_and_no_shift_start(client, session):
    _setup_shop(session, shift_start=time(9, 0))
    section = make_section(session, shift_hours=Decimal("8.00"), workdays={0, 1, 2, 3, 4})
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-WAIT", active=True)
    # Среда — праздник, рабочее окно четверга: 09:00..18:00 (с обедом 12..13).
    # Сдано во вторник в 16:30 (1.5 ч до конца окна 18:00), принято в четверг в 10:00 (1.0 ч от начала окна 09:00) -> 2.50 ч.
    add_holiday(session, SYS, day=WED, name="Праздник")
    make_task(
        session, worker, section, order=order, task_date=TUE, status=TaskStatus.ACCEPTED,
        issued_at=msk(TUE, 9), submitted_at=msk(TUE, 16, 30), accepted_at=msk(THU, 10, 0),
    )
    session.commit()

    resp = client.get(REPORT, params={"from": TUE.isoformat(), "to": TUE.isoformat()})
    assert resp.status_code == 200, resp.text
    assert resp.json()["workers"][0]["awaiting_hours"] == "2.50"

    # Без shift_start -> awaiting_hours: null
    upsert_shop(
        session, SYS, name="Тест-цех", timezone="Europe/Moscow",
        unpaid_breaks=[(time(12, 0), time(13, 0))], shift_start=None,
    )
    session.commit()

    resp = client.get(REPORT, params={"from": TUE.isoformat(), "to": TUE.isoformat()})
    assert resp.status_code == 200, resp.text
    assert resp.json()["workers"][0]["awaiting_hours"] is None


def test_reasons_shares_sum_to_one_and_counts(client, session):
    _setup_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    reasons = session.scalars(select(BlockReason).order_by(BlockReason.position)).all()
    r1, r2 = reasons[0], reasons[1]

    # 1 черновик (не входит в issued), 1 снято после выдачи, 1 заблокировано по r1,
    # 3 заблокировано по r2 (одно затем разблокировано и принято — всё равно в blocked и reasons).
    make_task(session, worker, section, task_date=MON, status=TaskStatus.DRAFT)
    make_task(session, worker, section, task_date=MON, status=TaskStatus.CANCELLED, issued_at=msk(MON, 8))
    make_task(session, worker, section, task_date=MON, status=TaskStatus.BLOCKED,
              issued_at=msk(MON, 8), blocked_at=msk(MON, 10), blocked_reason_id=r1.id)
    for idx in range(2):
        make_task(session, worker, section, task_date=MON, status=TaskStatus.BLOCKED,
                  issued_at=msk(MON, 8), blocked_at=msk(MON, 11 + idx), blocked_reason_id=r2.id)
    make_task(session, worker, section, task_date=MON, status=TaskStatus.ACCEPTED,
              issued_at=msk(MON, 8), blocked_at=msk(MON, 9), blocked_reason_id=r2.id,
              submitted_at=msk(MON, 14), accepted_at=msk(MON, 14))
    session.commit()

    resp = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat()})
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["counts"] == {"issued": 5, "accepted": 1, "cancelled": 1, "blocked": 4}
    by_id = {item["reason_id"]: item for item in data["reasons"]}
    assert set(by_id) == {str(r1.id), str(r2.id)}
    assert by_id[str(r1.id)]["count"] == 1
    assert by_id[str(r1.id)]["share"] == "0.2500"
    assert by_id[str(r1.id)]["name"] == r1.name
    assert by_id[str(r2.id)]["count"] == 3
    assert by_id[str(r2.id)]["share"] == "0.7500"
    assert sum(Decimal(item["share"]) for item in data["reasons"]) == Decimal("1.0000")


def test_norm_vs_fact_ignores_no_norm_and_unaccepted(client, session):
    _setup_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-NORM", active=True)

    # Принятое с нормой -> учитывается
    t_ok = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.ACCEPTED,
                     norm_hours=Decimal("3.50"), issued_at=msk(MON, 8),
                     submitted_at=msk(MON, 12), accepted_at=msk(MON, 12))
    _entry(session, worker, section, task=t_ok, order=order, work_date=MON, hours=Decimal("4.00"))

    # Принятое без нормы -> игнорируется в norm/fact, но входит в worked_hours
    t_no_norm = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.ACCEPTED,
                          norm_hours=None, issued_at=msk(MON, 8),
                          submitted_at=msk(MON, 14), accepted_at=msk(MON, 14))
    _entry(session, worker, section, task=t_no_norm, order=order, work_date=MON, hours=Decimal("1.50"))

    # Непринятое (submitted) с нормой -> игнорируется в norm/fact, но входит в worked_hours
    t_sub = make_task(session, worker, section, order=order, task_date=MON, status=TaskStatus.SUBMITTED,
                      norm_hours=Decimal("2.00"), issued_at=msk(MON, 8), submitted_at=msk(MON, 16))
    _entry(session, worker, section, task=t_sub, order=order, work_date=MON, hours=Decimal("1.00"))
    session.commit()

    resp = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat()})
    assert resp.status_code == 200, resp.text
    row = resp.json()["workers"][0]
    assert row["norm_hours"] == "3.50"
    assert row["fact_hours"] == "4.00"
    assert row["worked_hours"] == "6.50"


def test_no_order_wages_visibility_and_roles(client, client_as, agent_client, session):
    _setup_shop(session)
    section = make_section(session, auto_approve=False)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))

    # Утверждённая отметка без заказа: 2 ч * 400 = 800, +30% начислений = 1040.00
    t_approved = make_task(session, worker, section, order=None, task_date=MON, status=TaskStatus.ACCEPTED,
                           issued_at=msk(MON, 8), submitted_at=msk(MON, 11), accepted_at=msk(MON, 11))
    _entry(session, worker, section, task=t_approved, order=None, work_date=MON, hours=Decimal("2.00"))
    approve_day(session, SYS, scope=None, section_id=section.id, work_date=MON)

    # Ожидающая утверждения отметка без заказа: 1 ч входит в hours, но НЕ в wages
    t_pending = make_task(session, worker, section, order=None, task_date=TUE, status=TaskStatus.SUBMITTED,
                          issued_at=msk(TUE, 8), submitted_at=msk(TUE, 10))
    _entry(session, worker, section, task=t_pending, order=None, work_date=TUE, hours=Decimal("1.00"))

    staff = client_as(UserRole.STAFF, login="staff-rep")
    tech = client_as(UserRole.TECHNOLOGIST, login="tech-rep")
    master = client_as(UserRole.MASTER, login="master-rep", section=section)
    agent = agent_client("dispatcher")
    session.commit()

    params = {"from": MON.isoformat(), "to": TUE.isoformat()}
    owner_resp = client.get(REPORT, params=params)
    assert owner_resp.status_code == 200, owner_resp.text
    assert owner_resp.json()["no_order"] == {"hours": "3.00", "wages": "1040.00"}

    staff_resp = staff.get(REPORT, params=params)
    assert staff_resp.status_code == 200, staff_resp.text
    assert staff_resp.json()["no_order"] == {"hours": "3.00", "wages": None}

    tech_resp = tech.get(REPORT, params=params)
    assert tech_resp.status_code == 200, tech_resp.text
    assert tech_resp.json()["no_order"] == {"hours": "3.00", "wages": None}

    master_resp = master.get(REPORT, params=params)
    assert master_resp.status_code == 403
    assert master_resp.json()["error"] == "role_forbidden"

    agent_resp = agent.get(REPORT, params=params)
    assert agent_resp.status_code == 403
    assert agent_resp.json()["error"] == "humans_only"


def test_period_limits_and_filters(client, session):
    _setup_shop(session)
    s1 = make_section(session, "Сборка")
    s2 = make_section(session, "Сварка", position=2)
    w1 = make_worker(session, s1, PayScheme.HOURLY, Decimal("400"))
    w2 = make_worker(session, s2, PayScheme.HOURLY, Decimal("500"))
    t1 = make_task(session, w1, s1, task_date=MON, status=TaskStatus.ISSUED, issued_at=msk(MON, 8))
    t2 = make_task(session, w2, s2, task_date=MON, status=TaskStatus.ISSUED, issued_at=msk(MON, 8))
    _entry(session, w1, s1, task=t1, work_date=MON, hours=Decimal("3.00"))
    _entry(session, w2, s2, task=t2, work_date=MON, hours=Decimal("5.00"))
    session.commit()

    # 367 дней -> 422 report_period_too_long
    resp_367 = client.get(REPORT, params={"from": "2026-01-01", "to": "2027-01-02"})
    assert resp_367.status_code == 422
    assert resp_367.json()["error"] == "report_period_too_long"

    # 366 дней -> 200
    resp_366 = client.get(REPORT, params={"from": "2026-01-01", "to": "2027-01-01"})
    assert resp_366.status_code == 200, resp_366.text

    # from > to -> 422 invalid_interval
    resp_rev = client.get(REPORT, params={"from": TUE.isoformat(), "to": MON.isoformat()})
    assert resp_rev.status_code == 422
    assert resp_rev.json()["error"] == "invalid_interval"

    # Фильтр по worker_id
    resp_w1 = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat(), "worker_id": str(w1.id)})
    assert resp_w1.status_code == 200, resp_w1.text
    assert [w["worker_id"] for w in resp_w1.json()["workers"]] == [str(w1.id)]
    assert resp_w1.json()["counts"]["issued"] == 1

    # Фильтр по section_id
    resp_s2 = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat(), "section_id": str(s2.id)})
    assert resp_s2.status_code == 200, resp_s2.text
    assert [w["worker_id"] for w in resp_s2.json()["workers"]] == [str(w2.id)]
    assert resp_s2.json()["counts"]["issued"] == 1


def test_draft_only_day_and_rejected_only_day_count_as_full_idle(client, session):
    _setup_shop(session)
    section = make_section(session, shift_hours=Decimal("8.00"))
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-IDLE", active=True)
    make_task(session, worker, section, task_date=MON, status=TaskStatus.DRAFT)
    bad = _entry(session, worker, section, order=order, work_date=TUE, hours=Decimal("3.00"))
    reject_entry(session, SYS, scope=None, entry_id=bad.id, reason="ошибка")
    session.commit()
    data = client.get(REPORT, params={"from": MON.isoformat(), "to": TUE.isoformat()}).json()
    row, = data["workers"]
    assert (row["idle_hours"], row["worked_hours"]) == ("16.00", "0.00")


def test_reassigned_task_hours_stay_with_the_worker_who_marked_them(client, session):
    _setup_shop(session)
    section = make_section(session, shift_hours=Decimal("8.00"))
    first = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    second = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-RE", active=True)
    task = make_task(session, first, section, order=order, task_date=MON, status=TaskStatus.STARTED,
                     norm_hours=Decimal("3.00"), issued_at=msk(MON, 8))
    _entry(session, first, section, task=task, order=order, work_date=MON, hours=Decimal("2.00"))
    # Задание снято с первого («не могу»), офис отдал второму; тот доделал и сдал.
    with acting(session, SYS, action="task.update"):
        task.worker_id = second.id
        session.flush()
    _entry(session, second, section, task=task, order=order, work_date=MON, hours=Decimal("1.00"))
    with acting(session, SYS, action="task.accept"):
        task.status = TaskStatus.ACCEPTED
        task.submitted_at, task.accepted_at = msk(MON, 15), msk(MON, 16)
        session.flush()
    session.commit()
    rows = {r["worker_id"]: r for r in client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat()}).json()["workers"]}
    assert rows[str(first.id)]["worked_hours"] == "2.00"
    assert rows[str(second.id)]["worked_hours"] == "1.00"
    assert rows[str(second.id)]["fact_hours"] == "1.00" and rows[str(first.id)]["fact_hours"] == "0.00"


def test_reason_shares_sum_to_exactly_one_for_three_equal_reasons(client, session):
    _setup_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    for reason in session.scalars(select(BlockReason).order_by(BlockReason.position)).all()[:3]:
        make_task(session, worker, section, task_date=MON, status=TaskStatus.BLOCKED, issued_at=msk(MON, 8),
                  blocked_at=msk(MON, 10), blocked_reason_id=reason.id)
    session.commit()
    data = client.get(REPORT, params={"from": MON.isoformat(), "to": MON.isoformat()}).json()
    shares = [Decimal(item["share"]) for item in data["reasons"]]
    assert len(shares) == 3 and sum(shares) == Decimal("1.0000")


def test_worker_filter_keeps_hours_of_tasks_reassigned_away(client, session):
    _setup_shop(session)
    section = make_section(session, shift_hours=Decimal("8.00"))
    first = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    second = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, number="R-FILT", active=True)
    task = make_task(session, first, section, order=order, task_date=MON, status=TaskStatus.STARTED,
                     issued_at=msk(MON, 8))
    _entry(session, first, section, task=task, order=order, work_date=MON, hours=Decimal("2.00"))
    with acting(session, SYS, action="task.update"):
        task.worker_id = second.id
        session.flush()
    session.commit()
    params = {"from": MON.isoformat(), "to": MON.isoformat()}
    full = {r["worker_id"]: r for r in client.get(REPORT, params=params).json()["workers"]}
    only = {r["worker_id"]: r for r in client.get(REPORT, params={**params, "worker_id": str(first.id)}).json()["workers"]}
    assert full[str(first.id)]["worked_hours"] == only[str(first.id)]["worked_hours"] == "2.00"
