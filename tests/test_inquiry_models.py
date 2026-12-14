from datetime import date
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import text
from sqlalchemy.exc import IntegrityError

from bulat.db.models import Inquiry, Operation, OperationRate, ShopSettings, TonnageTariff
from bulat.domain import InquiryStatus
from bulat.journal import Actor, acting
from bulat.quoting.model import OperationMode
from factories import make_counterparty, make_legal_entity, make_shop


ACTOR = Actor("system", "test")
DAY = date(2026, 11, 20)
NEXT_DAY = date(2026, 11, 21)


def _tariff(**changes):
    fields = dict(product_type="Рама Демо", class_name="Лёгкая", valid_from=DAY, price_per_t=Decimal("740.25"))
    return TonnageTariff(**(fields | changes))


def _operation(**changes):
    fields = dict(name="Гибка Демо", mode=OperationMode.PER_LOAD, position=2)
    return Operation(**(fields | changes))


def _rate(operation_id, **changes):
    fields = dict(operation_id=operation_id, valid_from=DAY, hour_price=Decimal("198.25"))
    return OperationRate(**(fields | changes))


def _inquiry(**changes):
    fields = dict(number="DEMO-1", inquiry_date=DAY, client_name="Клиент Демо", title="Партия рам Демо")
    return Inquiry(**(fields | changes))


def _insert(session, *rows):
    with acting(session, ACTOR):
        session.add_all(rows)
        session.flush()
    for row in rows:
        session.refresh(row)


def _reject(session, row, sqlstate):
    with pytest.raises(IntegrityError) as error:
        with session.begin_nested():
            _insert(session, row)
    assert error.value.orig.sqlstate == sqlstate


def test_tonnage_tariff_roundtrip_and_constraints(session):
    tariff = _tariff(description="Демонстрационный тариф")
    later_tariff = _tariff(valid_from=NEXT_DAY, price_per_t=Decimal("0"))
    _insert(session, tariff, later_tariff, _tariff(product_type="Стойка Демо"), _tariff(class_name="Усиленная"))

    assert tariff.product_type == "Рама Демо"
    assert tariff.class_name == "Лёгкая"
    assert tariff.valid_from == DAY
    assert tariff.price_per_t == Decimal("740.25")
    assert tariff.description == "Демонстрационный тариф"
    assert later_tariff.description is None
    assert later_tariff.price_per_t == Decimal("0")
    _reject(session, _tariff(), "23505")
    _reject(session, _tariff(class_name="Отдельный класс Демо", price_per_t=Decimal("-0.01")), "23514")


def test_operation_and_rate_roundtrip_and_constraints(session):
    operation = _operation()
    alternate = _operation(name="Сборка Демо", mode=OperationMode.PER_PIECE)
    _insert(session, operation, alternate)
    rate = _rate(operation.id, default_minutes=Decimal("4.25"))
    later_rate = _rate(operation.id, valid_from=NEXT_DAY, hour_price=Decimal("0"))
    _insert(session, rate, later_rate, _rate(alternate.id))

    assert operation.name == "Гибка Демо"
    assert operation.mode is OperationMode.PER_LOAD
    assert operation.position == 2
    assert alternate.mode is OperationMode.PER_PIECE
    assert rate.operation_id == operation.id
    assert rate.valid_from == DAY
    assert rate.hour_price == Decimal("198.25")
    assert rate.default_minutes == Decimal("4.25")
    assert later_rate.hour_price == Decimal("0")
    assert later_rate.default_minutes == Decimal("0")
    _reject(session, _operation(), "23505")
    _reject(session, _operation(name="Операция Демо", mode="unknown"), "23514")
    _reject(session, _rate(operation.id), "23505")
    _reject(session, _rate(operation.id, valid_from=date(2026, 11, 22), hour_price=Decimal("-0.01")), "23514")
    _reject(session, _rate(operation.id, valid_from=date(2026, 11, 22), default_minutes=Decimal("-0.01")), "23514")
    _reject(session, _rate(uuid4()), "23503")


def test_shop_load_factor_default_and_constraint(session):
    shop = make_shop(session)
    session.refresh(shop)
    assert shop.load_factor_default == Decimal("1")

    with acting(session, ACTOR):
        shop.load_factor_default = Decimal("1.0375")
        session.flush()
    session.refresh(shop)
    assert shop.load_factor_default == Decimal("1.0375")

    with pytest.raises(IntegrityError) as error:
        with session.begin_nested(), acting(session, ACTOR):
            shop.load_factor_default = Decimal("0")
            session.flush()
    assert error.value.orig.sqlstate == "23514"


def test_inquiry_roundtrip_and_defaults(session):
    counterparty = make_counterparty(session)
    entity = make_legal_entity(session)
    draft = _inquiry()
    positions = [{
        "method": "tonnage", "title": "Рама Демо", "product_type": "Рама Демо", "class_name": "Лёгкая",
        "alt_class_name": None, "mass_t": "0.250", "mass_source": "manual",
    }]
    other_lines = [{"kind": "logistics", "note": "Доставка Демо", "amount": "23.45"}]
    filled = _inquiry(
        number="DEMO-2", counterparty_id=counterparty.id, legal_entity_id=entity.id,
        reply_due=NEXT_DAY, note="Модельная заметка", status=InquiryStatus.REVIEW,
        load_factor=Decimal("1.0375"), urgency_factor=Decimal("1.2500"),
        positions=positions, other_lines=other_lines,
    )
    confirmed = _inquiry(number="DEMO-3", status=InquiryStatus.CONFIRMED)
    _insert(session, draft, filled, confirmed)

    assert draft.number == "DEMO-1"
    assert draft.inquiry_date == DAY
    assert draft.client_name == "Клиент Демо"
    assert draft.title == "Партия рам Демо"
    assert draft.status == "draft"
    assert draft.status is InquiryStatus.DRAFT
    assert draft.revision == 1 and draft.metal_manual_amount is None
    assert draft.counterparty_id is None and draft.legal_entity_id is None
    assert draft.reply_due is None and draft.note is None
    assert draft.positions == [] and draft.other_lines == []
    assert draft.load_factor == draft.urgency_factor == Decimal("1")
    assert filled.counterparty_id == counterparty.id and filled.legal_entity_id == entity.id
    assert filled.reply_due == NEXT_DAY and filled.note == "Модельная заметка"
    assert filled.status is InquiryStatus.REVIEW
    assert confirmed.status is InquiryStatus.CONFIRMED
    assert filled.load_factor == Decimal("1.0375") and filled.urgency_factor == Decimal("1.2500")
    assert filled.positions == positions and filled.other_lines == other_lines


def test_inquiry_constraints(session):
    _insert(session, _inquiry())
    _reject(session, _inquiry(), "23505")
    _reject(session, _inquiry(number="DEMO-2", load_factor=Decimal("0")), "23514")
    _reject(session, _inquiry(number="DEMO-2", urgency_factor=Decimal("0")), "23514")
    _reject(session, _inquiry(number="DEMO-2", revision=0), "23514")
    _reject(session, _inquiry(number="DEMO-2", metal_manual_amount=Decimal("-0.01")), "23514")
    zero_metal = _inquiry(number="DEMO-ZERO", metal_manual_amount=Decimal("0.00"))
    _insert(session, zero_metal)
    assert zero_metal.metal_manual_amount == Decimal("0.00")
    _reject(session, _inquiry(number="DEMO-2", status="unknown"), "23514")
    _reject(session, _inquiry(number="DEMO-2", counterparty_id=uuid4()), "23503")
    _reject(session, _inquiry(number="DEMO-2", legal_entity_id=uuid4()), "23503")


@pytest.mark.parametrize("column", [
    "price_per_t",
    "hour_price",
    "default_minutes",
    "load_factor_default",
    "load_factor",
    "urgency_factor",
    "metal_manual_amount",
])
def test_nan_rejected(session, column):
    changes = {column: Decimal("NaN")}
    if column == "price_per_t":
        row = _tariff(**changes)
    elif column in ("hour_price", "default_minutes"):
        operation = _operation()
        _insert(session, operation)
        row = _rate(operation.id, **changes)
    elif column == "load_factor_default":
        row = ShopSettings(name="Тест-цех", **changes)
    else:
        row = _inquiry(**changes)
    _reject(session, row, "23514")


def test_server_defaults_raw_sql(session):
    operation_id = uuid4()
    with acting(session, ACTOR):
        session.execute(
            text(
                "INSERT INTO operations (id, name, mode, position) "
                "VALUES (:id, 'Гибка Демо', 'per_load', 1)"
            ),
            {"id": operation_id},
        )
        default_minutes = session.execute(
            text(
                "INSERT INTO operation_rates (id, operation_id, valid_from, hour_price) "
                "VALUES (:id, :operation_id, :day, :hour_price) RETURNING default_minutes"
            ),
            {"id": uuid4(), "operation_id": operation_id, "day": DAY, "hour_price": Decimal("198.25")},
        ).scalar_one()
        inquiry = session.execute(
            text(
                "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
                "VALUES (:id, 'DEMO-SQL', :day, 'Клиент Демо', 'Партия рам Демо') "
                "RETURNING status, positions, other_lines, load_factor, urgency_factor"
            ),
            {"id": uuid4(), "day": DAY},
        ).mappings().one()
        load_factor_default = session.execute(text(
            "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
            "VALUES (1, 'Тест-цех', 'Europe/Moscow', 'RU', 'RUB', '[]') RETURNING load_factor_default"
        )).scalar_one()

    assert default_minutes == Decimal("0")
    assert inquiry["status"] == "draft"
    assert inquiry["positions"] == []
    assert inquiry["other_lines"] == []
    assert inquiry["load_factor"] == Decimal("1")
    assert inquiry["urgency_factor"] == Decimal("1")
    assert load_factor_default == Decimal("1")
