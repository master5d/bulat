"""Сводит проверенные строки проекта в ведомость деталей."""

from dataclasses import dataclass, field

from bulat.cutting.model import PartLine
from bulat.intake.flags import _PartKey, _check_row, _multiplier, _part_key, intake_flags
from bulat.text_keys import lookalike_key


@dataclass
class _PartGroup:
    quantity: int = 0
    marks: dict[str, int] = field(default_factory=dict)
    rows: list[str] = field(default_factory=list)
    pages: list[int] = field(default_factory=list)


def consolidate(data: dict) -> tuple[list[PartLine], list[dict]]:
    """Сводит спецификации с заданным числом марок или подтверждённым отсутствием марки."""
    if any(flag.blocking for flag in intake_flags(data)):
        raise ValueError("intake_blocked")

    spellings = _spellings(data)
    groups: dict[_PartKey, _PartGroup] = {}
    for table in data["tables"]:
        if table["excluded"] or table["kind"] != "spec":
            continue
        mark = table["mark"]
        multiplier = _multiplier(table)
        assert multiplier is not None
        for row in table["rows"]:
            if row["excluded"]:
                continue
            part, _ = _check_row(row["fields"])
            assert part is not None
            key = _part_key(part)
            group = groups.get(key)
            if group is None:
                group = groups[key] = _PartGroup()
            quantity = part.quantity * multiplier
            group.quantity += quantity
            if mark:
                group.marks[mark] = group.marks.get(mark, 0) + quantity
            group.rows.append(row["id"])
            group.pages.append(row.get("page", table["page"]))

    parts = []
    result = []
    for position, (key, group) in enumerate(groups.items(), start=1):
        profile, standard, steel = (spellings[index][part_key] for index, part_key in enumerate(key[:3]))
        _, _, _, length, weight = key
        parts.append(PartLine(position, profile, standard, steel, length, group.quantity, weight, tuple(group.marks.items())))
        result.append({"position": position, "rows": group.rows, "pages": group.pages})
    return parts, result


def _spellings(data: dict) -> tuple[dict[str, str], dict[str, str], dict[str, str]]:
    """Написание профиля, ГОСТ и стали по ключу на весь разбор: первая строка текста, иначе первая."""
    chosen: tuple[dict[str, tuple[str, bool]], ...] = ({}, {}, {})
    for table in data["tables"]:
        if table["excluded"] or table["kind"] != "spec":
            continue
        for row in table["rows"]:
            if row["excluded"]:
                continue
            part, _ = _check_row(row["fields"])
            assert part is not None
            is_text = row["origin"] == "text"
            for found, value in zip(chosen, (part.profile, part.standard, part.steel)):
                key = lookalike_key(value)
                if key not in found or (is_text and not found[key][1]):
                    found[key] = (value, is_text)
    return tuple({key: value for key, (value, _) in found.items()} for found in chosen)
