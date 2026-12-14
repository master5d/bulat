"""Модель данных и правила материалов для 1D-раскроя проката."""

from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
from typing import Any

from bulat.text_keys import lookalike_key

_PLATE_THICKNESS_RE = re.compile(r"^-\s*(\d+(?:[.,]\d+)?)")
_RULE_FIELDS = frozenset({
    "stock_lengths_mm",
    "kerf_mm",
    "end_trim_mm",
    "max_splices",
    "min_piece_mm",
    "price_per_tonne",
})
_DEFAULT_EXTRA_FIELDS = frozenset({"flat_allowance", "splice_price"})
_ENTRY_EXTRA_FIELDS = frozenset({"group", "steel"})


@dataclass(frozen=True)
class PartLine:
    """Строка ведомости деталей заказа."""

    position: int
    profile: str
    standard: str
    steel: str
    length_mm: int
    quantity: int
    weight_kg: Decimal
    marks: tuple[tuple[str, int], ...] = ()

    @property
    def is_plate(self) -> bool:
        return self.profile.startswith("-")

    @property
    def group(self) -> str:
        if not self.is_plate:
            return self.profile
        match = _PLATE_THICKNESS_RE.match(self.profile)
        if match is None:
            return self.profile
        return f"Лист {match.group(1)}"


@dataclass(frozen=True)
class Rule:
    """Правило раскроя для профиля или по умолчанию."""

    stock_lengths_mm: tuple[int, ...] = (12000,)
    kerf_mm: int = 0
    end_trim_mm: int = 0
    max_splices: int = 1
    min_piece_mm: int = 0
    price_per_tonne: Decimal | None = None

    def usable(self, stock_mm: int) -> int:
        """Полезная длина хлыста после торцовки."""
        return stock_mm - self.end_trim_mm


@dataclass(frozen=True)
class Rules:
    """Набор правил раскроя цеха."""

    default: Rule = Rule()
    by_key: Mapping[tuple[str, str | None], Rule] = field(default_factory=dict)
    flat_allowance: Decimal = Decimal("0")
    splice_price: Decimal = Decimal("0")

    # Индекс по ключу двойников; ключ, собравший два разных точных ключа, в него не попадает.
    _twin_index: dict[tuple[str, str | None], tuple[str, str | None]] = field(
        init=False, repr=False, compare=False
    )
    _twin_clash: bool = field(init=False, repr=False, compare=False)

    def __post_init__(self) -> None:
        index: dict[tuple[str, str | None], tuple[str, str | None]] = {}
        clashed: set[tuple[str, str | None]] = set()
        for exact in self.by_key:
            group, steel = exact
            twin = (lookalike_key(group), lookalike_key(steel) if steel is not None else None)
            if twin in index and index[twin] != exact:
                clashed.add(twin)
            else:
                index[twin] = exact
        for twin in clashed:
            del index[twin]
        object.__setattr__(self, "_twin_index", index)
        object.__setattr__(self, "_twin_clash", bool(clashed))

    def _by_twin(self, group: str, steel: str | None) -> Rule | None:
        key = (lookalike_key(group), lookalike_key(steel) if steel is not None else None)
        exact = self._twin_index.get(key)
        return None if exact is None else self.by_key[exact]

    def rule_for(self, group: str, steel: str) -> Rule:
        """Поиск правила: (группа, сталь) → то же по ключу двойников → (группа, None) → то же по ключу → default."""
        if (group, steel) in self.by_key:
            return self.by_key[(group, steel)]
        found = self._by_twin(group, steel)
        if found is not None:
            return found
        if (group, None) in self.by_key:
            return self.by_key[(group, None)]
        found = self._by_twin(group, None)
        if found is not None:
            return found
        return self.default


def rules_have_twins(rules: Rules) -> bool:
    """Есть два разных точных ключа правил, совпадающих по ключу двойников."""
    return rules._twin_clash


@dataclass(frozen=True)
class Demand:
    """Потребность по одной позиции деталей для решателя."""

    position: int
    length_mm: int
    quantity: int


def _invalid_rules() -> ValueError:
    return ValueError("rules_invalid")


def _parse_int(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        raise _invalid_rules()
    return value


def _parse_decimal(value: object, *, allow_none: bool) -> Decimal | None:
    if value is None:
        if allow_none:
            return None
        raise _invalid_rules()
    if isinstance(value, bool):
        raise _invalid_rules()
    if isinstance(value, float):
        if not math.isfinite(value):
            raise _invalid_rules()
        raw = str(value)
    elif isinstance(value, Decimal):
        raw = value
    elif isinstance(value, (int, str)):
        raw = str(value).strip() if isinstance(value, str) else value
        if raw == "":
            raise _invalid_rules()
    else:
        raise _invalid_rules()
    try:
        result = Decimal(raw)
    except (InvalidOperation, ValueError):
        raise _invalid_rules() from None
    if not result.is_finite() or result < 0:
        raise _invalid_rules()
    return result


def _parse_rule(raw: Mapping, *, allowed_extra: frozenset[str]) -> Rule:
    unknown = set(raw) - _RULE_FIELDS - allowed_extra
    if unknown:
        raise _invalid_rules()

    if "stock_lengths_mm" in raw:
        lengths_raw = raw["stock_lengths_mm"]
        if isinstance(lengths_raw, (str, bytes)) or not isinstance(lengths_raw, Sequence):
            raise _invalid_rules()
        stock_lengths = tuple(_parse_int(item) for item in lengths_raw)
    else:
        stock_lengths = (12000,)

    if not stock_lengths or any(length <= 0 for length in stock_lengths):
        raise _invalid_rules()

    kerf_mm = _parse_int(raw["kerf_mm"]) if "kerf_mm" in raw else 0
    end_trim_mm = _parse_int(raw["end_trim_mm"]) if "end_trim_mm" in raw else 0
    max_splices = _parse_int(raw["max_splices"]) if "max_splices" in raw else 1
    min_piece_mm = _parse_int(raw["min_piece_mm"]) if "min_piece_mm" in raw else 0
    price_per_tonne = (
        _parse_decimal(raw["price_per_tonne"], allow_none=True)
        if "price_per_tonne" in raw
        else None
    )

    if kerf_mm < 0 or end_trim_mm < 0 or min_piece_mm < 0:
        raise _invalid_rules()
    if max_splices not in (0, 1):
        raise _invalid_rules()
    if end_trim_mm >= min(stock_lengths):
        raise _invalid_rules()

    return Rule(
        stock_lengths_mm=stock_lengths,
        kerf_mm=kerf_mm,
        end_trim_mm=end_trim_mm,
        max_splices=max_splices,
        min_piece_mm=min_piece_mm,
        price_per_tonne=price_per_tonne,
    )


def rules_from_json(data: Mapping) -> Rules:
    """Разбор JSON-представления правил цеха с проверкой ограничений."""
    if not isinstance(data, Mapping):
        raise _invalid_rules()
    if set(data) - {"default", "rules"}:
        raise _invalid_rules()

    default_raw = data.get("default", {})
    if not isinstance(default_raw, Mapping):
        raise _invalid_rules()
    default_rule = _parse_rule(default_raw, allowed_extra=_DEFAULT_EXTRA_FIELDS)

    flat_allowance = (
        _parse_decimal(default_raw["flat_allowance"], allow_none=False)
        if "flat_allowance" in default_raw
        else Decimal("0")
    )
    splice_price = (
        _parse_decimal(default_raw["splice_price"], allow_none=False)
        if "splice_price" in default_raw
        else Decimal("0")
    )
    assert flat_allowance is not None and splice_price is not None

    rules_raw = data.get("rules", [])
    if isinstance(rules_raw, (str, bytes)) or not isinstance(rules_raw, Sequence):
        raise _invalid_rules()

    by_key: dict[tuple[str, str | None], Rule] = {}
    for entry in rules_raw:
        if not isinstance(entry, Mapping):
            raise _invalid_rules()
        group = entry.get("group")
        if not isinstance(group, str) or not group.strip():
            raise _invalid_rules()
        steel = entry.get("steel")
        if steel is not None and (not isinstance(steel, str) or not steel.strip()):
            raise _invalid_rules()
        key = (group, steel)
        if key in by_key:
            raise _invalid_rules()
        by_key[key] = _parse_rule(entry, allowed_extra=_ENTRY_EXTRA_FIELDS)

    return Rules(
        default=default_rule,
        by_key=by_key,
        flat_allowance=flat_allowance,
        splice_price=splice_price,
    )


def canonical_decimal(value: Decimal) -> str:
    """Форматирует Decimal без хвостовых нулей и без экспоненты."""
    if value == 0:
        return "0"
    return format(value.normalize(), "f")


def _rule_to_json(rule: Rule) -> dict[str, Any]:
    return {
        "stock_lengths_mm": list(rule.stock_lengths_mm),
        "kerf_mm": rule.kerf_mm,
        "end_trim_mm": rule.end_trim_mm,
        "max_splices": rule.max_splices,
        "min_piece_mm": rule.min_piece_mm,
        "price_per_tonne": None if rule.price_per_tonne is None else canonical_decimal(rule.price_per_tonne),
    }


def rules_to_json(rules: Rules) -> dict[str, Any]:
    """Сериализует правила цеха в JSON-совместимый словарь (обратно rules_from_json)."""
    return {
        "default": {
            **_rule_to_json(rules.default),
            "flat_allowance": canonical_decimal(rules.flat_allowance),
            "splice_price": canonical_decimal(rules.splice_price),
        },
        "rules": [
            {"group": group, "steel": steel, **_rule_to_json(rule)}
            for (group, steel), rule in sorted(
                rules.by_key.items(),
                key=lambda item: (item[0][0], item[0][1] is not None, item[0][1] or ""),
            )
        ],
    }
