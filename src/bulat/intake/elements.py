"""Проверяет и сводит ведомости элементов КМ по маркам."""

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass
from decimal import Decimal

from bulat.intake.flags import Flag, _read_number, _review_flags, intake_flags
from bulat.quoting import mark_name_reason
from bulat.text_keys import lookalike_key

_MAX_MASS_KG = Decimal("100000")
_TOTAL_TOLERANCE = Decimal("0.02")


@dataclass(frozen=True)
class ElementLine:
    mark: str
    profile: str
    steel: str
    total_kg: Decimal
    table: str
    row: str
    page: int


def _enabled_tables(tables: list[dict]) -> Iterator[dict]:
    return (table for table in tables if table["kind"] == "elements" and not table["excluded"])


def has_elements(data: dict) -> bool:
    return any(group for table in _enabled_tables(data["tables"]) for group in _groups(table))


def _field(row: dict, name: str) -> str:
    return (row["fields"] or {}).get(name) or ""


def _groups(table: dict) -> Iterator[list[dict]]:
    # None — продолжения исключённой марки, пустой список — ещё не было марки.
    group: list[dict] | None = []
    for row in table["rows"]:
        if _field(row, "mark").strip():
            if group:
                yield group
            group = None if row["excluded"] else [row]
        elif row["excluded"] or group is None:
            continue
        elif group:
            group.append(row)
        else:
            yield [row]
    if group:
        yield group


def _mass(row: dict) -> tuple[Decimal | None, str | None]:
    total_text = _field(row, "total").strip()
    weight_text = _field(row, "weight").strip()
    quantity_text = _field(row, "quantity").strip()
    calculated = None
    if weight_text and quantity_text:
        weight = _read_number(weight_text)
        quantity = _read_number(quantity_text)
        if weight is not None and weight > 0 and quantity is not None and quantity > 0:
            calculated = weight * quantity
    if total_text:
        total = _read_number(total_text)
        if total is None or total <= 0:
            return None, "bad_total"
        if calculated is not None and abs(total - calculated) > total * _TOTAL_TOLERANCE:
            return total, "total_mismatch"
        return total, None
    if weight_text and quantity_text and calculated is None:
        return None, "bad_total"
    return calculated, None


def _row_flag(code: str, table: dict, row: dict, *, blocking: bool = True) -> Flag:
    return Flag(code, blocking, table["id"], row["id"], row.get("page", table["page"]))


def _inspect(tables: list[dict]) -> tuple[list[tuple[ElementLine, list[dict]]], list[Flag]]:
    lines: list[tuple[ElementLine, list[dict]]] = []
    flags: list[Flag] = []
    marks: dict[str, list[Flag]] = defaultdict(list)
    for table in _enabled_tables(tables):
        groups = list(_groups(table))
        # Для проверки единиц нужна вся шапка, включая колонки массы, пропущенные при разметке.
        flags.extend(_review_flags(table, (row for group in groups for row in group)))
        for rows in groups:
            first = rows[0]
            raw_mark = _field(first, "mark")
            mark = raw_mark.strip()
            if not mark:
                flags.append(_row_flag("mark_missing", table, first))
                continue
            if mark_name_reason(raw_mark) is not None:
                flags.append(_row_flag("bad_mark", table, first))
            marks[lookalike_key(mark)].append(_row_flag("mark_repeated", table, first))
            profile = _field(first, "profile").strip()
            mass = None
            has_mass = False
            for row in rows:
                row_profile = _field(row, "profile").strip()
                if row_profile and row_profile != profile:
                    flags.append(_row_flag("mixed_profiles", table, row, blocking=False))
                value, code = _mass(row)
                if value is None and code is None:
                    continue
                if has_mass or code == "bad_total":
                    flags.append(_row_flag("bad_total", table, row))
                if not has_mass:
                    mass = value
                if code == "total_mismatch":
                    flags.append(_row_flag(code, table, row, blocking=False))
                has_mass = True
            if not has_mass:
                flags.append(_row_flag("weight_missing", table, first))
            if mass is not None:
                if mass > _MAX_MASS_KG:
                    flags.append(_row_flag("unit_suspect", table, first))
                lines.append((ElementLine(
                    mark, profile, _field(first, "steel").strip(), mass,
                    table["id"], first["id"], first.get("page", table["page"]),
                ), rows))
    for occurrences in marks.values():
        if len(occurrences) > 1:
            flags.extend(occurrences)
    return lines, flags


def element_flags(tables: list[dict]) -> list[Flag]:
    return _inspect(tables)[1]


def consolidate_elements(data: dict) -> tuple[list[ElementLine], list[dict]]:
    if any(flag.blocking for flag in intake_flags(data)):
        raise ValueError("intake_blocked")
    groups, _ = _inspect(data["tables"])
    lines = []
    result = []
    for position, (line, rows) in enumerate(groups, start=1):
        lines.append(line)
        result.append({
            "position": position,
            "rows": [row["id"] for row in rows],
            "pages": [row.get("page", line.page) for row in rows],
        })
    return lines, result


def elements_to_json(lines: list[ElementLine]) -> list[dict]:
    return [
        {
            "mark": line.mark, "profile": line.profile, "steel": line.steel, "total_kg": format(line.total_kg, "f"),
            "source": {"table": line.table, "row": line.row, "page": line.page},
        }
        for line in lines
    ]


def elements_from_json(data: list[dict]) -> list[ElementLine]:
    return [
        ElementLine(item["mark"], item["profile"], item["steel"], Decimal(item["total_kg"]),
                    item["source"]["table"], item["source"]["row"], item["source"]["page"])
        for item in data
    ]
