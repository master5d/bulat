"""Synthetic KMD report package for the demo shop: four tables of an invented building.

Everything here is made up: the object, the marks, the lengths and the quantities. Profile masses and paint
perimeters are rounded demo figures, not a reference catalogue.
"""

from __future__ import annotations

import io
import math
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from openpyxl import Workbook

from bulat.cutting.model import Rule, Rules

ORDER = "ДЕМО-001-КМД"
OBJECT = "Демо-склад 18 × 36 м (вымышленный объект)"
NOTE = "Данные вымышленные: демо-цех Булата."

# Надбавка на раскрой «плоским процентом» и запас метизов — демо-значения.
ALLOWANCE = Decimal("0.03")
FASTENER_RESERVE = Decimal("0.05")
STOCK_LENGTH_MM = 12_000

FILES = {
    "parts": "Ведомость деталей.xlsx",
    "metal": "Выборка металла.xlsx",
    "fasteners": "Ведомость метизов.xlsx",
    "paint": "Ведомость окраски марок.xlsx",
}

_STEEL_KG_PER_MM3 = Decimal("0.00000785")
_SHEET_GOST = "ГОСТ 19903-2015"


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class Profile:
    name: str
    gost: str
    kg_per_m: Decimal
    paint_m2_per_m: Decimal


def _profile(name: str, gost: str, kg_per_m: str, paint_m2_per_m: str) -> Profile:
    return Profile(name, gost, Decimal(kg_per_m), Decimal(paint_m2_per_m))


_I30 = _profile("I30Б1", "ГОСТ Р 57837-2017", "32.9", "1.17")
_I40 = _profile("I40Б2", "ГОСТ Р 57837-2017", "66.0", "1.45")
_CH20 = _profile("Швеллер 20П", "ГОСТ 8240-97", "18.4", "0.66")
_L100 = _profile("Уголок 100x8", "ГОСТ 8509-93", "12.25", "0.39")
_T140 = _profile("Труба 140x140x5", "ГОСТ 30245-2003", "20.69", "0.56")
_T100 = _profile("Труба 100x100x4", "ГОСТ 30245-2003", "11.73", "0.40")
_T80 = _profile("Труба 80x80x4", "ГОСТ 30245-2003", "9.22", "0.32")


@dataclass(frozen=True)
class Part:
    """A part of one assembly: rolled profile by length, or a plate «-thickness x width» by length."""

    profile: str
    gost: str
    steel: str
    length_mm: int
    count: int
    weight_kg: Decimal
    paint_m2: Decimal
    metal_group: str


def _rolled(profile: Profile, steel: str, length_mm: int, count: int) -> Part:
    metres = Decimal(length_mm) / 1000
    return Part(
        profile.name, profile.gost, steel, length_mm, count,
        _q2(profile.kg_per_m * metres), profile.paint_m2_per_m * metres, profile.name,
    )


def _plate(thickness: int, width: int, steel: str, length_mm: int, count: int) -> Part:
    weight = _q2(Decimal(thickness * width * length_mm) * _STEEL_KG_PER_MM3)
    paint = Decimal(2 * width * length_mm) / 1_000_000
    return Part(f"-{thickness}x{width}", _SHEET_GOST, steel, length_mm, count, weight, paint, f"Лист {thickness}")


@dataclass(frozen=True)
class Fastener:
    name: str
    grade: str
    gost: str
    kg_per_1000: Decimal
    count: int


def _bolt_set(size: int, length: int, bolts: int) -> tuple[Fastener, ...]:
    bolt_kg, nut_kg, washer_kg = {16: ("113", "33", "11.3"), 20: ("240", "63", "17.2")}[size]
    return (
        Fastener(f"Болт М{size}x{length}", "8.8", "ГОСТ 7798-70", Decimal(bolt_kg), bolts),
        Fastener(f"Гайка М{size}", "8", "ГОСТ 5915-70", Decimal(nut_kg), bolts),
        Fastener(f"Шайба {size}", "", "ГОСТ 11371-78", Decimal(washer_kg), bolts * 2),
    )


@dataclass(frozen=True)
class Assembly:
    mark: str
    name: str
    quantity: int
    parts: tuple[Part, ...]
    fasteners: tuple[Fastener, ...] = ()


# Длины подобраны под раскрой хлыста 12 м: 5 980 и 5 990 — две детали впритык; 6 020 — две уже не входят;
# 7 450, 8 400 и 9 050 — остаток с каждого хлыста; 12 300 — длиннее хлыста, без стыка не сделать.
ASSEMBLIES: tuple[Assembly, ...] = (
    Assembly("К1", "Колонна", 14, (
        _rolled(_I30, "С355", 8_400, 1),
        _plate(20, 400, "С355", 400, 1),
        _plate(12, 300, "С255", 300, 1),
        _plate(10, 140, "С255", 250, 4),
    )),
    Assembly("ФС1", "Ферма стропильная", 7, (
        _rolled(_T140, "С355", 9_050, 2),
        _rolled(_T140, "С355", 12_300, 1),
        _rolled(_T100, "С255", 2_310, 8),
        _rolled(_T80, "С255", 1_480, 5),
        _plate(10, 250, "С255", 320, 4),
    ), _bolt_set(20, 70, 8)),
    Assembly("Б1", "Балка", 6, (
        _rolled(_I40, "С255", 5_870, 1),
        _plate(12, 200, "С255", 410, 2),
    ), _bolt_set(20, 70, 8)),
    Assembly("П1", "Прогон", 48, (
        _rolled(_CH20, "С255", 5_980, 1),
        _plate(8, 100, "С255", 180, 2),
    ), _bolt_set(16, 50, 4)),
    Assembly("П2", "Прогон", 12, (
        _rolled(_CH20, "С255", 6_020, 1),
        _plate(8, 100, "С255", 180, 2),
    ), _bolt_set(16, 50, 4)),
    Assembly("РС1", "Распорка", 20, (
        _rolled(_T80, "С255", 5_990, 1),
        _plate(8, 100, "С255", 180, 2),
    ), _bolt_set(16, 50, 4)),
    Assembly("СВ1", "Связь", 12, (
        _rolled(_L100, "С255", 7_450, 1),
        _plate(8, 200, "С255", 260, 2),
    ), _bolt_set(16, 50, 4)),
)


@dataclass(frozen=True)
class PartRow:
    position: int
    profile: str
    gost: str
    steel: str
    length_mm: int
    quantity: int
    weight_kg: Decimal
    total_kg: Decimal
    marks: tuple[tuple[str, int], ...]
    metal_group: str


def part_rows() -> list[PartRow]:
    """One position per (profile, steel, length); a position lists the marks it goes into."""
    merged: dict[tuple[str, str, int], tuple[Part, list[tuple[str, int]]]] = {}
    for assembly in ASSEMBLIES:
        for part in assembly.parts:
            _, marks = merged.setdefault((part.profile, part.steel, part.length_mm), (part, []))
            marks.append((assembly.mark, part.count * assembly.quantity))
    rows = []
    for position, (part, marks) in enumerate(merged.values(), start=1):
        quantity = sum(count for _, count in marks)
        rows.append(PartRow(
            position, part.profile, part.gost, part.steel, part.length_mm, quantity,
            part.weight_kg, part.weight_kg * quantity, tuple(marks), part.metal_group,
        ))
    return rows


def _workbook(title: str, header: tuple[str, ...], rows: list[tuple], total: tuple) -> bytes:
    workbook = Workbook()
    sheet = workbook.active
    sheet.title = title[:31]
    for line in (title, f"Заказ: {ORDER}", f"Объект: {OBJECT}", NOTE):
        sheet.append([line])
    sheet.append([])
    sheet.append(header)
    for row in rows:
        sheet.append([float(cell) if isinstance(cell, Decimal) else cell for cell in row])
    sheet.append([float(cell) if isinstance(cell, Decimal) else cell for cell in total])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _parts_table() -> bytes:
    rows = part_rows()
    return _workbook(
        "Ведомость деталей",
        ("Позиция", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во", "Масса детали, кг",
         "Масса всех, кг", "Отправочные марки"),
        [(row.position, row.profile, row.gost, row.steel, row.length_mm, row.quantity, row.weight_kg, row.total_kg,
          "; ".join(f"{mark} ({count})" for mark, count in row.marks)) for row in rows],
        ("Итого", None, None, None, None, sum(row.quantity for row in rows), None,
         sum((row.total_kg for row in rows), Decimal(0))),
    )


def _metal_table() -> bytes:
    groups: dict[tuple[str, str, str], Decimal] = {}
    for row in part_rows():
        key = (row.metal_group, row.gost, row.steel)
        groups[key] = groups.get(key, Decimal(0)) + row.total_kg
    rows = [(*key, net, _q2(net * (1 + ALLOWANCE))) for key, net in groups.items()]
    percent = int(ALLOWANCE * 100)
    return _workbook(
        "Выборка металла",
        ("Профиль", "ГОСТ профиля", "Марка стали", "Масса, кг", f"Масса с надбавкой на раскрой {percent} %, кг"),
        rows,
        ("Итого", None, None, sum((row[3] for row in rows), Decimal(0)), sum((row[4] for row in rows), Decimal(0))),
    )


def _fasteners_table() -> bytes:
    counts: dict[tuple[str, str, str, Decimal], int] = {}
    for assembly in ASSEMBLIES:
        for item in assembly.fasteners:
            key = (item.name, item.grade, item.gost, item.kg_per_1000)
            counts[key] = counts.get(key, 0) + item.count * assembly.quantity
    rows = []
    for (name, grade, gost, kg_per_1000), count in sorted(counts.items()):
        reserved = math.ceil(count * (1 + FASTENER_RESERVE))
        rows.append((name, grade or None, gost, count, reserved, kg_per_1000, _q2(kg_per_1000 * reserved / 1000)))
    percent = int(FASTENER_RESERVE * 100)
    return _workbook(
        "Ведомость метизов",
        ("Наименование", "Класс прочности", "ГОСТ", "Количество", f"Количество с запасом {percent} %",
         "Масса 1000 шт., кг", "Масса всех с запасом, кг"),
        rows,
        ("Итого", None, None, None, None, None, sum((row[6] for row in rows), Decimal(0))),
    )


def _paint_table() -> bytes:
    rows = []
    for assembly in ASSEMBLIES:
        weight = sum((part.weight_kg * part.count for part in assembly.parts), Decimal(0))
        area = _q2(sum((part.paint_m2 * part.count for part in assembly.parts), Decimal(0)))
        rows.append((
            assembly.mark, assembly.name, assembly.quantity, weight, weight * assembly.quantity,
            area, area * assembly.quantity,
        ))
    return _workbook(
        "Ведомость окраски марок",
        ("Марка", "Наименование", "Количество", "Масса одной, кг", "Масса всех, кг", "Площадь окраски одной, м2",
         "Площадь окраски всех, м2"),
        rows,
        ("Итого", None, sum(row[2] for row in rows), None, sum((row[4] for row in rows), Decimal(0)), None,
         sum((row[6] for row in rows), Decimal(0))),
    )


def demo_rules() -> Rules:
    """Вымышленные правила материалов и цены демо-цеха для раскроя."""
    default = Rule(
        stock_lengths_mm=(STOCK_LENGTH_MM,),
        kerf_mm=3,
        end_trim_mm=0,
        max_splices=1,
        min_piece_mm=500,
        price_per_tonne=Decimal("90000"),
    )
    return Rules(
        default=default,
        by_key={
            ("Труба 80x80x4", None): Rule(
                stock_lengths_mm=(STOCK_LENGTH_MM, 6_000),
                kerf_mm=default.kerf_mm,
                end_trim_mm=default.end_trim_mm,
                max_splices=default.max_splices,
                min_piece_mm=400,
                price_per_tonne=default.price_per_tonne,
            ),
            ("Труба 140x140x5", "С355"): Rule(
                stock_lengths_mm=default.stock_lengths_mm,
                kerf_mm=default.kerf_mm,
                end_trim_mm=default.end_trim_mm,
                max_splices=default.max_splices,
                min_piece_mm=700,
                price_per_tonne=Decimal("105000"),
            ),
            ("Лист 20", "С355"): Rule(
                stock_lengths_mm=default.stock_lengths_mm,
                kerf_mm=default.kerf_mm,
                end_trim_mm=default.end_trim_mm,
                max_splices=default.max_splices,
                min_piece_mm=default.min_piece_mm,
                price_per_tonne=Decimal("98000"),
            ),
        },
        flat_allowance=ALLOWANCE,
        splice_price=Decimal("1500"),
    )


def build_package() -> dict[str, bytes]:
    """File name → xlsx bytes for the four tables of the demo KMD package."""
    return {
        FILES["parts"]: _parts_table(),
        FILES["metal"]: _metal_table(),
        FILES["fasteners"]: _fasteners_table(),
        FILES["paint"]: _paint_table(),
    }
