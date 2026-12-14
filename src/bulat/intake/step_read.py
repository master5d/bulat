"""Чтение геометрии и дерева сборки STEP через OpenCascade (cadquery-ocp)."""

from __future__ import annotations

from dataclasses import dataclass
from math import isfinite
from pathlib import Path
from tempfile import TemporaryDirectory
from contextlib import nullcontext
from time import monotonic

from OCP.Bnd import Bnd_Box
from OCP.BRepBndLib import BRepBndLib
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.IFSelect import IFSelect_RetDone
from OCP.Interface import Interface_Static
from OCP.STEPCAFControl import STEPCAFControl_Reader
from OCP.TCollection import TCollection_AsciiString, TCollection_ExtendedString
from OCP.TColStd import TColStd_SequenceOfAsciiString
from OCP.TDataStd import TDataStd_Name
from OCP.TDF import TDF_Label, TDF_LabelSequence, TDF_Tool
from OCP.TDocStd import TDocStd_Document
from OCP.TopAbs import TopAbs_SOLID
from OCP.TopExp import TopExp_Explorer
from OCP.TopLoc import TopLoc_Location
from OCP.XCAFDoc import XCAFDoc, XCAFDoc_DocumentTool, XCAFDoc_GraphNode

from bulat.errors import ProjectFileInvalid
from bulat.intake.step_names import fix_name

MIN_MODEL_EXTENT_MM = 100.0
MAX_MODEL_EXTENT_MM = 500_000.0

_UNIT_MAP: dict[str, str] = {
    "mm": "mm",
    "millimetre": "mm",
    "millimeter": "mm",
    "millimetres": "mm",
    "millimeters": "mm",
    "cm": "cm",
    "centimetre": "cm",
    "centimeter": "cm",
    "centimetres": "cm",
    "centimeters": "cm",
    "m": "m",
    "metre": "m",
    "meter": "m",
    "metres": "m",
    "meters": "m",
    "in": "in",
    "inch": "in",
    "inches": "in",
}


@dataclass(frozen=True)
class StepBody:
    name: str
    material: str | None
    volume_mm3: float
    size_mm: tuple[float, float, float]


@dataclass(frozen=True)
class StepRead:
    bodies: list[StepBody]
    skipped_no_volume: int
    unit: str
    model_extent_mm: float = 0.0


def _check_budget(deadline: float) -> None:
    if monotonic() >= deadline:
        raise ProjectFileInvalid("read_timeout")


def _validate_header_and_trailer(data: bytes) -> None:
    head = data[:512]
    if head.startswith(b"\xef\xbb\xbf"):
        head = head[3:]
    if not head.lstrip().startswith(b"ISO-10303-21"):
        raise ProjectFileInvalid("not_step")
    if b"END-ISO-10303-21" not in data:
        raise ProjectFileInvalid("damaged")


def _extract_unit(reader: STEPCAFControl_Reader) -> str:
    length_units = TColStd_SequenceOfAsciiString()
    angle_units = TColStd_SequenceOfAsciiString()
    solid_units = TColStd_SequenceOfAsciiString()
    reader.Reader().FileUnits(length_units, angle_units, solid_units)
    if length_units.Length() == 0:
        raise ProjectFileInvalid("step_units")

    normalized: list[str] = []
    for idx in range(1, length_units.Length() + 1):
        raw = length_units.Value(idx).ToCString().strip().lower()
        canonical = _UNIT_MAP.get(raw)
        if canonical is None:
            raise ProjectFileInvalid("step_units")
        normalized.append(canonical)
    return normalized[0]


def _label_name(label: TDF_Label) -> str:
    attr = TDataStd_Name()
    if label.FindAttribute(TDataStd_Name.GetID_s(), attr):
        return fix_name(attr.Get().ToExtString()).strip()
    return ""


def _label_material(label: TDF_Label) -> str | None:
    guid = XCAFDoc.MaterialRefGUID_s()
    if not label.IsAttribute(guid):
        return None
    node = XCAFDoc_GraphNode()
    if not label.FindAttribute(guid, node):
        return None
    if node.NbFathers() < 1:
        return None
    mat_label = node.GetFather(1).Label()
    name = _label_name(mat_label)
    return name or None


def _shape_has_solid(shape) -> bool:
    explorer = TopExp_Explorer(shape, TopAbs_SOLID)
    return explorer.More()


def _sorted_bbox_mm(shape) -> tuple[float, float, float]:
    box = Bnd_Box()
    BRepBndLib.AddOptimal_s(shape, box, False, False)
    if box.IsVoid():
        return (0.0, 0.0, 0.0)
    xmin, ymin, zmin, xmax, ymax, zmax = box.Get()
    dims = sorted((xmax - xmin, ymax - ymin, zmax - zmin), reverse=True)
    return (float(dims[0]), float(dims[1]), float(dims[2]))


def _shape_volume(shape) -> float:
    props = GProp_GProps()
    BRepGProp.VolumeProperties_s(shape, props)
    return float(props.Mass())


def read_step(data: bytes, *, budget_s: float, source_path: str | None = None) -> StepRead:
    """Читает STEP из байтов в мм, обходит дерево XCAF и считает объёмы и габариты тел.

    source_path — готовый файл с теми же байтами (родитель создал его во временном
    каталоге); тогда копия не пишется и в TMP ничего не остаётся при убийстве процесса.
    """
    if not isfinite(budget_s) or budget_s <= 0:
        raise ProjectFileInvalid("read_timeout")
    deadline = monotonic() + budget_s

    _validate_header_and_trailer(data)
    _check_budget(deadline)

    Interface_Static.SetCVal_s("xstep.cascade.unit", "MM")

    with TemporaryDirectory(prefix="bulat-step-") if source_path is None else nullcontext() as tmp_dir:
        if source_path is None:
            step_path = Path(tmp_dir) / "model.step"
            step_path.write_bytes(data)
        else:
            step_path = Path(source_path)

        reader = STEPCAFControl_Reader()
        reader.SetNameMode(True)
        reader.SetMatMode(True)

        try:
            status = reader.ReadFile(str(step_path))
        except Exception:
            raise ProjectFileInvalid("damaged") from None

        if status != IFSelect_RetDone:
            raise ProjectFileInvalid("damaged")

        _check_budget(deadline)
        unit = _extract_unit(reader)

        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        try:
            transferred = reader.Transfer(doc)
        except Exception:
            raise ProjectFileInvalid("damaged") from None
        if not transferred:
            raise ProjectFileInvalid("damaged")

    _check_budget(deadline)

    shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

    bodies: list[StepBody] = []
    skipped_no_volume = 0
    model_box = Bnd_Box()
    proto_cache: dict[str, tuple[float, tuple[float, float, float]]] = {}

    def walk(label: TDF_Label, parent_loc: TopLoc_Location, inherited_name: str, inherited_mat: str | None) -> None:
        nonlocal skipped_no_volume
        _check_budget(deadline)

        name = _label_name(label)
        material = _label_material(label) or inherited_mat

        if shape_tool.IsReference_s(label):
            loc = parent_loc.Multiplied(shape_tool.GetLocation_s(label))
            referred = TDF_Label()
            if shape_tool.GetReferredShape_s(label, referred):
                walk(referred, loc, name or inherited_name, material)
            return

        if shape_tool.IsAssembly_s(label):
            comps = TDF_LabelSequence()
            shape_tool.GetComponents_s(label, comps)
            for idx in range(1, comps.Length() + 1):
                walk(comps.Value(idx), parent_loc, name or inherited_name, material)
            return

        shape = shape_tool.GetShape_s(label)
        if shape.IsNull():
            return

        if not _shape_has_solid(shape):
            skipped_no_volume += 1
            return

        key = TCollection_AsciiString()
        TDF_Tool.Entry_s(label, key)
        proto_key = key.ToCString()
        cached = proto_cache.get(proto_key)
        if cached is None:
            cached = (_shape_volume(shape), _sorted_bbox_mm(shape))
            proto_cache[proto_key] = cached
        volume, size_mm = cached
        if not isfinite(volume) or volume <= 0.0:
            skipped_no_volume += 1
            return

        located = shape.Moved(parent_loc) if not parent_loc.IsIdentity() else shape
        BRepBndLib.AddOptimal_s(located, model_box, False, False)

        bodies.append(
            StepBody(
                name=name or inherited_name,
                material=material,
                volume_mm3=volume,
                size_mm=size_mm,
            )
        )

    free_shapes = TDF_LabelSequence()
    shape_tool.GetFreeShapes(free_shapes)
    if free_shapes.Length() == 0:
        raise ProjectFileInvalid("damaged")

    identity = TopLoc_Location()
    for idx in range(1, free_shapes.Length() + 1):
        walk(free_shapes.Value(idx), identity, "", None)

    max_extent = 0.0
    if bodies and not model_box.IsVoid():
        xmin, ymin, zmin, xmax, ymax, zmax = model_box.Get()
        max_extent = max(xmax - xmin, ymax - ymin, zmax - zmin)
        if max_extent < MIN_MODEL_EXTENT_MM or max_extent > MAX_MODEL_EXTENT_MM:
            raise ProjectFileInvalid("step_units_implausible")

    return StepRead(
        bodies=bodies, skipped_no_volume=skipped_no_volume, unit=unit, model_extent_mm=float(max_extent),
    )
