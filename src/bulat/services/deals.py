from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import String, case, cast, exists, false, func, literal, null, select, union_all
from sqlalchemy.orm import Session

from bulat.api.serialize import fixed, json_value, money
from bulat.db.models import (
    Counterparty,
    Inquiry,
    MoneyAllocation,
    MoneyOperation,
    Offer,
    Order,
    OrderSection,
    OrderType,
    TimeEntry,
    User,
)
from bulat.domain import (
    EntryStatus,
    InquiryOutcome,
    InquiryStatus,
    MoneyCategory,
    MoneyDirection,
    OfferStatus,
    OrderStatus,
)

STAGES: tuple[str, ...] = ("new", "calc", "approval", "prep", "work", "done", "closed", "declined")
_STAGE_INDEX: dict[str, int] = {stage: index for index, stage in enumerate(STAGES)}


def deal_stage(
    *,
    inquiry_status: InquiryStatus | None,
    inquiry_outcome: InquiryOutcome | None,
    offer_open: bool,
    order_status: OrderStatus | None,
    sections_total: int,
    sections_completed: int,
    entries: int,
) -> str:
    if order_status is not None:
        if order_status is OrderStatus.CLOSED:
            return "closed"
        if sections_total > 0 and sections_completed >= sections_total:
            return "done"
        if entries > 0:
            return "work"
        return "prep"

    if inquiry_status is None:
        raise ValueError("deal must have either an order or an inquiry")
    if inquiry_outcome is InquiryOutcome.ORDER:
        raise ValueError("inquiry outcome 'order' requires an order")
    if inquiry_outcome in (InquiryOutcome.CLIENT_DECLINED, InquiryOutcome.SHOP_DECLINED):
        return "declined"
    if inquiry_status is InquiryStatus.DRAFT:
        return "new"
    if inquiry_status is InquiryStatus.REVIEW:
        return "calc"
    if inquiry_status is InquiryStatus.CONFIRMED:
        return "approval" if offer_open else "calc"
    raise ValueError(f"unsupported inquiry status: {inquiry_status}")


def list_deals(
    s: Session,
    *,
    stage: str | None = None,
    type_id: UUID | None = None,
    responsible_id: UUID | None = None,
    q: str | None = None,
) -> dict[str, Any]:
    if stage is not None and stage not in _STAGE_INDEX:
        raise ValueError(f"unknown stage: {stage}")

    latest_offer_price_sq = (
        select(Offer.price_net)
        .where(Offer.inquiry_id == Inquiry.id, Offer.status != OfferStatus.DRAFT)
        .order_by(Offer.version.desc())
        .limit(1)
        .scalar_subquery()
    )
    offer_open_sq = exists(
        select(Offer.id).where(
            Offer.inquiry_id == Inquiry.id,
            Offer.status.in_((OfferStatus.ISSUED, OfferStatus.SENT)),
        )
    )

    orders_select = select(
        literal("order").label("kind"),
        Order.id.label("id"),
        Order.number.label("number"),
        Order.title.label("title"),
        Order.counterparty_id.label("counterparty_id"),
        cast(null(), String).label("client_name"),
        Order.price_net.label("price_net"),
        Order.vat_rate.label("vat_rate"),
        Order.status.label("order_status"),
        cast(null(), Inquiry.status.type).label("inquiry_status"),
        cast(null(), Inquiry.outcome.type).label("inquiry_outcome"),
        Order.ready_by.label("ready_by"),
        Order.responsible_user_id.label("responsible_user_id"),
        Order.order_type_id.label("order_type_id"),
        cast(null(), Offer.price_net.type).label("latest_offer_price"),
        false().label("offer_open"),
    )
    inquiries_select = select(
        literal("inquiry").label("kind"),
        Inquiry.id.label("id"),
        Inquiry.number.label("number"),
        Inquiry.title.label("title"),
        Inquiry.counterparty_id.label("counterparty_id"),
        Inquiry.client_name.label("client_name"),
        cast(null(), Order.price_net.type).label("price_net"),
        cast(null(), Order.vat_rate.type).label("vat_rate"),
        cast(null(), Order.status.type).label("order_status"),
        Inquiry.status.label("inquiry_status"),
        Inquiry.outcome.label("inquiry_outcome"),
        cast(null(), Order.ready_by.type).label("ready_by"),
        cast(null(), Order.responsible_user_id.type).label("responsible_user_id"),
        cast(null(), Order.order_type_id.type).label("order_type_id"),
        latest_offer_price_sq.label("latest_offer_price"),
        offer_open_sq.label("offer_open"),
    ).where(Inquiry.order_id.is_(None))
    source_rows = s.execute(union_all(orders_select, inquiries_select)).all()
    order_rows = [row for row in source_rows if row.kind == "order"]
    inquiry_rows = [row for row in source_rows if row.kind == "inquiry"]

    sections_rows = s.execute(
        select(
            OrderSection.order_id,
            func.count(),
            func.count(OrderSection.completed_at),
        ).group_by(OrderSection.order_id)
    ).all()
    sections_by_order = {order_id: (int(total), int(completed)) for order_id, total, completed in sections_rows}

    entries_rows = s.execute(
        select(TimeEntry.order_id, func.count())
        .where(TimeEntry.status != EntryStatus.REJECTED)
        .group_by(TimeEntry.order_id)
    ).all()
    entries_by_order = {order_id: int(count) for order_id, count in entries_rows}

    signed_amount = case(
        (MoneyOperation.direction == MoneyDirection.IN, MoneyAllocation.amount),
        else_=-MoneyAllocation.amount,
    )
    paid_rows = s.execute(
        select(MoneyAllocation.order_id, func.sum(signed_amount))
        .join(MoneyOperation, MoneyOperation.id == MoneyAllocation.operation_id)
        .where(
            MoneyAllocation.order_id.is_not(None),
            MoneyAllocation.category == MoneyCategory.CLIENT_RECEIPT,
        )
        .group_by(MoneyAllocation.order_id)
    ).all()
    paid_by_order = {order_id: Decimal(total) for order_id, total in paid_rows if total is not None}

    counterparty_ids = {row.counterparty_id for row in order_rows} | {
        row.counterparty_id for row in inquiry_rows if row.counterparty_id is not None
    }
    counterparties = dict(
        s.execute(select(Counterparty.id, Counterparty.name).where(Counterparty.id.in_(counterparty_ids))).all()
    )

    user_ids = {row.responsible_user_id for row in order_rows if row.responsible_user_id is not None}
    users = dict(s.execute(select(User.id, User.display_name).where(User.id.in_(user_ids))).all())

    type_ids = {row.order_type_id for row in order_rows if row.order_type_id is not None}
    order_types = dict(s.execute(select(OrderType.id, OrderType.name).where(OrderType.id.in_(type_ids))).all())

    deals: list[dict[str, Any]] = []

    for order in order_rows:
        sections_total, sections_completed = sections_by_order.get(order.id, (0, 0))
        entries = entries_by_order.get(order.id, 0)
        card_stage = deal_stage(
            inquiry_status=None,
            inquiry_outcome=None,
            offer_open=False,
            order_status=order.order_status,
            sections_total=sections_total,
            sections_completed=sections_completed,
            entries=entries,
        )
        gross = order.price_net * (Decimal(1) + order.vat_rate)
        paid_share = None if gross == 0 else fixed(paid_by_order.get(order.id, Decimal(0)) / gross, 4)
        deals.append(
            {
                "kind": "order",
                "id": str(order.id),
                "number": order.number,
                "title": order.title,
                "counterparty_name": counterparties[order.counterparty_id],
                "amount": money(order.price_net),
                "stage": card_stage,
                "ready_by": json_value(order.ready_by),
                "responsible_name": users.get(order.responsible_user_id) if order.responsible_user_id is not None else None,
                "responsible_user_id": json_value(order.responsible_user_id),
                "order_type_name": order_types.get(order.order_type_id) if order.order_type_id is not None else None,
                "order_type_id": json_value(order.order_type_id),
                "paid_share": paid_share,
            }
        )

    for inquiry in inquiry_rows:
        card_stage = deal_stage(
            inquiry_status=inquiry.inquiry_status,
            inquiry_outcome=inquiry.inquiry_outcome,
            offer_open=bool(inquiry.offer_open),
            order_status=None,
            sections_total=0,
            sections_completed=0,
            entries=0,
        )
        counterparty_name = (
            counterparties.get(inquiry.counterparty_id, inquiry.client_name)
            if inquiry.counterparty_id is not None
            else inquiry.client_name
        )
        deals.append(
            {
                "kind": "inquiry",
                "id": str(inquiry.id),
                "number": inquiry.number,
                "title": inquiry.title,
                "counterparty_name": counterparty_name,
                "amount": money(inquiry.latest_offer_price),
                "stage": card_stage,
                "ready_by": None,
                "responsible_name": None,
                "responsible_user_id": None,
                "order_type_name": None,
                "order_type_id": None,
                "paid_share": None,
            }
        )

    if stage is not None:
        deals = [item for item in deals if item["stage"] == stage]
    if type_id is not None:
        type_str = str(type_id)
        deals = [item for item in deals if item["order_type_id"] == type_str]
    if responsible_id is not None:
        resp_str = str(responsible_id)
        deals = [item for item in deals if item["responsible_user_id"] == resp_str]
    if q:
        needle = q.casefold()
        deals = [
            item
            for item in deals
            if needle in (item["title"] or "").casefold()
            or needle in (item["number"] or "").casefold()
            or needle in (item["counterparty_name"] or "").casefold()
        ]

    deals.sort(key=lambda item: (item["number"], item["id"]), reverse=True)
    deals.sort(key=lambda item: _STAGE_INDEX[item["stage"]])

    return {"stages": list(STAGES), "deals": deals}
