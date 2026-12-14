from collections import defaultdict
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import case, select
from sqlalchemy.orm import Session

from bulat.api.serialize import money
from bulat.costing import cost_entries, effective
from bulat.db.models import (
    CostCoefficients as DBCostCoefficients,
    Counterparty,
    Order,
    OrderCost,
    OrderCostLine,
    OrderSection,
    PayRate as DBPayRate,
    PieceRate as DBPieceRate,
    Section,
    TimeEntry,
    Worker,
)
from bulat.domain import (
    Coefficients,
    CostLine,
    Entry,
    EntryStatus,
    OrderEconomics,
    OrderSectionPlan,
    PayRate,
    PieceRate,
    OrderStatus,
)
from bulat.errors import BulatError, NotFound
from bulat.load import LoadDay, LoadPlan, section_load
from bulat.services.orders import orders_with_names
from bulat.services.settings import get_shop, shop_calendar
from bulat.workcal import month_norm_hours
from bulat.economics import order_economics


def _local_date(value: datetime, timezone: str) -> date:
    return value.astimezone(ZoneInfo(timezone)).date()


def _required_order(s: Session, order_id: UUID) -> Order:
    order = s.get(Order, order_id)
    if order is None:
        raise NotFound()
    return order


def order_economics_on(s: Session, order_id: UUID, on: date) -> OrderEconomics:
    order = _required_order(s, order_id)
    shop = get_shop(s)

    db_plans = s.scalars(select(OrderSection).where(OrderSection.order_id == order_id)
                         .order_by(OrderSection.position, OrderSection.id)).all()
    sections = {section.id: section for section in s.scalars(select(Section)).all()}
    plans = [
        OrderSectionPlan(
            section_id=plan.section_id,
            norm_hours=plan.norm_hours,
            planned_rate=plan.planned_rate,
            planned_quantity=plan.planned_quantity,
            planned_start=plan.planned_start,
            planned_end=plan.planned_end,
            completed=plan.completed_at is not None
            and _local_date(plan.completed_at, shop.timezone) <= on,
        )
        for plan in db_plans
    ]

    estimate_lines = [
        CostLine(line.kind, line.amount)
        for line in s.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order_id)).all()
    ]
    coefficients = [
        Coefficients(row.valid_from, row.payroll_charges, row.overhead)
        for row in s.scalars(select(DBCostCoefficients)).all()
    ]

    selected_rows = s.scalars(
        select(TimeEntry).where(
            TimeEntry.order_id == order_id,
            TimeEntry.status == EntryStatus.APPROVED,
            TimeEntry.work_date <= on,
        ).order_by(TimeEntry.work_date, TimeEntry.id)
    ).all()
    entries = [
        Entry(row.id, row.worker_id, row.order_id, row.section_id, row.work_date, row.hours, row.quantity)
        for row in selected_rows
    ]
    worker_ids = {entry.worker_id for entry in entries}
    # В знаменателе оклада — все утверждённые часы работника, включая задания без заказа.
    all_marked_rows = s.scalars(
        select(TimeEntry).where(
            TimeEntry.worker_id.in_(worker_ids) if worker_ids else False,
            TimeEntry.status == EntryStatus.APPROVED,
            TimeEntry.work_date <= on,
        )
    ).all()
    marked: dict[tuple[UUID, int, int], Decimal] = defaultdict(Decimal)
    for row in all_marked_rows:
        marked[(row.worker_id, row.work_date.year, row.work_date.month)] += row.hours

    workers = {worker.id: worker for worker in s.scalars(select(Worker).where(Worker.id.in_(worker_ids))).all()}
    norm: dict[tuple[UUID, int, int], Decimal] = {}
    for entry in entries:
        worker = workers[entry.worker_id]
        section = sections[worker.section_id]
        key = (entry.worker_id, entry.work_date.year, entry.work_date.month)
        if key not in norm:
            norm[key] = month_norm_hours(
                shop_calendar(s, section), entry.work_date.year, entry.work_date.month, section.shift_hours
            )

    pay_rates: dict[UUID, list[PayRate]] = {}
    if worker_ids:
        for row in s.scalars(select(DBPayRate).where(DBPayRate.worker_id.in_(worker_ids))).all():
            pay_rates.setdefault(row.worker_id, []).append(PayRate(row.valid_from, row.scheme, row.amount))
    section_ids = {entry.section_id for entry in entries}
    piece_rates: dict[UUID, list[PieceRate]] = {}
    if section_ids:
        for row in s.scalars(select(DBPieceRate).where(DBPieceRate.section_id.in_(section_ids))).all():
            piece_rates.setdefault(row.section_id, []).append(PieceRate(row.valid_from, row.rate))

    costs = cost_entries(entries, pay_rates, piece_rates, coefficients, norm, marked)
    done_quantity: dict[UUID, Decimal] = defaultdict(Decimal)
    for row in selected_rows:
        if row.quantity is not None:
            done_quantity[row.section_id] += row.quantity

    fact_lines = [
        CostLine(row.kind, row.amount)
        for row in s.scalars(
            select(OrderCost).where(OrderCost.order_id == order_id, OrderCost.day <= on)
        ).all()
    ]
    return order_economics(
        price_net=order.price_net,
        order_closed=order.status is OrderStatus.CLOSED,
        plans=plans,
        estimate_lines=estimate_lines,
        estimate_coefficients=effective(coefficients, order.estimate_date),
        entry_costs=costs,
        done_quantity=done_quantity,
        fact_lines=fact_lines,
        today=on,
    )


def going_negative(order: Order, economics: OrderEconomics) -> bool:
    # Один предикат для строки /reports/orders и плитки утренней сводки: расходиться им негде.
    return order.status == OrderStatus.ACTIVE and economics.margin_forecast < 0


_STATUS_RANK = {OrderStatus.ACTIVE: 0, OrderStatus.DRAFT: 1, OrderStatus.CLOSED: 2}


def orders_report(s: Session, on: date) -> list[dict]:
    # Номер сортирует база, как в GET /orders: одна сортировка строк на оба списка.
    rank = case(*((Order.status == status, value) for status, value in _STATUS_RANK.items()))
    orders = s.execute(orders_with_names().order_by(rank, Order.number)).all()
    clients = dict(s.execute(select(Counterparty.id, Counterparty.name)).all())
    names = dict(s.execute(select(Section.id, Section.name)).all())
    result = []
    for order, responsible_name, order_type_name in orders:
        row = {"id": str(order.id), "number": order.number, "title": order.title, "status": order.status.value,
               "responsible_name": responsible_name, "order_type_name": order_type_name,
               "ready_by": order.ready_by.isoformat() if order.ready_by else None,
               "client": clients[order.counterparty_id], "price_net": money(order.price_net)}
        try:
            economics = order_economics_on(s, order.id, on)
        except BulatError as error:
            # Ошибка экономики одного заказа держится в его строке и не гасит весь список (D10).
            plans = s.scalars(select(OrderSection).where(OrderSection.order_id == order.id)
                              .order_by(OrderSection.position, OrderSection.id)).all()
            row |= {"estimate_total": None, "fact_total": None, "forecast_total": None, "margin_estimate": None,
                    "margin_forecast": None, "going_negative": False,
                    "sections": [{"section_id": str(plan.section_id), "name": names[plan.section_id], "state": None,
                                  "overspent": False} for plan in plans],
                    "economics_error": error.code}
        else:
            row |= {"estimate_total": money(economics.estimate_total), "fact_total": money(economics.fact_total),
                    "forecast_total": money(economics.forecast_total),
                    "margin_estimate": money(economics.margin_estimate),
                    "margin_forecast": money(economics.margin_forecast),
                    "going_negative": going_negative(order, economics),
                    "sections": [{"section_id": str(section.section_id), "name": names[section.section_id],
                                  "state": section.state.value,
                                  "overspent": section.fact is not None and section.fact.total > section.estimate.total}
                                 for section in economics.sections],
                    "economics_error": None}
        result.append(row)
    return result


def sections_load(s: Session, start: date, end: date) -> dict[UUID, list[LoadDay]]:
    shop = get_shop(s)
    # Порядок цеха, а не порядок вставки: от него зависят ключи /sections/load и строки загрузки утренней сводки.
    sections = s.scalars(select(Section).order_by(Section.position, Section.id)).all()
    rows = s.execute(
        select(OrderSection).join(Order, Order.id == OrderSection.order_id).where(
            Order.status == OrderStatus.ACTIVE,
            OrderSection.planned_start.is_not(None),
            OrderSection.planned_end.is_not(None),
        )
    ).scalars().all()
    by_section: dict[UUID, list[LoadPlan]] = defaultdict(list)
    for row in rows:
        completed_on = (
            _local_date(row.completed_at, shop.timezone) if row.completed_at is not None else None
        )
        by_section[row.section_id].append(
            LoadPlan(row.norm_hours, row.planned_start, row.planned_end, completed_on)
        )
    return {
        section.id: section_load(
            by_section[section.id],
            shop_calendar(s, section),
            section.people,
            section.shift_hours,
            start,
            end,
        )
        for section in sections
    }
