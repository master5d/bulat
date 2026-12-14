"""Детерминированный отпечаток входных данных раскроя."""

from __future__ import annotations

import hashlib
import json
from collections.abc import Sequence

from bulat.cutting.model import PartLine, Rules, canonical_decimal, rules_to_json


def input_fingerprint(parts: Sequence[PartLine], rules: Rules) -> str:
    """Возвращает SHA-256 (64 hex) канонического JSON деталей и правил (без марок и бюджета)."""
    ordered_parts = sorted(
        parts,
        key=lambda part: (
            part.position,
            part.profile,
            part.standard,
            part.steel,
            part.length_mm,
            part.quantity,
            canonical_decimal(part.weight_kg),
        ),
    )
    payload = {
        "parts": [
            {
                "position": part.position,
                "profile": part.profile,
                "standard": part.standard,
                "steel": part.steel,
                "length_mm": part.length_mm,
                "quantity": part.quantity,
                "weight_kg": canonical_decimal(part.weight_kg),
            }
            for part in ordered_parts
        ],
        "rules": rules_to_json(rules),
    }
    canonical = json.dumps(payload, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()
