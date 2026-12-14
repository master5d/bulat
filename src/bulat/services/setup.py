"""Чеклист «Начало работы» (план 48): какие из семи шагов настройки цеха уже сделаны. Только читает."""

from datetime import date, datetime, timezone
from zoneinfo import ZoneInfo

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from bulat.db.models import ApiToken, CostCoefficients, Section, ShopSettings, User, Worker
from bulat.domain import TokenKind, UserRole
from bulat.services.readiness import offer_readiness

PRICING_CODES = ("tariffs_empty", "operations_empty", "material_rules_empty")
REQUISITES_CODES = ("legal_entity_none", "legal_requisites_incomplete")


def _count(s: Session, model, *conditions) -> int:
    return s.scalar(select(func.count()).select_from(model).where(*conditions)) or 0


def _shop_today(now: datetime, shop: ShopSettings | None) -> date | None:
    if shop is None:
        return None
    return now.astimezone(ZoneInfo(shop.timezone)).date()


def _codes(report: dict, wanted: tuple[str, ...]) -> list[str]:
    found = {item["code"] for item in report["items"]}
    return [code for code in wanted if code in found]


def setup_steps(s: Session, now: datetime) -> dict:
    """Возвращает семь шагов чеклиста по порядку; ничего не пишет, в том числе ожидающие изменения сессии."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    with s.no_autoflush:
        shop = s.get(ShopSettings, 1)
        readiness = offer_readiness(s)
        sections = _count(s, Section)
        workers = _count(s, Worker, Worker.archived_at.is_(None))
        today = _shop_today(now, shop)
        coefficients = today is not None and _count(s, CostCoefficients, CostCoefficients.valid_from <= today) > 0
        helpers = _count(s, User, User.active.is_(True), User.role != UserRole.OWNER)
        tablets = _count(
            s, ApiToken, ApiToken.kind == TokenKind.TABLET, ApiToken.revoked_at.is_(None), ApiToken.expires_at > now,
        )

    # (ключ, число или None, коды недостающего); пустой список кодов — шаг сделан.
    table: list[tuple[str, int | None, list[str]]] = [
        ("shop", None, [] if shop is not None else ["shop_settings_empty"]),
        ("requisites", None, _codes(readiness, REQUISITES_CODES)),
        ("sections", sections, [] if sections else ["sections_empty"]),
        ("workers", workers, [] if workers else ["workers_empty"]),
        ("pricing", None, _codes(readiness, PRICING_CODES)),
        ("coefficients", None, [] if coefficients else ["coefficients_empty"]),
        ("access", None, [] if helpers or tablets else ["access_empty"]),
    ]
    steps = [{"key": key, "done": not missing, "count": count, "missing": missing} for key, count, missing in table]
    done = sum(step["done"] for step in steps)
    return {"steps": steps, "done": done, "total": len(steps), "complete": done == len(steps)}
