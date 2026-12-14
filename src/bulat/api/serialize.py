from datetime import date, datetime, time, timezone
from decimal import Decimal, ROUND_HALF_UP
from enum import Enum
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import Numeric, select

from bulat.cutting.model import PartLine, Rules, rules_to_json
from bulat.db.models import ExternalLink, Inquiry, Offer, Operation, OperationRate, Order, ShopSettings
from bulat.domain import OfferStatus
from bulat.money import q2
from bulat.offers.pricing import vat_amounts
from bulat.services import invoices as invoices_service
from bulat.workcal import mask_to_workdays


def json_value(value: Any) -> Any:
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, datetime):
        return value.astimezone(timezone.utc).isoformat()
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, time):
        return value.isoformat(timespec="minutes")
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, UUID):
        return str(value)
    if isinstance(value, dict):
        return {str(k): json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [json_value(v) for v in value]
    return value


def money(value: Decimal | None) -> str | None:
    return None if value is None else str(q2(value))


def fixed(value: Decimal | None, places: int) -> str | None:
    if value is None:
        return None
    return str(value.quantize(Decimal(1).scaleb(-places), rounding=ROUND_HALF_UP))


def entity(obj: Any, *, exclude: tuple[str, ...] = ()) -> dict[str, Any]:
    result = {}
    for column in obj.__mapper__.columns:
        if column.key in exclude:
            continue
        value = getattr(obj, column.key)
        if isinstance(column.type, Numeric) and value is not None:
            if column.type.scale == 2:
                value = money(value)
            else:
                value = fixed(value, column.type.scale)
        result[column.key] = json_value(value)
    return result


# Помощники ответа, общие для маршрутов и исполнителей (R10): bulat.autonomy не импортирует bulat.api.routers.
def section_payload(section: Any) -> dict[str, Any]:
    # Рабочие дни — списком 0–6 (пн = 0) вместо битовой маски модели.
    result = entity(section)
    result.pop("workdays_mask")
    result["workdays"] = sorted(mask_to_workdays(section.workdays_mask))
    return result


def shop_payload(shop: Any) -> dict[str, Any]:
    return {key: json_value(getattr(shop, key)) for key in
            ("name", "timezone", "country", "currency", "unpaid_breaks", "shift_start", "started_on", "decision_ttl_days")}


def quote_operation_payload(operation: Operation, rates: list[OperationRate]) -> dict[str, Any]:
    return {**entity(operation), "rates": [entity(rate) for rate in rates]}


def load_factor_payload(shop: ShopSettings) -> dict[str, str]:
    return {"load_factor": format(shop.load_factor_default, ".4f")}


def metal_markup_payload(shop: ShopSettings) -> dict[str, str]:
    return {"metal_markup": format(shop.metal_markup, ".4f"), "km_waste": format(shop.km_waste, ".4f")}


def inquiry_payload(inquiry: Inquiry) -> dict[str, Any]:
    return entity(inquiry, exclude=("positions", "other_lines", "elements", "snapshot"))


def inquiry_review_payload(inquiry: Inquiry) -> dict[str, Any]:
    return {
        key: json_value(getattr(inquiry, key))
        for key in ("submitted_by", "submitted_at", "review_note", "confirmed_by", "confirmed_at", "last_edited_by")
    }


def inquiry_list_payload(inquiry: Inquiry, quote: dict, *, references_changed: bool) -> dict[str, Any]:
    return {
        **inquiry_payload(inquiry),
        "total_min": quote["total_min"],
        "total_max": quote["total_max"],
        "complete": quote["complete"],
        "references_changed": references_changed,
    }


def order_payload(order: Order, responsible_name: str | None = None, order_type_name: str | None = None) -> dict[str, Any]:
    return entity(order) | {"responsible_name": responsible_name, "order_type_name": order_type_name}


def order_detail_payload(order: Order, inquiry: Inquiry | None, responsible_name: str | None, order_type_name: str | None) -> dict[str, Any]:
    return {
        **order_payload(order, responsible_name, order_type_name),
        "inquiry_id": json_value(inquiry.id) if inquiry is not None else None,
        "inquiry_metal_mode": json_value(inquiry.metal_mode) if inquiry is not None else None,
    }


def report_payload(report: Any, statement_id: UUID | None = None) -> dict[str, Any]:
    return {
        "statement_id": None if statement_id is None else str(statement_id),
        "total": int(report.total), "by_rules": int(report.by_rules),
        "by_agent": int(report.by_agent), "manual": int(report.manual),
        "queue": int(report.queue), "proposed": int(report.proposed),
        "agent_approved": int(report.agent_approved),
        "shares": {key: fixed(value, 4) for key, value in report.shares().items()},
    }


def elba_bill_payload(link: ExternalLink | None) -> dict[str, Any] | None:
    if link is None:
        return None
    return {
        "status": link.status,
        "paid": money(link.paid),
        "number": link.number,
        "synced_at": json_value(link.updated_at),
    }


def invoice_payload(session: Any, invoice: Any) -> dict[str, Any]:
    paid = invoices_service.invoice_paid(session, [invoice.id])[invoice.id]
    link = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "bill",
            ExternalLink.local_id == invoice.id,
        )
    ).one_or_none()
    result = entity(invoice)
    result.update({
        "paid": money(paid),
        "outstanding": money(Decimal(invoice.amount) - paid),
        "payment_state": invoices_service.payment_state(invoice.amount, paid),
        "elba": elba_bill_payload(link),
    })
    return result


def outbox_payload(row: Any) -> dict[str, Any]:
    return entity(row)


def decision_payload(decision: Any) -> dict[str, Any]:
    # Все колонки решения: id, action, payload, status, proposed_by, reason, source_doc, created_at, expires_at,
    # decided_by, decided_at, note, result, error.
    return entity(decision)


def tablet_payload(token: Any) -> dict[str, Any]:
    return {
        "id": json_value(token.id),
        "label": token.label,
        "section_id": json_value(token.section_id),
        "created_at": json_value(token.created_at),
        "expires_at": json_value(token.expires_at),
        "revoked_at": json_value(token.revoked_at),
    }


def part_payload(part: PartLine) -> dict[str, Any]:
    return {
        "position": part.position,
        "profile": part.profile,
        "standard": part.standard,
        "steel": part.steel,
        "length_mm": part.length_mm,
        "quantity": part.quantity,
        "weight_kg": fixed(part.weight_kg, 3),
        "marks": [[mark, count] for mark, count in part.marks],
    }


def material_rules_payload(rules: Rules) -> dict[str, Any]:
    return rules_to_json(rules)


def cost_line_payload(line: Any) -> dict[str, Any]:
    row = entity(line)
    return {key: row[key] for key in ("id", "kind", "amount", "source", "note")}


def _shop_today(session: Any) -> date:
    shop = session.get(ShopSettings, 1)
    tz = ZoneInfo(shop.timezone) if shop is not None else timezone.utc
    return datetime.now(tz).date()


def offer_payload(session: Any, offer: Offer, *, today: date | None = None) -> dict[str, Any]:
    result = entity(offer, exclude=("snapshot",))
    if offer.price_net is not None and offer.vat_rate is not None:
        vat, gross = vat_amounts(offer.price_net, offer.vat_rate)
        result["vat_amount"] = money(vat)
        result["price_gross"] = money(gross)
    else:
        result["vat_amount"] = None
        result["price_gross"] = None
    from bulat.services.offers import missing_for_issue, warnings_for_issue

    is_draft = offer.status is OfferStatus.DRAFT
    result["missing"] = missing_for_issue(session, offer) if is_draft else []
    result["warnings"] = warnings_for_issue(session, offer) if is_draft else []
    current_day = _shop_today(session) if today is None else today
    result["expired"] = (
        offer.status in (OfferStatus.ISSUED, OfferStatus.SENT)
        and offer.valid_until is not None
        and offer.valid_until < current_day
    )
    return result

