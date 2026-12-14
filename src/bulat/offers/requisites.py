"""Валидация и проверка полноты реквизитов юрлица и контрагента."""

from __future__ import annotations

import re
from typing import Any

from bulat.errors import RequisitesInvalid

LEGAL_FIELDS: tuple[str, ...] = (
    "address",
    "bank_name",
    "bank_account",
    "bik",
    "signer_name",
    "signer_title",
)
COUNTERPARTY_FIELDS: tuple[str, ...] = ("address",)
# Контакты контрагента (план 40, задача 3): необязательны, для КП не нужны и в документы не печатаются.
COUNTERPARTY_CONTACT_FIELDS: tuple[str, ...] = ("contact_name", "phone", "note")
COUNTERPARTY_ALL_FIELDS: tuple[str, ...] = COUNTERPARTY_FIELDS + COUNTERPARTY_CONTACT_FIELDS

_MAX_LENGTH = 255
_MAX_LENGTHS: dict[str, int] = {"note": 2000}
_DIGIT_RULES: dict[str, tuple[int, str]] = {
    "bank_account": (20, "invalid_bank_account"),
    "bik": (9, "invalid_bik"),
}


def clean_requisites(raw: dict[str, Any], fields: tuple[str, ...]) -> dict[str, str]:
    """Нормализует и проверяет реквизиты по допустимому набору полей."""
    if not isinstance(raw, dict):
        raise RequisitesInvalid(detail={"reason": "invalid_type"})
    allowed = set(fields)
    cleaned: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or key not in allowed:
            raise RequisitesInvalid(detail={"field": str(key), "reason": "unknown_field"})
        if value is None:
            continue
        if not isinstance(value, str):
            raise RequisitesInvalid(detail={"field": key, "reason": "invalid_type"})
        trimmed = value.strip()
        if not trimmed:
            continue
        if len(trimmed) > _MAX_LENGTHS.get(key, _MAX_LENGTH):
            raise RequisitesInvalid(detail={"field": key, "reason": "too_long"})
        rule = _DIGIT_RULES.get(key)
        if rule is not None:
            length, reason = rule
            if not re.fullmatch(rf"[0-9]{{{length}}}", trimmed):
                raise RequisitesInvalid(detail={"field": key, "reason": reason})
        cleaned[key] = trimmed
    return {field: cleaned[field] for field in fields if field in cleaned}


def _blank(entity: Any, attr: str) -> bool:
    return not (getattr(entity, attr, None) or "").strip()


def _missing(entity: Any, fields: tuple[str, ...]) -> list[str]:
    # ИНН не блокирует (план 40): его нехватку называют warnings_*.
    missing: list[str] = ["name"] if _blank(entity, "name") else []
    requisites = getattr(entity, "requisites", None) or {}
    for field in fields:
        if not str(requisites.get(field) or "").strip():
            missing.append(field)
    return missing


def _warnings(entity: Any) -> list[str]:
    return ["tax_id"] if _blank(entity, "tax_id") else []


def missing_legal(entity: Any) -> list[str]:
    """Возвращает имена незаполненных обязательных реквизитов юрлица (ИНН сюда не входит)."""
    return _missing(entity, LEGAL_FIELDS)


def missing_counterparty(entity: Any) -> list[str]:
    """Возвращает имена незаполненных обязательных реквизитов контрагента (ИНН сюда не входит)."""
    return _missing(entity, COUNTERPARTY_FIELDS)


def warnings_legal(entity: Any) -> list[str]:
    """Незаполненные необязательные реквизиты юрлица, о которых надо предупредить: ИНН."""
    return _warnings(entity)


def warnings_counterparty(entity: Any) -> list[str]:
    """Незаполненные необязательные реквизиты контрагента, о которых надо предупредить: ИНН."""
    return _warnings(entity)
