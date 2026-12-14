from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import select

from bulat.db.models import JournalEntry, OrderCostLine
from bulat.domain import CostKind, CostLine, CostSource, OrderStatus
from bulat.errors import OrderClosed
from bulat.journal import acting
from bulat.services.orders import replace_cost_lines, set_order_status
from bulat.services.reports import order_economics_on
from factories import SYS, make_coefficients, make_order, make_section


ESTIMATE_CSV = (
    "тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
    "участок;Заготовка;100;400;;;;\n"
    "участок;Сборка;200;;10;т;;\n"
    "материалы;;;;;;300 000,00;лист\n"
    "субподряд;;;;;;60000;покраска\n"
)


def _insert_cutting_line(session, order_id, amount=D("250000.00"), note="Раскрой: без стыков"):
    with acting(session, SYS, action="order.cutting.apply"):
        row = OrderCostLine(
            order_id=order_id,
            kind=CostKind.MATERIALS,
            amount=amount,
            source=CostSource.CUTTING,
            note=note,
        )
        session.add(row)
        session.flush()
    return row


def test_put_and_import_preserve_cutting_line(client, session):
    make_section(session, "Заготовка", position=1, planned_rate=D("400"))
    make_section(session, "Сборка", position=2, planned_rate=D("450"))
    order = make_order(session)
    cutting = _insert_cutting_line(session, order.id)
    replace_cost_lines(
        session,
        SYS,
        order.id,
        [CostLine(CostKind.MATERIALS, D("10000")), CostLine(CostKind.LOGISTICS, D("15000"))],
    )
    session.commit()

    listed = client.get(f"/api/v1/orders/{order.id}/cost-lines")
    assert listed.status_code == 200
    items = listed.json()
    assert len(items) == 3
    for item in items:
        assert set(item) == {"id", "kind", "amount", "source", "note"}
    by_id = {item["id"]: item for item in items}
    assert by_id[str(cutting.id)] == {
        "id": str(cutting.id),
        "kind": "materials",
        "amount": "250000.00",
        "source": "cutting",
        "note": "Раскрой: без стыков",
    }
    manual_items = [item for item in items if item["id"] != str(cutting.id)]
    assert all(item["source"] == "manual" and item["note"] is None for item in manual_items)

    # PUT с одной новой строкой заменяет только ручные строки, строка раскроя цела.
    put_one = client.put(
        f"/api/v1/orders/{order.id}/cost-lines",
        json=[{"kind": "purchased", "amount": "20000"}],
    )
    assert put_one.status_code == 200
    rows = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert len(rows) == 2
    cutting_rows = [row for row in rows if row.source is CostSource.CUTTING]
    manual_rows = [row for row in rows if row.source is CostSource.MANUAL]
    assert len(cutting_rows) == 1
    assert (cutting_rows[0].id, cutting_rows[0].amount, cutting_rows[0].note) == (
        cutting.id,
        D("250000.00"),
        "Раскрой: без стыков",
    )
    assert [(row.kind, row.amount, row.source, row.note) for row in manual_rows] == [
        (CostKind.PURCHASED, D("20000.00"), CostSource.MANUAL, None),
    ]

    # В журнале replace не трогал строку раскроя.
    replace_entries = session.scalars(
        select(JournalEntry).where(
            JournalEntry.action == "order.cost_lines.replace",
            JournalEntry.entity == "order_cost_lines",
        )
    ).all()
    assert str(cutting.id) not in {entry.entity_id for entry in replace_entries}

    # Импорт сметы заменяет ручные строки, строка раскроя цела.
    imported = client.post(
        f"/api/v1/orders/{order.id}/estimate-import",
        files={"file": ("smeta.csv", ESTIMATE_CSV.encode("utf-8"), "text/csv")},
    )
    assert imported.status_code == 200
    assert imported.json() == {"sections": 2, "cost_lines": 2}
    rows = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert len(rows) == 3
    cutting_rows = [row for row in rows if row.source is CostSource.CUTTING]
    manual_rows = [row for row in rows if row.source is CostSource.MANUAL]
    assert len(cutting_rows) == 1
    assert (cutting_rows[0].id, cutting_rows[0].amount, cutting_rows[0].note) == (
        cutting.id,
        D("250000.00"),
        "Раскрой: без стыков",
    )
    assert sorted((row.kind, row.amount, row.source) for row in manual_rows) == [
        (CostKind.MATERIALS, D("300000.00"), CostSource.MANUAL),
        (CostKind.SUBCONTRACT, D("60000.00"), CostSource.MANUAL),
    ]

    # PUT с пустым списком стирает ручные строки, строка раскроя остаётся.
    put_empty = client.put(f"/api/v1/orders/{order.id}/cost-lines", json=[])
    assert put_empty.status_code == 200
    assert put_empty.json() == []
    after_empty = client.get(f"/api/v1/orders/{order.id}/cost-lines")
    assert after_empty.status_code == 200
    assert after_empty.json() == [
        {
            "id": str(cutting.id),
            "kind": "materials",
            "amount": "250000.00",
            "source": "cutting",
            "note": "Раскрой: без стыков",
        }
    ]


def test_reports_sum_cutting_and_manual_cost_lines(session):
    make_coefficients(session)
    order = make_order(session)
    _insert_cutting_line(session, order.id, amount=D("250000.00"), note="Раскрой: со стыками")
    replace_cost_lines(
        session,
        SYS,
        order.id,
        [CostLine(CostKind.MATERIALS, D("50000.00")), CostLine(CostKind.LOGISTICS, D("15000.00"))],
    )

    economics = order_economics_on(session, order.id, date(2026, 11, 18))
    assert economics.costs_estimate[CostKind.MATERIALS] == D("300000.00")
    assert economics.costs_estimate[CostKind.LOGISTICS] == D("15000.00")
    assert economics.estimate_total == D("315000.00")


@pytest.mark.parametrize("source_value", ["cutting", "manual"])
def test_put_cost_lines_rejects_source_field(client, session, source_value):
    order = make_order(session)
    replace_cost_lines(session, SYS, order.id, [CostLine(CostKind.MATERIALS, D("10000"))])
    session.commit()

    response = client.put(
        f"/api/v1/orders/{order.id}/cost-lines",
        json=[{"kind": "materials", "amount": "50000", "source": source_value}],
    )
    assert response.status_code == 422
    assert response.json()["error"] == "invalid_request"

    rows = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert [(row.kind, row.amount, row.source) for row in rows] == [
        (CostKind.MATERIALS, D("10000.00"), CostSource.MANUAL),
    ]


def test_replace_cost_lines_closed_order_still_fails(session):
    order = make_order(session)
    _insert_cutting_line(session, order.id)
    set_order_status(session, SYS, order.id, OrderStatus.ACTIVE)
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)

    with pytest.raises(OrderClosed):
        replace_cost_lines(session, SYS, order.id, [CostLine(CostKind.MATERIALS, D("1000"))])
