from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import uuid4

from bulat.db.models import Decision
from bulat.dispatcher.dayplan import allocate
from bulat.domain import EntrySource, PayScheme, TaskStatus, UserRole
from bulat.journal import acting
from bulat.services import day_plan
from bulat.services.orders import OrderSectionInput, replace_order_sections, set_order_meta
from bulat.services.settings import add_holiday
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from factories import SYS, make_coefficients, make_order, make_section, make_task, make_worker, make_worker_token

DAY = date(2026, 11, 12)  # четверг
URL = "/api/v1/day-plan/input"


def plan(session, section, order, hours="10"):
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, Decimal(hours))])


def section_of(data, section):
    return next(x for x in data["sections"] if x["section_id"] == str(section.id))


def test_route_and_calendar_in_plan_and_morning(session, client):
    make_coefficients(session)
    first = make_section(session, shift_hours=Decimal("6"), workdays={0, 2, 3, 4})
    other = make_section(session, "Покраска", position=2, workdays={0, 1})
    worker = make_worker(session, first, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, active=True)
    set_order_meta(session, SYS, order.id, ready_by=date(2026, 11, 17))
    replace_order_sections(session, SYS, order.id, [
        OrderSectionInput(first.id, 1, Decimal("5")), OrderSectionInput(other.id, 2, Decimal("7")),
    ])
    make_task(session, worker, first, order=order, task_date=DAY, norm_hours=Decimal("2"))
    make_task(session, worker, first, order=order, task_date=DAY, norm_hours=Decimal("1"),
              status=TaskStatus.ACCEPTED)
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, first.id, EntrySource.TABLET,
                                                  work_date=date(2026, 11, 10), hours=Decimal("1")))
    session.commit()
    before = client.get(URL, params={"date": DAY.isoformat()}).json()
    assert section_of(before, first)["positions"][0]["working_hours"] == "18.00"
    add_holiday(session, SYS, day=date(2026, 11, 13), name="Праздник")
    session.commit()
    data = client.get(URL, params={"date": DAY.isoformat()}).json()
    assert data["fingerprint"] != before["fingerprint"]
    assert data["fingerprint"] == day_plan.fingerprint(data)
    assert len(data["sections"]) == 1
    pos, = section_of(data, first)["positions"]
    assert pos["remaining_hours"] == "1.00"
    assert pos["route_remaining_hours"] == "8.00"
    assert pos["working_hours"] == "12.00"
    row, = client.get("/api/v1/reports/orders", params={"on": DAY.isoformat(), "with_priority": True}).json()
    assert row["priority"] == {"zone": "yellow", "section": first.name,
                               "reason": "До 2026-11-17 по календарю 12 ч, по маршруту осталось 8 ч (66,67 %)"}
    item, = allocate(section_of(data, first), DAY)
    assert item["norm_hours"] == Decimal("1.00")
    assert item["rationale"] == "Жёлтая зона. До 2026-11-17 по календарю 12 ч, по маршруту осталось 8 ч (66,67 %)"


def test_morning_distinguishes_no_route_and_finished_route(session, client):
    from bulat.services.orders import complete_order_section

    make_coefficients(session)
    make_order(session, "00-01", active=True)
    order = make_order(session, "00-02", active=True)
    section = make_section(session)
    plan(session, section, order)
    complete_order_section(session, SYS, order.id, section.id, completed_at=datetime(2026, 11, 11, tzinfo=timezone.utc))
    session.commit()
    rows = client.get("/api/v1/reports/orders", params={"on": DAY.isoformat(), "with_priority": True}).json()
    assert [row["priority"]["zone"] for row in rows] == ["none", "green"]
    assert "не задана" in rows[0]["priority"]["reason"]
    assert "0 ч" in rows[1]["priority"]["reason"]


def test_input_remaining_hours(session):
    make_coefficients(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, active=True)
    plan(session, section, order)
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET,
                                                    work_date=date(2026, 11, 10), hours=Decimal("3")))
    make_task(session, worker, section, order=order, task_date=DAY, norm_hours=Decimal("2"))
    data = day_plan.build_input(session, DAY)
    positions = section_of(data, section)["positions"]
    assert [p["remaining_hours"] for p in positions] == ["5.00"]
    assert positions[0]["order_id"] == str(order.id)
    from bulat.services.orders import complete_order_section
    complete_order_section(session, SYS, order.id, section.id, completed_at=datetime(2026, 11, 11, tzinfo=timezone.utc))
    assert section_of(day_plan.build_input(session, DAY), section)["positions"] == []


def test_input_free_hours_and_slots(session):
    section = make_section(session)
    first = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    for status, norm in [(TaskStatus.DRAFT, "2"), (TaskStatus.ISSUED, "1"), (TaskStatus.CANCELLED, "3"),
                         (TaskStatus.ACCEPTED, "3"), (TaskStatus.SUBMITTED, "3")]:
        make_task(session, first, section, task_date=DAY, status=status, norm_hours=Decimal(norm))
    workers = section_of(day_plan.build_input(session, DAY), section)["workers"]
    by_id = {w["worker_id"]: w for w in workers}
    assert by_id[str(first.id)] == {"worker_id": str(first.id), "free_hours": "5.00", "free_slots": 2}
    others = [w for w in workers if w["worker_id"] != str(first.id)]
    assert others[0]["free_hours"] == "8.00" and others[0]["free_slots"] == 4


def test_input_skips_non_working_days(session):
    section = make_section(session)
    make_section(session, "Сварка", position=2, workdays={0, 1, 2, 4})
    data = day_plan.build_input(session, DAY)
    assert [x["name"] for x in data["sections"]] == ["Сборка"]
    assert day_plan.build_input(session, date(2026, 11, 14))["sections"] == []
    add_holiday(session, SYS, day=DAY, name="Праздник")
    assert day_plan.build_input(session, DAY)["sections"] == []
    assert day_plan.next_working_date(session, date(2026, 11, 11)) == date(2026, 11, 13)
    assert day_plan.next_working_date(session, date(2026, 11, 13)) == date(2026, 11, 16)
    assert section is not None


def test_input_agent_only_and_no_personal_data(session, agent_client, client, client_as):
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, active=True)
    plan(session, section, order)
    session.commit()
    response = agent_client("dispatcher").get(URL, params={"date": DAY.isoformat()})
    assert response.status_code == 200, response.text
    assert "Тестовый работник" not in response.text and "Клиент Демо" not in response.text
    assert "full_name" not in response.text
    assert response.json()["pending_fingerprint"] is None
    assert client.get(URL, params={"date": DAY.isoformat()}).status_code == 200
    assert client.get(URL, params={"date": "не-дата"}).status_code == 422
    token = make_worker_token(session, worker)
    session.commit()
    from bulat.api import create_app  # noqa: F401
    worker_client = client_as(UserRole.OWNER, login="x2")
    worker_client.headers["Authorization"] = f"Bearer {token}"
    assert worker_client.get(URL, params={"date": DAY.isoformat()}).status_code in (401, 403)


def test_fingerprint_stable_and_pending(session):
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    order = make_order(session, active=True)
    plan(session, section, order)
    one = day_plan.build_input(session, DAY)
    assert day_plan.build_input(session, DAY)["fingerprint"] == one["fingerprint"]
    make_task(session, worker, section, order=order, task_date=DAY, norm_hours=Decimal("1"))
    two = day_plan.build_input(session, DAY)
    assert two["fingerprint"] != one["fingerprint"]
    assert day_plan.pending_fingerprint(session, DAY) is None
    with acting(session, SYS):
        session.add(Decision(action="task.plan_day", payload={}, proposed_by="dispatcher", reason="r",
                             source_doc=f"day_plan:{DAY.isoformat()}:{two['fingerprint']}",
                             expires_at=datetime.now(timezone.utc) + timedelta(days=1)))
        session.flush()
    assert day_plan.pending_fingerprint(session, DAY) == two["fingerprint"]
    assert day_plan.pending_fingerprint(session, date(2026, 11, 13)) is None


def test_input_positions_tie_is_ordered_by_order_number(session):
    section = make_section(session)
    make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    second = make_order(session, "Б-2", active=True)
    first = make_order(session, "А-1", active=True)
    plan(session, section, second)
    plan(session, section, first)
    positions = section_of(day_plan.build_input(session, DAY), section)["positions"]
    assert [p["order_id"] for p in positions] == [str(first.id), str(second.id)]
