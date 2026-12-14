"""Синтетические правила материалов, ведомость деталей и раскрой КМД для демо-цеха."""

from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.country import get_package
from bulat.cutting.model import rules_to_json
from bulat.db.models import Counterparty, LegalEntity, MoneyAccount, Order, ShopSettings
from bulat.demo.kmd_package import FILES, OBJECT, ORDER, build_package, demo_rules
from bulat.errors import DemoRefused
from bulat.imports.parts_table import parse_parts_table
from bulat.journal import Actor
from bulat.services.materials import compute_cutting_plan, replace_order_parts, set_material_rules
from bulat.services.orders import create_order

_ACTOR = Actor("system", "demo-materials")
_SHOP = "Демо-цех"
_ACCOUNT = "Расчётный счёт ООО"


def _require_demo_shop(s: Session) -> tuple[ShopSettings, LegalEntity, Counterparty]:
    shop = s.get(ShopSettings, 1)
    if shop is None or shop.name != _SHOP:
        raise DemoRefused()
    account = s.scalars(select(MoneyAccount).where(MoneyAccount.name == _ACCOUNT)).first()
    if account is None or account.number is None or not account.number.startswith("00"):
        raise DemoRefused()
    entity = s.scalars(
        select(LegalEntity)
        .where(LegalEntity.archived_at.is_(None))
        .order_by(LegalEntity.name, LegalEntity.id)
    ).first()
    counterparty = s.scalars(
        select(Counterparty).order_by(Counterparty.name, Counterparty.id)
    ).first()
    if (
        entity is None
        or not (entity.tax_id or "").startswith("00")
        or counterparty is None
        or not (counterparty.tax_id or "").startswith("00")
    ):
        raise DemoRefused()
    return shop, entity, counterparty


def seed_materials(s: Session, *, budget_seconds: float | None = None) -> dict[str, Any]:
    """Ставит демо-правила материалов, загружает ведомость КМД на черновик ДЕМО-001-КМД и считает план."""
    shop, entity, counterparty = _require_demo_shop(s)

    parts_bytes = build_package()[FILES["parts"]]
    parts = parse_parts_table(parts_bytes, FILES["parts"])

    set_material_rules(s, _ACTOR, rules_to_json(demo_rules()))

    order = s.scalars(select(Order).where(Order.number == ORDER)).one_or_none()
    if order is None:
        package = get_package(shop.country)
        vat_rate = Decimal("0.20") if package.is_vat_payer(entity.vat_mode) else Decimal("0")
        mass_t = (
            sum((part.weight_kg * part.quantity for part in parts), Decimal(0)) / Decimal(1000)
        ).quantize(Decimal("0.001"))
        order = create_order(
            s,
            _ACTOR,
            number=ORDER,
            legal_entity_id=entity.id,
            counterparty_id=counterparty.id,
            title=OBJECT,
            price_net=Decimal("4500000.00"),
            vat_rate=vat_rate,
            estimate_date=shop.started_on or date(2026, 11, 1),
            mass_t=mass_t,
        )

    parts_count = replace_order_parts(s, _ACTOR, order.id, parts)
    plan = compute_cutting_plan(s, _ACTOR, order.id, budget_seconds=budget_seconds)
    s.flush()
    return {
        "order": order.number,
        "order_id": str(order.id),
        "parts": parts_count,
        "plan": "computed",
        "fingerprint": plan.fingerprint,
    }


__all__ = ["seed_materials"]
