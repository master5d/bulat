"""Замок зависимостей для старого процессора цеха (план 38): numpy 2.3+ на AMD A4-3400 падает с SIGILL."""

import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _locked(name: str) -> list[str]:
    lock = tomllib.loads((ROOT / "uv.lock").read_text(encoding="utf-8"))
    return [pkg["version"] for pkg in lock["package"] if pkg["name"] == name]


def test_lock_keeps_numpy_below_2_3_for_the_shop_cpu():
    versions = _locked("numpy")
    assert versions, "numpy пропал из uv.lock: ограничение больше ничего не держит или ortools его не требует"
    for version in versions:
        major, minor = (int(part) for part in version.split(".")[:2])
        assert (major, minor) < (2, 3), version


def test_pyproject_declares_the_numpy_constraint():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "numpy<2.3" in config["tool"]["uv"]["constraint-dependencies"]
