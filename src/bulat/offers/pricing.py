"""Чистая логика расчёта НДС, графика оплаты и разбивки строк клиентского КП."""

from __future__ import annotations

from dataclasses import dataclass
from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from bulat.errors import OfferTermsInvalid
from bulat.money import q2


_MAX_STAGES = 12
_MAX_DAYS = 3650
_HUNDRED = Decimal("100.00")
_ZERO = Decimal("0.00")

OTHER_KIND_TITLES: dict[str, str] = {
    "materials": "Материалы",
    "purchased": "Покупные изделия",
    "subcontract": "Субподряд",
    "logistics": "Логистика",
}


@dataclass(frozen=True)
class ClientLine:
    kind: Literal["work", "metal", "other"]
    title: str
    amount: Decimal


def vat_amounts(price_net: Decimal, vat_rate: Decimal) -> tuple[Decimal, Decimal]:
    """Возвращает пару (сумма НДС, итог с НДС), округлённую до копеек."""
    net = q2(price_net)
    vat = q2(net * vat_rate)
    return vat, q2(net + vat)


def _parse_share(raw: Any) -> Decimal:
    if isinstance(raw, bool) or not isinstance(raw, (str, int, Decimal)):
        raise OfferTermsInvalid(detail={"field": "share", "reason": "invalid_type"})
    try:
        value = raw if isinstance(raw, Decimal) else Decimal(str(raw).strip())
    except InvalidOperation:
        raise OfferTermsInvalid(detail={"field": "share", "reason": "invalid_decimal"}) from None
    if not value.is_finite() or value <= _ZERO or value > _HUNDRED:
        raise OfferTermsInvalid(detail={"field": "share", "reason": "out_of_range"})
    rounded = q2(value)
    if rounded != value:
        raise OfferTermsInvalid(detail={"field": "share", "reason": "precision"})
    return rounded


def check_terms(terms: list[dict]) -> list[dict]:
    """Проверяет этапы оплаты и нормализует доли в строки с двумя знаками."""
    if not isinstance(terms, list):
        raise OfferTermsInvalid(detail={"reason": "invalid_type"})
    if not terms:
        raise OfferTermsInvalid(detail={"reason": "empty"})
    if len(terms) > _MAX_STAGES:
        raise OfferTermsInvalid(detail={"reason": "too_many"})

    normalized: list[dict[str, Any]] = []
    total = _ZERO
    for item in terms:
        if not isinstance(item, dict) or set(item) != {"share", "days"}:
            raise OfferTermsInvalid(detail={"reason": "invalid_stage"})
        share = _parse_share(item["share"])
        days = item["days"]
        if type(days) is not int or days < 0 or days > _MAX_DAYS:
            raise OfferTermsInvalid(detail={"field": "days", "reason": "invalid_days"})
        total += share
        normalized.append({"share": str(share), "days": days})

    if total != _HUNDRED:
        raise OfferTermsInvalid(detail={"reason": "sum_not_100", "sum": str(total)})
    return normalized


def _position_weight(pos_quote: dict[str, Any]) -> Decimal:
    return (Decimal(pos_quote["total_min"]) + Decimal(pos_quote["total_max"])) / Decimal(2)


def _inquiry_work_weight(quote_work: list[dict[str, Any]]) -> Decimal:
    return sum(
        ((Decimal(line["amount_min"]) + Decimal(line["amount_max"])) / Decimal(2) for line in quote_work),
        Decimal(0),
    )


def _other_line_title(other_meta: dict[str, Any]) -> str:
    kind = str(other_meta.get("kind") or "")
    base = OTHER_KIND_TITLES.get(kind, "Прочее")
    note = str(other_meta.get("note") or "").strip()
    return f"{base}: {note}" if note else base


def split_client_lines(
    snapshot_quote: dict[str, Any],
    positions: list[dict[str, Any]],
    price_net: Decimal,
    other_lines: list[dict[str, Any]],
) -> list[ClientLine]:
    """Распределяет цену работы по позициям снимка, сохраняя суммы металла и прочих строк."""
    net = q2(Decimal(price_net))
    metal_total = q2(Decimal(snapshot_quote.get("metal_total", "0")))
    raw_other = snapshot_quote.get("other") or []
    client_other_lines: list[ClientLine] = []
    other_sum = _ZERO
    for idx, item in enumerate(raw_other):
        amount = q2(Decimal(item["amount_max"]))
        other_sum += amount
        if amount > _ZERO:
            other_meta = other_lines[idx] if idx < len(other_lines) else {}
            client_other_lines.append(
                ClientLine(kind="other", title=_other_line_title(other_meta), amount=amount)
            )

    work_budget = q2(net - metal_total - other_sum)

    quote_positions = snapshot_quote.get("positions") or []
    work_entries: list[tuple[str, Decimal]] = []
    for idx, pos_quote in enumerate(quote_positions):
        pos_data = positions[idx] if idx < len(positions) else {}
        title = str(pos_data.get("title") or f"Позиция {pos_quote.get('index', idx + 1)}")
        work_entries.append((title, _position_weight(pos_quote)))

    quote_work = snapshot_quote.get("work") or []
    if quote_work:
        work_entries.append(("Работы по заявке", _inquiry_work_weight(quote_work)))

    nonzero_entries = [(title, weight) for title, weight in work_entries if weight > Decimal(0)]
    total_weight = sum((weight for _, weight in nonzero_entries), Decimal(0))
    result: list[ClientLine] = []
    if total_weight <= Decimal(0):
        result.append(ClientLine(kind="work", title="Работы", amount=work_budget))
    else:
        allocated = _ZERO
        for idx, (title, weight) in enumerate(nonzero_entries):
            if idx == len(nonzero_entries) - 1:
                amount = q2(work_budget - allocated)
            else:
                amount = q2(work_budget * weight / total_weight)
                allocated += amount
            result.append(ClientLine(kind="work", title=title, amount=amount))

    if metal_total > _ZERO:
        result.append(ClientLine(kind="metal", title="Металл", amount=metal_total))
    result.extend(client_other_lines)
    return result
