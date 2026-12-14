"""Стартовые движения из итогов материала в копии CRM."""

from datetime import date
from decimal import Decimal

from sqlalchemy import String, func, select
from sqlalchemy.orm import Session

from bulat.crm_import.report import MATERIAL_INCONSISTENT, MATERIAL_WITHOUT_ORDER, ReportItem
from bulat.crm_import.schema import CrmDeal
from bulat.db.models import ExternalLink, JournalEntry, Order, OrderMaterialMovement
from bulat.domain import MaterialSource, MaterialUnit, MovementKind
from bulat.errors import BulatError, MaterialQtyInvalid, MaterialReturnExceedsOnHand, MaterialUseExceedsOnHand
from bulat.journal import Actor
from bulat.services import material_ledger

_UNITS = {"кг": MaterialUnit.KG, "м": MaterialUnit.M}
_MOVEMENTS = (("issued", MovementKind.ISSUE), ("used", MovementKind.USE), ("returned", MovementKind.RETURN))
_TOTALS = ("need", "issued", "used", "returned")


def import_deal_materials(
    s: Session, actor: Actor, order: Order | None, deal: CrmDeal, import_day: date,
    *, counts: dict[str, int] | None = None,
) -> list[ReportItem]:
    if not deal.materials:
        return []
    if order is None:
        return [ReportItem(MATERIAL_WITHOUT_ORDER, deal.number, "materials")]

    links = {link.external_id: link for link in s.scalars(select(ExternalLink).where(
        ExternalLink.system == "shop-crm", ExternalLink.organization_id == "shop-crm",
        ExternalLink.kind == "material_line", ExternalLink.external_id.in_([row.id for row in deal.materials]),
    ))}
    if counts is not None and links:
        counts["lines_linked"] += len(links)
        # Журнал отличает стартовые движения от поздних ручных с такой же заметкой.
        counts["movements_linked"] += s.scalar(select(func.count()).select_from(OrderMaterialMovement)
            .join(JournalEntry, JournalEntry.entity_id == OrderMaterialMovement.id.cast(String))
            .where(OrderMaterialMovement.line_id.in_([link.local_id for link in links.values()]),
                   JournalEntry.entity == OrderMaterialMovement.__tablename__,
                   JournalEntry.before.is_(None), JournalEntry.reason == "Перенос из CRM"))
    items = []
    for row in deal.materials:
        link = links.get(row.id)
        if link is not None:
            items.extend(ReportItem("changed_in_crm", deal.number, field) for field in _TOTALS
                         if Decimal(link.data[field]) != getattr(row, field))
            continue
        if len(row.id) > 128:
            items.append(ReportItem(MATERIAL_INCONSISTENT, deal.number, "id"))
            continue
        try:
            line = material_ledger.add_line(
                s, actor, order.id, material_name=row.name, unit=_UNITS[row.unit],
                need=row.need, source=MaterialSource(row.source), allow_closed=True,
            )
        except MaterialQtyInvalid:
            items.append(ReportItem(MATERIAL_INCONSISTENT, deal.number, "need"))
            continue
        except BulatError as exc:
            if exc.code != "invalid_request":
                raise
            items.append(ReportItem(MATERIAL_INCONSISTENT, deal.number, "name"))
            continue
        if counts is not None:
            counts["lines_created"] += 1
        for field, kind in _MOVEMENTS:
            qty = getattr(row, field)
            if not qty:
                continue
            try:
                material_ledger.record_movement(
                    s, actor, line.id, kind=kind, qty=qty, moved_on=import_day,
                    note="Перенесено из CRM (итоги)", allow_closed=True,
                )
            except (MaterialQtyInvalid, MaterialUseExceedsOnHand, MaterialReturnExceedsOnHand):
                items.append(ReportItem(MATERIAL_INCONSISTENT, deal.number, field))
            else:
                if counts is not None:
                    counts["movements_created"] += 1
        s.add(ExternalLink(
            system="shop-crm", organization_id="shop-crm", kind="material_line", external_id=row.id,
            local_id=line.id, number=str(deal.number), data={field: str(getattr(row, field)) for field in _TOTALS},
        ))
    return items
