from dataclasses import asdict, replace
from datetime import date
from decimal import Decimal
from uuid import UUID

from psycopg.errors import ForeignKeyViolation, UniqueViolation
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.api.schemas import InquiryCreateInput, InquiryUpdate
from bulat.api.serialize import inquiry_list_payload, inquiry_payload, inquiry_review_payload
from bulat.db.models import Counterparty, Inquiry, LegalEntity
from bulat.errors import DuplicateInquiryNumber, InquiryInvalid, NotFound
from bulat.intake.elements import elements_from_json
from bulat.journal import Actor, acting
from bulat.quoting import (
    InquiryHeader, InquiryInput, References, factor_from_value, header_from_values, inquiry_fingerprint, price_inquiry,
    quote_to_json, used_refs,
)
from bulat.quoting.model import (
    checked_total_mass_t, other_lines_from_json, other_lines_to_json, positions_from_json, positions_to_json,
)
from bulat.services.inquiry_metal import (
    MetalContext, editable_inquiry_parts, has_tonnage, inquiry_snapshot, journal_unchanged_inquiry, mark_masses, metal_context,
    position_facts, require_inquiry_revision, resolve_part_masses,
)
from bulat.services.quote_refs import references_on
from bulat.services.settings import get_shop


def _require_links(s: Session, counterparty_id: UUID | None, legal_entity_id: UUID | None) -> None:
    if counterparty_id is not None and s.get(Counterparty, counterparty_id) is None:
        raise NotFound()
    if legal_entity_id is not None and s.get(LegalEntity, legal_entity_id) is None:
        raise NotFound()


def _flush_inquiry(s: Session) -> None:
    try:
        s.flush()
    except IntegrityError as error:
        original = error.orig
        if isinstance(original, UniqueViolation) and original.diag.constraint_name == "uq_inquiries_number":
            raise DuplicateInquiryNumber() from None
        if isinstance(original, ForeignKeyViolation) and original.diag.constraint_name in {
            "fk_inquiries_counterparty_id_counterparties", "fk_inquiries_legal_entity_id_legal_entities",
        }:
            raise NotFound() from None
        raise


def create_inquiry(
    s: Session,
    actor: Actor,
    *,
    number: str,
    inquiry_date: date,
    client_name: str,
    title: str,
    counterparty_id: UUID | None = None,
    legal_entity_id: UUID | None = None,
    reply_due: date | None = None,
    note: str | None = None,
) -> Inquiry:
    header = header_from_values(number, client_name, title, note)
    _require_links(s, counterparty_id, legal_entity_id)
    inquiry = Inquiry(
        **asdict(header), inquiry_date=inquiry_date,
        counterparty_id=counterparty_id, legal_entity_id=legal_entity_id, reply_due=reply_due,
        load_factor=get_shop(s).load_factor_default, urgency_factor=Decimal("1.0000"),
        last_edited_by=actor.label(),
    )
    with s.begin_nested(), acting(s, actor, action="inquiry.create"):
        s.add(inquiry)
        _flush_inquiry(s)
    return inquiry


def check_inquiry_update(
    s: Session, inquiry_id: UUID, data: InquiryUpdate,
) -> tuple[Inquiry, InquiryHeader, InquiryInput]:
    header = header_from_values(data.number, data.client_name, data.title, data.note)
    inquiry, parts = editable_inquiry_parts(s, inquiry_id, for_update=True)
    require_inquiry_revision(inquiry, data.revision)
    entry = InquiryInput(
        data.inquiry_date, factor_from_value(data.load_factor, "load_factor"),
        factor_from_value(data.urgency_factor, "urgency_factor"),
        positions_from_json(data.positions), other_lines_from_json(data.other_lines),
        header=header,
    )
    positions, _ = resolve_part_masses(entry.positions, parts, elements_from_json(inquiry.elements))
    checked_total_mass_t(positions)
    price_inquiry(replace(entry, positions=positions), references_on(s, entry.inquiry_date))
    return inquiry, header, entry


def update_inquiry(s: Session, actor: Actor, inquiry_id: UUID, data: InquiryUpdate) -> Inquiry:
    inquiry, header, entry = check_inquiry_update(s, inquiry_id, data)
    _require_links(s, data.counterparty_id, data.legal_entity_id)
    fields = data.model_dump(include=set(InquiryCreateInput.model_fields))
    fields.update(asdict(header))
    try:
        before = inquiry_fingerprint(_stored_inquiry_input(inquiry))
    except InquiryInvalid:
        # Корректной правкой можно восстановить заявку с невалидными сохранёнными позициями.
        before = None
    with s.begin_nested(), acting(s, actor, action="inquiry.update"):
        for field, value in fields.items():
            setattr(inquiry, field, value)
        inquiry.load_factor = entry.load_factor
        inquiry.urgency_factor = entry.urgency_factor
        inquiry.positions = positions_to_json(entry.positions)
        if not has_tonnage(inquiry.positions):
            # Сумма металла без позиций по тоннажу в цену не входит и «спящей» не остаётся.
            inquiry.metal_manual_amount = None
        inquiry.other_lines = other_lines_to_json(entry.other_lines)
        if before != inquiry_fingerprint(entry):
            inquiry.last_edited_by = actor.label()
        if s.is_modified(inquiry, include_collections=False):
            inquiry.revision += 1
        journal_unchanged_inquiry(s, inquiry)
        _flush_inquiry(s)
    return inquiry


def _stored_inquiry_input(inquiry: Inquiry) -> InquiryInput:
    return InquiryInput(
        inquiry.inquiry_date, inquiry.load_factor, inquiry.urgency_factor,
        positions_from_json(inquiry.positions), other_lines_from_json(inquiry.other_lines),
        header=InquiryHeader(inquiry.number, inquiry.client_name, inquiry.title, inquiry.note),
    )


def _quote_input(metal: MetalContext, *, allow_small_mass: bool) -> tuple[InquiryInput, list[dict]]:
    entry = _stored_inquiry_input(metal.inquiry)
    positions, unassigned = resolve_part_masses(
        entry.positions, metal.parts, metal.elements, allow_small_mass=allow_small_mass,
    )
    return replace(entry, positions=positions, metal=metal.quote_input()), unassigned


def _references_changed(inquiry: Inquiry, entry: InquiryInput, refs: References) -> bool:
    snapshot = inquiry_snapshot(inquiry)
    if snapshot is None:
        return False
    baseline = inquiry.confirmed_fingerprint or snapshot["fingerprint"]
    return inquiry_fingerprint(entry, refs) != baseline


def state_from_context(s: Session, metal: MetalContext, *, allow_small_mass: bool = False) -> dict:
    inquiry = metal.inquiry
    entry, unassigned = _quote_input(metal, allow_small_mass=allow_small_mass)
    refs = references_on(s, entry.inquiry_date)
    snapshot = inquiry_snapshot(inquiry)
    current = {
        "inquiry": inquiry_payload(inquiry),
        "status": inquiry.status.value,
        "review": inquiry_review_payload(inquiry),
        "references_changed": _references_changed(inquiry, entry, refs),
    }
    if snapshot is not None:
        return {"position_facts": None, **snapshot, **current}
    return {
        **current,
        "positions": inquiry.positions,
        "position_facts": position_facts(entry.positions, metal.parts, metal.elements),
        "other_lines": inquiry.other_lines,
        "quote": quote_to_json(price_inquiry(entry, refs)),
        "fingerprint": inquiry_fingerprint(entry, refs),
        "references": used_refs(entry, refs),
        "metal": metal.state(unassigned),
        "unassigned_marks": unassigned,
    }


def inquiry_state(s: Session, inquiry_id: UUID, *, include_marks: bool = False) -> dict:
    context = metal_context(s, inquiry_id)
    # Ранее сохранённую позицию с округлённым нулём можно открыть и исправить.
    state = state_from_context(s, context, allow_small_mass=True)
    if include_marks and inquiry_snapshot(context.inquiry) is None:
        state["marks"] = mark_masses(context.parts, context.elements)
    return state


def list_inquiries(s: Session) -> list[dict]:
    inquiry_ids = s.scalars(select(Inquiry.id).order_by(Inquiry.inquiry_date.desc(), Inquiry.number)).all()
    refs_by_date: dict[date, References] = {}
    rows = []
    for inquiry_id in inquiry_ids:
        metal = metal_context(s, inquiry_id)
        entry, _ = _quote_input(metal, allow_small_mass=True)
        day = entry.inquiry_date
        if day not in refs_by_date:
            refs_by_date[day] = references_on(s, day)
        refs = refs_by_date[day]
        snapshot = inquiry_snapshot(metal.inquiry)
        quote = snapshot["quote"] if snapshot is not None else quote_to_json(price_inquiry(entry, refs))
        rows.append(inquiry_list_payload(
            metal.inquiry, quote, references_changed=_references_changed(metal.inquiry, entry, refs),
        ))
    return rows
