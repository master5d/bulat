from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select, text

from bulat.db.models import ActionStage, Inquiry, JournalEntry, Offer, Order, PaymentStage
from bulat.domain import InquiryOutcome, OfferStatus, UserRole
from bulat.errors import (
    BulatError,
    InquiryNotConfirmed,
    NotFound,
    OfferDraftExists,
    OfferIncomplete,
    OfferLegalEntityRequired,
    OfferNotDraft,
    OfferNotFound,
    OfferRevisionConflict,
    OfferStale,
    OfferTermsInvalid,
    PriceOutsideQuote,
)
from bulat.journal import Actor
from bulat.offers.pricing import ClientLine, check_terms, split_client_lines, vat_amounts
from bulat.services.offers import OfferUpdate, create_offer, get_offer, issue_offer, list_offers, update_offer
from bulat.services import offers as offers_service
from bulat.services.settings import create_legal_entity, set_counterparty_requisites, set_legal_requisites
from factories import SYS, make_counterparty, make_legal_entity
from test_inquiries import CREATE, TONNAGE, create, state, tariff, update
from test_inquiry_metal import expect, put_metal
from test_inquiry_review import confirm, submit
from test_offer_requisites import FULL_LEGAL_REQUISITES


OFFICE_ACTOR = Actor("human", "offer-office")


@pytest.fixture
def office(client_as):
    return client_as(UserRole.STAFF, login="offer-office")


@pytest.fixture
def reviewer(client_as):
    return client_as(UserRole.TECHNOLOGIST, login="offer-tech")


@pytest.fixture
def legal_entity(session, office):
    entity = make_legal_entity(session)
    set_legal_requisites(session, SYS, entity.id, FULL_LEGAL_REQUISITES)
    session.flush()
    return entity


@pytest.fixture
def counterparty(session, office):
    cp = make_counterparty(session)
    set_counterparty_requisites(session, SYS, cp.id, {"address": "г. Демо, ул. Заводская, д. 5"})
    session.flush()
    return cp


@pytest.fixture
def offer_tariffs(client, office):
    tariff(client, "2026-03-01", "100.00")
    resp = client.post("/api/v1/settings/tariffs", json={
        "product_type": TONNAGE["product_type"], "class_name": "Класс Б",
        "valid_from": "2026-03-01", "price_per_t": "200.00",
    })
    assert resp.status_code == 201, resp.text


def _create_priced_inquiry(office, *, number="OFF-1", inquiry_date="2026-03-15",
                           legal_entity_id=None, counterparty_id=None, positions=None):
    payload = {
        **CREATE,
        "number": number,
        "inquiry_date": inquiry_date,
        "legal_entity_id": str(legal_entity_id) if legal_entity_id else None,
        "counterparty_id": str(counterparty_id) if counterparty_id else None,
    }
    path = create(office, **payload)
    pos = positions or [
        TONNAGE,
        {**TONNAGE, "title": "Балка", "alt_class_name": "Класс Б", "mass_t": "3.000"},
    ]
    expect(update(office, path, inquiry_date=inquiry_date, number=number,
                  legal_entity_id=payload["legal_entity_id"],
                  counterparty_id=payload["counterparty_id"],
                  positions=pos))
    expect(put_metal(office, path, mode="shop", variant="no_splice", manual_amount="100.00"))
    return path


@pytest.fixture
def confirmed_inquiry(office, reviewer, offer_tariffs, legal_entity, counterparty):
    path = _create_priced_inquiry(
        office, legal_entity_id=legal_entity.id, counterparty_id=counterparty.id,
    )
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    return UUID(path.rsplit("/", 1)[1]), path


# --- Pure pricing functions (no DB) ---


def test_vat_amounts():
    assert vat_amounts(Decimal("1000.00"), Decimal("0.20")) == (Decimal("200.00"), Decimal("1200.00"))
    assert vat_amounts(Decimal("10.03"), Decimal("0.20")) == (Decimal("2.01"), Decimal("12.04"))
    assert vat_amounts(Decimal("500.00"), Decimal("0")) == (Decimal("0.00"), Decimal("500.00"))


def test_check_terms_valid_and_invalid():
    assert check_terms([{"share": 40, "days": 0}, {"share": "60", "days": 14}]) == [
        {"share": "40.00", "days": 0},
        {"share": "60.00", "days": 14},
    ]
    assert check_terms([{"share": Decimal("33.33"), "days": 0}, {"share": "33.33", "days": 7},
                        {"share": "33.34", "days": 30}]) == [
        {"share": "33.33", "days": 0},
        {"share": "33.33", "days": 7},
        {"share": "33.34", "days": 30},
    ]
    assert check_terms([{"share": "100", "days": 3650}]) == [{"share": "100.00", "days": 3650}]
    for bad in (
        [],
        [{"share": "40", "days": 0}, {"share": "40", "days": 10}],
        [{"share": "100", "days": -1}],
        [{"share": "0", "days": 0}, {"share": "100", "days": 0}],
        [{"share": "10", "days": i} for i in range(13)],
        [{"share": "33.333", "days": 0}, {"share": "66.667", "days": 5}],
        [{"share": "100", "days": True}],
        [{"share": "100", "days": 3651}],
        [{"share": "100", "days": 10**9}],
    ):
        with pytest.raises(OfferTermsInvalid) as exc:
            check_terms(bad)
        assert exc.value.code == "offer_terms_invalid"
        assert exc.value.http_status == 422


def test_split_client_lines_three_positions_with_remainder():
    quote = {
        "positions": [
            {"index": 1, "total_min": "100.00", "total_max": "100.00"},
            {"index": 2, "total_min": "100.00", "total_max": "100.00"},
            {"index": 3, "total_min": "100.00", "total_max": "100.00"},
        ],
        "work": [],
        "metal_total": "250.00",
        "other": [{"label": "other", "amount_max": "50.00"}],
    }
    other_lines = [{"kind": "subcontract", "amount": "50.00", "note": "Оцинковка"}]
    positions = [{"title": "Опора"}, {"title": "Балка"}, {"title": "Колонна"}]
    price_net = Decimal("400.00")  # work_budget = 400 - 250 - 50 = 100.00
    lines = split_client_lines(quote, positions, price_net, other_lines)
    assert lines == [
        ClientLine("work", "Опора", Decimal("33.33")),
        ClientLine("work", "Балка", Decimal("33.33")),
        ClientLine("work", "Колонна", Decimal("33.34")),
        ClientLine("metal", "Металл", Decimal("250.00")),
        ClientLine("other", "Субподряд: Оцинковка", Decimal("50.00")),
    ]
    assert sum((line.amount for line in lines), Decimal("0.00")) == price_net


def test_split_client_lines_other_label_fallback_and_zero_weight_skipped():
    quote = {
        "positions": [
            {"index": 1, "total_min": "0.00", "total_max": "0.00"},
            {"index": 2, "total_min": "100.00", "total_max": "100.00"},
            {"index": 3, "total_min": "0.00", "total_max": "0.00"},
        ],
        "work": [],
        "metal_total": "0.00",
        "other": [
            {"label": "other", "amount_max": "20.00"},
            {"label": "other", "amount_max": "30.00"},
            {"label": "other", "amount_max": "40.00"},
            {"label": "Игнор", "amount_max": "10.00"},
        ],
    }
    other_lines = [
        {"kind": "materials", "amount": "20.00", "note": "   "},
        {"kind": "purchased", "amount": "30.00", "note": "Метизы"},
        {"kind": "logistics", "amount": "40.00", "note": "Доставка"},
        {"kind": "unknown_kind", "amount": "10.00", "note": None},
    ]
    positions = [{"title": "Нулевая 1"}, {"title": "Балка"}, {"title": "Нулевая 2"}]
    price_net = Decimal("300.00")
    lines = split_client_lines(quote, positions, price_net, other_lines)
    assert lines == [
        ClientLine("work", "Балка", Decimal("200.00")),
        ClientLine("other", "Материалы", Decimal("20.00")),
        ClientLine("other", "Покупные изделия: Метизы", Decimal("30.00")),
        ClientLine("other", "Логистика: Доставка", Decimal("40.00")),
        ClientLine("other", "Прочее", Decimal("10.00")),
    ]
    assert sum((line.amount for line in lines), Decimal("0.00")) == price_net


def test_split_client_lines_zero_weights_and_zero_metal():
    quote = {
        "positions": [
            {"index": 1, "total_min": "0.00", "total_max": "0.00"},
            {"index": 2, "total_min": "0.00", "total_max": "0.00"},
        ],
        "work": [],
        "metal_total": "0.00",
        "other": [{"label": "other", "amount_max": "120.00"}],
    }
    other_lines = [{"kind": "unknown", "amount": "120.00"}]
    positions = [{"title": "Позиция 1"}, {"title": "Позиция 2"}]
    price_net = Decimal("500.00")
    lines = split_client_lines(quote, positions, price_net, other_lines)
    assert lines == [
        ClientLine("work", "Работы", Decimal("380.00")),
        ClientLine("other", "Прочее", Decimal("120.00")),
    ]
    assert all(line.kind != "metal" for line in lines)
    assert sum((line.amount for line in lines), Decimal("0.00")) == price_net


def test_split_client_lines_includes_inquiry_work():
    quote = {
        "positions": [
            {"index": 1, "total_min": "200.00", "total_max": "200.00"},
        ],
        "work": [{"amount_min": "100.00", "amount_max": "100.00"}],
        "metal_total": "0.00",
        "other": [],
    }
    lines = split_client_lines(quote, [{"title": "Ферма"}], Decimal("330.00"), [])
    assert lines == [
        ClientLine("work", "Ферма", Decimal("220.00")),
        ClientLine("work", "Работы по заявке", Decimal("110.00")),
    ]
    assert sum((line.amount for line in lines), Decimal("0.00")) == Decimal("330.00")


# --- Service & lifecycle tests ---


def test_create_offer_requires_confirmed_and_legal_entity(office, reviewer, session, offer_tariffs, legal_entity):
    path = _create_priced_inquiry(office, legal_entity_id=legal_entity.id)
    unconfirmed_id = UUID(path.rsplit("/", 1)[1])
    with pytest.raises(InquiryNotConfirmed) as exc:
        create_offer(session, OFFICE_ACTOR, unconfirmed_id)
    assert exc.value.code == "inquiry_not_confirmed"

    no_le_path = _create_priced_inquiry(office, number="OFF-NOLE", legal_entity_id=None)
    submit(office, no_le_path)
    confirm(reviewer, no_le_path, state(reviewer, no_le_path))
    no_le_id = UUID(no_le_path.rsplit("/", 1)[1])
    with pytest.raises(OfferLegalEntityRequired) as exc_le:
        create_offer(session, OFFICE_ACTOR, no_le_id)
    assert exc_le.value.code == "offer_legal_entity_required"


def test_offer_numbering_and_versions(office, reviewer, session, offer_tariffs, legal_entity, counterparty):
    path1 = _create_priced_inquiry(
        office, number="OFF-N1", inquiry_date="2026-03-15",
        legal_entity_id=legal_entity.id, counterparty_id=counterparty.id,
    )
    submit(office, path1)
    confirm(reviewer, path1, state(reviewer, path1))
    inq1_id = UUID(path1.rsplit("/", 1)[1])

    path2 = _create_priced_inquiry(
        office, number="OFF-N2", inquiry_date="2026-04-01",
        legal_entity_id=legal_entity.id, counterparty_id=counterparty.id,
    )
    submit(office, path2)
    confirm(reviewer, path2, state(reviewer, path2))
    inq2_id = UUID(path2.rsplit("/", 1)[1])

    other_le = create_legal_entity(
        session, SYS, name="ООО Другое", tax_id="0012345673", tax_branch_code="001601002", vat_mode="vat",
    )
    path3 = _create_priced_inquiry(
        office, number="OFF-N3", inquiry_date="2026-04-02",
        legal_entity_id=other_le.id, counterparty_id=counterparty.id,
    )
    submit(office, path3)
    confirm(reviewer, path3, state(reviewer, path3))
    inq3_id = UUID(path3.rsplit("/", 1)[1])

    o1 = create_offer(session, OFFICE_ACTOR, inq1_id)
    assert (o1.number, o1.version, o1.counterparty_id) == ("КП-2026-1", 1, counterparty.id)

    with pytest.raises(OfferDraftExists) as exc:
        create_offer(session, OFFICE_ACTOR, inq1_id)
    assert exc.value.code == "offer_draft_exists"

    o2 = create_offer(session, OFFICE_ACTOR, inq2_id)
    assert (o2.number, o2.version) == ("КП-2026-2", 1)

    o3 = create_offer(session, OFFICE_ACTOR, inq3_id)
    assert (o3.number, o3.version) == ("КП-2026-1", 1)

    # Issue v1 of inquiry 1, then create v2 -> keeps same number!
    low = Decimal(o1.snapshot["quote"]["total_min"])
    o1 = update_offer(session, OFFICE_ACTOR, o1.id, OfferUpdate(
        revision=o1.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    o1 = issue_offer(session, OFFICE_ACTOR, o1.id)
    assert o1.status is OfferStatus.ISSUED

    o1_v2 = create_offer(session, OFFICE_ACTOR, inq1_id)
    assert (o1_v2.number, o1_v2.version) == ("КП-2026-1", 2)
    assert [o.version for o in list_offers(session, inq1_id)] == [2, 1]


def test_update_offer_bounds_terms_erasure_and_non_draft(session, confirmed_inquiry):
    inq_id, _ = confirmed_inquiry
    offer = create_offer(session, OFFICE_ACTOR, inq_id)
    low = Decimal(offer.snapshot["quote"]["total_min"])
    high = Decimal(offer.snapshot["quote"]["total_max"])
    assert high > low

    with pytest.raises(PriceOutsideQuote) as exc_high:
        update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
            revision=offer.revision, price_net=high + Decimal("0.01"),
        ))
    assert exc_high.value.code == "price_outside_quote"
    assert exc_high.value.detail == {"min": str(low), "max": str(high)}

    with pytest.raises(OfferTermsInvalid):
        update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
            revision=offer.revision, payment_terms=[{"share": "40", "days": 0}, {"share": "40", "days": 10}],
        ))

    with pytest.raises(OfferRevisionConflict) as exc_rev:
        update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
            revision=offer.revision + 1, note="старая ревизия",
        ))
    assert (exc_rev.value.http_status, exc_rev.value.code, exc_rev.value.detail) == (
        409, "offer_revision_conflict", {"revision": offer.revision},
    )

    updated = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        lead_time="10 дней",
        payment_terms=[{"share": "100", "days": 0}],
        note="Черновик примечание",
    ))
    assert updated.revision == 2
    assert (updated.price_net, updated.lead_time, updated.note) == (low, "10 дней", "Черновик примечание")

    # Empty values erase fields.
    erased = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=updated.revision, lead_time="   ", note="", payment_terms=[],
    ))
    assert erased.lead_time is None
    assert erased.note is None
    assert erased.payment_terms == []

    # Fill again and issue -> further update rejected with offer_not_draft.
    ready = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=erased.revision, payment_terms=[{"share": "100", "days": 0}],
    ))
    issued = issue_offer(session, OFFICE_ACTOR, ready.id)
    with pytest.raises(OfferNotDraft) as exc_nd:
        update_offer(session, OFFICE_ACTOR, issued.id, OfferUpdate(revision=issued.revision, note="правка"))
    assert exc_nd.value.code == "offer_not_draft"


def test_issue_offer_bounds_and_incomplete(office, reviewer, session, offer_tariffs):
    le_empty = make_legal_entity(session)
    cp_empty = make_counterparty(session)
    path = _create_priced_inquiry(
        office, number="OFF-INC", legal_entity_id=le_empty.id, counterparty_id=cp_empty.id,
    )
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    inq_id = UUID(path.rsplit("/", 1)[1])

    offer = create_offer(session, OFFICE_ACTOR, inq_id)
    with pytest.raises(OfferIncomplete) as exc:
        issue_offer(session, OFFICE_ACTOR, offer.id)
    assert exc.value.code == "offer_incomplete"
    missing = set(exc.value.detail["missing"])
    assert {"price_net", "vat_rate", "valid_until", "payment_terms"} <= missing
    assert "legal.address" in missing and "legal.bik" in missing
    assert "counterparty.address" in missing

    # Also missing counterparty_id itself.
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision, counterparty_id=None,
    ))
    with pytest.raises(OfferIncomplete) as exc_nocp:
        issue_offer(session, OFFICE_ACTOR, offer.id)
    assert "counterparty_id" in exc_nocp.value.detail["missing"]

    # Fill requisites and test price_net = total_min passes, total_max + 0.01 fails at issue too.
    set_legal_requisites(session, SYS, le_empty.id, FULL_LEGAL_REQUISITES)
    set_counterparty_requisites(session, SYS, cp_empty.id, {"address": "г. Демо"})
    low = Decimal(offer.snapshot["quote"]["total_min"])
    high = Decimal(offer.snapshot["quote"]["total_max"])
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision,
        counterparty_id=cp_empty.id,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    # Force out-of-quote price directly in DB to verify issue_offer guard.
    session.execute(text("UPDATE offers SET price_net = :p WHERE id = :id"), {"p": high + Decimal("0.01"), "id": offer.id})
    session.expire(offer)
    with pytest.raises(PriceOutsideQuote) as exc_p:
        issue_offer(session, OFFICE_ACTOR, offer.id)
    assert exc_p.value.code == "price_outside_quote"

    session.execute(text("UPDATE offers SET price_net = :p WHERE id = :id"), {"p": low, "id": offer.id})
    session.expire(offer)
    issued = issue_offer(session, OFFICE_ACTOR, offer.id)
    assert issued.status is OfferStatus.ISSUED
    assert issued.issued_by == OFFICE_ACTOR.label()
    assert issued.issued_at is not None


def test_stale_draft_after_reopen_preserves_offer_snapshot(office, reviewer, session, confirmed_inquiry):
    inq_id, path = confirmed_inquiry
    offer = create_offer(session, OFFICE_ACTOR, inq_id)
    initial_snapshot = dict(offer.snapshot)
    session.commit()

    assert office.post(f"{path}/reopen").status_code == 200
    expect(update(office, path,
                  number=initial_snapshot["inquiry"]["number"],
                  inquiry_date=initial_snapshot["inquiry"]["inquiry_date"],
                  legal_entity_id=initial_snapshot["inquiry"]["legal_entity_id"],
                  counterparty_id=initial_snapshot["inquiry"]["counterparty_id"],
                  positions=[{**TONNAGE, "mass_t": "4.000"}]))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))

    # Populate all fields on the draft offer, then attempt issue -> offer_stale!
    low = Decimal(initial_snapshot["quote"]["total_min"])
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    with pytest.raises(OfferStale) as exc:
        issue_offer(session, OFFICE_ACTOR, offer.id)
    assert exc.value.code == "offer_stale"
    session.expire_all()
    stored = get_offer(session, offer.id)
    assert stored.status is OfferStatus.DRAFT
    assert stored.snapshot == initial_snapshot


def test_create_offer_replaces_stale_draft_with_carried_terms_and_price_in_bounds(
    office, reviewer, session, confirmed_inquiry,
):
    inq_id, path = confirmed_inquiry
    old_draft = create_offer(session, OFFICE_ACTOR, inq_id)
    old_id = old_draft.id
    old_number = old_draft.number
    old_fingerprint = old_draft.fingerprint
    old_snapshot = dict(old_draft.snapshot)
    kept_price = Decimal(old_snapshot["quote"]["total_max"])

    old_draft = update_offer(session, OFFICE_ACTOR, old_id, OfferUpdate(
        revision=old_draft.revision,
        price_net=kept_price,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        lead_time="15 дней",
        payment_terms=[{"share": "40", "days": 0}, {"share": "60", "days": 14}],
        note="Условия сохраняются",
    ))
    session.commit()

    assert office.post(f"{path}/reopen").status_code == 200
    expect(update(
        office, path,
        number=old_snapshot["inquiry"]["number"],
        inquiry_date=old_snapshot["inquiry"]["inquiry_date"],
        legal_entity_id=old_snapshot["inquiry"]["legal_entity_id"],
        counterparty_id=old_snapshot["inquiry"]["counterparty_id"],
        positions=[
            {**TONNAGE, "mass_t": "2.600"},
            {**TONNAGE, "title": "Балка", "alt_class_name": "Класс Б", "mass_t": "3.000"},
        ],
    ))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    session.expire_all()

    new_draft = create_offer(session, OFFICE_ACTOR, inq_id)
    assert new_draft.id != old_id
    assert session.get(Offer, old_id) is None
    assert (new_draft.number, new_draft.version) == (old_number, 1)
    assert new_draft.fingerprint != old_fingerprint
    assert new_draft.snapshot != old_snapshot
    assert Decimal(new_draft.snapshot["quote"]["total_min"]) <= kept_price <= Decimal(new_draft.snapshot["quote"]["total_max"])
    assert new_draft.price_net == kept_price
    assert new_draft.vat_rate == Decimal("0.20")
    assert new_draft.valid_until == date(2026, 12, 31)
    assert new_draft.lead_time == "15 дней"
    assert new_draft.payment_terms == [{"share": "40.00", "days": 0}, {"share": "60.00", "days": 14}]
    assert new_draft.note == "Условия сохраняются"

    with pytest.raises(OfferDraftExists) as exc_exists:
        create_offer(session, OFFICE_ACTOR, inq_id)
    assert exc_exists.value.code == "offer_draft_exists"

    issued = issue_offer(session, OFFICE_ACTOR, new_draft.id)
    assert issued.status is OfferStatus.ISSUED

    entries = session.execute(
        select(JournalEntry.action, JournalEntry.entity_id)
        .where(JournalEntry.entity == "offers", JournalEntry.entity_id.in_([str(old_id), str(new_draft.id)]))
        .order_by(JournalEntry.id)
    ).all()
    assert [(action, entity_id) for action, entity_id in entries] == [
        ("offer.create", str(old_id)),
        ("offer.update", str(old_id)),
        ("offer.create", str(old_id)),
        ("offer.create", str(new_draft.id)),
        ("offer.issue", str(new_draft.id)),
    ]


def test_create_offer_stale_draft_drops_price_outside_new_bounds_and_frees_version(
    office, reviewer, session, confirmed_inquiry,
):
    inq_id, path = confirmed_inquiry
    v1 = create_offer(session, OFFICE_ACTOR, inq_id)
    v1_low = Decimal(v1.snapshot["quote"]["total_min"])
    v1 = update_offer(session, OFFICE_ACTOR, v1.id, OfferUpdate(
        revision=v1.revision,
        price_net=v1_low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    v1 = issue_offer(session, OFFICE_ACTOR, v1.id)

    v2 = create_offer(session, OFFICE_ACTOR, inq_id)
    v2_id = v2.id
    v2_snapshot = dict(v2.snapshot)
    old_low = Decimal(v2_snapshot["quote"]["total_min"])
    v2 = update_offer(session, OFFICE_ACTOR, v2_id, OfferUpdate(
        revision=v2.revision,
        price_net=old_low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 11, 30),
        lead_time="20 дней",
        payment_terms=[{"share": "100", "days": 0}],
        note="v2 примечание",
    ))
    session.commit()

    assert office.post(f"{path}/reopen").status_code == 200
    expect(update(
        office, path,
        number=v2_snapshot["inquiry"]["number"],
        inquiry_date=v2_snapshot["inquiry"]["inquiry_date"],
        legal_entity_id=v2_snapshot["inquiry"]["legal_entity_id"],
        counterparty_id=v2_snapshot["inquiry"]["counterparty_id"],
        positions=[
            {**TONNAGE, "mass_t": "10.000"},
            {**TONNAGE, "title": "Балка", "alt_class_name": "Класс Б", "mass_t": "3.000"},
        ],
    ))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    session.expire_all()

    v2_new = create_offer(session, OFFICE_ACTOR, inq_id)
    assert v2_new.id != v2_id
    assert session.get(Offer, v2_id) is None
    assert (v2_new.number, v2_new.version) == (v1.number, 2)
    assert old_low < Decimal(v2_new.snapshot["quote"]["total_min"])
    assert v2_new.price_net is None
    assert v2_new.vat_rate == Decimal("0.20")
    assert v2_new.valid_until == date(2026, 11, 30)
    assert v2_new.lead_time == "20 дней"
    assert v2_new.payment_terms == [{"share": "100.00", "days": 0}]
    assert v2_new.note == "v2 примечание"
    assert get_offer(session, v1.id).status is OfferStatus.ISSUED

    new_low = Decimal(v2_new.snapshot["quote"]["total_min"])
    v2_new = update_offer(session, OFFICE_ACTOR, v2_new.id, OfferUpdate(
        revision=v2_new.revision,
        price_net=new_low,
    ))
    v2_issued = issue_offer(session, OFFICE_ACTOR, v2_new.id)
    session.expire_all()
    assert v2_issued.status is OfferStatus.ISSUED
    assert get_offer(session, v1.id).status is OfferStatus.REPLACED


def test_issue_v2_replaces_v1_atomically(session, confirmed_inquiry):
    inq_id, _ = confirmed_inquiry
    v1 = create_offer(session, OFFICE_ACTOR, inq_id)
    low = Decimal(v1.snapshot["quote"]["total_min"])
    v1 = update_offer(session, OFFICE_ACTOR, v1.id, OfferUpdate(
        revision=v1.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    v1 = issue_offer(session, OFFICE_ACTOR, v1.id)

    v2 = create_offer(session, OFFICE_ACTOR, inq_id)
    # Failing issue of v2 leaves v1 issued.
    with pytest.raises(OfferIncomplete):
        issue_offer(session, OFFICE_ACTOR, v2.id)
    session.expire_all()
    assert get_offer(session, v1.id).status is OfferStatus.ISSUED

    v2 = update_offer(session, OFFICE_ACTOR, v2.id, OfferUpdate(
        revision=v2.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    v2 = issue_offer(session, OFFICE_ACTOR, v2.id)
    session.expire_all()
    assert get_offer(session, v1.id).status is OfferStatus.REPLACED
    assert get_offer(session, v2.id).status is OfferStatus.ISSUED

    with pytest.raises(OfferNotFound) as exc_nf:
        get_offer(session, uuid4())
    assert (exc_nf.value.http_status, exc_nf.value.code) == (404, "offer_not_found")


@pytest.mark.parametrize("stage", [0, 1, 2])
def test_agent_cannot_issue_offer_at_any_stage(client, agent_client, session, confirmed_inquiry, stage):
    inq_id, _ = confirmed_inquiry
    offer = create_offer(session, OFFICE_ACTOR, inq_id)
    low = Decimal(offer.snapshot["quote"]["total_min"])
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    session.commit()

    put_stage = client.put("/api/v1/actions/offer.issue/stage", json={"stage": 2})
    assert (put_stage.status_code, put_stage.json()) == (422, {"error": "action_not_for_agents"})

    session.execute(text(
        "INSERT INTO action_stages (action, stage, updated_at) VALUES ('offer.issue', :stage, now()) "
        "ON CONFLICT (action) DO UPDATE SET stage = :stage"
    ), {"stage": stage})
    session.commit()

    response = agent_client().post("/api/v1/agent/actions/offer.issue", json={
        "payload": {"offer_id": str(offer.id)},
        "reason": "Выпустить КП по просьбе клиента",
    })
    assert (response.status_code, response.json()) == (403, {"error": "action_not_for_agents"})
    session.expire_all()
    assert get_offer(session, offer.id).status is OfferStatus.DRAFT


def test_offer_actions_journaled(session, confirmed_inquiry):
    inq_id, _ = confirmed_inquiry
    offer = create_offer(session, OFFICE_ACTOR, inq_id)
    low = Decimal(offer.snapshot["quote"]["total_min"])
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision,
        price_net=low,
        vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31),
        payment_terms=[{"share": "100", "days": 0}],
    ))
    offer = issue_offer(session, OFFICE_ACTOR, offer.id)

    entries = session.execute(
        select(JournalEntry.action, JournalEntry.actor, JournalEntry.entity, JournalEntry.entity_id)
        .where(JournalEntry.entity == "offers", JournalEntry.entity_id == str(offer.id))
        .order_by(JournalEntry.id)
    ).all()
    assert [(a, actor) for a, actor, _, _ in entries] == [
        ("offer.create", OFFICE_ACTOR.label()),
        ("offer.update", OFFICE_ACTOR.label()),
        ("offer.issue", OFFICE_ACTOR.label()),
    ]


def test_inquiry_legal_entity_change_gives_new_numbering_line_and_stale_draft(
    office, reviewer, session, confirmed_inquiry,
):
    inq_id, path = confirmed_inquiry
    draft = create_offer(session, OFFICE_ACTOR, inq_id)
    initial = dict(draft.snapshot["inquiry"])
    old_legal = draft.legal_entity_id
    other_le = create_legal_entity(
        session, SYS, name="ООО Смена", tax_id="0012345105", tax_branch_code="001601003", vat_mode="vat",
    )
    session.commit()

    assert office.post(f"{path}/reopen").status_code == 200
    expect(update(office, path, number=initial["number"], inquiry_date=initial["inquiry_date"],
                  legal_entity_id=str(other_le.id), counterparty_id=initial["counterparty_id"],
                  positions=state(office, path)["positions"]))
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))

    # Отпечаток мог не измениться, но юрлицо другое: старый черновик не выпускается.
    low = Decimal(draft.snapshot["quote"]["total_min"])
    draft = update_offer(session, OFFICE_ACTOR, draft.id, OfferUpdate(
        revision=draft.revision, price_net=low, vat_rate=Decimal("0.20"),
        valid_until=date(2026, 12, 31), payment_terms=[{"share": "100", "days": 0}],
    ))
    with pytest.raises(OfferStale):
        issue_offer(session, OFFICE_ACTOR, draft.id)

    replaced = create_offer(session, OFFICE_ACTOR, inq_id)
    assert replaced.legal_entity_id == other_le.id != old_legal
    assert (replaced.number, replaced.version) == ("КП-2026-1", 1)


TODAY = date(2026, 11, 29)


@pytest.fixture
def issued_offer(session, confirmed_inquiry, monkeypatch):
    monkeypatch.setattr(offers_service, "shop_today", lambda s: TODAY, raising=False)
    inquiry_id, _ = confirmed_inquiry
    offer = create_offer(session, OFFICE_ACTOR, inquiry_id)
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision, price_net=Decimal(offer.snapshot["quote"]["total_min"]),
        vat_rate=Decimal("0.20"), valid_until=TODAY,
        payment_terms=[{"share": "33", "days": 0}, {"share": "33", "days": 7}, {"share": "34", "days": 30}],
    ))
    return issue_offer(session, OFFICE_ACTOR, offer.id)


def _acceptance_state(session, offer, status):
    if status == "accepted":
        offers_service.accept_offer(session, OFFICE_ACTOR, offer.id, number="ACCEPTED-1")
    elif status == "sent":
        offers_service.send_offer(session, OFFICE_ACTOR, offer.id, note=None)
    elif status == "declined":
        offers_service.decline_offer(session, OFFICE_ACTOR, offer.id, reason="Отказ")
    else:
        from bulat.journal import acting
        with acting(session, OFFICE_ACTOR):
            offer.status = OfferStatus(status)
            session.flush()


def _assert_offer_error(error, code, status=409):
    assert (error.value.code, error.value.http_status) == (code, status)


@pytest.mark.parametrize(("note", "expected"), [(None, None), ("  ", None), ("  Письмо клиенту  ", "Письмо клиенту")])
def test_send_offer(session, issued_offer, note, expected):
    offer = offers_service.send_offer(session, OFFICE_ACTOR, issued_offer.id, note=note)
    session.expire_all()
    assert offer.status is OfferStatus.SENT
    assert offer.sent_at is not None and offer.sent_at.tzinfo is not None
    assert offer.sent_by == OFFICE_ACTOR.label()
    assert offer.sent_note == expected
    assert session.get(Inquiry, offer.inquiry_id).outcome is None


@pytest.mark.parametrize("status", ["draft", "sent", "accepted", "replaced", "declined"])
def test_send_offer_rejects_status(session, issued_offer, status):
    _acceptance_state(session, issued_offer, status)
    with pytest.raises(BulatError) as exc:
        offers_service.send_offer(session, OFFICE_ACTOR, issued_offer.id, note=None)
    _assert_offer_error(exc, "offer_not_sendable")


@pytest.mark.parametrize("status", ["issued", "sent"])
@pytest.mark.parametrize("shares", [("33", "33", "34"), ("33.33", "33.33", "33.34")])
def test_accept_offer_creates_order_and_exact_payment_schedule(session, issued_offer, status, shares):
    from bulat.journal import acting
    with acting(session, OFFICE_ACTOR):
        issued_offer.payment_terms = [{"share": share, "days": days} for share, days in zip(shares, (0, 7, 30))]
        session.flush()
    _acceptance_state(session, issued_offer, status)
    offer, order = offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="ACCEPT-1")
    session.expire_all()
    assert offer.status is OfferStatus.ACCEPTED
    assert offer.accepted_at is not None and offer.accepted_at.tzinfo is not None
    assert offer.accepted_by == OFFICE_ACTOR.label()
    assert offer.order_id == order.id
    assert order.number == "ACCEPT-1"
    assert (order.price_net, order.vat_rate, order.legal_entity_id, order.counterparty_id) == (
        offer.price_net, offer.vat_rate, offer.legal_entity_id, offer.counterparty_id,
    )
    inquiry = session.get(Inquiry, offer.inquiry_id)
    assert inquiry.outcome is InquiryOutcome.ORDER and inquiry.order_id == order.id
    stages = session.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id).order_by(PaymentStage.position)).all()
    expected_shares = ([Decimal("0.3300"), Decimal("0.3300"), Decimal("0.3400")] if shares[0] == "33"
                       else [Decimal("0.3333"), Decimal("0.3333"), Decimal("0.3334")])
    assert [stage.share for stage in stages] == expected_shares
    assert sum(stage.share for stage in stages) == Decimal(1)
    assert [stage.name for stage in stages] == ["Этап 1", "Этап 2", "Этап 3"]
    assert [stage.due_date for stage in stages] == [TODAY, TODAY + timedelta(days=7), TODAY + timedelta(days=30)]
    before = session.scalars(select(Order.id)).all()
    journal_before = session.scalar(select(func.count()).select_from(JournalEntry))
    # Повтор с тем же номером — тот же заказ, без записей (спека §9 п. 4).
    same_offer, same_order = offers_service.accept_offer(session, OFFICE_ACTOR, offer.id, number=order.number)
    assert (same_offer.id, same_order.id) == (offer.id, order.id)
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == journal_before
    # Другой номер — 409 с заказом в detail, второго заказа нет.
    with pytest.raises(BulatError) as exc:
        offers_service.accept_offer(session, OFFICE_ACTOR, offer.id, number="ACCEPT-2")
    _assert_offer_error(exc, "offer_already_accepted")
    assert exc.value.detail == {"order_id": str(order.id)}
    assert session.scalars(select(Order.id)).all() == before
    # Закрытая исходом order заявка не допускает выпуска следующей версии.
    with acting(session, OFFICE_ACTOR):
        draft = Offer(
            inquiry_id=offer.inquiry_id, legal_entity_id=offer.legal_entity_id, number=offer.number,
            version=offer.version + 1, snapshot=offer.snapshot, fingerprint=offer.fingerprint,
            created_by=OFFICE_ACTOR.label(),
        )
        session.add(draft)
        session.flush()
    with pytest.raises(OfferStale):
        issue_offer(session, OFFICE_ACTOR, draft.id)
    assert get_offer(session, offer.id).status is OfferStatus.ACCEPTED


@pytest.mark.parametrize("status", ["draft", "replaced", "declined"])
def test_accept_offer_rejects_status(session, issued_offer, status):
    _acceptance_state(session, issued_offer, status)
    with pytest.raises(BulatError) as exc:
        offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="BAD-1")
    _assert_offer_error(exc, "offer_not_acceptable")
    assert session.scalar(select(Order.id)) is None


@pytest.mark.parametrize("action", ["send", "accept"])
def test_expired_offer_unchanged(session, issued_offer, monkeypatch, action):
    monkeypatch.setattr(offers_service, "shop_today", lambda s: TODAY + timedelta(days=1))
    kwargs = {"note": None} if action == "send" else {"number": "EXPIRED-1"}
    before = session.scalars(select(JournalEntry.id)).all()
    with pytest.raises(BulatError) as exc:
        getattr(offers_service, f"{action}_offer")(session, OFFICE_ACTOR, issued_offer.id, **kwargs)
    _assert_offer_error(exc, "offer_expired")
    session.expire_all()
    assert issued_offer.status is OfferStatus.ISSUED
    assert issued_offer.order_id is None
    assert session.scalar(select(Order.id)) is None
    assert session.scalars(select(JournalEntry.id)).all() == before


@pytest.mark.parametrize("reconfirm", [False, True])
def test_accept_offer_rejects_reopened_inquiry(session, issued_offer, office, reviewer, confirmed_inquiry, reconfirm):
    inquiry_id, path = confirmed_inquiry
    session.commit()
    assert office.post(f"{path}/reopen").status_code == 200
    if reconfirm:
        expect(put_metal(office, path, mode="shop", variant="no_splice", manual_amount="101.00"))
        submit(office, path)
        confirm(reviewer, path, state(reviewer, path))
        assert session.get(Inquiry, inquiry_id).confirmed_fingerprint != issued_offer.fingerprint
    with pytest.raises(OfferStale):
        offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="STALE-1")
    assert session.scalar(select(Order.id)) is None
    assert get_offer(session, issued_offer.id).status is OfferStatus.ISSUED


def test_accept_offer_rejects_changed_legal_entity(session, issued_offer):
    from bulat.journal import acting
    other = create_legal_entity(
        session, SYS, name="ООО Другой Демо", tax_id="0012345105", tax_branch_code="001601003", vat_mode="vat",
    )
    with acting(session, OFFICE_ACTOR):
        session.get(Inquiry, issued_offer.inquiry_id).legal_entity_id = other.id
        session.flush()
    with pytest.raises(OfferStale):
        offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="STALE-LE")
    assert session.scalar(select(Order.id)) is None
    assert get_offer(session, issued_offer.id).status is OfferStatus.ISSUED


def test_accept_offer_duplicate_number_rolls_back(session, issued_offer):
    from sqlalchemy.exc import IntegrityError
    from bulat.services.orders import create_order
    existing = create_order(
        session, OFFICE_ACTOR, number="TAKEN", counterparty_id=issued_offer.counterparty_id,
        legal_entity_id=issued_offer.legal_entity_id, vat_rate=issued_offer.vat_rate,
        price_net=issued_offer.price_net, title="Демо", estimate_date=TODAY,
    )
    before = session.scalars(select(JournalEntry.id)).all()
    with pytest.raises(IntegrityError) as exc:
        offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="TAKEN")
    assert exc.value.orig.sqlstate == "23505"
    assert exc.value.orig.diag.constraint_name == "uq_orders_number"
    # Существующий HTTP-обработчик переводит эту же ошибку в conflict, 409.
    import asyncio
    from bulat.api import create_app
    app = create_app(lambda: session)
    response = asyncio.run(app.exception_handlers[IntegrityError](None, exc.value))
    assert (response.status_code, response.body) == (409, b'{"error":"conflict"}')
    session.expire_all()
    assert session.scalars(select(Order.id)).all() == [existing.id]
    assert issued_offer.status is OfferStatus.ISSUED and issued_offer.order_id is None
    assert session.get(Inquiry, issued_offer.inquiry_id).outcome is None
    assert session.scalars(select(JournalEntry.id)).all() == before
    offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="FREE")


def test_accept_offer_payment_failure_rolls_back_everything(session, issued_offer, monkeypatch):
    from bulat.services import orders
    from bulat.errors import InvalidShare
    original = orders.replace_payment_stages
    def fail_after_writing(s, actor, order_id, stages):
        original(s, actor, order_id, stages)
        raise InvalidShare()
    monkeypatch.setattr(orders, "replace_payment_stages", fail_after_writing)
    before = session.scalars(select(JournalEntry.id)).all()
    with pytest.raises(InvalidShare):
        offers_service.accept_offer(session, OFFICE_ACTOR, issued_offer.id, number="FAIL-1")
    session.expire_all()
    assert session.scalar(select(Order.id)) is None
    assert session.scalar(select(PaymentStage.id)) is None
    assert issued_offer.status is OfferStatus.ISSUED and issued_offer.order_id is None
    assert session.get(Inquiry, issued_offer.inquiry_id).outcome is None
    assert session.scalars(select(JournalEntry.id)).all() == before


@pytest.mark.parametrize("status", ["issued", "sent"])
def test_decline_offer(session, issued_offer, status):
    _acceptance_state(session, issued_offer, status)
    offer = offers_service.decline_offer(session, OFFICE_ACTOR, issued_offer.id, reason="  Условия не подошли  ")
    session.expire_all()
    assert offer.status is OfferStatus.DECLINED
    assert offer.declined_at is not None and offer.declined_at.tzinfo is not None
    assert offer.declined_by == OFFICE_ACTOR.label()
    assert offer.decline_reason == "Условия не подошли"
    assert session.get(Inquiry, offer.inquiry_id).outcome is None


def test_decline_offer_requires_reason(session, issued_offer):
    with pytest.raises(BulatError) as exc:
        offers_service.decline_offer(session, OFFICE_ACTOR, issued_offer.id, reason=" \t\n ")
    _assert_offer_error(exc, "offer_decline_reason_required", 422)
    assert get_offer(session, issued_offer.id).status is OfferStatus.ISSUED


@pytest.mark.parametrize("status", ["draft", "accepted", "replaced", "declined"])
def test_decline_offer_rejects_status(session, issued_offer, status):
    _acceptance_state(session, issued_offer, status)
    with pytest.raises(BulatError) as exc:
        offers_service.decline_offer(session, OFFICE_ACTOR, issued_offer.id, reason="Отказ")
    _assert_offer_error(exc, "offer_not_declinable")


@pytest.mark.parametrize(("action", "kwargs"), [("send", {"note": None}), ("accept", {"number": "J-1"}), ("decline", {"reason": "Отказ"})])
def test_offer_acceptance_actions_journaled(session, issued_offer, action, kwargs):
    getattr(offers_service, f"{action}_offer")(session, OFFICE_ACTOR, issued_offer.id, **kwargs)
    entries = session.scalars(select(JournalEntry).where(
        JournalEntry.entity == "offers", JournalEntry.entity_id == str(issued_offer.id),
        JournalEntry.action == f"offer.{action}",
    )).all()
    assert len(entries) == 1
    assert entries[0].actor == OFFICE_ACTOR.label()
    assert entries[0].before["status"] == "issued"
    assert entries[0].after["status"] == {"send": "sent", "accept": "accepted", "decline": "declined"}[action]


@pytest.mark.parametrize("action", ["send", "accept", "decline"])
def test_offer_acceptance_not_found(session, action):
    kwargs = {"send": {"note": None}, "accept": {"number": "NF"}, "decline": {"reason": "Отказ"}}[action]
    with pytest.raises(OfferNotFound):
        getattr(offers_service, f"{action}_offer")(session, OFFICE_ACTOR, uuid4(), **kwargs)


def test_shop_today_uses_shop_timezone(session, monkeypatch):
    from bulat.db.models import ShopSettings
    from bulat.journal import acting
    from factories import make_shop
    class Clock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 11, 29, 0, 30, tzinfo=timezone.utc).astimezone(tz)
    monkeypatch.setattr(offers_service, "datetime", Clock)
    make_shop(session)
    with acting(session, SYS):
        session.get(ShopSettings, 1).timezone = "America/Chicago"
        session.flush()
    assert offers_service.shop_today(session) == date(2026, 11, 28)
    with acting(session, SYS):
        session.get(ShopSettings, 1).timezone = "Europe/Moscow"
        session.flush()
    assert offers_service.shop_today(session) == date(2026, 11, 29)


def test_concurrent_acceptance_creates_only_one_order(pg_server):
    from concurrent.futures import ThreadPoolExecutor
    from pathlib import Path
    from threading import Barrier
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, func
    from bulat.db.session import BulatSession
    from test_never import _issued_offer

    # Отдельная БД: две настоящие транзакции видят фикстуру после commit.
    pg_server.psql("CREATE DATABASE bulat_offer_accept_race;")
    url = pg_server.get_uri("bulat_offer_accept_race").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url, connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=20000"})
    try:
        with BulatSession(engine) as setup:
            offer = _issued_offer(setup)
            offer_id, inquiry_id = offer.id, offer.inquiry_id
            setup.commit()
        start = Barrier(2)
        def accept(number):
            with BulatSession(engine) as concurrent:
                # Обе сессии уже прочитали issued: блокировка должна перечитать актуальное состояние.
                assert concurrent.get(Offer, offer_id).status is OfferStatus.ISSUED
                start.wait(timeout=10)
                try:
                    _, order = offers_service.accept_offer(concurrent, OFFICE_ACTOR, offer_id, number=number)
                    order_id = order.id
                    concurrent.commit()
                    return "accepted", order_id
                except BulatError as error:
                    concurrent.rollback()
                    return error.code, None
        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(accept, ("RACE-1", "RACE-2")))
        assert sorted(code for code, _ in results) == ["accepted", "offer_already_accepted"]  # номера разные
        order_id = next(order_id for code, order_id in results if code == "accepted")
        with BulatSession(engine) as check:
            assert check.scalar(select(func.count()).select_from(Order)) == 1
            assert check.scalar(select(func.count()).select_from(PaymentStage)) == 1
            assert check.get(Offer, offer_id).order_id == order_id
            assert check.get(Inquiry, inquiry_id).order_id == order_id
            assert check.scalar(select(func.count()).select_from(JournalEntry).where(JournalEntry.action == "offer.accept")) == 1
    finally:
        engine.dispose()


@pytest.mark.parametrize(("action", "body", "status", "expected"), [
    ("send", {"note": "Письмо клиенту"}, 200, "sent"),
    ("accept", {"number": "HTTP-ACCEPT"}, 201, "accepted"),
    ("decline", {"reason": "Условия не подошли"}, 200, "declined"),
])
def test_offer_outcome_routes(office, session, issued_offer, action, body, status, expected):
    response = office.post(f"/api/v1/offers/{issued_offer.id}/{action}", json=body)
    assert response.status_code == status, response.text
    payload = response.json()
    if action == "accept":
        assert payload["order_id"] == payload["offer"]["order_id"]
        payload = payload["offer"]
    assert payload["id"] == str(issued_offer.id)
    assert payload["status"] == expected
    session.expire_all()
    assert session.get(Offer, issued_offer.id).status.value == expected


def test_offer_decline_route_requires_reason(office, issued_offer):
    response = office.post(f"/api/v1/offers/{issued_offer.id}/decline", json={"reason": " \t "})
    assert (response.status_code, response.json()) == (422, {"error": "offer_decline_reason_required"})
