"""Сводная ведомость металла по ведомости деталей."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal

from bulat.cutting.model import PartLine


@dataclass(frozen=True)
class GroupSummary:
    """Сводная строка по группе металла, стандарту и марке стали."""

    group: str
    standard: str
    steel: str
    plate: bool
    parts: int
    length_mm: int
    net_kg: Decimal


def summarize(parts: Sequence[PartLine]) -> list[GroupSummary]:
    """Собирает сводную ведомость по ключу (group, standard, steel) в порядке первого появления."""
    acc: dict[tuple[str, str, str], list] = {}
    for part in parts:
        key = (part.group, part.standard, part.steel)
        entry = acc.get(key)
        part_length = 0 if part.is_plate else part.length_mm * part.quantity
        part_weight = part.weight_kg * part.quantity
        if entry is None:
            acc[key] = [part.is_plate, part.quantity, part_length, part_weight]
        else:
            entry[1] += part.quantity
            entry[2] += part_length
            entry[3] += part_weight

    return [
        GroupSummary(
            group=group,
            standard=standard,
            steel=steel,
            plate=plate,
            parts=count,
            length_mm=length_mm,
            net_kg=net_kg,
        )
        for (group, standard, steel), (plate, count, length_mm, net_kg) in acc.items()
    ]


def kg_per_mm(summary: GroupSummary) -> Decimal:
    """Масса погонного миллиметра проката; для листа не вызывается."""
    if summary.plate or summary.length_mm <= 0:
        raise ValueError("plate_has_no_linear_mass")
    return summary.net_kg / summary.length_mm
