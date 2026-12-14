import json
import re
from pathlib import Path

import pytest

from bulat.sbom import OPERATORS, DistInfo, is_denied, npm_distributions, render_sbom, runtime_distributions

NPM_LOCK_SAMPLE = Path(__file__).parent / "data" / "npm-lock-sample.json"
WEB_LOCK = Path(__file__).parents[1] / "web" / "package-lock.json"


@pytest.mark.parametrize(
    "lic,expected",
    [
        ("MIT", False),
        ("Apache-2.0", False),
        ("BSD-3-Clause", False),
        ("LGPL-3.0-only", False),
        ("GNU Lesser General Public License v3 (LGPLv3)", False),
        ("GPL-3.0-only", True),
        ("AGPL-3.0-or-later", True),
        ("GNU General Public License v3 (GPLv3)", True),
        ("GNU Affero General Public License v3", True),
        ("GNU General Public License v2 or later", True),
        ("GNU Library or Lesser General Public License (LGPL)", False),
        ("GNU Library General Public License v2", False),
        ("GNU General Public License v3 or later with GCC Runtime Library Exception", True),
        ("", None),
        ("MIT AND Apache-2.0", False),
        ("MIT AND GPL-3.0-only", True),
        ("MIT OR GPL-3.0-only", False),
        ("GPL-2.0-only OR AGPL-3.0-only", True),
        ("GPL-2.0-only WITH Classpath-exception-2.0", True),
        ("Apache-2.0 WITH LLVM-exception", False),
        ("(MIT OR Apache-2.0) AND BSD-3-Clause", False),
        ("UNLICENSED", None),
        ("SEE LICENSE IN LICENSE.md", None),
        ("(MIT", None),
        ("LGPL-3.0-or-later", False),
        ("0BSD", False),
        ("(MIT Foo)", None),
        ("MIT (Foo)", None),
        ("MIT AND Some Text", None),
        ("Mozilla Public License 2.0 (MPL 2.0)", False),
    ],
)
def test_is_denied(lic, expected):
    assert is_denied(lic) is expected


def test_runtime_closure_has_core_and_no_dev_tools():
    names = {d.name for d in runtime_distributions()}
    assert {"sqlalchemy", "alembic", "psycopg", "psycopg-binary"} <= names
    assert not names & {"pytest", "pgserver"}


# Пакеты без лицензии в метаданных: имя → лицензия, сверенная по репозиторию пакета (URL — в комментарии).
OVERRIDES: dict[str, str] = {
    # В метаданных — «BSD license (see license.txt for details), Copyright …»: текст license.txt в пакете — BSD-3
    # (ReportLab Open Source License, https://www.reportlab.com/opensource/); перешёл в основные зависимости с планом 24.
    "reportlab": "BSD-3-Clause",
    # numpy 2.2.x (потолок плана 38: numpy 2.3+ даёт SIGILL на процессоре цеха): в метаданных — только строка копирайта,
    # LICENSE.txt пакета — BSD-3-Clause (https://github.com/numpy/numpy/blob/v2.2.6/LICENSE.txt; вшитые части — 0BSD/MIT/Zlib/CC0).
    "numpy": "BSD-3-Clause",
}

# Собственный код без поля license: имя → причина пропуска.
OWN_CODE: dict[str, str] = {
    "@desops/ui-kit": "собственный код авторов Булата, вендорная копия; лицензия MIT репо (LICENSE, NOTICE), решение владельца 2026-12-13",
}

NPM_ALLOWED = {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC", "0BSD"}


def _expression_allowed(lic: str) -> bool:
    """Допуск выражения SPDX: атом — из NPM_ALLOWED, AND — все части, OR — хотя бы одна, WITH — по левому операнду.

    Грамматика — как у is_denied (bulat.sbom), скобки группируют; ошибка разбора и хвост после выражения — не допуск.
    """

    def or_(tokens: list[str]) -> tuple[bool, list[str]]:
        value, rest = and_(tokens)
        while rest[:1] == ["OR"]:
            right, rest = and_(rest[1:])
            value = value or right
        return value, rest

    def and_(tokens: list[str]) -> tuple[bool, list[str]]:
        value, rest = with_(tokens)
        while rest[:1] == ["AND"]:
            right, rest = with_(rest[1:])
            value = value and right
        return value, rest

    def with_(tokens: list[str]) -> tuple[bool, list[str]]:
        value, rest = atom(tokens)
        if rest[:1] == ["WITH"]:
            if len(rest) < 2 or rest[1] in ("(", ")", *OPERATORS):
                raise ValueError(lic)
            rest = rest[2:]
        return value, rest

    def atom(tokens: list[str]) -> tuple[bool, list[str]]:
        if not tokens or tokens[0] in (")", *OPERATORS):
            raise ValueError(lic)
        if tokens[0] != "(":
            return tokens[0] in NPM_ALLOWED, tokens[1:]
        value, rest = or_(tokens[1:])
        if rest[:1] != [")"]:
            raise ValueError(lic)
        return value, rest[1:]

    try:
        value, rest = or_(re.findall(r"\(|\)|[^\s()]+", lic))
    except ValueError:
        return False
    return value and not rest


def _allowed(d: DistInfo) -> bool:
    if d.name in OWN_CODE:
        return True
    lic = OVERRIDES.get(d.name, d.license)
    return is_denied(lic) is False and _expression_allowed(lic)


def test_runtime_licenses_allowed():
    bad = [
        f"{d.name}=={d.version}: {OVERRIDES.get(d.name, d.license)!r}"
        for d in runtime_distributions()
        if is_denied(OVERRIDES.get(d.name, d.license)) is not False
    ]
    assert not bad, "запрещённая или неизвестная лицензия: " + "; ".join(bad)


def test_npm_licenses_allowed():
    dists = npm_distributions(WEB_LOCK)
    bad = [f"{d.name}@{d.version}: {OVERRIDES.get(d.name, d.license)!r}" for d in dists if not _allowed(d)]
    assert not bad, "запрещённая или неизвестная лицензия npm: " + "; ".join(bad)
    npm_names = {d.name for d in dists}
    assert "@desops/ui-kit" in npm_names
    known = npm_names | {d.name for d in runtime_distributions()}
    stale = sorted((set(OVERRIDES) | set(OWN_CODE)) - known)
    assert not stale, "записи без пакета в замыканиях: " + "; ".join(stale)


@pytest.mark.parametrize(
    "lic,expected",
    [
        ("MIT AND SSPL-1.0", False),
        ("MIT OR SSPL-1.0", True),
        ("(MIT OR Apache-2.0) AND BSD-3-Clause", True),
        ("Apache-2.0 WITH LLVM-exception", True),
        ("SSPL-1.0", False),
    ],
)
def test_npm_license_expression(lic, expected):
    # SSPL-1.0 is_denied не запрещает (семейство GPL — нет), но и в NPM_ALLOWED её нет: AND с ней не допуск.
    assert _allowed(DistInfo("x", "1.0.0", lic)) is expected


def test_sbom_is_current():
    sbom = Path(__file__).parents[1] / "docs" / "sbom.md"
    expected = render_sbom(runtime_distributions(), npm=npm_distributions(WEB_LOCK))
    assert sbom.read_text(encoding="utf-8") == expected


def test_npm_distributions_skips_dev_and_links():
    dists = npm_distributions(NPM_LOCK_SAMPLE)
    assert [d.name for d in dists] == ["@desops/ui-kit", "react", "react-dom"]


def test_npm_distributions_license_empty():
    dists = npm_distributions(NPM_LOCK_SAMPLE)
    kit = next(d for d in dists if d.name == "@desops/ui-kit")
    assert kit == DistInfo(name="@desops/ui-kit", version="0.1.0", license="")
    assert is_denied(kit.license) is None


def _write_lock(path: Path, packages: dict) -> Path:
    path.write_text(json.dumps({"lockfileVersion": 3, "packages": packages}), encoding="utf-8")
    return path


def test_npm_distributions_dedup_by_name_version(tmp_path):
    lock = _write_lock(
        tmp_path / "package-lock.json",
        {
            "": {"name": "demo"},
            "node_modules/left-pad": {"version": "1.3.0", "license": "MIT"},
            "node_modules/a/node_modules/left-pad": {"name": "left-pad", "version": "1.3.0"},
        },
    )
    assert npm_distributions(lock) == [DistInfo("left-pad", "1.3.0", "MIT")]

    conflict = _write_lock(
        tmp_path / "conflict-lock.json",
        {
            "": {"name": "demo"},
            "node_modules/left-pad": {"version": "1.3.0", "license": "MIT"},
            "node_modules/a/node_modules/left-pad": {"name": "left-pad", "version": "1.3.0", "license": "ISC"},
        },
    )
    with pytest.raises(ValueError, match="npm_license_conflict"):
        npm_distributions(conflict)


def test_render_sbom_two_tables():
    python = [DistInfo("alembic", "1.0.0", "MIT")]
    text = render_sbom(python, npm=npm_distributions(NPM_LOCK_SAMPLE))
    assert "## Кабина (npm)" in text
    assert "| react | 19.0.0 | MIT |" in text.splitlines()
    assert "## Кабина (npm)" not in render_sbom(python)


def test_unknown_license_needs_override(monkeypatch):
    d = DistInfo("x", "1.0.0", "UNLICENSED")
    assert _allowed(d) is False
    monkeypatch.setitem(OVERRIDES, "x", "MIT")
    assert _allowed(d) is True
