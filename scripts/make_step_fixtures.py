"""Генератор вымышленных STEP-фикстур на CadQuery для тестов и демо."""

from __future__ import annotations

import math
import re
from dataclasses import dataclass
from pathlib import Path

import cadquery as cq

_LENGTH_UNIT_RE = re.compile(
    r"(#(\d+))\s*=\s*\(\s*LENGTH_UNIT\(\)\s*NAMED_UNIT\(\*\)\s*SI_UNIT\(\.MILLI\.,\.METRE\.\)\s*\);"
)


@dataclass(frozen=True)
class StepFixture:
    path: Path
    volumes_mm3: tuple[float, ...]
    names: tuple[str, ...]
    unit: str = "mm"

    @property
    def volume_mm3(self) -> float:
        return sum(self.volumes_mm3)


def plate(out_dir: Path) -> StepFixture:
    """Лист 100×200×10 мм, аналитический объём 200 000 мм³."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "plate.step"
    solid = cq.Workplane("XY").box(200.0, 100.0, 10.0)
    solid.val().exportStep(str(path))
    return StepFixture(path=path, volumes_mm3=(200_000.0,), names=())


def angle(out_dir: Path) -> StepFixture:
    """Уголок 75×75×6 длиной 3000 мм, аналитический объём 2 592 000 мм³."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "angle.step"
    pts = [(0.0, 0.0), (75.0, 0.0), (75.0, 6.0), (6.0, 6.0), (6.0, 75.0), (0.0, 75.0)]
    solid = cq.Workplane("XY").polyline(pts).close().extrude(3000.0)
    solid.val().exportStep(str(path))
    return StepFixture(path=path, volumes_mm3=(2_592_000.0,), names=())


def plate_with_holes(out_dir: Path) -> StepFixture:
    """Лист 300×300×12 мм с 4 отверстиями Ø20 мм, аналитический объём 1 064 920.36 мм³."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "plate_with_holes.step"
    solid = (
        cq.Workplane("XY")
        .box(300.0, 300.0, 12.0)
        .faces(">Z")
        .workplane()
        .rect(180.0, 180.0, forConstruction=True)
        .vertices()
        .hole(20.0)
    )
    solid.val().exportStep(str(path))
    expected_vol = 300.0 * 300.0 * 12.0 - 4.0 * math.pi * (10.0**2) * 12.0
    return StepFixture(path=path, volumes_mm3=(expected_vol,), names=())


def named_assembly(out_dir: Path) -> StepFixture:
    """Сборка с русскими именами, вложенной сборкой и двумя одинаковыми узлами."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "named_assembly.step"

    pts = [(0.0, 0.0), (75.0, 0.0), (75.0, 6.0), (6.0, 6.0), (6.0, 75.0), (0.0, 75.0)]
    angle_wp = cq.Workplane("XY").polyline(pts).close().extrude(1000.0)
    plate_wp = cq.Workplane("XY").box(200.0, 100.0, 12.0)

    sub = cq.Assembly(name="Узел")
    sub.add(angle_wp, name="Уголок 75x75x6 С255")

    root = cq.Assembly(name="Рама")
    root.add(sub, name="Узел_1", loc=cq.Location((0.0, 0.0, 0.0)))
    root.add(sub, name="Узел_2", loc=cq.Location((500.0, 0.0, 0.0)))
    root.add(plate_wp, name="Лист 12 С345", loc=cq.Location((0.0, 300.0, 0.0)))
    root.export(str(path))

    angle_vol = 864.0 * 1000.0
    plate_vol = 200.0 * 100.0 * 12.0
    return StepFixture(
        path=path,
        volumes_mm3=(angle_vol, angle_vol, plate_vol),
        names=("Уголок 75x75x6 С255", "Уголок 75x75x6 С255", "Лист 12 С345"),
    )


def big(out_dir: Path, n: int = 500) -> StepFixture:
    """Сборка из n одинаковых пластин для проверки масштаба и бюджета времени."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / f"big_{n}.step"
    box_wp = cq.Workplane("XY").box(100.0, 50.0, 10.0)
    asm = cq.Assembly(name="Большая_сборка")
    for idx in range(n):
        row, col = divmod(idx, 25)
        asm.add(box_wp, name=f"Лист 10 С245 №{idx}", loc=cq.Location((col * 120.0, row * 70.0, 0.0)))
    asm.export(str(path))
    vol = 100.0 * 50.0 * 10.0
    return StepFixture(
        path=path,
        volumes_mm3=(vol,) * n,
        names=tuple(f"Лист 10 С245 №{i}" for i in range(n)),
    )


def inches_file(out_dir: Path) -> StepFixture:
    """Брусок 10×2×1 дюйм (254×50.8×25.4 мм) в единицах INCH."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "inches.step"
    cq.Workplane("XY").box(10.0, 2.0, 1.0).val().exportStep(str(path))

    text = path.read_text(encoding="utf-8")
    match = _LENGTH_UNIT_RE.search(text)
    if match is None:
        raise RuntimeError("LENGTH_UNIT SI_UNIT(.MILLI.,.METRE.) not found in generated STEP")
    orig_id = int(match.group(2))
    base_id = orig_id + 1000
    dim_id = orig_id + 1001
    meas_id = orig_id + 1002
    replacement = (
        f"#{orig_id} = ( CONVERSION_BASED_UNIT('INCH',#{meas_id}) LENGTH_UNIT() NAMED_UNIT(#{dim_id}) );\n"
        f"#{dim_id} = DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.);\n"
        f"#{meas_id} = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(25.4),#{base_id});\n"
        f"#{base_id} = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );"
    )
    path.write_text(text[: match.start()] + replacement + text[match.end() :], encoding="utf-8")
    vol_mm3 = 254.0 * 50.8 * 25.4
    return StepFixture(path=path, volumes_mm3=(vol_mm3,), names=(), unit="in")


def raw_utf8_names(out_dir: Path) -> StepFixture:
    """STEP с именами деталей, записанными как сырые байты UTF-8 (не \\X2\\)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "raw_utf8_names.step"
    asm = cq.Assembly(name="Сборка")
    asm.add(cq.Workplane("XY").box(100.0, 50.0, 10.0), name="Уголок 75x75x6 С255")
    asm.export(str(path))
    vol = 100.0 * 50.0 * 10.0
    return StepFixture(path=path, volumes_mm3=(vol,), names=("Уголок 75x75x6 С255",))


def open_shell(out_dir: Path) -> StepFixture:
    """Незамкнутая грань/оболочка без объёма (для проверки skipped_no_volume)."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "open_shell.step"
    face = cq.Workplane("XY").rect(100.0, 200.0).extrude(10.0).faces(">Z").val()
    face.exportStep(str(path))
    return StepFixture(path=path, volumes_mm3=(), names=())


def huge_model(out_dir: Path) -> StepFixture:
    """Тело с габаритом 600 м (> 500 м), чтобы проверить отказ step_units_implausible."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "huge_model.step"
    cq.Workplane("XY").box(600_000.0, 1000.0, 1000.0).val().exportStep(str(path))
    return StepFixture(path=path, volumes_mm3=(600_000.0 * 1000.0 * 1000.0,), names=())


def unknown_units_file(out_dir: Path) -> StepFixture:
    """STEP с неизвестной единицей длины (FURLONG) для проверки отказа step_units."""
    out_dir.mkdir(parents=True, exist_ok=True)
    path = out_dir / "unknown_units.step"
    cq.Workplane("XY").box(10.0, 10.0, 10.0).val().exportStep(str(path))
    text = path.read_text(encoding="utf-8")
    match = _LENGTH_UNIT_RE.search(text)
    if match is None:
        raise RuntimeError("LENGTH_UNIT SI_UNIT(.MILLI.,.METRE.) not found in generated STEP")
    orig_id = int(match.group(2))
    base_id = orig_id + 1000
    dim_id = orig_id + 1001
    meas_id = orig_id + 1002
    replacement = (
        f"#{orig_id} = ( CONVERSION_BASED_UNIT('FURLONG',#{meas_id}) LENGTH_UNIT() NAMED_UNIT(#{dim_id}) );\n"
        f"#{dim_id} = DIMENSIONAL_EXPONENTS(1.,0.,0.,0.,0.,0.,0.);\n"
        f"#{meas_id} = LENGTH_MEASURE_WITH_UNIT(LENGTH_MEASURE(201168.0),#{base_id});\n"
        f"#{base_id} = ( LENGTH_UNIT() NAMED_UNIT(*) SI_UNIT(.MILLI.,.METRE.) );"
    )
    path.write_text(text[: match.start()] + replacement + text[match.end() :], encoding="utf-8")
    return StepFixture(path=path, volumes_mm3=(), names=(), unit="furlong")
