"""Переходы проверки предрасчёта и сохранение снимка."""

from datetime import datetime, timezone
from decimal import Decimal
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import Inquiry, Order, User
from bulat.domain import CostLine, InquiryOutcome, InquiryStatus, UserRole
from bulat.errors import (
    InquiryFingerprintMismatch, InquiryIncomplete, InquiryNotConfirmed, InquiryNotDraft, InquiryNotInReview,
    PriceOutsideQuote, SelfConfirmForbidden,
)
from bulat.intake.elements import elements_from_json
from bulat.journal import Actor, acting
from bulat.quoting.model import (
    TonnagePosition, checked_total_mass_t, inquiry_error, other_lines_from_json, positions_from_json,
    validate_inquiry_text,
)
from bulat.services import materials, orders
from bulat.services.inquiries import inquiry_state, state_from_context
from bulat.services.inquiry_metal import (
    inquiry_parts, metal_context, require_inquiry, require_open_inquiry, resolve_part_masses,
)


def _require_draft(inquiry: Inquiry) -> None:
    require_open_inquiry(inquiry)
    if inquiry.status != InquiryStatus.DRAFT:
        raise InquiryNotDraft()


def _require_complete(state: dict) -> None:
    if not state["positions"] or not state["quote"]["complete"]:
        raise InquiryIncomplete()


def check_inquiry_submit(s: Session, inquiry_id: UUID) -> Inquiry:
    context = metal_context(s, inquiry_id)
    _require_draft(context.inquiry)
    _require_complete(state_from_context(s, context))
    return context.inquiry


def submit_inquiry(s: Session, actor: Actor, inquiry_id: UUID) -> Inquiry:
    # Сначала блокируем заявку, затем отдельным запросом читаем ведомость и план после возможного ожидания.
    require_inquiry(s, inquiry_id, for_update=True)
    inquiry = check_inquiry_submit(s, inquiry_id)
    return _mark_review(s, actor, inquiry)


def mark_imported_review(s: Session, actor: Actor, inquiry_id: UUID) -> Inquiry:
    """Только для переноса исторической заявки CRM без полного предрасчёта."""
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    _require_draft(inquiry)
    return _mark_review(s, actor, inquiry)


def _mark_review(s: Session, actor: Actor, inquiry: Inquiry) -> Inquiry:
    with acting(s, actor, action="inquiry.submit"):
        inquiry.status = InquiryStatus.REVIEW
        inquiry.submitted_by = actor.label()
        inquiry.submitted_at = datetime.now(timezone.utc)
        inquiry.review_note = None
        s.flush()
    return inquiry


def _lock_in_review(s: Session, inquiry_id: UUID) -> Inquiry:
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    require_open_inquiry(inquiry)
    if inquiry.status != InquiryStatus.REVIEW:
        raise InquiryNotInReview()
    return inquiry


def confirm_inquiry(s: Session, actor: Actor, inquiry_id: UUID, *, fingerprint: str) -> Inquiry:
    inquiry = _lock_in_review(s, inquiry_id)
    if actor.label() == inquiry.last_edited_by:
        role = None
        if actor.kind == "human":
            role = s.scalar(select(User.role).where(User.login == actor.name, User.active.is_(True)))
        if role != UserRole.OWNER:
            raise SelfConfirmForbidden()
    snapshot = state_from_context(s, metal_context(s, inquiry_id))
    if snapshot["fingerprint"] != fingerprint:
        raise InquiryFingerprintMismatch()
    _require_complete(snapshot)
    with acting(s, actor, action="inquiry.confirm"):
        inquiry.status = InquiryStatus.CONFIRMED
        inquiry.confirmed_by = actor.label()
        inquiry.confirmed_at = datetime.now(timezone.utc)
        inquiry.confirmed_fingerprint = fingerprint
        inquiry.snapshot = snapshot
        s.flush()
    return inquiry


def return_inquiry(s: Session, actor: Actor, inquiry_id: UUID, *, note: str) -> Inquiry:
    inquiry = _lock_in_review(s, inquiry_id)
    if not note.strip():
        raise inquiry_error("note", "empty")
    validate_inquiry_text(note, "note")
    with acting(s, actor, action="inquiry.return"):
        inquiry.status = InquiryStatus.DRAFT
        inquiry.review_note = note
        s.flush()
    return inquiry


def reopen_inquiry(s: Session, actor: Actor, inquiry_id: UUID) -> Inquiry:
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    require_open_inquiry(inquiry)
    if inquiry.status != InquiryStatus.CONFIRMED:
        raise InquiryNotConfirmed()
    with acting(s, actor, action="inquiry.reopen"):
        inquiry.status = InquiryStatus.DRAFT
        inquiry.submitted_by = None
        inquiry.submitted_at = None
        inquiry.review_note = None
        inquiry.confirmed_by = None
        inquiry.confirmed_at = None
        inquiry.confirmed_fingerprint = None
        inquiry.snapshot = None
        s.flush()
    return inquiry


def create_order_from_inquiry(
    s: Session, actor: Actor, inquiry_id: UUID, *,
    number: str, counterparty_id: UUID, legal_entity_id: UUID, vat_rate: Decimal, price_net: Decimal,
) -> Order:
    with s.begin_nested():
        inquiry = require_inquiry(s, inquiry_id, for_update=True)
        require_open_inquiry(inquiry)
        if inquiry.status != InquiryStatus.CONFIRMED or inquiry.snapshot is None:
            raise InquiryNotConfirmed()
        snapshot = inquiry.snapshot
        quote = snapshot["quote"]
        low, high = quote["total_min"], quote["total_max"]
        if not price_net.is_finite() or price_net <= 0 or not Decimal(low) <= price_net <= Decimal(high):
            raise PriceOutsideQuote(detail={"min": low, "max": high})

        parts = inquiry_parts(s, inquiry_id)
        # Подтверждённый снимок мог сохранить позицию, масса которой округляется до нуля.
        positions, _ = resolve_part_masses(
            positions_from_json(snapshot["positions"]), parts, elements_from_json(inquiry.elements),
            allow_small_mass=True,
        )
        tonnage = tuple(position for position in positions if isinstance(position, TonnagePosition))
        mass_t = checked_total_mass_t(tonnage) if tonnage else None
        order = orders.create_order(
            s, actor, number=number, counterparty_id=counterparty_id, legal_entity_id=legal_entity_id,
            vat_rate=vat_rate, price_net=price_net, title=inquiry.title, estimate_date=inquiry.inquiry_date, mass_t=mass_t,
        )
        if parts:
            materials.replace_order_parts(s, actor, order.id, parts)
        lines = [CostLine(line.kind, line.amount) for line in other_lines_from_json(snapshot["other_lines"])]
        if lines:
            orders.replace_cost_lines(s, actor, order.id, lines)
        with acting(s, actor, action="inquiry.create_order"):
            inquiry.outcome = InquiryOutcome.ORDER
            inquiry.outcome_at = datetime.now(timezone.utc)
            inquiry.order_id = order.id
            s.flush()
    return order


def close_inquiry(s: Session, actor: Actor, inquiry_id: UUID, *, outcome: InquiryOutcome, reason: str) -> Inquiry:
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    require_open_inquiry(inquiry)
    if outcome not in (InquiryOutcome.CLIENT_DECLINED, InquiryOutcome.SHOP_DECLINED):
        raise inquiry_error("outcome", "invalid")
    if not reason.strip():
        raise inquiry_error("reason", "empty")
    validate_inquiry_text(reason, "reason")
    snapshot = inquiry.snapshot if inquiry.snapshot is not None else inquiry_state(s, inquiry_id)
    with acting(s, actor, action="inquiry.close"):
        inquiry.snapshot = snapshot
        inquiry.outcome = outcome
        inquiry.outcome_reason = reason
        inquiry.outcome_at = datetime.now(timezone.utc)
        s.flush()
    return inquiry
