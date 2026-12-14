from datetime import date, datetime, timezone
from decimal import Decimal as D

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from bulat.db.models import JournalEntry, Order, OrderCost, OrderSection, PaymentStage
from bulat.country.ru import complete_inn
from bulat.domain import CostKind, CostLine, OrderStatus
from bulat.errors import BulatError, InvalidPlan, InvalidShare, InvalidState, InvalidVatRate, OrderClosed, SharesMustSumToOne, StageHasInvoice
from bulat.journal import Actor, acting
from bulat.services.invoices import cancel_invoice, create_stage_invoice, issue_invoice
from bulat.services.orders import (
    OrderSectionInput,
    PaymentStageInput,
    add_order_cost,
    complete_order_section,
    create_order,
    replace_cost_lines,
    replace_order_sections,
    replace_payment_stages,
    set_order_status,
)
from bulat.services.settings import create_legal_entity
from factories import make_counterparty, make_legal_entity, make_order, make_section, make_shop


ACTOR = Actor("human", "test")


def test_payment_stages_sum(session):
    order = make_order(session)
    with pytest.raises(SharesMustSumToOne):
        replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("0.3")), PaymentStageInput("b", D("0.6"))])
    assert len(replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("0.3")), PaymentStageInput("b", D("0.7"))])) == 2
    assert replace_payment_stages(session, ACTOR, order.id, []) == []
    assert session.scalars(select(PaymentStage)).all() == []


def test_payment_stages_edit_in_place(session):
    order = make_order(session)
    stages = replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("0.3")), PaymentStageInput("b", D("0.7"))])
    ids = [stage.id for stage in stages]
    renamed = replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("new a", D("0.3")), PaymentStageInput("new b", D("0.7"))])
    assert [(stage.id, stage.name) for stage in renamed] == [(ids[0], "new a"), (ids[1], "new b")]
    # Этапы сопоставляются по позиции, поэтому удаляется хвост: счёт — на последнем этапе.
    invoice = create_stage_invoice(session, ACTOR, ids[1], issued_on=date(2026, 11, 1))
    issue_invoice(session, ACTOR, invoice.id)
    # Та же доля другой записью (0.70 == 0.7) и новые названия — не смена доли.
    replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("0.3")), PaymentStageInput("b", D("0.70"))])

    def current():
        rows = session.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id).order_by(PaymentStage.position))
        return [(row.id, row.name, row.share) for row in rows]

    before = current()
    with pytest.raises(StageHasInvoice):  # смена доли этапа с действующим счётом
        replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("x", D("0.4")), PaymentStageInput("y", D("0.6"))])
    with pytest.raises(StageHasInvoice):  # удаление этапа с действующим счётом
        replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("z", D("1"))])
    assert current() == before  # отказ не записал ничего, в том числе правок соседнего этапа
    cancel_invoice(session, ACTOR, invoice.id)
    left = replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("z", D("1"))])
    assert [(stage.id, stage.name, stage.share) for stage in left] == [(ids[0], "z", D("1"))]
    assert invoice.payment_stage_id is None
    detached = session.scalars(select(JournalEntry).where(
        JournalEntry.action == "order.payment_stages.replace", JournalEntry.entity == "invoices")).all()
    assert [(entry.entity_id, entry.after) for entry in detached] == [(str(invoice.id), {"payment_stage_id": None})]


def test_stage_share_must_be_positive(session):
    order = make_order(session)
    with pytest.raises(InvalidShare):
        replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("1.5")), PaymentStageInput("b", D("-0.5"))])
    with pytest.raises(InvalidShare):
        replace_payment_stages(session, ACTOR, order.id, [PaymentStageInput("a", D("0")), PaymentStageInput("b", D("1"))])


def test_usn_entity_orders_have_no_vat(session):
    make_shop(session)
    entity = create_legal_entity(session, ACTOR, name="ИП", tax_id=complete_inn("0012345678"), vat_mode="usn")
    counterparty = make_counterparty(session)
    with pytest.raises(InvalidVatRate):
        create_order(session, ACTOR, number="USN-1", legal_entity_id=entity.id, counterparty_id=counterparty.id, title="x", price_net=D("1"), vat_rate=D("0.20"), estimate_date=date(2026, 11, 1))
    assert create_order(session, ACTOR, number="USN-2", legal_entity_id=entity.id, counterparty_id=counterparty.id, title="x", price_net=D("1"), vat_rate=D("0"), estimate_date=date(2026, 11, 1))


def test_order_price_and_vat_checked(session):
    make_shop(session)
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)
    common = {
        "legal_entity_id": entity.id,
        "counterparty_id": counterparty.id,
        "title": "Проверка",
        "estimate_date": date(2026, 11, 1),
    }
    for number, price, vat, code in (
        ("BAD-PRICE", D("-1"), D("0.20"), "invalid_price"),
        ("BAD-VAT", D("1"), D("1.5"), "invalid_vat_rate"),
    ):
        with pytest.raises(BulatError) as error:
            create_order(session, ACTOR, number=number, price_net=price, vat_rate=vat, **common)
        assert error.value.code == code

    with pytest.raises(IntegrityError):
        with session.begin_nested(), acting(session, ACTOR):
            session.add(Order(number="DB-BAD", price_net=D("-1"), vat_rate=D("1.5"), status=OrderStatus.DRAFT, **common))
            session.flush()


def test_replace_sections_keeps_only_new_set(session):
    order = make_order(session)
    first = make_section(session, "A")
    second = make_section(session, "B")
    replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(first.id, 1, D("8")), OrderSectionInput(second.id, 2, D("8"))])
    result = replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(second.id, 1, D("8"))])
    assert [item.section_id for item in result] == [second.id]
    assert result[0].planned_rate == D("450")
    rows = session.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all()
    assert [row.section_id for row in rows] == [second.id]


def test_plan_validated(session):
    order = make_order(session)
    section = make_section(session)
    with pytest.raises(InvalidPlan) as invalid_dates:
        replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(section.id, 1, D("8"), planned_start=date(2026, 2, 2), planned_end=date(2026, 2, 1))])
    assert invalid_dates.value.code == "invalid_plan_dates"
    with pytest.raises(InvalidPlan) as duplicate:
        replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(section.id, 1, D("8")), OrderSectionInput(section.id, 2, D("8"))])
    assert duplicate.value.code == "duplicate_section"


def test_closed_order_is_frozen(session):
    order = make_order(session)
    set_order_status(session, ACTOR, order.id, OrderStatus.ACTIVE)
    set_order_status(session, ACTOR, order.id, OrderStatus.CLOSED)
    with pytest.raises(OrderClosed):
        replace_cost_lines(session, ACTOR, order.id, [CostLine(CostKind.MATERIALS, D("10"))])
    add_order_cost(session, ACTOR, order.id, kind=CostKind.MATERIALS, amount=D("10"), day=date(2026, 11, 1))
    costs = session.scalars(select(OrderCost).where(OrderCost.order_id == order.id)).all()
    assert len(costs) == 1
    assert costs[0].amount == D("10")


def test_status_transitions(session):
    order = make_order(session)
    set_order_status(session, ACTOR, order.id, OrderStatus.ACTIVE)
    set_order_status(session, ACTOR, order.id, OrderStatus.CLOSED)
    with pytest.raises(InvalidState) as invalid_status:
        set_order_status(session, ACTOR, order.id, OrderStatus.ACTIVE)
    assert invalid_status.value.code == "invalid_status_transition"


def test_replace_sections_keeps_completed_at(session):
    # Завершение участка — факт (прогноз завершённого участка = факт): правка плана его не стирает.
    order = make_order(session)
    section = make_section(session)
    first = replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(section.id, 1, D("8"))])
    done = datetime(2026, 11, 2, 15, 0, tzinfo=timezone.utc)
    complete_order_section(session, ACTOR, order.id, section.id, completed_at=done)
    result = replace_order_sections(session, ACTOR, order.id, [OrderSectionInput(section.id, 1, D("12"))])
    session.refresh(result[0])
    assert (result[0].id, result[0].norm_hours, result[0].completed_at) == (first[0].id, D("12"), done)
