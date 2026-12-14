"""Каждый публичный генератор scripts/make_step_fixtures.py вызывается хотя бы одним тестом.

Находка ретро 2026-12-09: big() приняли без единого вызова, и он оказался неработающим.
"""

from __future__ import annotations

import ast
from pathlib import Path

_ROOT = Path(__file__).resolve().parents[1]
_GENERATORS = _ROOT / "scripts" / "make_step_fixtures.py"


def _public_functions() -> list[str]:
    tree = ast.parse(_GENERATORS.read_text(encoding="utf-8"))
    return [n.name for n in tree.body if isinstance(n, ast.FunctionDef) and not n.name.startswith("_")]


def _called_names() -> set[str]:
    names: set[str] = set()
    for path in (_ROOT / "tests").glob("*.py"):
        if path.name == Path(__file__).name:
            continue
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Call):
                f = node.func
                if isinstance(f, ast.Attribute):
                    names.add(f.attr)
                elif isinstance(f, ast.Name):
                    names.add(f.id)
    return names


def test_every_step_fixture_generator_is_called_by_a_test() -> None:
    funcs = _public_functions()
    assert funcs, "в генераторе нет публичных функций — тест-гвард ничего не проверяет"
    unused = sorted(set(funcs) - _called_names())
    assert not unused, f"генераторы без единого вызова в тестах: {unused}"
