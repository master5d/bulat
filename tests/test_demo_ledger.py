"""Тесты демо-засева учёта материала по заказам (план 51, задача 3)."""

from datetime import date
from decimal import Decimal as D

import pytest
from sqlalchemy import func, select

from bulat.cli import main
from bulat.db.models import (
    JournalEntry,
    Order,
    OrderMaterialLine,
    OrderMaterialMovement,
)
from bulat.demo import seed_demo
from bulat.demo import inquiries as demo_inquiries
from bulat.demo.kmd_package import ORDER as KMD_ORDER
from bulat.demo.ledger import seed_ledger
from bulat.demo.materials import seed_materials
from bulat.demo.offers import _ORDER as OFFER_ORDER, seed_offers
from bulat.domain import MaterialSource, MaterialUnit, MovementKind
from bulat.errors import DemoRefused
from bulat.services import material_ledger as service
from factories import make_order, make_shop
from test_demo_inquiries import cli_session

TODAY = date(2026, 11, 20)


def _seed_prereqs(session, monkeypatch):
    monkeypatch.setattr(demo_inquiries, "_seed_project", lambda s, inquiry_id: None)
    seed_demo(session, today=TODAY)
    demo_inquiries.seed_inquiries(session, budget_seconds=0)
    seed_offers(session)
    seed_materials(session, budget_seconds=0)


def _snapshot(session):
    lines = session.scalars(
        select(OrderMaterialLine).order_by(OrderMaterialLine.order_id, OrderMaterialLine.position)
    ).all()
    movements = session.scalars(
        select(OrderMaterialMovement).order_by(
            OrderMaterialMovement.line_id, OrderMaterialMovement.moved_on, OrderMaterialMovement.id
        )
    ).all()
    return (
        [(l.order_id, l.position, l.material_name, l.unit, l.source, l.need, l.note) for l in lines],
        [(m.line_id, m.kind, m.qty, m.moved_on, m.note) for m in movements],
    )


def test_seed_ledger_populates_two_demo_orders_and_is_idempotent(session, monkeypatch):
    _seed_prereqs(session, monkeypatch)

    first = seed_ledger(session)
    assert first["lines"] >= 2
    assert first["movements"] >= 5

    kmd = session.scalars(select(Order).where(Order.number == KMD_ORDER)).one()
    offer_order = session.scalars(select(Order).where(Order.number == OFFER_ORDER)).one()
    # Заказ из КП заявки КМД связан с заявкой с давальческим металлом (default_source == client).
    assert service.default_source(session, offer_order.id) is MaterialSource.CLIENT

    kmd_rows = service.order_material(session, kmd.id)
    offer_rows = service.order_material(session, offer_order.id)
    assert kmd_rows
    assert offer_rows

    # В заказе из КП складская труба в м имеет source == stock, выдачу+расход и нехватку;
    # давальческий лист в кг имеет source == client и все три вида движений.
    offer_pipes = [(line, totals, movs) for line, totals, movs in offer_rows if line.unit is MaterialUnit.M]
    assert len(offer_pipes) == 1
    pipe_line, pipe_totals, pipe_movs = offer_pipes[0]
    assert pipe_line.source is MaterialSource.STOCK
    assert {MovementKind.ISSUE, MovementKind.USE} <= {m.kind for m in pipe_movs}
    assert pipe_totals.missing > D("0.000")

    offer_sheets = [(line, totals, movs) for line, totals, movs in offer_rows if line.unit is MaterialUnit.KG]
    assert len(offer_sheets) == 1
    assert offer_sheets[0][0].source is MaterialSource.CLIENT
    assert {m.kind for m in offer_sheets[0][2]} == {MovementKind.ISSUE, MovementKind.USE, MovementKind.RETURN}

    # В заказе КМД: давальческий лист в кг (issue/use/return, missing > 0) и складская труба в м (issue/use).
    kmd_sheets = [(line, totals, movs) for line, totals, movs in kmd_rows if line.unit is MaterialUnit.KG]
    assert len(kmd_sheets) == 1
    assert kmd_sheets[0][0].source is MaterialSource.CLIENT
    assert {m.kind for m in kmd_sheets[0][2]} == {MovementKind.ISSUE, MovementKind.USE, MovementKind.RETURN}
    assert kmd_sheets[0][1].missing > D("0.000")

    kmd_pipes = [(line, totals, movs) for line, totals, movs in kmd_rows if line.unit is MaterialUnit.M]
    assert len(kmd_pipes) == 1
    assert kmd_pipes[0][0].source is MaterialSource.STOCK
    assert {MovementKind.ISSUE, MovementKind.USE} <= {m.kind for m in kmd_pipes[0][2]}

    all_rows = [*kmd_rows, *offer_rows]
    # Итоги согласованы и остаток на руках не отрицательный.
    for _, totals, _ in all_rows:
        assert totals.on_hand >= D("0.000")

    before = _snapshot(session)
    line_count = session.scalar(select(func.count()).select_from(OrderMaterialLine))
    mov_count = session.scalar(select(func.count()).select_from(OrderMaterialMovement))
    assert (line_count, mov_count) == (first["lines"], first["movements"])

    # Повторный вызов идемпотентен: ничего не добавляет, числа в БД те же.
    second = seed_ledger(session)
    assert second == {"lines": 0, "movements": 0}
    assert _snapshot(session) == before
    assert session.scalar(select(func.count()).select_from(OrderMaterialLine)) == line_count
    assert session.scalar(select(func.count()).select_from(OrderMaterialMovement)) == mov_count

    actors = set(
        session.scalars(select(JournalEntry.actor).where(JournalEntry.action == "material_line.add")).all()
    )
    assert actors == {"system:demo-ledger"}


def test_seed_ledger_refuses_foreign_shop(session):
    make_shop(session)
    make_order(session, number=KMD_ORDER)
    make_order(session, number=OFFER_ORDER)
    with pytest.raises(DemoRefused):
        seed_ledger(session)
    assert session.scalar(select(func.count()).select_from(OrderMaterialLine)) == 0
    assert session.scalar(select(func.count()).select_from(OrderMaterialMovement)) == 0


def test_seed_ledger_refuses_without_demo_orders(session):
    seed_demo(session, today=TODAY)
    with pytest.raises(DemoRefused):
        seed_ledger(session)
    assert session.scalar(select(func.count()).select_from(OrderMaterialLine)) == 0


def test_demo_ledger_cli_and_repeat(cli_session, capsys, monkeypatch):
    monkeypatch.setattr(demo_inquiries, "_seed_project", lambda s, inquiry_id: None)
    session = cli_session("bulat_cli_demo_ledger")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    assert main(["demo", "inquiries", "--budget", "0"]) == 0
    assert main(["demo", "offers"]) == 0
    assert main(["demo", "materials", "--budget", "0"]) == 0
    capsys.readouterr()

    assert main(["demo", "ledger"]) == 0
    first_out = capsys.readouterr().out.strip()
    assert first_out.startswith("lines=") and " movements=" in first_out
    session.rollback()
    line_count = session.scalar(select(func.count()).select_from(OrderMaterialLine))
    mov_count = session.scalar(select(func.count()).select_from(OrderMaterialMovement))
    assert first_out == f"lines={line_count} movements={mov_count}"
    assert line_count >= 2 and mov_count >= 5

    assert main(["demo", "ledger"]) == 0
    assert capsys.readouterr().out.strip() == "lines=0 movements=0"
    session.rollback()
    assert session.scalar(select(func.count()).select_from(OrderMaterialLine)) == line_count
    assert session.scalar(select(func.count()).select_from(OrderMaterialMovement)) == mov_count


def test_demo_ledger_cli_refuses_foreign_shop(cli_session, capsys):
    session = cli_session("bulat_cli_demo_ledger_refused")
    make_shop(session)
    session.commit()
    capsys.readouterr()

    assert main(["demo", "ledger"]) == 2
    assert capsys.readouterr().err.strip() == "demo_refused"
