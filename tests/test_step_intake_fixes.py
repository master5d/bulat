"""Тесты волны исправлений приёма STEP: сводка, единицы, группировка, мемоизация, отказы."""

from __future__ import annotations

import importlib.util
import sys
import tempfile
from pathlib import Path
from time import monotonic

import cadquery as cq
import pytest

from bulat.errors import ProjectFileInvalid
from bulat.intake import step_read
from bulat.intake.flags import intake_flags
from bulat.intake.guarded import read_step_guarded
from bulat.intake.step_build import build_step_intake
from bulat.intake.step_read import StepBody, StepRead, read_step
from conftest_step import step_fixtures_dir, step_plate  # noqa: F401
from factories import make_shop
from test_inquiries import create, state

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("make_step_fixtures_fixes", _ROOT / "scripts" / "make_step_fixtures.py")
assert _SPEC is not None and _SPEC.loader is not None
_GEN = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _GEN
_SPEC.loader.exec_module(_GEN)

_MM_UNIT = "SI_UNIT(.MILLI.,.METRE.)"


def _box_file(tmp_path: Path, name: str, size: tuple[float, float, float], unit_text: str | None = None) -> bytes:
    path = tmp_path / name
    cq.Workplane("XY").box(*size).val().exportStep(str(path))
    text = path.read_text(encoding="utf-8")
    if unit_text is not None:
        assert _MM_UNIT in text
        text = text.replace(_MM_UNIT, unit_text)
    return text.encode("utf-8")


def _body(name="Лист 10", material=None, volume=1000.0, size=(100.0, 50.0, 10.0)) -> StepBody:
    return StepBody(name=name, material=material, volume_mm3=volume, size_mm=size)


def _read(*bodies: StepBody, skipped: int = 0) -> StepRead:
    return StepRead(bodies=list(bodies), skipped_no_volume=skipped, unit="mm", model_extent_mm=1000.0)


@pytest.fixture
def inquiry(client, session):
    make_shop(session)
    return create(client)


def _upload(client, path, name, content):
    return client.post(f"{path}/project-files", files={"file": (name, content, "application/octet-stream")})


# п. 1
def test_summary_carries_skipped_bodies_and_unit(client, inquiry, step_fixtures_dir):  # noqa: F811
    content = _box_file(step_fixtures_dir, "ok.step", (3000.0, 75.0, 75.0))
    assert _upload(client, inquiry, "ok.step", content).status_code == 201
    summary = state(client, f"{inquiry}/intake")["summary"]
    assert summary["skipped_no_volume"] == 0
    assert summary["step_unit"] == "mm"
    assert summary["step_extent_mm"] == pytest.approx(3000.0, abs=1.0)


# п. 2
def test_read_step_with_source_path_leaves_no_temp_dir(step_plate):  # noqa: F811
    before = set(Path(tempfile.gettempdir()).glob("bulat-step-*"))
    read_step(step_plate.path.read_bytes(), budget_s=30.0, source_path=str(step_plate.path))
    assert set(Path(tempfile.gettempdir()).glob("bulat-step-*")) == before


def test_killed_guarded_read_leaves_no_bulat_step_dir(step_fixtures_dir):  # noqa: F811
    path = _GEN.big(step_fixtures_dir, n=500).path
    before = set(Path(tempfile.gettempdir()).glob("bulat-step-*"))
    with pytest.raises(ProjectFileInvalid) as failure:
        read_step_guarded(path.read_bytes(), seconds=0.3)
    assert failure.value.detail["reason"] in {"timeout", "damaged"}
    assert set(Path(tempfile.gettempdir()).glob("bulat-step-*")) == before


# п. 3
def test_units_six_mm_rejected_six_thousand_accepted(tmp_path):
    with pytest.raises(ProjectFileInvalid) as failure:
        read_step(_box_file(tmp_path, "small.step", (6.0, 2.0, 1.0)), budget_s=30.0)
    assert failure.value.detail["reason"] == "step_units_implausible"
    result = read_step(_box_file(tmp_path, "beam.step", (6000.0, 200.0, 100.0)), budget_s=30.0)
    assert len(result.bodies) == 1
    assert result.model_extent_mm == pytest.approx(6000.0, abs=1.0)


# п. 6: единицы cm и m
def test_units_cm_and_m_converted_to_mm(tmp_path):
    cm = read_step(_box_file(tmp_path, "cm.step", (30.0, 10.0, 5.0), "SI_UNIT(.CENTI.,.METRE.)"), budget_s=30.0)
    assert cm.unit == "cm"
    assert cm.bodies[0].size_mm[0] == pytest.approx(300.0, rel=1e-4)
    m = read_step(_box_file(tmp_path, "m.step", (3.0, 1.0, 0.5), "SI_UNIT($,.METRE.)"), budget_s=30.0)
    assert m.unit == "m"
    assert m.bodies[0].size_mm[0] == pytest.approx(3000.0, rel=1e-4)
    assert m.bodies[0].volume_mm3 == pytest.approx(3000.0 * 1000.0 * 500.0, rel=1e-4)


# п. 4
def test_group_splits_by_material_and_ignores_float_noise():
    data = build_step_intake(_read(_body(material="С245"), _body(material="С345"), _body(material=None)))
    assert [row["fields"]["quantity"] for row in data["tables"][0]["rows"]] == ["1", "1", "1"]
    # шум float на границе округления прежней сетки 0.1 не расщепляет тела
    noisy = build_step_intake(_read(_body(volume=1000.05), _body(volume=1000.05 + 1e-9)))
    assert [row["fields"]["quantity"] for row in noisy["tables"][0]["rows"]] == ["2"]


# п. 5
def test_length_suspect_flag_for_profile_not_sheet():
    # Уголок 75x75x6 с габаритом 300x200x150: обе другие стороны больше 75
    suspect = build_step_intake(_read(_body(name="Уголок 75x75x6", volume=2.0e6, size=(300.0, 200.0, 150.0))))
    codes = {flag.code for flag in intake_flags(suspect)}
    assert "step_length_suspect" in codes
    normal = build_step_intake(_read(_body(name="Уголок 75x75x6", volume=2.0e6, size=(3000.0, 75.0, 75.0))))
    assert "step_length_suspect" not in {flag.code for flag in intake_flags(normal)}


# п. 6: масштаб
def test_big_assembly_reads_in_time_and_weight_matches(step_fixtures_dir):  # noqa: F811
    fixture = _GEN.big(step_fixtures_dir, n=500)
    start = monotonic()
    result = read_step(fixture.path.read_bytes(), budget_s=120.0)
    assert monotonic() - start < 120.0
    assert len(result.bodies) == 500
    assert sum(b.volume_mm3 for b in result.bodies) == pytest.approx(fixture.volume_mm3, rel=1e-4)
    data = build_step_intake(result)
    total = sum(float(row["fields"]["total"]) for row in data["tables"][0]["rows"])
    assert total == pytest.approx(fixture.volume_mm3 * 7850e-9, abs=0.0005 * 500)  # вес детали хранится с 3 знаками: допуск = накопленное округление


# п. 6: отказы защищённого запуска
def test_guarded_step_result_too_large(monkeypatch, step_plate):  # noqa: F811
    monkeypatch.setenv("BULAT_PROJECT_RESULT_MAX_BYTES", "1")
    with pytest.raises(ProjectFileInvalid) as failure:
        read_step_guarded(step_plate.path.read_bytes(), seconds=60.0)
    assert failure.value.detail == {"reason": "too_large"}


def test_guarded_step_timeout(step_plate):  # noqa: F811
    with pytest.raises(ProjectFileInvalid) as failure:
        read_step_guarded(step_plate.path.read_bytes(), seconds=0.001)
    assert failure.value.detail == {"reason": "timeout"}


@pytest.mark.parametrize("truncate", [False, True])
def test_guarded_step_not_step_or_truncated(step_plate, truncate):  # noqa: F811
    raw = step_plate.path.read_bytes()
    data = raw[: len(raw) // 2] if truncate else b"%PDF-1.4 not a step"
    with pytest.raises(ProjectFileInvalid) as failure:
        read_step_guarded(data, seconds=30.0)
    assert failure.value.detail["reason"] == ("damaged" if truncate else "not_step")


def test_api_step_failures_are_422(client, inquiry, monkeypatch, step_plate):  # noqa: F811
    raw = step_plate.path.read_bytes()
    truncated = _upload(client, inquiry, "cut.step", raw[: len(raw) // 2])
    assert (truncated.status_code, truncated.json()["detail"]) == (422, {"reason": "damaged"})
    monkeypatch.setenv("BULAT_PROJECT_RESULT_MAX_BYTES", "1")
    large = _upload(client, inquiry, "plate.step", raw)
    assert (large.status_code, large.json()["detail"]) == (422, {"reason": "too_large"})
    monkeypatch.delenv("BULAT_PROJECT_RESULT_MAX_BYTES")
    monkeypatch.setenv("BULAT_PROJECT_PARSE_SECONDS", "0.001")
    slow = _upload(client, inquiry, "plate.step", raw)
    assert (slow.status_code, slow.json()["detail"]) == (422, {"reason": "timeout"})


# п. 7
def test_prototype_volume_is_computed_once(monkeypatch, tmp_path):
    path = tmp_path / "fifty.step"
    wp = cq.Workplane("XY").box(100.0, 50.0, 10.0)
    asm = cq.Assembly(name="Сборка")
    for idx in range(50):
        asm.add(wp, name=f"Лист 10 №{idx}", loc=cq.Location((idx * 120.0, 0.0, 0.0)))
    asm.export(str(path))
    calls = 0
    original = step_read._shape_volume

    def counting(shape):
        nonlocal calls
        calls += 1
        return original(shape)

    monkeypatch.setattr(step_read, "_shape_volume", counting)
    result = read_step(path.read_bytes(), budget_s=60.0)
    assert len(result.bodies) == 50
    assert calls == 1
