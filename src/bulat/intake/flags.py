"""Вычисляет пометки разбора и проверяет поля для сведения."""

from collections import Counter, defaultdict
from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from bulat.imports.part_fields import PartFields, _MAX_PG_INT, _MAX_WEIGHT_KG, _positive_int, check_part_fields
from bulat.intake.headers import element_mass_unit_suspect, unit_suspects
from bulat.intake.recognize import _normalized_number
from bulat.text_keys import has_mixed_word, lookalike_key

_UNIT_TOLERANCE = Decimal("0.01")
_TOTAL_TOLERANCE = Decimal("0.05")
_KG_PRECISION = Decimal("0.001")

_PartKey = tuple[str, str, str, int, Decimal]


@dataclass(frozen=True)
class Flag:
    code: str
    blocking: bool
    table: str | None
    row: str | None
    page: int | None


def _read_number(value: str | None) -> Decimal | None:
    normalized = _normalized_number(value)
    return Decimal(normalized) if normalized is not None else None


def _part_key(part: PartFields) -> _PartKey:
    return (
        lookalike_key(part.profile), lookalike_key(part.standard), lookalike_key(part.steel),
        part.length_mm, part.weight_kg,
    )


def _multiplier(table: dict) -> int | None:
    if not table["mark"]:
        return 1 if table.get("no_mark") is True else None
    count = table["mark_count"]
    return count if type(count) is int and count > 0 else None


def _check_row(fields: dict) -> tuple[PartFields | None, list[str]]:
    weight_text = fields.get("weight")
    total_text = fields.get("total")
    has_weight = bool(weight_text and weight_text.strip())
    has_total = bool(total_text and total_text.strip())
    weight = _normalized_number(weight_text)
    total = _read_number(total_text)
    quantity_text = _normalized_number(fields.get("quantity"))
    if not has_weight:
        quantity = Decimal(quantity_text) if quantity_text is not None else None
        if total is not None and total > 0 and quantity is not None and quantity >= 1:
            unit = total / quantity
            if unit < _MAX_WEIGHT_KG:
                unit = unit.quantize(_KG_PRECISION, rounding=ROUND_HALF_UP)
            else:
                unit = _MAX_WEIGHT_KG
            weight = format(unit, "f")

    part, codes = check_part_fields(
        position=_normalized_number(fields.get("position")),
        profile=fields.get("profile"),
        standard=fields.get("standard"),
        steel=fields.get("steel"),
        length=_normalized_number(fields.get("length")),
        quantity=quantity_text,
        weight=weight,
    )
    if not has_weight and not has_total:
        codes[codes.index("bad_weight")] = "weight_missing"
    if has_total and total is None:
        return None, [*codes, "bad_total"]
    return part, codes


def _row_flags(
    table: dict, multiplier: int | None, quantities: dict[_PartKey, list[tuple[int, Flag]]],
    step_suspects: frozenset[str] = frozenset(),
) -> list[Flag]:
    table_id, table_page = table["id"], table["page"]
    positions: set[int] = set()
    flags: list[Flag] = []
    masses: list[Decimal] = []
    missing_mass = False
    for row in table["rows"]:
        if row["excluded"]:
            continue
        row_id = row["id"]
        page = row.get("page", table_page)
        fields = row["fields"]
        if fields is None:
            continue
        part, codes = _check_row(fields)
        flags.extend(Flag(code, True, table_id, row_id, page) for code in codes)
        if part is not None and multiplier is not None and table["kind"] == "spec":
            quantities[_part_key(part)].append((
                part.quantity * multiplier, Flag("quantity_too_large", True, table_id, row_id, page),
            ))

        if "bad_position" not in codes:
            position = part.position if part is not None else _positive_int(fields["position"])
            if position in positions:
                flags.append(Flag("duplicate_position", False, table_id, row_id, page))
            positions.add(position)

        total = _read_number(fields.get("total"))
        weight = _read_number(fields.get("weight"))
        quantity = _read_number(fields.get("quantity"))
        if weight is None and "bad_weight" not in codes and "weight_too_large" not in codes and total is not None:
            if quantity is not None and quantity > 0 and "bad_quantity" not in codes:
                flags.append(Flag("weight_derived", False, table_id, row_id, page))
        if row.get("origin") == "step":
            flags.append(Flag("step_mass_from_geometry", False, table_id, row_id, page))
        if row["id"] in step_suspects:
            flags.append(Flag("step_length_suspect", False, table_id, row_id, page))
        if row.get("material_hint") == "not_steel":
            flags.append(Flag("material_not_steel", False, table_id, row_id, page))
        calculated = None
        if weight is not None and weight > 0 and quantity is not None and quantity > 0:
            calculated = quantity * weight
            if total is not None and abs(total - calculated) > _UNIT_TOLERANCE * quantity:
                flags.append(Flag("weight_mismatch", False, table_id, row_id, page))
        mass = total if total is not None else calculated
        if mass is None or "bad_total" in codes:
            missing_mass = True
        else:
            masses.append(mass)

    declared = _read_number(table["declared_total"])
    if declared is None and "total_cells" in table:
        flags.append(Flag("total_unreadable", False, table_id, None, table_page))
    elif declared is not None and not missing_mass and abs(declared - sum(masses)) > _TOTAL_TOLERANCE:
        flags.append(Flag("total_mismatch", False, table_id, None, table_page))
    return flags


def _review_flags(table: dict, rows: Iterable[dict]) -> list[Flag]:
    pending = [row for row in rows if not row["confirmed"]]
    flags = []
    header, mapping = table["header"], table["mapping"] or {}
    if table["kind"] == "elements":
        suspect = element_mass_unit_suspect(header, mapping)
    else:
        suspect = bool(pending and unit_suspects(header, mapping))
    if suspect or (pending and table.get("unit_suspect")):
        flags.append(Flag("unit_suspect", True, table["id"], None, table["page"]))
    flags.extend(
        Flag("vision_row", True, table["id"], row["id"], row.get("page", table["page"]))
        for row in pending if row["origin"] == "vision"
    )
    return flags


_SPELLED_FIELDS = ("profile", "standard", "steel")


def _spellings(values: list[str | None]) -> dict[str, set[str]]:
    """Написания (после strip) по ключу двойников; пустые значения не участвуют."""
    result: dict[str, set[str]] = defaultdict(set)
    for value in values:
        if isinstance(value, str) and value.strip():
            result[lookalike_key(value)].add(value.strip())
    return result


def _suspect(value: str | None, spellings: dict[str, set[str]]) -> bool:
    if not isinstance(value, str) or not value.strip():
        return False
    return has_mixed_word(value) or len(spellings[lookalike_key(value)]) > 1


def _lookalike_flags(tables: list[dict]) -> list[Flag]:
    """Мягкая пометка: смешанное слово или другое написание того же значения в разборе."""
    flags: list[Flag] = []
    mark_spellings = _spellings([table["mark"] for table in tables])
    spec_rows = [
        (table, row) for table in tables if table["kind"] == "spec"
        for row in table["rows"] if not row["excluded"] and row["fields"] is not None
    ]
    field_spellings = {
        name: _spellings([row["fields"].get(name) for _, row in spec_rows]) for name in _SPELLED_FIELDS
    }
    for table in tables:
        if _suspect(table["mark"], mark_spellings):
            flags.append(Flag("lookalike_letters", False, table["id"], None, table["page"]))
        for owner, row in spec_rows:
            if owner is table and any(
                _suspect(row["fields"].get(name), field_spellings[name]) for name in _SPELLED_FIELDS
            ):
                flags.append(Flag("lookalike_letters", False, table["id"], row["id"], row.get("page", table["page"])))
    return flags


def intake_flags(data: dict) -> list[Flag]:
    from bulat.intake.elements import element_flags

    verdicts = data.get("vision", {})
    flags = [
        Flag("page_unread", False, None, None, page)
        for page in data["unread_pages"] if verdicts.get(str(page)) != "read"
    ]
    tables = [table for table in data["tables"] if not table["excluded"]]
    spec_and_unknown = [table for table in tables if table["kind"] != "elements"]
    marks = Counter(lookalike_key(table["mark"]) for table in spec_and_unknown if table["mark"])
    quantities: dict[_PartKey, list[tuple[int, Flag]]] = defaultdict(list)
    for table in tables:
        table_id, page = table["id"], table["page"]
        kind = table["kind"]
        if kind != "elements":
            mark = table["mark"]
            multiplier = _multiplier(table)
            if mark:
                if multiplier is None:
                    flags.append(Flag("mark_count_missing", True, table_id, None, page))
                if marks[lookalike_key(mark)] > 1:
                    flags.append(Flag("mark_repeated", True, table_id, None, page))
            else:
                if kind == "spec" and multiplier is None:
                    flags.append(Flag("mark_missing", True, table_id, None, page))
                if marks:
                    flags.append(Flag("double_count", True, table_id, None, page))
        if kind == "unknown":
            flags.append(Flag("table_unknown", table.get("model") == "manual_review", table_id, None, page))
        if table.get("mapped_by") == "model":
            flags.append(Flag("model_mapped", False, table_id, None, page))
        if kind == "spec":
            flags.extend(_review_flags(table, (row for row in table["rows"] if not row["excluded"])))
            flags.extend(_row_flags(table, multiplier, quantities, frozenset(data.get("length_suspect_rows", ()))))
    for contributions in quantities.values():
        # Все слагаемые положительны, поэтому сумма по одной марке не больше суммы позиции.
        if sum(quantity for quantity, _ in contributions) > _MAX_PG_INT:
            flags.extend(flag for _, flag in contributions)
    flags.extend(_lookalike_flags(spec_and_unknown))
    flags.extend(element_flags(tables))
    if {"spec", "elements"} <= {table["kind"] for table in tables}:
        flags.append(Flag("mixed_kinds", True, None, None, None))
    return flags
