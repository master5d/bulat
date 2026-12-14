"""Фикстуры pytest, генерирующие вымышленные STEP-файлы через scripts/make_step_fixtures.py."""

from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parents[1]
_SPEC = importlib.util.spec_from_file_location("make_step_fixtures", _ROOT / "scripts" / "make_step_fixtures.py")
assert _SPEC is not None and _SPEC.loader is not None
_GEN = importlib.util.module_from_spec(_SPEC)
sys.modules[_SPEC.name] = _GEN
_SPEC.loader.exec_module(_GEN)


@pytest.fixture(scope="module")
def step_fixtures_dir(tmp_path_factory: pytest.TempPathFactory) -> Path:
    return tmp_path_factory.mktemp("step_fixtures")


@pytest.fixture(scope="module")
def step_plate(step_fixtures_dir: Path):
    return _GEN.plate(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_angle(step_fixtures_dir: Path):
    return _GEN.angle(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_plate_with_holes(step_fixtures_dir: Path):
    return _GEN.plate_with_holes(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_named_assembly(step_fixtures_dir: Path):
    return _GEN.named_assembly(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_inches(step_fixtures_dir: Path):
    return _GEN.inches_file(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_raw_utf8_names(step_fixtures_dir: Path):
    return _GEN.raw_utf8_names(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_open_shell(step_fixtures_dir: Path):
    return _GEN.open_shell(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_huge_model(step_fixtures_dir: Path):
    return _GEN.huge_model(step_fixtures_dir)


@pytest.fixture(scope="module")
def step_unknown_units(step_fixtures_dir: Path):
    return _GEN.unknown_units_file(step_fixtures_dir)


def test_step_fixture_generator_creates_files(step_plate):
    assert step_plate.path.is_file()
    assert step_plate.path.read_bytes().startswith(b"ISO-10303-21;")
