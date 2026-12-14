from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

import pytest
from sqlalchemy import select

from bulat.cli import main
from bulat.db.models import Inquiry, JournalEntry, Offer, Order, PaymentStage
from bulat.domain import InquiryOutcome, OfferStatus
from bulat.errors import DemoRefused
from bulat.journal import Actor, acting
from bulat.services import offers
from factories import make_shop
from test_demo_inquiries import cli_session
from test_demo_materials import TODAY


ACCEPTED_ON = date(2030, 3, 10)


def _state(session):
    session.rollback()
    return {
        model: {
            row.id: {column.name: getattr(row, column.name) for column in model.__table__.columns}
            for row in session.scalars(select(model))
        }
        for model in (Inquiry, Offer, Order, PaymentStage, JournalEntry)
    }


@pytest.mark.parametrize("foreign_shop", [False, True], ids=["empty", "foreign"])
def test_demo_offers_cli_refuses_other_databases(cli_session, capsys, foreign_shop):
    session = cli_session(f"bulat_demo_offers_refused_{int(foreign_shop)}")
    if foreign_shop:
        make_shop(session)
        session.commit()
    before = _state(session)
    capsys.readouterr()
    assert main(["demo", "offers"]) == 2
    assert capsys.readouterr().err.strip() == "demo_refused"
    assert _state(session) == before


@pytest.mark.parametrize("with_inquiries", [False, True], ids=["no-inquiry", "no-draft"])
def test_demo_offers_cli_requires_kmd_draft(cli_session, capsys, with_inquiries):
    session = cli_session(f"bulat_demo_offers_missing_{int(with_inquiries)}")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    if with_inquiries:
        assert main(["demo", "inquiries", "--budget", "0"]) == 0
        with acting(session, Actor("system", "test-demo-offers")):
            session.delete(session.scalars(select(Offer)).one())
            session.flush()
        session.commit()
    before = _state(session)
    capsys.readouterr()
    assert main(["demo", "offers"]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err.splitlines() == [
        "demo_refused", "Нужна демо-заявка КМД с черновиком КП: выполните bulat demo inquiries.",
    ]
    assert _state(session) == before


def test_demo_offers_cli_accepts_once_with_payment_stages(cli_session, capsys, monkeypatch):
    session = cli_session("bulat_demo_offers_accept")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    assert main(["demo", "inquiries", "--budget", "0"]) == 0
    before = _state(session)
    monkeypatch.setattr(offers, "shop_today", lambda s: ACCEPTED_ON)
    capsys.readouterr()

    assert main(["demo", "offers"]) == 0
    captured = capsys.readouterr()
    assert (captured.out.strip(), captured.err) == ("offers_accepted=1 orders=1", "")
    session.rollback()
    offer = session.scalars(select(Offer)).one()
    assert offer.status is OfferStatus.ACCEPTED
    assert offer.issued_at is not None and offer.sent_at is not None and offer.accepted_at is not None
    assert offer.valid_until == ACCEPTED_ON + timedelta(days=45)
    assert offer.lead_time == "20 рабочих дней"
    assert offer.payment_terms == [{"share": "50.00", "days": 0}, {"share": "50.00", "days": 14}]
    quote = offer.snapshot["quote"]
    midpoint = ((Decimal(quote["total_min"]) + Decimal(quote["total_max"])) / 2).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP,
    )
    assert offer.price_net == midpoint
    order = session.get(Order, offer.order_id)
    assert order.number == "ДЕМО-ЗАКАЗ-КП"
    assert (order.price_net, order.vat_rate, order.legal_entity_id, order.counterparty_id) == (
        offer.price_net, offer.vat_rate, offer.legal_entity_id, offer.counterparty_id,
    )
    assert session.get(Inquiry, offer.inquiry_id).outcome is InquiryOutcome.ORDER
    stages = session.scalars(select(PaymentStage).where(
        PaymentStage.order_id == order.id,
    ).order_by(PaymentStage.position)).all()
    assert [(stage.name, stage.share, stage.due_date) for stage in stages] == [
        ("Этап 1", Decimal("0.5000"), ACCEPTED_ON),
        ("Этап 2", Decimal("0.5000"), ACCEPTED_ON + timedelta(days=14)),
    ]
    assert sum(stage.share for stage in stages) == Decimal(1)
    entries = session.scalars(select(JournalEntry).where(JournalEntry.entity_id == str(offer.id))).all()
    assert {entry.action for entry in entries} >= {"offer.issue", "offer.send", "offer.accept"}
    after = _state(session)
    assert len(after[Order]) == len(before[Order]) + 1
    monkeypatch.setattr(offers, "shop_today", lambda s: ACCEPTED_ON + timedelta(days=100))
    assert main(["demo", "offers"]) == 0
    captured = capsys.readouterr()
    assert (captured.out.strip(), captured.err) == ("offers_accepted=0 orders=0", "")
    assert _state(session) == after


def test_demo_offers_cli_rolls_back_if_accept_fails(cli_session, capsys, monkeypatch):
    session = cli_session("bulat_demo_offers_rollback")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    assert main(["demo", "inquiries", "--budget", "0"]) == 0
    before = _state(session)
    monkeypatch.setattr(offers, "shop_today", lambda s: ACCEPTED_ON)

    def refuse_accept(*args, **kwargs):
        raise DemoRefused({"message": "Тестовый отказ принятия."})

    monkeypatch.setattr(offers, "accept_offer", refuse_accept)
    capsys.readouterr()
    assert main(["demo", "offers"]) == 2
    assert capsys.readouterr().err.splitlines() == ["demo_refused", "Тестовый отказ принятия."]
    assert _state(session) == before
