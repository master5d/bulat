"""Преобразует результат чтения STEP в данные разбора формы build_intake."""

from __future__ import annotations

from dataclasses import dataclass
import re
from math import floor, log10
from decimal import ROUND_HALF_UP, Decimal

from bulat.intake.headers import FIELDS
from bulat.intake.step_names import fix_name, parse_name
from bulat.intake.step_read import StepBody, StepRead

STEEL_DENSITY_KG_PER_MM3 = Decimal("7850") / Decimal("1000000000")
_KG_PRECISION = Decimal("0.001")
_MM_PRECISION = Decimal("0.1")
_SHEET_THICKNESS_RATIO = 5

STEP_HEADER: tuple[str, ...] = (
    "Поз.",
    "Профиль",
    "ГОСТ",
    "Марка стали",
    "Длина, мм",
    "Кол-во",
    "Масса ед., кг",
    "Масса общ., кг",
)
STEP_MAPPING: dict[str, int] = {field: idx for idx, field in enumerate(FIELDS)}

_GroupKey = tuple[str, str, tuple[int, float], tuple[float, float, float]]


@dataclass
class _BodyGroup:
    name: str
    material: str | None
    volume_mm3: float
    dims_mm: tuple[float, float, float]
    count: int = 0


def _sorted_dims(size_mm: tuple[float, float, float]) -> tuple[float, float, float]:
    d0, d1, d2 = sorted((float(size_mm[0]), float(size_mm[1]), float(size_mm[2])), reverse=True)
    return (d0, d1, d2)


def _fmt_mm(value: float) -> str:
    rounded = Decimal(str(value)).quantize(_MM_PRECISION, rounding=ROUND_HALF_UP)
    if rounded == rounded.to_integral_value():
        return str(int(rounded))
    return format(rounded.normalize(), "f")


def _weight_kg(volume_mm3: float) -> Decimal:
    return (Decimal(str(volume_mm3)) * STEEL_DENSITY_KG_PER_MM3).quantize(_KG_PRECISION, rounding=ROUND_HALF_UP)


def _quant(value: float) -> tuple[int, float]:
    """Квантует число с относительным допуском ~1e-6 (шум float не расщепляет группы)."""
    if value <= 0.0:
        return (0, 0.0)
    exponent = floor(log10(value))
    return (exponent, round(value / 10**exponent, 5))


def _group_bodies(bodies: list[StepBody]) -> list[_BodyGroup]:
    groups: dict[_GroupKey, _BodyGroup] = {}
    for body in bodies:
        name = fix_name(body.name).strip()
        material = fix_name(body.material).strip() if body.material else None
        if material == "":
            material = None
        dims = _sorted_dims(body.size_mm)
        key: _GroupKey = (
            name,
            material or "",
            _quant(body.volume_mm3),
            (round(dims[0], 1), round(dims[1], 1), round(dims[2], 1)),
        )
        group = groups.get(key)
        if group is None:
            group = _BodyGroup(name=name, material=material, volume_mm3=body.volume_mm3, dims_mm=dims, count=0)
            groups[key] = group
        group.count += 1
    return list(groups.values())


_SECTION_RE = re.compile(r"\d+(?:[.,]\d+)?(?:\s*[xXхХ×]\s*\d+(?:[.,]\d+)?)+")


def _section_max(profile: str) -> float | None:
    """Наибольшая сторона сечения из названия профиля вида «Уголок 75x75x6» (иначе None)."""
    match = _SECTION_RE.search(profile)
    if match is None:
        return None
    numbers = [float(n.replace(",", ".")) for n in re.findall(r"\d+(?:[.,]\d+)?", match.group(0))]
    return max(numbers)


def _length_suspect(profile: str, dims: tuple[float, float, float]) -> bool:
    """Габарит не согласуется с сечением из названия: длина меньше сечения или обе другие стороны больше него."""
    section = _section_max(profile)
    if section is None:
        return False
    d_max, d_mid, d_min = dims
    return d_max < section or (d_mid > section and d_min > section)


def build_step_intake(read: StepRead) -> dict:
    """Строит данные разбора в единой форме build_intake из прочитанного STEP."""
    rows: list[dict] = []
    suspect_rows: list[str] = []
    for position, group in enumerate(_group_bodies(read.bodies), start=1):
        d_max, d_mid, d_min = group.dims_mm
        is_sheet = d_min > 0.0 and d_mid > 0.0 and d_min * _SHEET_THICKNESS_RATIO <= d_mid

        hints = parse_name(group.name)
        mat_hints = parse_name(group.material) if group.material else None

        if is_sheet and (hints.profile is None or hints.kind == "sheet"):
            profile = f"-{_fmt_mm(d_min)}x{_fmt_mm(d_mid)}"
        else:
            profile = hints.profile or ""

        standard = hints.standard or (mat_hints.standard if mat_hints else None) or ""
        steel = hints.steel or (mat_hints.steel if mat_hints else None) or ""
        not_steel = hints.not_steel or (mat_hints.not_steel if mat_hints else False)

        if not is_sheet and _length_suspect(profile, group.dims_mm):
            suspect_rows.append(f"t1r{position}")
        length_mm = int(Decimal(str(d_max)).quantize(Decimal("1"), rounding=ROUND_HALF_UP))
        unit_weight = _weight_kg(group.volume_mm3)
        total_weight = (unit_weight * group.count).quantize(_KG_PRECISION, rounding=ROUND_HALF_UP)

        fields = {
            "position": str(position),
            "profile": profile,
            "standard": standard,
            "steel": steel,
            "length": str(length_mm),
            "quantity": str(group.count),
            "weight": format(unit_weight, "f"),
            "total": format(total_weight, "f"),
        }
        cells = [fields[field] for field in FIELDS]

        rows.append(
            {
                "id": f"t1r{position}",
                "page": 1,
                "cells": cells,
                "fields": fields,
                "origin": "step",
                "edited": False,
                "confirmed": False,
                "excluded": False,
                "note": group.name,
                "material": group.material,
                "material_hint": "not_steel" if not_steel else None,
            }
        )

    table = {
        "id": "t1",
        "page": 1,
        "title": "STEP",
        "kind": "spec",
        "header": list(STEP_HEADER),
        "mapping": dict(STEP_MAPPING),
        "mapped_by": "step",
        "mark": None,
        "mark_count": None,
        "no_mark": True,
        "excluded": False,
        "declared_total": None,
        "rows": rows,
    }
    return {
        "pages": 1,
        "unread_pages": [],
        "tables": [table],
        "result": None,
        "source": "step",
        "skipped_no_volume": read.skipped_no_volume,
        "step_unit": read.unit,
        "step_extent_mm": round(read.model_extent_mm, 1),
        "length_suspect_rows": suspect_rows,
    }
