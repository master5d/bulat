from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bulat import domain
from bulat.db import models
from bulat.journal import Actor, acting
from factories import make_counterparty, make_legal_entity, make_shop


ACTOR = Actor("system", "test")
NOW = datetime(2026, 11, 28, 12, tzinfo=timezone.utc)
FINGERPRINT = "2" * 64
SNAPSHOT = {"quote": {"total_min": "1000.00", "total_max": "1200.00", "complete": True}, "positions": []}


def _acceptance_order(session, legal_entity):
    from bulat.services.orders import create_order
    return create_order(
        session, ACTOR, number="MODEL-1", legal_entity_id=legal_entity.id,
        counterparty_id=make_counterparty(session).id, title="Демо", price_net=Decimal("1000"),
        vat_rate=Decimal("0.20"), estimate_date=NOW.date(),
    )


@pytest.fixture
def inquiry(session):
    make_shop(session)
    with acting(session, ACTOR):
        row = models.Inquiry(
            number="IR-OFFER-1", inquiry_date=date(2026, 11, 28), client_name="Клиент Демо", title="Балка",
        )
        session.add(row)
        session.flush()
    return row


@pytest.fixture
def legal_entity(session):
    return make_legal_entity(session)


@pytest.fixture
def counterparty(session):
    return make_counterparty(session)


def _offer(inquiry_id, legal_entity_id, **overrides):
    fields = {
        "inquiry_id": inquiry_id,
        "legal_entity_id": legal_entity_id,
        "number": "КП-2026-1",
        "version": 1,
        "snapshot": SNAPSHOT,
        "fingerprint": FINGERPRINT,
        "created_by": "human:office",
    }
    return models.Offer(**(fields | overrides))


def test_offer_roundtrip_and_server_defaults(session, inquiry, legal_entity, counterparty):
    with acting(session, ACTOR):
        offer = _offer(
            inquiry.id,
            legal_entity.id,
            counterparty_id=counterparty.id,
            price_net=Decimal("1100.00"),
            vat_rate=Decimal("0.2000"),
            valid_until=date(2026, 12, 31),
            lead_time="15 рабочих дней",
            payment_terms=[{"share": "40.00", "days": 0}, {"share": "60.00", "days": 14}],
            note="Примечание",
        )
        session.add(offer)
        session.flush()

    offer_id = offer.id
    session.expunge_all()
    row = session.get(models.Offer, offer_id)
    assert row is not None
    assert row.status is domain.OfferStatus.DRAFT
    assert row.version == 1
    assert row.revision == 1
    assert row.number == "КП-2026-1"
    assert row.snapshot == SNAPSHOT
    assert row.fingerprint == FINGERPRINT
    assert row.price_net == Decimal("1100.00")
    assert row.vat_rate == Decimal("0.2000")
    assert row.valid_until == date(2026, 12, 31)
    assert row.lead_time == "15 рабочих дней"
    assert row.payment_terms == [{"share": "40.00", "days": 0}, {"share": "60.00", "days": 14}]
    assert row.note == "Примечание"
    assert row.created_by == "human:office"
    assert row.issued_by is None
    assert row.issued_at is None


def test_offer_server_defaults_after_issue(session, inquiry, legal_entity):
    with acting(session, ACTOR):
        first = _offer(
            inquiry.id,
            legal_entity.id,
            status=domain.OfferStatus.ISSUED,
            price_net=Decimal("1000.00"),
            vat_rate=Decimal("0.2000"),
            issued_by="human:office",
            issued_at=NOW,
        )
        session.add(first)
        session.flush()

    row = session.execute(text(
        "INSERT INTO offers (id, inquiry_id, legal_entity_id, number, version, snapshot, fingerprint, created_by) "
        "VALUES (:id, :inq, :le, 'КП-2026-1', 2, '{}', :fp, 'human:office') "
        "RETURNING status, payment_terms, revision"
    ), {"id": uuid4(), "inq": inquiry.id, "le": legal_entity.id, "fp": FINGERPRINT}).one()
    assert row == ("draft", [], 1)


@pytest.mark.parametrize("missing", ["issued_at", "issued_by", "price_net", "vat_rate"])
def test_issued_offer_rejects_missing_required_fields(session, inquiry, legal_entity, missing):
    fields = {
        "status": domain.OfferStatus.ISSUED,
        "price_net": Decimal("1000.00"),
        "vat_rate": Decimal("0.2000"),
        "issued_by": "human:office",
        "issued_at": NOW,
        missing: None,
    }
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, **fields))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_offers_issued_fields_present"


def test_second_draft_for_same_inquiry_rejected_by_partial_index(session, inquiry, legal_entity):
    with acting(session, ACTOR):
        session.add(_offer(inquiry.id, legal_entity.id, version=1))
        session.flush()
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, version=2))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_offers_draft"


def test_duplicate_inquiry_version_rejected(session, inquiry, legal_entity):
    with acting(session, ACTOR):
        session.add(_offer(
            inquiry.id,
            legal_entity.id,
            version=1,
            status=domain.OfferStatus.ISSUED,
            price_net=Decimal("1000.00"),
            vat_rate=Decimal("0.2000"),
            issued_by="human:office",
            issued_at=NOW,
        ))
        session.flush()
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, number="КП-2026-99", version=1))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_offers_inquiry_id"


def test_duplicate_legal_number_version_rejected(session, inquiry, legal_entity):
    with acting(session, ACTOR):
        other_inquiry = models.Inquiry(
            number="IR-OFFER-2", inquiry_date=date(2026, 11, 28), client_name="Клиент 2", title="Ферма",
        )
        session.add(other_inquiry)
        session.flush()
        session.add(_offer(inquiry.id, legal_entity.id, number="КП-2026-1", version=1))
        session.flush()
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(other_inquiry.id, legal_entity.id, number="КП-2026-1", version=1))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_offers_legal_entity_id"


@pytest.mark.parametrize(("assignment", "constraint"), [
    ("status = 'unknown', price_net = 1000, vat_rate = 0.2, issued_by = 'human:office', issued_at = now()",
     "ck_offers_status_known"),
    ("version = 0", "ck_offers_version_positive"),
    ("revision = 0", "ck_offers_revision_positive"),
    ("price_net = -1", "ck_offers_price_nonnegative"),
    ("vat_rate = 1.5", "ck_offers_vat_rate_range"),
])
def test_offer_check_constraints(session, inquiry, legal_entity, assignment, constraint):
    with acting(session, ACTOR):
        offer = _offer(inquiry.id, legal_entity.id)
        session.add(offer)
        session.flush()
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested():
            session.execute(text(f"UPDATE offers SET {assignment} WHERE id = :id"), {"id": offer.id})
    assert exc.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("missing", ["accepted_at", "accepted_by", "order_id"])
def test_accepted_offer_requires_acceptance_fields(session, inquiry, legal_entity, missing):
    order = _acceptance_order(session, legal_entity)
    fields = dict(
        status=domain.OfferStatus.ACCEPTED, price_net=Decimal("1000"), vat_rate=Decimal("0.20"),
        issued_at=NOW, issued_by="human:office", accepted_at=NOW, accepted_by="human:office", order_id=order.id,
    )
    fields[missing] = None
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, **fields))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_offers_accepted_fields_present"


@pytest.mark.parametrize(("missing", "value"), [
    ("declined_at", None), ("declined_by", None), ("decline_reason", None),
    ("decline_reason", ""), ("decline_reason", "   "),
])
def test_declined_offer_requires_fields(session, inquiry, legal_entity, missing, value):
    fields = dict(
        status=domain.OfferStatus.DECLINED, price_net=Decimal("1000"), vat_rate=Decimal("0.20"),
        issued_at=NOW, issued_by="human:office", declined_at=NOW, declined_by="human:office", decline_reason="Отказ",
    )
    fields[missing] = value
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, **fields))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_offers_declined_fields_present"


def test_offer_acceptance_fields_roundtrip_and_unique_order(session, inquiry, legal_entity):
    order = _acceptance_order(session, legal_entity)
    fields = dict(
        status=domain.OfferStatus.ACCEPTED, price_net=Decimal("1000"), vat_rate=Decimal("0.20"),
        issued_at=NOW, issued_by="human:office", sent_at=NOW, sent_by="human:office", sent_note="Письмо",
        accepted_at=NOW, accepted_by="human:office", order_id=order.id,
    )
    with acting(session, ACTOR):
        offer = _offer(inquiry.id, legal_entity.id, **fields)
        session.add(offer)
        session.flush()
    offer_id = offer.id
    session.expunge_all()
    offer = session.get(models.Offer, offer_id)
    for name, value in fields.items():
        assert getattr(offer, name) == value
    assert offer.declined_at is None and offer.declined_by is None and offer.decline_reason is None
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, version=2, **fields))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "uq_offers_order"


def test_offer_order_must_exist(session, inquiry, legal_entity):
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_offer(inquiry.id, legal_entity.id, order_id=uuid4()))
            session.flush()
    assert exc.value.orig.diag.constraint_name == "fk_offers_order_id_orders"
