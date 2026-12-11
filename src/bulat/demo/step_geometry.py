'''Utility functions for simple geometry creation using OCP (OpenCascade) primitives.

This module provides a minimal API that mirrors the original CadQuery‑based
functions used in the demo tests.  It relies on the OCP Python bindings which
are already available in the environment.

The public callables are:
    * box(width, depth, height)
    * polygon_face(points, z=0.0)
    * extrude(points, length)
    * drilled_plate(width, depth, height, centers, radius)
    * write_step(shape, output)
    * Assembly(name) with add() and export()
'''

from __future__ import annotations

from pathlib import Path
from typing import List, Tuple, Union

# OCP imports – the bindings expose the C++ classes directly.
from OCP.BRepPrimAPI import (
    BRepPrimAPI_MakeBox,
    BRepPrimAPI_MakeCylinder,
    BRepPrimAPI_MakePrism,
)
from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeFace
from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut
from OCP.gp import gp_Pnt, gp_Dir, gp_Ax2, gp_Vec, gp_Trsf
from OCP.STEPControl import STEPControl_Writer, STEPControl_AsIs
from OCP.IFSelect import IFSelect_RetDone
from OCP.XCAFDoc import XCAFDoc_DocumentTool
from OCP.TDocStd import TDocStd_Document
from OCP.TCollection import TCollection_ExtendedString
from OCP.TopLoc import TopLoc_Location
from OCP.TDataStd import TDataStd_Name
from OCP.STEPCAFControl import STEPCAFControl_Writer

# Simple type aliases – we avoid importing the heavy TopoDS module for typing only.
Point2D = Tuple[float, float]
Shape = object  # Represents a TopoDS_Shape instance.


def box(width: float, depth: float, height: float) -> Shape:
    """Create a centered box solid.

    The box is centred at the origin; the lower corner is at
    ``(-w/2, -d/2, -h/2)``.
    """
    p0 = gp_Pnt(-width / 2.0, -depth / 2.0, -height / 2.0)
    return BRepPrimAPI_MakeBox(p0, width, depth, height).Shape()


def polygon_face(points: List[Point2D], z: float = 0.0) -> Shape:
    """Create a planar face from a list of (x, y) points at a given Z.

    The points are interpreted as a closed polygon.  An empty list raises
    ``ValueError`` because a face cannot be built without geometry.
    """
    if not points:
        raise ValueError("points list must not be empty")
    poly = BRepBuilderAPI_MakePolygon()
    for x, y in points:
        poly.Add(gp_Pnt(x, y, z))
    poly.Close()
    wire = poly.Wire()
    face = BRepBuilderAPI_MakeFace(wire).Face()
    return face


def extrude(points: List[Point2D], length: float) -> Shape:
    """Extrude a polygon defined by *points* along the +Z direction.

    The function builds a face with :func:`polygon_face` and then creates a
    prism of the requested *length*.
    """
    base_face = polygon_face(points)
    prism = BRepPrimAPI_MakePrism(base_face, gp_Vec(0.0, 0.0, length)).Shape()
    return prism


def drilled_plate(
    width: float,
    depth: float,
    height: float,
    centers: List[Point2D],
    radius: float,
) -> Shape:
    """Create a rectangular plate with cylindrical holes.

    *width*, *depth* and *height* define a centred box.  *centers* is an
    iterable of ``(x, y)`` coordinates (relative to the plate centre) where a
    through‑hole of *radius* will be cut.  The hole depth is ``2*height`` so
    that it fully penetrates the plate.
    """
    plate = box(width, depth, height)
    for cx, cy in centers:
        cyl_axis = gp_Ax2(gp_Pnt(cx, cy, -height), gp_Dir(0.0, 0.0, 1.0))
        cylinder = BRepPrimAPI_MakeCylinder(cyl_axis, radius, 2.0 * height).Shape()
        plate = BRepAlgoAPI_Cut(plate, cylinder).Shape()
    return plate


def write_step(shape: Shape, output: str | Path) -> None:
    """Write *shape* to a STEP file.

    The function uses ``STEPControl_Writer`` in *AsIs* mode.  If either the
    transfer or the write operation does not return ``IFSelect_RetDone`` a
    ``RuntimeError`` is raised – this matches the “fail loudly” requirement.
    """
    writer = STEPControl_Writer()
    status = writer.Transfer(shape, STEPControl_AsIs)
    if status != IFSelect_RetDone:
        raise RuntimeError(f"STEP transfer failed with status {status}")
    status = writer.Write(str(output))
    if status != IFSelect_RetDone:
        raise RuntimeError(f"STEP write failed with status {status}")


class Assembly:
    """Simple XCAF assembly builder.

    The class builds a hierarchy of shapes (or nested ``Assembly`` objects) and
    writes the result to a STEP file using the XCAF framework.  Only the API
    required by the task is implemented – it is deliberately lightweight but
    fully functional for the demo use‑case.
    """

    def __init__(self, name: str):
        self.name = name
        # Each entry: (shape_or_assembly, occurrence_name, offset)
        self._children: List[Tuple[Union[Shape, "Assembly"], str, Tuple[float, float, float]]] = []

    def add(
        self,
        shape_or_assembly: Union[Shape, "Assembly"],
        name: str,
        offset: Tuple[float, float, float] = (0.0, 0.0, 0.0),
    ) -> None:
        """Add a shape or nested assembly.

        *name* is the occurrence name that will appear in the STEP file.  The
        optional *offset* translates the component relative to its parent.
        """
        self._children.append((shape_or_assembly, name, offset))

    def export(self, output: str | Path) -> None:
        """Export the full hierarchy to a STEP file.

        The implementation follows the steps described in the task:
        1. Create an XCAF document.
        2. Create a top‑level assembly shape and assign its UTF‑8 name.
        3. Recursively add children, re‑using nested definitions when the same
           ``Assembly`` instance appears more than once.
        4. Call ``UpdateAssemblies`` to finalise the structure.
        5. Transfer the document to a STEP writer and write the file, raising on
           any error.
        """
        # 1. XCAF document
        doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))
        shape_tool = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())

        nested_definitions = {}

        # 2. Top‑level assembly shape
        top_shape = shape_tool.NewShape()
        TDataStd_Name.Set_s(top_shape, TCollection_ExtendedString(self.name, True))

        # Helper to add a component (leaf or nested assembly)
        def _add(parent_shape: Shape, item: Union[Shape, "Assembly"], occ_name: str, offset: Tuple[float, float, float]):
            # Build a location from the offset vector.
            trsf = gp_Trsf()
            trsf.SetTranslation(gp_Vec(*offset))
            loc = TopLoc_Location(trsf)

            if isinstance(item, Assembly):
                # Nested assembly – reuse definition if already created.
                key = id(item)
                if key in nested_definitions:
                    child_shape = nested_definitions[key]
                else:
                    child_shape = shape_tool.NewShape()
                    TDataStd_Name.Set_s(child_shape, TCollection_ExtendedString(item.name, True))
                    nested_definitions[key] = child_shape
                    # Recursively add its children.
                    for sub_item, sub_name, sub_offset in item._children:
                        _add(child_shape, sub_item, sub_name, sub_offset)
                # Link the nested assembly into the parent.
                component = shape_tool.AddComponent(parent_shape, child_shape, loc)
                TDataStd_Name.Set_s(component, TCollection_ExtendedString(occ_name, True))
            else:
                # Leaf shape – add it to the document and link.
                leaf_shape = shape_tool.AddShape(item, False)
                TDataStd_Name.Set_s(leaf_shape, TCollection_ExtendedString(occ_name, True))
                component = shape_tool.AddComponent(parent_shape, leaf_shape, loc)
                TDataStd_Name.Set_s(component, TCollection_ExtendedString(occ_name, True))

        # 3. Add all top‑level children.
        for child, child_name, child_offset in self._children:
            _add(top_shape, child, child_name, child_offset)

        # 4. Finalise assembly hierarchy.
        shape_tool.UpdateAssemblies()

        # 5. Write to STEP using the XCAF writer.
        writer = STEPCAFControl_Writer()
        if not writer.Transfer(doc, STEPControl_AsIs):
            raise RuntimeError("STEPCAF transfer failed")
        status = writer.Write(str(output))
        if status != IFSelect_RetDone:
            raise RuntimeError(f"STEPCAF write failed with status {status}")


__all__ = [
    "box",
    "polygon_face",
    "extrude",
    "drilled_plate",
    "write_step",
    "Assembly",
]
