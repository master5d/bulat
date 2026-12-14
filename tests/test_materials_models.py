from datetime import datetime, timezone
from decimal import Decimal
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError

from bulat.db.models import JournalEntry, OrderCostLine, OrderCuttingPlan, OrderPart
from bulat.domain import CostKind, CostSource
from bulat.journal import Actor, acting
from factories import make_order, make_shop


def test_cost_source_enum_values():
    assert CostSource.MANUAL == "manual"
    assert CostSource.BANK == "bank"
    assert CostSource.CUTTING == "cutting"


def test_order_cost_line_source_defaults_and_constraints(session):
    actor = Actor("system", "test")
    order = make_order(session, number=f"CL-{uuid4().hex[:8]}")

    with acting(session, actor):
        manual_line = OrderCostLine(order_id=order.id, kind=CostKind.MATERIALS, amount=Decimal("100.00"))
        cutting_line = OrderCostLine(
            order_id=order.id,
            kind=CostKind.MATERIALS,
            amount=Decimal("250.00"),
            source=CostSource.CUTTING,
            note="Раскрой: без стыков",
        )
        session.add_all([manual_line, cutting_line])
        session.flush()

    session.refresh(manual_line)
    session.refresh(cutting_line)
    assert manual_line.source == CostSource.MANUAL
    assert cutting_line.source == CostSource.CUTTING

    with pytest.raises(IntegrityError):
        with session.begin_nested(), acting(session, actor):
            session.add(
                OrderCostLine(
                    order_id=order.id,
                    kind=CostKind.MATERIALS,
                    amount=Decimal("50.00"),
                    source=CostSource.BANK,
                )
            )
            session.flush()


def test_order_cost_line_one_cutting_per_order_allows_multiple_manual(session):
    actor = Actor("system", "test")
    order = make_order(session, number=f"CL-UNIQ-{uuid4().hex[:8]}")
    other_order = make_order(session, number=f"CL-UNIQ-{uuid4().hex[:8]}")

    with acting(session, actor):
        session.add_all([
            OrderCostLine(order_id=order.id, kind=CostKind.MATERIALS, amount=Decimal("100.00")),
            OrderCostLine(order_id=order.id, kind=CostKind.MATERIALS, amount=Decimal("200.00")),
            OrderCostLine(
                order_id=order.id,
                kind=CostKind.MATERIALS,
                amount=Decimal("300.00"),
                source=CostSource.CUTTING,
                note="Раскрой: без стыков",
            ),
            OrderCostLine(
                order_id=other_order.id,
                kind=CostKind.MATERIALS,
                amount=Decimal("400.00"),
                source=CostSource.CUTTING,
                note="Раскрой: без стыков",
            ),
        ])
        session.flush()

    with pytest.raises(IntegrityError):
        with session.begin_nested(), acting(session, actor):
            session.add(
                OrderCostLine(
                    order_id=order.id,
                    kind=CostKind.MATERIALS,
                    amount=Decimal("350.00"),
                    source=CostSource.CUTTING,
                    note="Раскрой: со стыками",
                )
            )
            session.flush()


def test_shop_settings_material_rules_default_and_journal(session):
    actor = Actor("system", "test")
    shop = make_shop(session)
    session.refresh(shop)
    assert shop.material_rules == {}

    new_rules = {"default": {"kerf_mm": 3}}
    with acting(session, actor, action="shop.material_rules"):
        shop.material_rules = new_rules
        session.flush()

    entry = session.scalars(select(JournalEntry).order_by(JournalEntry.id.desc())).first()
    assert entry is not None
    assert entry.before == {"material_rules": {}}
    assert entry.after == {"material_rules": new_rules}


def test_order_part_constraints(session):
    actor = Actor("system", "test")
    order = make_order(session, number=f"P-{uuid4().hex[:8]}")
    other_order = make_order(session, number=f"P-{uuid4().hex[:8]}")

    def part(**overrides):
        fields = {
            "order_id": order.id,
            "position": 1,
            "profile": "Швеллер 20П",
            "standard": "ГОСТ 8240-97",
            "steel": "С255",
            "length_mm": 6000,
            "quantity": 4,
            "weight_kg": Decimal("110.400"),
            "marks": [["Б1", 2], ["Б2", 2]],
        }
        return OrderPart(**(fields | overrides))

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(part(length_mm=0))
    rejected(part(length_mm=-10))
    rejected(part(quantity=0))
    rejected(part(quantity=-1))
    rejected(part(weight_kg=Decimal("-0.001")))

    with acting(session, actor):
        p1 = part(weight_kg=Decimal("0.000"))
        p_other = part(order_id=other_order.id)
        session.add_all([p1, p_other])
        session.flush()

    rejected(part(position=1))


def test_order_cutting_plan_constraints(session):
    actor = Actor("system", "test")
    order = make_order(session, number=f"CP-{uuid4().hex[:8]}")
    now = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)
    fp = "a" * 64

    def plan(**overrides):
        fields = {
            "order_id": order.id,
            "fingerprint": fp,
            "computed_at": now,
            "data": {"summary": []},
        }
        return OrderCuttingPlan(**(fields | overrides))

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(plan(applied_variant="no_splice"))
    rejected(plan(applied_variant="no_splice", applied_fingerprint=fp, applied_at=now))
    rejected(plan(applied_at=now, applied_amount=Decimal("100.00")))
    rejected(
        plan(
            applied_variant="other",
            applied_fingerprint=fp,
            applied_at=now,
            applied_amount=Decimal("100.00"),
        )
    )

    with acting(session, actor):
        row = plan(
            applied_variant="splice",
            applied_fingerprint=fp,
            applied_at=now,
            applied_amount=Decimal("12345.67"),
        )
        session.add(row)
        session.flush()
    session.refresh(row)
    assert row.applied_variant == "splice"
    assert row.applied_amount == Decimal("12345.67")


def test_deleting_order_cascades_parts_and_plan(session):
    actor = Actor("system", "test")
    order = make_order(session, number=f"DEL-{uuid4().hex[:8]}")
    now = datetime(2026, 11, 18, 12, 0, tzinfo=timezone.utc)

    with acting(session, actor):
        session.add(
            OrderPart(
                order_id=order.id,
                position=1,
                profile="Швеллер 20П",
                standard="ГОСТ 8240-97",
                steel="С255",
                length_mm=5000,
                quantity=2,
                weight_kg=Decimal("92.000"),
                marks=[["Б1", 2]],
            )
        )
        session.add(
            OrderCuttingPlan(
                order_id=order.id,
                fingerprint="b" * 64,
                computed_at=now,
                data={"summary": []},
            )
        )
        session.flush()

    order_id = order.id
    with acting(session, actor, action="order.delete"):
        session.delete(order)
        session.flush()

    assert session.scalars(select(OrderPart).where(OrderPart.order_id == order_id)).all() == []
    assert session.get(OrderCuttingPlan, order_id) is None
