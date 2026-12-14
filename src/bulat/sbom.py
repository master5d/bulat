"""Runtime dependency inspection and SBOM rendering."""

import json
import re
from collections import deque
from dataclasses import dataclass
from importlib import metadata
from pathlib import Path

from packaging.requirements import Requirement
from packaging.utils import canonicalize_name


@dataclass(frozen=True)
class DistInfo:
    name: str
    version: str
    license: str


def _license(dist: metadata.Distribution) -> str:
    expression = dist.metadata.get("License-Expression")
    if expression:
        return expression

    license_text = dist.metadata.get("License") or ""
    first_line = license_text.splitlines()[0].strip() if license_text else ""
    if first_line and len(first_line) < 100:
        return first_line

    classifiers = [
        value.removeprefix("License :: ")
        for value in dist.metadata.get_all("Classifier", [])
        if value.startswith("License :: ")
    ]
    return "; ".join(classifiers)


def _active(requirement: Requirement, extras: set[str]) -> bool:
    if requirement.marker is None:
        return True
    return any(requirement.marker.evaluate({"extra": extra}) for extra in extras | {""})


def runtime_distributions(root: str = "bulat") -> list[DistInfo]:
    """Return the transitive runtime dependency closure, excluding *root*."""
    queue: deque[tuple[str, frozenset[str]]] = deque(
        [(canonicalize_name(root), frozenset())]
    )
    seen: set[tuple[str, frozenset[str]]] = set()
    found: dict[str, DistInfo] = {}

    while queue:
        name, requested_extras = queue.popleft()
        state = (name, requested_extras)
        if state in seen:
            continue
        seen.add(state)

        try:
            dist = metadata.distribution(name)
        except metadata.PackageNotFoundError:
            continue

        if name != canonicalize_name(root):
            found.setdefault(
                name,
                DistInfo(
                    name=name,
                    version=dist.version,
                    license=_license(dist),
                ),
            )

        # Only extras explicitly requested by a parent are active.  Merely
        # advertising an extra in metadata must not pull optional dev tools
        # into the runtime closure.
        marker_extras = set(requested_extras)
        for raw in dist.requires or []:
            requirement = Requirement(raw)
            if not _active(requirement, marker_extras):
                continue
            dependency = canonicalize_name(requirement.name)
            requested = frozenset(canonicalize_name(extra) for extra in requirement.extras)
            queue.append((dependency, requested))

    return sorted(found.values(), key=lambda item: item.name)


def _legacy(license: str) -> bool | None:
    if not license:
        return None
    upper = license.upper()
    if "LGPL" in upper or "LESSER" in upper or "LIBRARY GENERAL PUBLIC" in upper:
        return False
    return (
        "AGPL" in upper
        or "AFFERO" in upper
        or "GPL" in upper
        or "GENERAL PUBLIC LICENSE" in upper
    )


OPERATORS = ("AND", "OR", "WITH")          # только заглавные: "or later" и "with" в классификаторах — прежний путь


class _Malformed(Exception):
    pass


def _classifier(tokens: list[str]) -> bool:
    # Форма классификатора: "слово слово … (группа)" — без AND/OR/WITH, ровно одна пара скобок
    # в самом конце, внутри без вложенных скобок, перед ней не меньше двух слов. Пример:
    # "GNU General Public License v3 (GPLv3)". Форма узкая намеренно: _legacy — список запретов
    # и на всё прочее отвечает False, поэтому ошибочное SPDX-выражение ("(MIT Foo)", "MIT (Foo)")
    # туда попадать не должно — оно идёт в разборщик и даёт None (fail-closed).
    if set(OPERATORS) & set(tokens) or tokens.count("(") != 1 or tokens.count(")") != 1:
        return False
    open_at = tokens.index("(")
    return tokens[-1] == ")" and open_at >= 2 and len(tokens) - open_at > 2


def is_denied(license: str) -> bool | None:
    text = license.strip()
    if not text or text == "UNLICENSED" or text.startswith("SEE LICENSE IN"):
        return None                         # неизвестно — fail-closed, пропуск только через OVERRIDES
    tokens = re.findall(r"\(|\)|[^\s()]+", text)
    if not ({"(", ")"} & set(tokens) or set(OPERATORS) & set(tokens)) or _classifier(tokens):
        return _legacy(text)                # прежняя классификация одной строки, без изменений
    try:
        value, rest = _or(tokens)
    except _Malformed:
        return None
    return None if rest else value


# грамматика: or := and ("OR" and)* ; and := with ("AND" with)* ; with := atom ("WITH" ID)? ; atom := ID | "(" or ")"
# OR:   любая часть False → False; иначе любая None → None; иначе True
# AND:  любая часть True → True;  иначе любая None → None; иначе False
# WITH: значение базовой лицензии, исключение не смягчает и не ужесточает
# ID:   _legacy(id); "UNLICENSED" и пустой ID → None


def _combine(values: list[bool | None], decisive: bool) -> bool | None:
    if decisive in values:
        return decisive
    if None in values:
        return None
    return not decisive


def _or(tokens: list[str]) -> tuple[bool | None, list[str]]:
    value, rest = _and(tokens)
    values = [value]
    while rest and rest[0] == "OR":
        value, rest = _and(rest[1:])
        values.append(value)
    return _combine(values, decisive=False), rest


def _and(tokens: list[str]) -> tuple[bool | None, list[str]]:
    value, rest = _with(tokens)
    values = [value]
    while rest and rest[0] == "AND":
        value, rest = _with(rest[1:])
        values.append(value)
    return _combine(values, decisive=True), rest


def _with(tokens: list[str]) -> tuple[bool | None, list[str]]:
    value, rest = _atom(tokens)
    if rest and rest[0] == "WITH":
        if len(rest) < 2 or rest[1] in ("(", ")") or rest[1] in OPERATORS:
            raise _Malformed
        rest = rest[2:]
    return value, rest


def _atom(tokens: list[str]) -> tuple[bool | None, list[str]]:
    if not tokens:
        raise _Malformed
    head, rest = tokens[0], tokens[1:]
    if head == "(":
        value, rest = _or(rest)
        if not rest or rest[0] != ")":
            raise _Malformed
        return value, rest[1:]
    if head == ")" or head in OPERATORS:
        raise _Malformed
    if head == "UNLICENSED":
        return None, rest
    return _legacy(head), rest


def npm_distributions(lock_path: Path) -> list[DistInfo]:
    """Runtime closure of an npm lockfile v3: no root, no dev entries, no links."""
    packages = json.loads(Path(lock_path).read_text(encoding="utf-8")).get("packages", {})
    found: dict[tuple[str, str], DistInfo] = {}
    for key, entry in packages.items():
        if key == "" or entry.get("dev") is True or entry.get("link") is True:
            continue
        name = entry.get("name") or key.rsplit("node_modules/", 1)[-1]
        version = entry.get("version", "")
        license = entry.get("license")
        dist = DistInfo(
            name=name,
            version=version,
            license=license if isinstance(license, str) else "",
        )
        # Ключ — ровно (name, version): запись с лицензией вытесняет запись без неё,
        # две разные непустые лицензии одного name@version — конфликт, а не выбор.
        known = found.get((name, version))
        if known is None or not known.license:
            found[(name, version)] = dist
        elif dist.license and dist.license != known.license:
            raise ValueError(f"npm_license_conflict:{name}@{version}")
    return sorted(found.values(), key=lambda d: (d.name, d.version))


def _table(dists: list[DistInfo]) -> list[str]:
    lines = [
        "| Пакет | Версия | Лицензия |",
        "| --- | --- | --- |",
    ]
    lines.extend(f"| {d.name} | {d.version} | {d.license} |" for d in dists)
    return lines


def render_sbom(dists: list[DistInfo], npm: list[DistInfo] | None = None) -> str:
    lines = [
        "# SBOM — зависимости времени выполнения",
        "",
        "Генерируется командой `uv run bulat sbom --write`. Не править руками.",
        "",
    ]
    lines.extend(_table(sorted(dists, key=lambda d: d.name)))
    if npm is not None:
        lines.extend(["", "## Кабина (npm)", ""])
        lines.extend(_table(sorted(npm, key=lambda d: (d.name, d.version))))
    return "\n".join(lines) + "\n"
