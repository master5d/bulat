"""Канонический отпечаток входа и справочных значений предрасчёта."""

import hashlib
import json
from collections.abc import Callable
from dataclasses import asdict
from decimal import Decimal

from bulat.domain import MetalMode
from bulat.quoting.calc import References, operation_refs, tariff_keys
from bulat.quoting.model import InquiryInput, MetalInput, TonnagePosition, other_lines_to_json, positions_to_json


def _canonical_decimal(value: Decimal) -> str:
    if value.is_zero():
        return "0"
    text = format(value, "f")
    return text.rstrip("0").rstrip(".") if "." in text else text


def _used_refs(inquiry: InquiryInput, refs: References, decimal_text: Callable[[Decimal], str]) -> dict:
    tariffs: dict[str, dict[str, str | None]] = {}
    operations: dict[str, dict[str, str | None]] = {}
    for index, position in enumerate(inquiry.positions, 1):
        if isinstance(position, TonnagePosition):
            for key in tariff_keys(position):
                product_type, class_name = key
                rate = refs.tariffs.get(key)
                tariffs.setdefault(product_type, {})[class_name] = None if rate is None else decimal_text(rate)
        else:
            for line, operation in operation_refs(position, index, refs):
                rate = operation.hour_price
                operations[str(line.operation_id)] = {
                    "mode": operation.mode.value,
                    "hour_price": None if rate is None else decimal_text(rate),
                    "default_minutes": decimal_text(operation.default_minutes),
                }
    return {"tariffs": tariffs, "operations": operations}


def used_refs(inquiry: InquiryInput, refs: References) -> dict:
    return _used_refs(inquiry, refs, lambda value: format(value, "f"))


def _metal_payload(metal: MetalInput | None) -> dict | None:
    if metal is None:
        return None
    selection = {
        "mode": metal.mode.value,
        "variant": metal.variant,
    }
    if not metal.has_parts and not metal.has_elements:
        if metal.manual_amount is not None:
            selection["manual_amount"] = _canonical_decimal(metal.manual_amount)
        return selection
    payload = {
        **selection,
        "purchase": None if metal.purchase is None else _canonical_decimal(metal.purchase),
        "missing": metal.missing,
    }
    if metal.has_elements:
        payload["elements_fingerprint"] = metal.elements_fingerprint
    else:
        payload.update(
            splices=metal.splices, splice_price=_canonical_decimal(metal.splice_price),
            plan_fingerprint=metal.plan_fingerprint, parts_fingerprint=metal.parts_fingerprint,
        )
    if metal.mode == MetalMode.SHOP:
        payload["markup"] = _canonical_decimal(metal.markup)
    return payload


def inquiry_fingerprint(inquiry: InquiryInput, refs: References | None = None) -> str:
    """Без справочников — отпечаток полей заявки, меняемых через её PUT."""
    positions = positions_to_json(inquiry.positions, decimal_text=_canonical_decimal)
    for position, encoded in zip(inquiry.positions, positions, strict=True):
        if isinstance(position, TonnagePosition) and position.mass_source == "parts" and position.mass_t is not None:
            encoded["mass_t"] = _canonical_decimal(position.mass_t)
    payload = {
        "inquiry_date": inquiry.inquiry_date.isoformat(),
        "load_factor": _canonical_decimal(inquiry.load_factor),
        "urgency_factor": _canonical_decimal(inquiry.urgency_factor),
        "positions": positions,
        "other_lines": other_lines_to_json(inquiry.other_lines, decimal_text=_canonical_decimal),
        "metal": _metal_payload(inquiry.metal),
    }
    if inquiry.header is not None:
        payload["header"] = asdict(inquiry.header)
    if refs is not None:
        payload["references"] = _used_refs(inquiry, refs, _canonical_decimal)
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
