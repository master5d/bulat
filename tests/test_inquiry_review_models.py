from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bulat import domain
from bulat.db import models
from bulat.journal import Actor, acting
from factories import make_order, make_shop


ACTOR = Actor("system", "test")
NOW = datetime(2026, 11, 23, 12, tzinfo=timezone.utc)
FINGERPRINT = "1" * 64
CONFIRMATION = {
    "confirmed_by": "human:reviewer",
    "confirmed_at": NOW,
    "confirmed_fingerprint": FINGERPRINT,
    "snapshot": {"quote": {"complete": True}},
}


@pytest.fixture
def inquiry(session):
    with acting(session, ACTOR):
        row = models.Inquiry(
            number="IR-1", inquiry_date=date(2026, 11, 23), client_name="Demo", title="Frame",
        )
        session.add(row)
        session.flush()
    return row


def _part(inquiry_id, **overrides):
    fields = {
        "inquiry_id": inquiry_id, "position": 1, "profile": "Demo profile", "standard": "Demo standard",
        "steel": "Demo steel", "length_mm": 1250, "quantity": 2, "weight_kg": Decimal("3.125"), "marks": [],
    }
    return models.InquiryPart(**(fields | overrides))


def test_review_models_roundtrip_and_cascade(session, inquiry):
    order = make_order(session)
    with acting(session, ACTOR):
        inquiry.metal_mode = domain.MetalMode.CUSTOMER
        inquiry.metal_variant = "splice"
        inquiry.last_edited_by = "human:editor"
        inquiry.submitted_by = "human:editor"
        inquiry.submitted_at = NOW
        inquiry.review_note = "Checked"
        inquiry.status = domain.InquiryStatus.CONFIRMED
        for key, value in CONFIRMATION.items():
            setattr(inquiry, key, value)
        inquiry.outcome = domain.InquiryOutcome.ORDER
        inquiry.outcome_at = NOW
        inquiry.order_id = order.id
        part = _part(inquiry.id)
        plan = models.InquiryCuttingPlan(
            inquiry_id=inquiry.id, fingerprint=FINGERPRINT, computed_at=NOW, data={"weight_kg": "6.250"},
        )
        session.add_all([part, plan])
        session.flush()

    inquiry_id, part_id, order_id = inquiry.id, part.id, order.id
    session.expunge_all()
    row = session.get(models.Inquiry, inquiry_id)
    assert row.metal_mode is domain.MetalMode.CUSTOMER
    assert row.metal_variant == "splice"
    assert (row.last_edited_by, row.submitted_by, row.submitted_at, row.review_note) == (
        "human:editor", "human:editor", NOW, "Checked",
    )
    assert {key: getattr(row, key) for key in CONFIRMATION} == CONFIRMATION
    assert row.outcome is domain.InquiryOutcome.ORDER
    assert (row.outcome_at, row.order_id) == (NOW, order_id)
    part = session.get(models.InquiryPart, part_id)
    assert (part.inquiry_id, part.position, part.quantity, part.weight_kg) == (inquiry_id, 1, 2, Decimal("3.125"))
    plan = session.get(models.InquiryCuttingPlan, inquiry_id)
    assert (plan.fingerprint, plan.computed_at, plan.data) == (FINGERPRINT, NOW, {"weight_kg": "6.250"})

    with acting(session, ACTOR):
        session.delete(row)
        session.flush()
    session.expunge_all()
    assert session.get(models.InquiryPart, part_id) is None
    assert session.get(models.InquiryCuttingPlan, inquiry_id) is None
    assert session.get(models.Order, order_id) is not None


def test_declined_outcome_roundtrip(session, inquiry):
    with acting(session, ACTOR):
        inquiry.outcome = domain.InquiryOutcome.CLIENT_DECLINED
        inquiry.outcome_reason = "Demo reason"
        inquiry.outcome_at = NOW
        inquiry.snapshot = {"fingerprint": FINGERPRINT}
        session.flush()
    session.refresh(inquiry)
    assert inquiry.outcome is domain.InquiryOutcome.CLIENT_DECLINED
    assert inquiry.outcome_reason == "Demo reason"
    assert inquiry.order_id is None
    assert inquiry.snapshot == {"fingerprint": FINGERPRINT}
    assert inquiry.confirmed_by is inquiry.confirmed_at is inquiry.confirmed_fingerprint is None


def test_server_defaults(session):
    defaults = session.execute(text(
        "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
        "VALUES (:id, 'IR-SQL', '2026-11-23', 'Demo', 'Frame') "
        "RETURNING metal_mode, metal_variant, outcome"
    ), {"id": uuid4()}).one()
    assert defaults == ("shop", "no_splice", None)
    assert session.execute(text(
        "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
        "VALUES (1, 'Demo', 'Europe/Moscow', 'RU', 'RUB', '[]') RETURNING metal_markup"
    )).scalar_one() == Decimal("0")


@pytest.mark.parametrize(("overrides", "constraint"), [
    ({}, "uq_inquiry_parts_inquiry_id"),
    ({"position": 2, "length_mm": 0}, "ck_inquiry_parts_length_positive"),
    ({"position": 2, "quantity": 0}, "ck_inquiry_parts_quantity_positive"),
    ({"position": 2, "weight_kg": Decimal("-1")}, "ck_inquiry_parts_weight_nonnegative"),
    ({"position": 2, "weight_kg": Decimal("NaN")}, "ck_inquiry_parts_weight_nonnegative"),
])
def test_inquiry_part_constraints(session, inquiry, overrides, constraint):
    with acting(session, ACTOR):
        session.add(_part(inquiry.id))
        session.flush()
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            session.add(_part(inquiry.id, **overrides))
            session.flush()
    assert exc.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("missing", tuple(CONFIRMATION))
def test_inquiry_rejects_partial_confirmation(session, inquiry, missing):
    values = CONFIRMATION | {missing: None}
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            for key, value in values.items():
                setattr(inquiry, key, value)
            session.flush()
    constraint = "snapshot_required_for_confirmation_or_outcome" if missing == "snapshot" else "confirmed_all_or_none"
    assert exc.value.orig.diag.constraint_name == f"ck_inquiries_{constraint}"


@pytest.mark.parametrize("confirmed", [False, True])
def test_inquiry_rejects_json_null_snapshot(session, inquiry, confirmed):
    assignment = (
        "confirmed_by = 'human:demo', confirmed_at = now(), confirmed_fingerprint = :fingerprint"
        if confirmed else "outcome = 'client_declined', outcome_at = now()"
    )
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested():
            session.execute(text(
                f"UPDATE inquiries SET {assignment}, snapshot = 'null'::jsonb WHERE id = :id"
            ), {"id": inquiry.id, "fingerprint": FINGERPRINT})
    assert exc.value.orig.diag.constraint_name == "ck_inquiries_snapshot_required_for_confirmation_or_outcome"


@pytest.mark.parametrize(("assignment", "constraint"), [
    ("metal_variant = 'unknown'", "ck_inquiries_metal_variant_known"),
    ("metal_mode = 'unknown'", "ck_inquiries_metal_mode_known"),
    ("outcome = 'unknown', outcome_at = now(), snapshot = '{}'", "ck_inquiries_outcome_known"),
    ("outcome = 'order', outcome_at = now(), snapshot = '{}'", "ck_inquiries_outcome_order_link"),
    ("order_id = :order_id", "ck_inquiries_outcome_order_link"),
    ("outcome = 'shop_declined', outcome_at = now(), order_id = :order_id, snapshot = '{}'",
     "ck_inquiries_outcome_order_link"),
    ("outcome = 'client_declined', snapshot = '{}'", "ck_inquiries_outcome_at_present"),
    ("outcome_at = now()", "ck_inquiries_outcome_at_present"),
    ("outcome = 'client_declined', outcome_at = now()", "ck_inquiries_snapshot_required_for_confirmation_or_outcome"),
    ("snapshot = '{}'", "ck_inquiries_snapshot_required_for_confirmation_or_outcome"),
    ("snapshot = 'null'::jsonb", "ck_inquiries_snapshot_required_for_confirmation_or_outcome"),
])
def test_inquiry_constraints(session, inquiry, assignment, constraint):
    params = {"id": inquiry.id}
    if ":order_id" in assignment:
        params["order_id"] = make_order(session).id
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested():
            session.execute(text(f"UPDATE inquiries SET {assignment} WHERE id = :id"), params)
    assert exc.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("markup", [Decimal("-0.0001"), Decimal("NaN")])
def test_shop_metal_markup_constraints(session, markup):
    shop = make_shop(session)
    with pytest.raises(IntegrityError) as exc:
        with session.begin_nested(), acting(session, ACTOR):
            shop.metal_markup = markup
            session.flush()
    assert exc.value.orig.diag.constraint_name == "ck_shop_settings_metal_markup_nonnegative"
