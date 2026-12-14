"""Проверка и нормализация полей строки ведомости деталей."""

from dataclasses import dataclass
from decimal import Decimal

from bulat.imports.estimate_table import _number, _text
from bulat.quoting import mark_name_reason

_MAX_PROFILE_LEN = 128
_MAX_STANDARD_LEN = 128
_MAX_STEEL_LEN = 64
_MAX_PG_INT = 2_147_483_647
_MAX_WEIGHT_KG = Decimal("10000000")


@dataclass(frozen=True)
class PartFields:
    position: int
    profile: str
    standard: str
    steel: str
    length_mm: int
    quantity: int
    weight_kg: Decimal


def _positive_int(value: object) -> int:
    num = _number(value, required=True)
    assert num is not None
    if num != num.to_integral_value() or num <= 0:
        raise ValueError
    return int(num)


def _positive_decimal(value: object) -> Decimal:
    num = _number(value, required=True)
    assert num is not None
    if num <= 0:
        raise ValueError
    return num


def _has_more_than_3_decimals(value: Decimal) -> bool:
    t = value.as_tuple()
    if not isinstance(t.exponent, int):
        return True
    digits = t.digits
    exp = t.exponent
    idx = len(digits)
    while idx > 0 and digits[idx - 1] == 0:
        idx -= 1
        exp += 1
    return idx > 0 and exp < -3


def check_part_fields(
    *,
    position: object,
    profile: object,
    standard: object,
    steel: object,
    length: object,
    quantity: object,
    weight: object,
) -> tuple[PartFields | None, list[str]]:
    """Возвращает нормализованные поля или коды ошибок в порядке колонок."""
    errors: list[str] = []

    parsed_position = None
    try:
        parsed_position = _positive_int(position)
    except ValueError:
        errors.append("bad_position")

    profile_text = _text(profile)
    if not profile_text:
        errors.append("profile_missing")
    elif len(profile_text) > _MAX_PROFILE_LEN:
        errors.append("profile_too_long")

    standard_text = _text(standard)
    if len(standard_text) > _MAX_STANDARD_LEN:
        errors.append("standard_too_long")

    steel_text = _text(steel)
    if not steel_text:
        errors.append("steel_missing")
    elif len(steel_text) > _MAX_STEEL_LEN:
        errors.append("steel_too_long")

    length_mm = None
    try:
        length_mm = _positive_int(length)
    except ValueError:
        errors.append("bad_length")
    else:
        if length_mm > _MAX_PG_INT:
            errors.append("length_too_large")

    parsed_quantity = None
    try:
        parsed_quantity = _positive_int(quantity)
    except ValueError:
        errors.append("bad_quantity")
    else:
        if parsed_quantity > _MAX_PG_INT:
            errors.append("quantity_too_large")

    weight_kg = None
    try:
        weight_kg = _positive_decimal(weight)
    except ValueError:
        errors.append("bad_weight")
    else:
        if weight_kg >= _MAX_WEIGHT_KG:
            errors.append("weight_too_large")
        elif _has_more_than_3_decimals(weight_kg):
            errors.append("weight_too_precise")

    if errors:
        return None, errors
    assert parsed_position is not None and length_mm is not None
    assert parsed_quantity is not None and weight_kg is not None
    return PartFields(parsed_position, profile_text, standard_text, steel_text, length_mm, parsed_quantity, weight_kg), []


def _marks_match_quantity(marks: tuple[tuple[str, int], ...], quantity: int) -> bool:
    return not marks or sum(count for _, count in marks) == quantity


def check_marks(marks: tuple[tuple[str, int], ...], quantity: int) -> bool:
    """Проверяет имена марок, положительные количества и их сумму, если марки заданы."""
    return _marks_match_quantity(marks, quantity) and all(
        mark_name_reason(mark) is None and count > 0 for mark, count in marks
    )
