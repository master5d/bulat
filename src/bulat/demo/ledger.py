"""Синтетический учёт материала и журнал движений для демо-цеха (план 51)."""

from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import Order, ShopSettings
from bulat.demo.kmd_package import ORDER as KMD_ORDER
from bulat.demo.materials import _require_demo_shop
from bulat.demo.offers import _ORDER as OFFER_ORDER
from bulat.domain import MaterialSource, MaterialUnit, MovementKind
from bulat.errors import DemoRefused
from bulat.journal import Actor
from bulat.services.material_ledger import add_line, list_lines, record_movement

_ACTOR = Actor("system", "demo-ledger")
_MISSING = "Нужны демо-заказы КМД и КП: выполните bulat demo offers и bulat demo materials."


def _seed_order(
    s: Session,
    order: Order,
    specs: tuple[tuple[str, MaterialUnit, MaterialSource, Decimal, str, tuple[tuple[MovementKind, Decimal, int, str], ...]], ...],
    base_date: date,
) -> tuple[int, int]:
    if list_lines(s, order.id):
        return 0, 0

    lines_created = 0
    movements_created = 0
    for material_name, unit, source, need, note, movements in specs:
        line = add_line(
            s,
            _ACTOR,
            order.id,
            material_name=material_name,
            unit=unit,
            need=need,
            source=source,
            note=note,
        )
        lines_created += 1
        for kind, qty, day_offset, mov_note in movements:
            record_movement(
                s,
                _ACTOR,
                line.id,
                kind=kind,
                qty=qty,
                moved_on=base_date + timedelta(days=day_offset),
                note=mov_note,
            )
            movements_created += 1
    return lines_created, movements_created


def seed_ledger(s: Session) -> dict[str, int]:
    """Засевает вымышленные строки учёта материала и движения для двух демо-заказов; повторно ничего не добавляет."""
    with s.begin_nested():
        s.get(ShopSettings, 1, with_for_update=True, populate_existing=True)
        shop, _, _ = _require_demo_shop(s)

        kmd_order = s.scalar(select(Order).where(Order.number == KMD_ORDER))
        offer_order = s.scalar(select(Order).where(Order.number == OFFER_ORDER))
        if kmd_order is None or offer_order is None:
            raise DemoRefused({"message": _MISSING})

        base_date = shop.started_on or date(2026, 11, 1)

        kmd_specs = (
            (
                "Лист 8 мм Ст3 (демо)",
                MaterialUnit.KG,
                MaterialSource.CLIENT,
                Decimal("840.000"),
                "Давальческий лист для демо-заказа",
                (
                    (MovementKind.ISSUE, Decimal("600.000"), 1, "Передача от заказчика (демо)"),
                    (MovementKind.USE, Decimal("320.500"), 3, "Раскрой партии 1 (демо)"),
                    (MovementKind.RETURN, Decimal("45.000"), 5, "Возврат остатка заказчику (демо)"),
                ),
            ),
            (
                "Труба проф. 80x80x4 (демо)",
                MaterialUnit.M,
                MaterialSource.STOCK,
                Decimal("120.000"),
                "Прогон стоек (демо)",
                (
                    (MovementKind.ISSUE, Decimal("120.000"), 2, "Выдача со склада (демо)"),
                    (MovementKind.USE, Decimal("74.250"), 4, "Сборка рам (демо)"),
                ),
            ),
        )
        offer_specs = (
            (
                "Труба проф. 60x40x3 (демо)",
                MaterialUnit.M,
                MaterialSource.STOCK,
                Decimal("96.000"),
                "Связи и прогоны (демо)",
                (
                    (MovementKind.ISSUE, Decimal("60.000"), 2, "Первая выдача со склада (демо)"),
                    (MovementKind.USE, Decimal("28.500"), 4, "Заготовка секции 1 (демо)"),
                ),
            ),
            (
                "Лист 6 мм 09Г2С (демо)",
                MaterialUnit.KG,
                MaterialSource.CLIENT,
                Decimal("350.000"),
                "Косынки и фасонки (демо)",
                (
                    (MovementKind.ISSUE, Decimal("350.000"), 1, "Приёмка давальческого листа (демо)"),
                    (MovementKind.USE, Decimal("180.000"), 3, "Плазменная резка (демо)"),
                    (MovementKind.RETURN, Decimal("20.000"), 6, "Возврат делового остатка (демо)"),
                ),
            ),
        )

        kmd_lines, kmd_movs = _seed_order(s, kmd_order, kmd_specs, base_date)
        offer_lines, offer_movs = _seed_order(s, offer_order, offer_specs, base_date)
        s.flush()
    return {"lines": kmd_lines + offer_lines, "movements": kmd_movs + offer_movs}


__all__ = ["seed_ledger"]
