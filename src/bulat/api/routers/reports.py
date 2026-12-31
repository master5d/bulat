from datetime import date, datetime
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from bulat.api.serialize import fixed, money
from bulat.api.deps import Principal, get_session, now, reader
from bulat.api.plan_priority import add_order_priorities
from bulat.autonomy.registry import OFFICE
from bulat.api.routers.money import _today
from bulat.domain import UserRole
from bulat.services.reports import order_economics_on, orders_report, sections_load
from bulat.services.settings import get_shop
from bulat.services.summary import morning_summary
from bulat.services.task_report import task_report

router = APIRouter()
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))
AGENT_READ = Depends(reader(True, roles=OFFICE))


def _labor(value):
    if value is None:
        return None
    return {"wages": money(value.wages), "charges": money(value.charges), "overhead": money(value.overhead), "total": money(value.total)}


def _economics(value):
    return {
        "price_net": money(value.price_net),
        "sections": [{
            "section_id": str(v.section_id), "state": v.state.value, "readiness": fixed(v.readiness, 4), "method": v.method,
            "estimate": _labor(v.estimate), "fact": _labor(v.fact), "forecast": _labor(v.forecast),
        } for v in value.sections],
        "costs_estimate": {k.value: money(v) for k, v in value.costs_estimate.items()},
        "costs_fact": None if value.costs_fact is None else {k.value: money(v) for k, v in value.costs_fact.items()},
        "costs_forecast": {k.value: money(v) for k, v in value.costs_forecast.items()},
        "estimate_total": money(value.estimate_total), "fact_total": money(value.fact_total), "forecast_total": money(value.forecast_total),
        "margin_estimate": money(value.margin_estimate), "margin_fact": money(value.margin_fact), "margin_forecast": money(value.margin_forecast),
    }


@router.get("/orders/{order_id}/economics", dependencies=[HUMAN_READ])
def economics(order_id: UUID, on: date | None = None, session: Session = S):
    if on is None:
        on = datetime.now(ZoneInfo(get_shop(session).timezone)).date()
    return _economics(order_economics_on(session, order_id, on))


@router.get("/reports/orders", dependencies=[HUMAN_READ])
def orders(on: date | None = None, session: Session = S, with_priority: bool = False):
    # В строке есть имя контрагента: маршрут только для людей, в отличие от утренней сводки агента.
    target = _today(session) if on is None else on
    rows = orders_report(session, target)
    if with_priority:
        add_order_priorities(session, target, rows)
    return rows


@router.get("/reports/morning")
def morning(on: date | None = None, principal: Principal = AGENT_READ, session: Session = S,
            at: datetime = Depends(now)):
    # Сводку читает агент (D8): без работников, ставок, табеля и имён контрагентов.
    return morning_summary(session, _today(session) if on is None else on, principal=principal, now=at)


@router.get("/sections/load", dependencies=[HUMAN_READ])
def load(start: date = Query(alias="from"), to: date | None = None, session: Session = S):
    end = start if to is None else to
    return {str(section_id): [{"day": row.day.isoformat(), "planned_hours": fixed(row.planned_hours, 2), "capacity_hours": fixed(row.capacity_hours, 2), "load": fixed(row.load, 4), "overloaded": row.overloaded} for row in rows] for section_id, rows in sections_load(session, start, end).items()}


@router.get("/reports/tasks")
def tasks_report(
    start: date = Query(alias="from"),
    to: date = Query(),
    worker_id: UUID | None = None,
    section_id: UUID | None = None,
    principal: Principal = HUMAN_READ,
    session: Session = S,
):
    include_pay = principal.user is not None and principal.user.role == UserRole.OWNER
    return task_report(
        session,
        date_from=start,
        date_to=to,
        worker_id=worker_id,
        section_id=section_id,
        include_pay=include_pay,
    )
