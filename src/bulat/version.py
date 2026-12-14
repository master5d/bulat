"""Версия сборки Булата (план 42, задача 3).

Пакет поставки — `git archive` без `.git`, поэтому коммит кладётся в архив файлом `bulat/VERSION`
(`scripts/make-bundle.sh`), а образ копирует его в `/app/VERSION`. Порядок: env `BULAT_VERSION`, `/app/VERSION`,
`VERSION` в корне дерева; пустое, нечитаемое или отсутствующее — `unknown`, не сбой.
"""

import os
from functools import cache
from pathlib import Path

UNKNOWN = "unknown"
MAX_LEN = 64  # столбец feedback.version — String(64)
VERSION_FILES: tuple[Path, ...] = (Path("/app/VERSION"), Path(__file__).resolve().parents[2] / "VERSION")


def _clean(raw: str) -> str:
    lines = raw.strip().splitlines()
    return lines[0].strip()[:MAX_LEN] if lines else ""


def _from_file(path: Path) -> str:
    try:
        return _clean(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError):
        return ""


@cache
def build_version() -> str:
    """Версия сборки (короткий sha коммита) или `unknown`; читается один раз за процесс."""
    found = _clean(os.environ.get("BULAT_VERSION", ""))
    for path in VERSION_FILES:
        if found:
            break
        found = _from_file(path)
    return found or UNKNOWN


__all__ = ["UNKNOWN", "build_version"]
