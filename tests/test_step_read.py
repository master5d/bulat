"""Тесты читателя STEP-геометрии и разбора имён деталей."""

from __future__ import annotations

import pytest

from bulat.errors import ProjectFileInvalid
from bulat.intake.step_names import NameHints, fix_name, parse_name
from bulat.intake.step_read import StepBody, StepRead, read_step

pytest_plugins = ["conftest_step"]


def test_volume_matches_analytic(step_plate, step_angle, step_plate_with_holes):
    for fixture in (step_plate, step_angle, step_plate_with_holes):
        result = read_step(fixture.path.read_bytes(), budget_s=30.0)
        assert isinstance(result, StepRead)
        assert len(result.bodies) == 1
        assert result.skipped_no_volume == 0
        assert result.unit == "mm"
        body = result.bodies[0]
        assert isinstance(body, StepBody)
        assert body.volume_mm3 == pytest.approx(fixture.volume_mm3, rel=1e-4)
        assert body.size_mm == tuple(sorted(body.size_mm, reverse=True))


def test_assembly_tree_names_and_instances(step_named_assembly):
    result = read_step(step_named_assembly.path.read_bytes(), budget_s=30.0)
    assert len(result.bodies) == 3
    names = [body.name for body in result.bodies]
    assert names.count("Уголок 75x75x6 С255") == 2
    assert names.count("Лист 12 С345") == 1
    assert sum(body.volume_mm3 for body in result.bodies) == pytest.approx(
        step_named_assembly.volume_mm3, rel=1e-4
    )


def test_units_inch_converted(step_inches):
    result = read_step(step_inches.path.read_bytes(), budget_s=30.0)
    assert result.unit == "in"
    assert len(result.bodies) == 1
    body = result.bodies[0]
    assert body.size_mm[0] == pytest.approx(254.0, rel=1e-4)
    assert body.size_mm[1] == pytest.approx(50.8, rel=1e-4)
    assert body.size_mm[2] == pytest.approx(25.4, rel=1e-4)
    assert body.volume_mm3 == pytest.approx(step_inches.volume_mm3, rel=1e-4)


def test_unknown_units_rejected(step_unknown_units):
    with pytest.raises(ProjectFileInvalid) as exc_info:
        read_step(step_unknown_units.path.read_bytes(), budget_s=30.0)
    assert exc_info.value.detail["reason"] == "step_units"


def test_implausible_size_rejected(step_huge_model):
    with pytest.raises(ProjectFileInvalid) as exc_info:
        read_step(step_huge_model.path.read_bytes(), budget_s=30.0)
    assert exc_info.value.detail["reason"] == "step_units_implausible"


def test_not_step_rejected():
    with pytest.raises(ProjectFileInvalid) as exc_info:
        read_step(b"\x89PNG\r\n\x1a\nrandom garbage not a step file", budget_s=10.0)
    assert exc_info.value.detail["reason"] == "not_step"


def test_truncated_file(step_plate):
    raw = step_plate.path.read_bytes()
    truncated = raw[: len(raw) // 2]
    with pytest.raises(ProjectFileInvalid) as exc_info:
        read_step(truncated, budget_s=10.0)
    assert exc_info.value.detail["reason"] == "damaged"


def test_bodies_without_volume_counted(step_open_shell):
    result = read_step(step_open_shell.path.read_bytes(), budget_s=30.0)
    assert result.bodies == []
    assert result.skipped_no_volume == 1


def test_fix_name_roundtrip(step_raw_utf8_names):
    mojibake = "Уголок".encode("utf-8").decode("latin-1")
    assert fix_name(mojibake) == "Уголок"
    assert fix_name("Уголок") == "Уголок"
    x2 = "\\X2\\04230433043E043B043E043A\\X0\\"
    assert fix_name(x2) == x2

    result = read_step(step_raw_utf8_names.path.read_bytes(), budget_s=30.0)
    assert [body.name for body in result.bodies] == ["Уголок 75x75x6 С255"]


def test_parse_name_hints():
    angle_hints = parse_name("Уголок 75x75x6 С255")
    assert isinstance(angle_hints, NameHints)
    assert angle_hints.profile == "Уголок 75x75x6"
    assert angle_hints.steel == "С255"
    assert angle_hints.kind == "rolled"
    assert angle_hints.not_steel is False

    sheet_hints = parse_name("Лист 12 С345")
    assert sheet_hints.kind == "sheet"
    assert sheet_hints.steel == "С345"
    assert sheet_hints.not_steel is False

    concrete_hints = parse_name("Бетон B25")
    assert concrete_hints.not_steel is True
    assert concrete_hints.profile is None
    assert concrete_hints.steel is None

    gost_hints = parse_name("Уголок 75x75x6 ГОСТ 8509-93 С255")
    assert gost_hints.profile == "Уголок 75x75x6"
    assert gost_hints.standard == "ГОСТ 8509-93"
    assert gost_hints.steel == "С255"
    assert gost_hints.kind == "rolled"


def test_budget_timeout_rejected(step_plate):
    with pytest.raises(ProjectFileInvalid) as exc_info:
        read_step(step_plate.path.read_bytes(), budget_s=0.0)
    assert exc_info.value.detail["reason"] == "read_timeout"
