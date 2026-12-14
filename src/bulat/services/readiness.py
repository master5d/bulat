"""Читающий отчёт о недостающих настройках для расчёта и выпуска КП."""

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.cutting.model import Rules
from bulat.db.models import LegalEntity, Operation, OperationRate, TonnageTariff
from bulat.errors import NotFound
from bulat.offers.requisites import missing_legal, warnings_legal
from bulat.services.materials import material_rules


def offer_readiness(s: Session) -> dict:
    """Возвращает недостающие настройки, не записывая даже ожидающие изменения сессии.

    `items` блокируют выпуск КП; `warnings` — нехватка, с которой КП выпускается (ИНН юрлица, план 40).
    """
    items = []
    warnings = []
    with s.no_autoflush:
        has_tariff = s.scalar(select(select(TonnageTariff.id).exists()))
        has_operation_rate = s.scalar(select(
            select(Operation.id).join(OperationRate, OperationRate.operation_id == Operation.id).exists()
        ))
        try:
            rules = material_rules(s)
        except NotFound:  # настроек цеха ещё нет — правила не заданы, отчёт всё равно строится
            rules = Rules()
        entities = s.scalars(
            select(LegalEntity)
            .where(LegalEntity.archived_at.is_(None))
            .order_by(LegalEntity.name, LegalEntity.id)
        ).all()

        for missing, code, where, what in (
            (not has_tariff, "tariffs_empty", "/settings/tariffs", "Задать тарифы за тонну"),
            (not has_operation_rate, "operations_empty", "/settings/operations", "Задать операции и ставки"),
            (rules == Rules(), "material_rules_empty", "/settings/material-rules", "Задать правила материалов"),
            (not entities, "legal_entity_none", "/legal-entities", "Добавить юрлицо цеха"),
        ):
            if missing:
                items.append({
                    "code": code,
                    "scope": "shop",
                    "entity_id": None,
                    "entity_name": None,
                    "missing": [],
                    "where": where,
                    "what": what,
                })

        for entity in entities:
            missing = missing_legal(entity)
            if missing:
                items.append({
                    "code": "legal_requisites_incomplete",
                    "scope": "legal_entity",
                    "entity_id": str(entity.id),
                    "entity_name": entity.name,
                    "missing": missing,
                    "where": f"/legal-entities/{entity.id}/requisites",
                    "what": "Заполнить реквизиты юрлица",
                })
            warned = warnings_legal(entity)
            if warned:
                warnings.append({
                    "code": "legal_tax_id_missing",
                    "scope": "legal_entity",
                    "entity_id": str(entity.id),
                    "entity_name": entity.name,
                    "missing": warned,
                    "where": "/legal-entities",
                    "what": "ИНН юрлица не указан: документы выйдут без ИНН",
                })

    return {"ready": not items, "items": items, "warnings": warnings}
