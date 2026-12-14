"""Regression checks for the mandatory ULTRA test-environment gate."""

from importlib import metadata
from pathlib import Path
import runpy

import pytest


PREPARE = Path(__file__).resolve().parents[1] / "scripts" / "prepare-ultra-tests.py"


def test_missing_pgserver_stops_preparation(monkeypatch, tmp_path):
    def missing(name):
        raise metadata.PackageNotFoundError(name)

    monkeypatch.setattr(metadata, "distribution", missing)
    with pytest.raises(metadata.PackageNotFoundError, match="pgserver"):
        runpy.run_path(str(PREPARE))["prepare_timezones"](tmp_path)
    assert not list(tmp_path.iterdir())


def test_rejects_pg_config_outside_disposable_venv(monkeypatch, tmp_path):
    class OutsideInstall:
        def locate_file(self, name):
            return tmp_path / "elsewhere" / name

    monkeypatch.setattr(metadata, "distribution", lambda _: OutsideInstall())
    with pytest.raises(RuntimeError, match="outside test environment"):
        runpy.run_path(str(PREPARE))["prepare_timezones"](tmp_path / ".venv")
