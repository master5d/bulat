from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session, load_only

from bulat.autonomy.registry import OFFICE
from bulat.country import get_package
from bulat.db.models import (
    Counterparty,
    Inquiry,
    LegalEntity,
    Order,
    OrderCost,
    OrderCostLine,
    OrderSection,
    OrderType,
    User,
    PaymentStage,
    Section,
    Invoice,
)
from bulat.domain import CostKind, CostLine, CostSource, InvoiceStatus, OrderStatus
from bulat.errors import BulatError, InvalidPlan, InvalidShare, InvalidState, InvalidVatRate, NotFound, OrderClosed, SharesMustSumToOne, StageHasInvoice
from bulat.errors import InvalidResponsible, OrderTypeArchived
from bulat.journal import Actor, acting
from bulat.services.settings import get_shop


@dataclass(frozen=True)
class OrderSectionInput:
    section_id: UUID
    position: int
    norm_hours: Decimal
    planned_rate: Decimal | None = None
    planned_quantity: Decimal | None = None
    unit: str | None = None
    planned_start: date | None = None
    planned_end: date | None = None


@dataclass(frozen=True)
class PaymentStageInput:
    name: str
    share: Decimal
    due_date: date | None = None


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def _order(s: Session, order_id: UUID):
    return _required(s, Order, order_id)


UNSET = object()


def orders_with_names():
    return (select(Order, User.display_name, OrderType.name)
            .outerjoin(User, User.id == Order.responsible_user_id)
            .outerjoin(OrderType, OrderType.id == Order.order_type_id))


def set_order_meta(s: Session, actor: Actor, order_id: UUID, *, ready_by=UNSET,
                   responsible_user_id=UNSET, order_type_id=UNSET) -> Order:
    order = s.get(Order, order_id, with_for_update=True, populate_existing=True)
    if order is None:
        raise NotFound()
    if responsible_user_id is not UNSET and responsible_user_id is not None:
        user = s.get(User, responsible_user_id, with_for_update={"read": True}, populate_existing=True)
        if user is None or not user.active or user.role not in OFFICE:
            raise InvalidResponsible()
    if order_type_id is not UNSET and order_type_id is not None:
        kind = s.get(OrderType, order_type_id, with_for_update={"read": True}, populate_existing=True)
        if kind is None:
            raise NotFound()
        if kind.archived and order.order_type_id != order_type_id:
            raise OrderTypeArchived()
    with acting(s, actor, action="order.meta"):
        if ready_by is not UNSET:
            order.ready_by = ready_by
        if responsible_user_id is not UNSET:
            order.responsible_user_id = responsible_user_id
        if order_type_id is not UNSET:
            order.order_type_id = order_type_id
        s.flush()
    return order


def order_inquiry(s: Session, order_id: UUID) -> Inquiry | None:
    return s.scalar(
        select(Inquiry).options(load_only(Inquiry.id, Inquiry.metal_mode)).where(Inquiry.order_id == order_id)
    )


def _open_for_plan(order: Order):
    if order.status is OrderStatus.CLOSED:
        raise OrderClosed()


def create_order(
    s: Session,
    actor: Actor,
    *,
    number: str,
    legal_entity_id: UUID,
    counterparty_id: UUID,
    title: str,
    price_net: Decimal,
    vat_rate: Decimal,
    estimate_date: date,
    mass_t: Decimal | None = None,
) -> Order:
    legal_entity = _required(s, LegalEntity, legal_entity_id)
    _required(s, Counterparty, counterparty_id)
    if price_net < Decimal(0):
        raise BulatError(code="invalid_price")
    if vat_rate < Decimal(0) or vat_rate > Decimal(1):
        raise InvalidVatRate()
    package = get_package(get_shop(s).country)
    if not package.is_vat_payer(legal_entity.vat_mode) and vat_rate != Decimal(0):
        raise InvalidVatRate()
    order = Order(
        number=number,
        legal_entity_id=legal_entity_id,
        counterparty_id=counterparty_id,
        title=title,
        price_net=price_net,
        vat_rate=vat_rate,
        estimate_date=estimate_date,
        mass_t=mass_t,
        status=OrderStatus.DRAFT,
    )
    with acting(s, actor, action="order.create"):
        s.add(order)
        s.flush()
    return order


def set_order_status(s: Session, actor: Actor, order_id: UUID, status: OrderStatus) -> Order:
    order = _order(s, order_id)
    allowed = {(OrderStatus.DRAFT, OrderStatus.ACTIVE), (OrderStatus.ACTIVE, OrderStatus.CLOSED)}
    if (order.status, status) not in allowed:
        raise InvalidState(code="invalid_status_transition")
    with acting(s, actor, action="order.status"):
        order.status = status
        s.flush()
    return order


def replace_order_sections(s: Session, actor: Actor, order_id: UUID, plans: list[OrderSectionInput]) -> list[OrderSection]:
    order = _order(s, order_id)
    _open_for_plan(order)
    sections = {}
    for plan in plans:
        if plan.section_id in sections:
            raise InvalidPlan(code="duplicate_section")
        sections[plan.section_id] = _required(s, Section, plan.section_id)
        if plan.planned_start is not None and plan.planned_end is not None and plan.planned_end < plan.planned_start:
            raise InvalidPlan(code="invalid_plan_dates")
    with acting(s, actor, action="order.sections.replace"):
        # Совпавший участок правится на месте: id строки и completed_at (факт завершения) переживают правку плана.
        existing = {row.section_id: row for row in s.scalars(select(OrderSection).where(OrderSection.order_id == order_id))}
        for section_id, row in existing.items():
            if section_id not in sections:
                s.delete(row)
        result = []
        for plan in plans:
            row = existing.get(plan.section_id)
            if row is None:
                # Участок, впервые поставленный в заказ, без своей ставки берёт текущую ставку участка.
                row = OrderSection(order_id=order_id, section_id=plan.section_id,
                                   planned_rate=sections[plan.section_id].planned_rate)
                s.add(row)
            row.position = plan.position
            row.norm_hours = plan.norm_hours
            # План хранит свою копию ставки: строка, уже стоящая в заказе, без новой ставки оставляет прежнюю.
            if plan.planned_rate is not None:
                row.planned_rate = plan.planned_rate
            row.planned_quantity = plan.planned_quantity
            row.unit = plan.unit
            row.planned_start = plan.planned_start
            row.planned_end = plan.planned_end
            result.append(row)
        s.flush()
    return result


def complete_order_section(s: Session, actor: Actor, order_id: UUID, section_id: UUID, *, completed_at: datetime):
    order = _order(s, order_id)
    _open_for_plan(order)
    item = s.scalar(select(OrderSection).where(OrderSection.order_id == order_id, OrderSection.section_id == section_id))
    if item is None:
        raise NotFound()
    with acting(s, actor, action="order.section.complete"):
        item.completed_at = completed_at
        s.flush()
    return item


def replace_cost_lines(s: Session, actor: Actor, order_id: UUID, lines: list[CostLine]) -> list[OrderCostLine]:
    order = _order(s, order_id)
    _open_for_plan(order)
    with acting(s, actor, action="order.cost_lines.replace"):
        # Ручная правка и импорт сметы заменяют только строки manual; строка раскроя (cutting) не трогается.
        old = list(
            s.scalars(
                select(OrderCostLine).where(
                    OrderCostLine.order_id == order_id,
                    OrderCostLine.source == CostSource.MANUAL,
                )
            ).all()
        )
        for item in old:
            s.delete(item)
        s.flush()
        result = [
            OrderCostLine(order_id=order_id, kind=line.kind, amount=line.amount, source=CostSource.MANUAL)
            for line in lines
        ]
        s.add_all(result)
        s.flush()
    return result


def replace_payment_stages(s: Session, actor: Actor, order_id: UUID, stages: list[PaymentStageInput]) -> list[PaymentStage]:
    order = _order(s, order_id)
    _open_for_plan(order)
    if any(stage.share <= Decimal(0) or stage.share > Decimal(1) for stage in stages):
        raise InvalidShare()
    if stages and sum((stage.share for stage in stages), Decimal(0)) != Decimal(1):
        raise SharesMustSumToOne()
    with acting(s, actor, action="order.payment_stages.replace"):
        old = list(s.scalars(select(PaymentStage).where(PaymentStage.order_id == order_id)).all())
        by_position = {item.position: item for item in old}
        incoming_positions = set(range(len(stages)))
        removed = [item for item in old if item.position not in incoming_positions]
        changed = [
            item for position, stage in enumerate(stages)
            if (item := by_position.get(position)) is not None and item.share != stage.share
        ]
        guarded = removed + changed
        if guarded:
            active = s.scalar(select(Invoice.id).where(
                Invoice.payment_stage_id.in_([item.id for item in guarded]),
                Invoice.status != InvoiceStatus.CANCELLED,
            ).limit(1))
            if active is not None:
                raise StageHasInvoice()
        for item in removed:
            for invoice in s.scalars(select(Invoice).where(
                Invoice.payment_stage_id == item.id, Invoice.status == InvoiceStatus.CANCELLED
            )).all():
                invoice.payment_stage_id = None
            s.flush()
            s.delete(item)
        result = []
        for position, stage in enumerate(stages):
            item = by_position.get(position)
            if item is None:
                item = PaymentStage(order_id=order_id, position=position)
                s.add(item)
            item.position = position
            item.name = stage.name
            item.share = stage.share
            item.due_date = stage.due_date
            result.append(item)
        s.flush()
    return result


def add_order_cost(s: Session, actor: Actor, order_id: UUID, *, kind: CostKind, amount: Decimal, day: date, note: str | None = None) -> OrderCost:
    _order(s, order_id)
    cost = OrderCost(order_id=order_id, kind=kind, amount=amount, day=day, note=note)
    with acting(s, actor, action="order.cost.add"):
        s.add(cost)
        s.flush()
    return cost
