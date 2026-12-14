"""Сервис коммерческих предложений: версии, выпуск, отправка, принятие и отказ."""

from __future__ import annotations

import copy
from dataclasses import dataclass
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo

from psycopg.errors import UniqueViolation
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.country import get_package
from bulat.db.models import Counterparty, Inquiry, JournalEntry, LegalEntity, Offer, Order, ShopSettings
from bulat.domain import InquiryStatus, OfferStatus
from bulat.errors import (
    InquiryNotConfirmed,
    InvalidVatRate,
    NotFound,
    OfferAlreadyAccepted,
    OfferDeclineReasonRequired,
    OfferDraftExists,
    OfferExpired,
    OfferIncomplete,
    OfferLegalEntityRequired,
    OfferNotAcceptable,
    OfferNotDeclinable,
    OfferNotDraft,
    OfferNotFound,
    OfferNotIssued,
    OfferNotSendable,
    OfferRevisionConflict,
    OfferStale,
    PriceOutsideQuote,
)
from bulat.journal import _FRAME_KEY, Actor, acting
from bulat.money import q2
from bulat.offers.documents import OfferDocumentData
from bulat.offers.pricing import check_terms, split_client_lines, vat_amounts
from bulat.offers.requisites import (
    COUNTERPARTY_FIELDS,
    missing_counterparty,
    missing_legal,
    warnings_counterparty,
    warnings_legal,
)
from bulat.services import orders
from bulat.services.inquiry_metal import require_inquiry, require_open_inquiry
from bulat.services.inquiry_review import create_order_from_inquiry
from bulat.services.settings import get_shop


class _Unset:
    pass


UNSET = _Unset()


@dataclass(frozen=True)
class OfferUpdate:
    revision: int
    price_net: Decimal | None | _Unset = UNSET
    vat_rate: Decimal | None | _Unset = UNSET
    valid_until: date | None | _Unset = UNSET
    lead_time: str | None | _Unset = UNSET
    payment_terms: list[dict[str, Any]] | None | _Unset = UNSET
    note: str | None | _Unset = UNSET
    counterparty_id: UUID | None | _Unset = UNSET


def _lock_offer(s: Session, offer_id: UUID) -> Offer:
    offer = s.scalar(
        select(Offer).where(Offer.id == offer_id).with_for_update().execution_options(populate_existing=True)
    )
    if offer is None:
        raise OfferNotFound()
    return offer


def _lock_inquiry_and_offer(s: Session, offer_id: UUID) -> tuple[Inquiry, Offer]:
    inquiry_id = s.scalar(select(Offer.inquiry_id).where(Offer.id == offer_id))
    if inquiry_id is None:
        raise OfferNotFound()
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    return inquiry, _lock_offer(s, offer_id)


def shop_today(s: Session) -> date:
    """Текущая дата в часовом поясе цеха (до настройки цеха — UTC)."""
    shop = s.get(ShopSettings, 1)
    tz = ZoneInfo(shop.timezone) if shop is not None else timezone.utc
    return datetime.now(tz).date()


def _require_legal_entity(s: Session, legal_entity_id: UUID, *, for_update: bool = False) -> LegalEntity:
    query = select(LegalEntity).where(LegalEntity.id == legal_entity_id).execution_options(populate_existing=True)
    if for_update:
        query = query.with_for_update()
    entity = s.scalar(query)
    if entity is None:
        raise NotFound()
    return entity


def _validate_price_in_quote(snapshot: dict[str, Any], price_net: Decimal) -> Decimal:
    quote = snapshot["quote"]
    low, high = quote["total_min"], quote["total_max"]
    if not price_net.is_finite() or not (Decimal(low) <= price_net <= Decimal(high)):
        raise PriceOutsideQuote(detail={"min": low, "max": high})
    return q2(price_net)


def _validate_vat_rate(s: Session, legal_entity: LegalEntity, vat_rate: Decimal) -> Decimal:
    if not vat_rate.is_finite() or vat_rate < Decimal(0) or vat_rate > Decimal(1):
        raise InvalidVatRate()
    package = get_package(get_shop(s).country)
    if not package.is_vat_payer(legal_entity.vat_mode) and vat_rate != Decimal(0):
        raise InvalidVatRate()
    return vat_rate


def _next_offer_number(s: Session, legal_entity_id: UUID, year: int) -> str:
    prefix = f"КП-{year}-"
    numbers = s.scalars(
        select(Offer.number).where(Offer.legal_entity_id == legal_entity_id, Offer.number.like(f"{prefix}%"))
    ).all()
    suffixes = []
    for number in numbers:
        tail = number[len(prefix):]
        if tail.isascii() and tail.isdigit():
            suffixes.append(int(tail))
    return f"{prefix}{max(suffixes, default=0) + 1}"


def _journal_unchanged_offer(s: Session, offer: Offer) -> None:
    if s.is_modified(offer, include_collections=False):
        return
    frame = s.info.get(_FRAME_KEY)
    s.add(JournalEntry(
        actor=s.info["bulat.actor"].label(),
        action=s.info["bulat.action"],
        entity=Offer.__tablename__,
        entity_id=str(offer.id),
        before={},
        after={},
        reason=frame.reason if frame else None,
        source_doc=frame.source_doc if frame else None,
    ))


def missing_for_issue(s: Session, offer: Offer) -> list[str]:
    """Возвращает перечень полей и реквизитов, которых не хватает для выпуска КП."""
    missing: list[str] = []
    if offer.price_net is None:
        missing.append("price_net")
    if offer.vat_rate is None:
        missing.append("vat_rate")
    if offer.valid_until is None:
        missing.append("valid_until")
    if not offer.payment_terms:
        missing.append("payment_terms")
    legal_entity = s.get(LegalEntity, offer.legal_entity_id)
    if legal_entity is None:
        missing.append("legal_entity")
    else:
        missing.extend(f"legal.{field}" for field in missing_legal(legal_entity))
    if offer.counterparty_id is None:
        missing.append("counterparty_id")
    else:
        counterparty = s.get(Counterparty, offer.counterparty_id)
        if counterparty is None:
            missing.append("counterparty_id")
        else:
            missing.extend(f"counterparty.{field}" for field in missing_counterparty(counterparty))
    return missing


def warnings_for_issue(s: Session, offer: Offer) -> list[str]:
    """Возвращает реквизиты, которых нет, но без которых КП выпускается (ИНН сторон): предупреждение, не блокер."""
    warnings: list[str] = []
    legal_entity = s.get(LegalEntity, offer.legal_entity_id)
    if legal_entity is not None:
        warnings.extend(f"legal.{field}" for field in warnings_legal(legal_entity))
    if offer.counterparty_id is not None:
        counterparty = s.get(Counterparty, offer.counterparty_id)
        if counterparty is not None:
            warnings.extend(f"counterparty.{field}" for field in warnings_counterparty(counterparty))
    return warnings


def _price_in_quote(snapshot: dict[str, Any], price_net: Decimal | None) -> Decimal | None:
    if price_net is None:
        return None
    try:
        return _validate_price_in_quote(snapshot, price_net)
    except PriceOutsideQuote:
        return None


def _draft_is_current(offer: Offer, inquiry: Any) -> bool:
    """Черновик актуален, если отпечаток и юрлицо совпадают с подтверждённой заявкой (контрагента правят в самом КП)."""
    return (
        offer.fingerprint == inquiry.confirmed_fingerprint
        and offer.legal_entity_id == inquiry.legal_entity_id
    )


def create_offer(
    s: Session,
    actor: Actor,
    inquiry_id: UUID,
    *,
    vat_rate: Decimal | None = None,
) -> Offer:
    """Создаёт черновик КП (версия 1 или следующая) по подтверждённой заявке."""
    inquiry = require_inquiry(s, inquiry_id, for_update=True)
    require_open_inquiry(inquiry)
    if inquiry.status != InquiryStatus.CONFIRMED or inquiry.snapshot is None or inquiry.confirmed_fingerprint is None:
        raise InquiryNotConfirmed()
    if inquiry.legal_entity_id is None:
        raise OfferLegalEntityRequired()

    legal_entity = _require_legal_entity(s, inquiry.legal_entity_id, for_update=True)
    if vat_rate is not None:
        vat_rate = _validate_vat_rate(s, legal_entity, vat_rate)

    existing = list(s.scalars(
        select(Offer)
        .where(Offer.inquiry_id == inquiry_id)
        .order_by(Offer.version.desc())
        .execution_options(populate_existing=True)
    ).all())
    draft = next((item for item in existing if item.status is OfferStatus.DRAFT), None)
    if draft is not None and _draft_is_current(draft, inquiry):
        raise OfferDraftExists()

    remaining = [item for item in existing if draft is None or item.id != draft.id]
    carried_vat_rate = vat_rate if vat_rate is not None else (draft.vat_rate if draft is not None else None)
    carried_price_net = _price_in_quote(inquiry.snapshot, draft.price_net) if draft is not None else None

    try:
        with s.begin_nested(), acting(s, actor, action="offer.create"):
            if draft is not None:
                # Устаревший черновик заменяется в той же транзакции, освобождая свою версию и слот черновика.
                carried_valid_until = draft.valid_until
                carried_lead_time = draft.lead_time
                carried_payment_terms = copy.deepcopy(draft.payment_terms)
                carried_note = draft.note
                s.delete(draft)
                s.flush()
            else:
                carried_valid_until = None
                carried_lead_time = None
                carried_payment_terms = []
                carried_note = None

            if remaining and remaining[0].legal_entity_id == legal_entity.id:
                number = remaining[0].number
            else:  # первая линия или заявка сменила юрлицо: номер из счётчика текущего юрлица
                number = _next_offer_number(s, legal_entity.id, inquiry.inquiry_date.year)
            version = remaining[0].version + 1 if remaining else 1

            offer = Offer(
                inquiry_id=inquiry.id,
                legal_entity_id=legal_entity.id,
                counterparty_id=inquiry.counterparty_id,
                number=number,
                version=version,
                status=OfferStatus.DRAFT,
                snapshot=copy.deepcopy(inquiry.snapshot),
                fingerprint=inquiry.confirmed_fingerprint,
                price_net=carried_price_net,
                vat_rate=carried_vat_rate,
                valid_until=carried_valid_until,
                lead_time=carried_lead_time,
                payment_terms=carried_payment_terms,
                note=carried_note,
                created_by=actor.label(),
            )
            s.add(offer)
            s.flush()
    except IntegrityError as error:
        original = error.orig
        if isinstance(original, UniqueViolation) and original.diag.constraint_name == "uq_offers_draft":
            raise OfferDraftExists() from None
        raise
    return offer


def _clean_text(value: str | None) -> str | None:
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def update_offer(s: Session, actor: Actor, offer_id: UUID, data: OfferUpdate) -> Offer:
    """Обновляет поля черновика КП; пустое значение стирает поле."""
    offer = _lock_offer(s, offer_id)
    if offer.status is not OfferStatus.DRAFT:
        raise OfferNotDraft()
    if offer.revision != data.revision:
        raise OfferRevisionConflict(offer.revision)

    updates: dict[str, Any] = {}
    if not isinstance(data.price_net, _Unset):
        updates["price_net"] = (
            None if data.price_net is None else _validate_price_in_quote(offer.snapshot, data.price_net)
        )
    if not isinstance(data.vat_rate, _Unset):
        if data.vat_rate is None:
            updates["vat_rate"] = None
        else:
            legal_entity = _require_legal_entity(s, offer.legal_entity_id)
            updates["vat_rate"] = _validate_vat_rate(s, legal_entity, data.vat_rate)
    if not isinstance(data.valid_until, _Unset):
        updates["valid_until"] = data.valid_until
    if not isinstance(data.lead_time, _Unset):
        updates["lead_time"] = _clean_text(data.lead_time)
    if not isinstance(data.note, _Unset):
        updates["note"] = _clean_text(data.note)
    if not isinstance(data.payment_terms, _Unset):
        updates["payment_terms"] = [] if not data.payment_terms else check_terms(data.payment_terms)
    if not isinstance(data.counterparty_id, _Unset):
        if data.counterparty_id is not None and s.get(Counterparty, data.counterparty_id) is None:
            raise NotFound()
        updates["counterparty_id"] = data.counterparty_id

    with s.begin_nested(), acting(s, actor, action="offer.update"):
        for field, value in updates.items():
            if getattr(offer, field) != value:
                setattr(offer, field, value)
        if s.is_modified(offer, include_collections=False):
            offer.revision += 1
        _journal_unchanged_offer(s, offer)
        s.flush()
    return offer


def issue_offer(s: Session, actor: Actor, offer_id: UUID) -> Offer:
    """Выпускает черновик КП, заменяя прежние выпущенные/отправленные версии линии."""
    inquiry, offer = _lock_inquiry_and_offer(s, offer_id)

    if offer.status is not OfferStatus.DRAFT:
        raise OfferNotDraft()
    if (
        inquiry.outcome is not None
        or inquiry.status != InquiryStatus.CONFIRMED
        or not _draft_is_current(offer, inquiry)
    ):
        raise OfferStale()

    missing = missing_for_issue(s, offer)
    if missing:
        raise OfferIncomplete(detail={"missing": missing})

    assert offer.price_net is not None and offer.vat_rate is not None
    _validate_price_in_quote(offer.snapshot, offer.price_net)
    legal_entity = _require_legal_entity(s, offer.legal_entity_id)
    _validate_vat_rate(s, legal_entity, offer.vat_rate)
    check_terms(offer.payment_terms)

    with s.begin_nested(), acting(s, actor, action="offer.issue"):
        previous = list(s.scalars(
            select(Offer)
            .where(
                Offer.inquiry_id == offer.inquiry_id,
                Offer.id != offer.id,
                Offer.status.in_((OfferStatus.ISSUED, OfferStatus.SENT)),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        ).all())
        for prev in previous:
            prev.status = OfferStatus.REPLACED
        offer.snapshot = {**offer.snapshot, "parties": _parties_now(s, offer, legal_entity)}
        offer.status = OfferStatus.ISSUED
        offer.issued_by = actor.label()
        offer.issued_at = datetime.now(timezone.utc)
        s.flush()
    return offer


def _require_unexpired(offer: Offer, today: date) -> None:
    if offer.valid_until is not None and offer.valid_until < today:
        raise OfferExpired()


def send_offer(s: Session, actor: Actor, offer_id: UUID, *, note: str | None) -> Offer:
    """Отмечает отправку выпущенного КП со свободной заметкой человека."""
    _, offer = _lock_inquiry_and_offer(s, offer_id)
    if offer.status is not OfferStatus.ISSUED:
        raise OfferNotSendable()
    _require_unexpired(offer, shop_today(s))
    with s.begin_nested(), acting(s, actor, action="offer.send"):
        offer.status = OfferStatus.SENT
        offer.sent_at = datetime.now(timezone.utc)
        offer.sent_by = actor.label()
        offer.sent_note = _clean_text(note)
        s.flush()
    return offer


def accept_offer(s: Session, actor: Actor, offer_id: UUID, *, number: str) -> tuple[Offer, Order]:
    """Принимает КП, атомарно создавая заказ, график оплаты и исход заявки (повтор — тот же заказ)."""
    offer, order, _ = accept_offer_once(s, actor, offer_id, number=number)
    return offer, order


def accept_offer_once(s: Session, actor: Actor, offer_id: UUID, *, number: str) -> tuple[Offer, Order, bool]:
    """Как accept_offer, третье значение — заказ создан этим вызовом (False — повтор того же принятия).

    Повтор с тем же номером заказа возвращает уже созданный заказ без записей; с другим номером —
    offer_already_accepted с `detail.order_id` (спека §9 п. 4).
    """
    inquiry, offer = _lock_inquiry_and_offer(s, offer_id)
    if offer.status is OfferStatus.ACCEPTED:
        order = s.get(Order, offer.order_id)
        if order is not None and order.number == number:
            return offer, order, False
        raise OfferAlreadyAccepted(detail={"order_id": str(offer.order_id)})
    if offer.status not in (OfferStatus.ISSUED, OfferStatus.SENT):
        raise OfferNotAcceptable()
    today = shop_today(s)
    _require_unexpired(offer, today)
    if (
        inquiry.status != InquiryStatus.CONFIRMED
        or inquiry.outcome is not None
        or not _draft_is_current(offer, inquiry)
    ):
        raise OfferStale()

    terms = check_terms(offer.payment_terms)
    stages: list[orders.PaymentStageInput] = []
    used_share = Decimal(0)
    for i, term in enumerate(terms, start=1):
        share = Decimal(1) - used_share if i == len(terms) else Decimal(term["share"]) / 100
        stages.append(orders.PaymentStageInput(
            name=f"Этап {i}", share=share, due_date=today + timedelta(days=term["days"]),
        ))
        used_share += share

    assert offer.counterparty_id is not None and offer.price_net is not None and offer.vat_rate is not None
    with s.begin_nested():
        order = create_order_from_inquiry(
            s, actor, inquiry.id, number=number, counterparty_id=offer.counterparty_id,
            legal_entity_id=offer.legal_entity_id, vat_rate=offer.vat_rate, price_net=offer.price_net,
        )
        orders.replace_payment_stages(s, actor, order.id, stages)
        with acting(s, actor, action="offer.accept"):
            offer.status = OfferStatus.ACCEPTED
            offer.accepted_at = datetime.now(timezone.utc)
            offer.accepted_by = actor.label()
            offer.order_id = order.id
            s.flush()
    return offer, order, True


def decline_offer(s: Session, actor: Actor, offer_id: UUID, *, reason: str) -> Offer:
    """Фиксирует отказ клиента от версии КП, сохраняя заявку открытой."""
    _, offer = _lock_inquiry_and_offer(s, offer_id)
    if offer.status not in (OfferStatus.ISSUED, OfferStatus.SENT):
        raise OfferNotDeclinable()
    cleaned_reason = _clean_text(reason)
    if cleaned_reason is None:
        raise OfferDeclineReasonRequired()
    with s.begin_nested(), acting(s, actor, action="offer.decline"):
        offer.status = OfferStatus.DECLINED
        offer.declined_at = datetime.now(timezone.utc)
        offer.declined_by = actor.label()
        offer.decline_reason = cleaned_reason
        s.flush()
    return offer


def _parties_now(s: Session, offer: Offer, legal_entity: LegalEntity) -> dict[str, dict[str, Any]]:
    """Стороны КП: наименование, ИНН и реквизиты на момент вызова (при выпуске — копия в снимок)."""
    row = s.get(Counterparty, offer.counterparty_id) if offer.counterparty_id is not None else None
    return {
        "legal": {
            "name": legal_entity.name, "tax_id": legal_entity.tax_id,
            "requisites": dict(legal_entity.requisites or {}),
        },
        "counterparty": (
            # Контакты (лицо, телефон, примечание) в документы не идут — в снимок КП только поля документов.
            {"name": row.name, "tax_id": row.tax_id, "requisites": {
                key: value for key, value in (row.requisites or {}).items() if key in COUNTERPARTY_FIELDS
            }}
            if row is not None else {}
        ),
    }


def get_offer(s: Session, offer_id: UUID) -> Offer:
    """Возвращает КП по идентификатору или OfferNotFound."""
    offer = s.scalar(select(Offer).where(Offer.id == offer_id).execution_options(populate_existing=True))
    if offer is None:
        raise OfferNotFound()
    return offer


def list_offers(s: Session, inquiry_id: UUID) -> list[Offer]:
    """Возвращает версии КП по заявке в порядке убывания версии."""
    require_inquiry(s, inquiry_id)
    return list(s.scalars(
        select(Offer).where(Offer.inquiry_id == inquiry_id).order_by(Offer.version.desc())
    ).all())


_DOCUMENT_STATUSES = (
    OfferStatus.ISSUED,
    OfferStatus.SENT,
    OfferStatus.ACCEPTED,
    OfferStatus.DECLINED,
    OfferStatus.REPLACED,
)


def document_data(s: Session, offer_id: UUID) -> OfferDocumentData:
    """Собирает данные выпущенного КП, реквизитов сторон и клиентских строк для печати."""
    offer = get_offer(s, offer_id)
    if offer.status not in _DOCUMENT_STATUSES:
        raise OfferNotIssued()
    assert offer.price_net is not None and offer.vat_rate is not None
    snapshot = offer.snapshot or {}
    parties = snapshot.get("parties")
    if parties is None:  # выпущено до фиксации сторон: читаем текущий справочник
        parties = _parties_now(s, offer, _require_legal_entity(s, offer.legal_entity_id))
    legal = dict(parties["legal"])
    counterparty = dict(parties["counterparty"])
    inquiry_title = str((snapshot.get("inquiry") or {}).get("title") or "")
    client_lines = split_client_lines(
        snapshot.get("quote") or {},
        snapshot.get("positions") or [],
        offer.price_net,
        snapshot.get("other_lines") or [],
    )
    vat, gross = vat_amounts(offer.price_net, offer.vat_rate)
    return OfferDocumentData(
        offer=offer,
        legal=legal,
        counterparty=counterparty,
        inquiry_title=inquiry_title,
        client_lines=client_lines,
        vat=vat,
        gross=gross,
    )
