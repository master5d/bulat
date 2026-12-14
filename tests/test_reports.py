from datetime import date
from decimal import Decimal as D
from uuid import uuid4

from sqlalchemy import select

from bulat.db.models import Section
from bulat.domain import CostKind, EntrySource, OrderStatus, PayScheme, SectionState
from bulat.services.orders import OrderSectionInput, add_order_cost, replace_order_sections, set_order_status
from bulat.services.reports import order_economics_on, sections_load
from bulat.services.settings import add_holiday
from bulat.services.time_entries import DayApproval, TimeEntryInput, approve_day, submit_time_entry
from factories import make_coefficients, make_order, make_section, make_worker, make_worked_example, SYS


def test_worked_example_through_db(session):
    order = make_worked_example(session)
    result = order_economics_on(session, order.id, date(2026, 11, 20))
    assert (result.fact_total, result.forecast_total, result.margin_forecast) == (D("461200"), D("664200"), D("335800"))
    # Граница «на дату»: на 11.11 — 120 ч × 400 × 1,8, материалы от 12.11 ещё не входят; на 12.11 — 140 ч и материалы.
    assert order_economics_on(session, order.id, date(2026, 11, 11)).fact_total == D("86400")
    assert order_economics_on(session, order.id, date(2026, 11, 12)).fact_total == D("410800")


def test_pending_and_future_entries_excluded(session):
    make_coefficients(session)
    section = make_section(session, auto_approve=False)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    order = make_order(session, active=True)
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 1), hours=D("8")))
    # Утверждённая отметка и счёт после даты расчёта в факт тоже не входят.
    submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, order.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 3), hours=D("8")))
    assert approve_day(session, SYS, scope=None, section_id=section.id, work_date=date(2026, 11, 3)) == DayApproval(1, 0)
    add_order_cost(session, SYS, order.id, kind=CostKind.MATERIALS, amount=D("1000"), day=date(2026, 11, 3))
    result = order_economics_on(session, order.id, date(2026, 11, 2))
    assert result.fact_total is None
    assert order_economics_on(session, order.id, date(2026, 11, 3)).fact_total == D("6760")


def test_salary_across_orders(session):
    make_coefficients(session)
    section = make_section(session, auto_approve=True, people=1)
    worker = make_worker(session, section, PayScheme.SALARY, D("64000"))
    add_holiday(session, SYS, day=date(2026, 11, 4), name="holiday")
    first, second = make_order(session, "A", active=True), make_order(session, "B", active=True)
    for order in (first, second):
        replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    for index in range(10):
        submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, first.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 5 + index), hours=D("8")))
    for index in range(5):
        submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, second.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 20 + index), hours=D("8")))
    result = order_economics_on(session, first.id, date(2026, 11, 30))
    assert result.sections[0].fact.wages == D("32000")


def test_sections_load_from_db(session):
    make_coefficients(session)
    section = make_section(session, people=4, shift_hours=D("8"))
    for number, status in (("A", OrderStatus.ACTIVE), ("B", OrderStatus.ACTIVE), ("D", OrderStatus.DRAFT)):
        order = make_order(session, number)
        replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("160" if number == "A" else "40"), D("400"), planned_start=date(2026, 11, 9 if number == "A" else 12), planned_end=date(2026, 11, 13))])
        if status is OrderStatus.ACTIVE:
            set_order_status(session, SYS, order.id, status)
    result = sections_load(session, date(2026, 11, 12), date(2026, 11, 12))
    assert result[section.id][0].load == D("1.625")


def test_section_done_from_completion_date(session):
    # ZAG закрыт 15.11 в 12:00 MSK: на 14.11 участок ещё идёт, с 15.11 — завершён.
    order = make_worked_example(session)
    zag = session.scalars(select(Section).where(Section.name == "ZAG")).one()
    states = [
        {item.section_id: item.state for item in order_economics_on(session, order.id, on).sections}[zag.id]
        for on in (date(2026, 11, 14), date(2026, 11, 15))
    ]
    assert states == [SectionState.IN_PROGRESS, SectionState.DONE]


def test_salary_overtime_shared_by_all_orders(session):
    # Переработка: отмечено больше нормы (200 ч при 160) — оклад делится по отмеченным часам месяца по всем заказам.
    make_coefficients(session)
    section = make_section(session, auto_approve=True, people=1)
    worker = make_worker(session, section, PayScheme.SALARY, D("64000"))
    add_holiday(session, SYS, day=date(2026, 11, 4), name="holiday")
    first, second = make_order(session, "A", active=True), make_order(session, "B", active=True)
    for order in (first, second):
        replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), D("400"))])
    for index in range(15):
        submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, first.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 2 + index), hours=D("8")))
    for index in range(10):
        submit_time_entry(session, SYS, TimeEntryInput(uuid4(), worker.id, second.id, section.id, EntrySource.TABLET, work_date=date(2026, 11, 17 + index), hours=D("8")))
    wages = [order_economics_on(session, order.id, date(2026, 11, 30)).sections[0].fact.wages for order in (first, second)]
    assert wages == [D("38400"), D("25600")]
