"""Исправление кодировки и разбор названий деталей из STEP по словарю шаблонов."""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal

ProfileKind = Literal["rolled", "sheet"]


@dataclass(frozen=True)
class NameHints:
    profile: str | None
    steel: str | None
    standard: str | None
    kind: ProfileKind | None
    not_steel: bool


# Словарь шаблонов как данные модуля.
NOT_STEEL_WORDS: tuple[str, ...] = (
    "бетон",
    "железобетон",
    "стекло",
    "дерево",
    "древесина",
    "утеплитель",
    "минвата",
    "пенополистирол",
    "кирпич",
    "гипсокартон",
    "пластик",
    "резина",
    "concrete",
    "glass",
    "wood",
    "timber",
    "insulation",
)

_DIM = r"\d+(?:[.,]\d+)?"
_SEP = r"\s*[xх×*]\s*"

PROFILE_PATTERNS: tuple[tuple[ProfileKind, re.Pattern[str]], ...] = (
    (
        "sheet",
        re.compile(
            rf"(?<![\w-])(?:Лист\s+{_DIM}(?:{_SEP}{_DIM})?|Полоса\s+{_DIM}{_SEP}{_DIM}|PL\s*{_DIM}(?:{_SEP}{_DIM})?)(?![\w])",
            re.IGNORECASE,
        ),
    ),
    (
        "sheet",
        re.compile(rf"(?<![\w])-{_DIM}{_SEP}{_DIM}(?![\w])", re.IGNORECASE),
    ),
    (
        "rolled",
        re.compile(
            rf"(?<![\w-])(?:Уголок\s+{_DIM}{_SEP}{_DIM}{_SEP}{_DIM}|L\s*{_DIM}{_SEP}{_DIM}{_SEP}{_DIM})(?![\w])",
            re.IGNORECASE,
        ),
    ),
    (
        "rolled",
        re.compile(
            rf"(?<![\w-])(?:Двутавр|Балка|Швеллер)\s+\d+[А-ЯA-Zа-яa-z0-9]*(?![\w])",
            re.IGNORECASE,
        ),
    ),
    (
        "rolled",
        re.compile(
            rf"(?<![\w-])Труба\s+(?:(?:проф\.?|кв\.?)\s+)?{_DIM}(?:{_SEP}{_DIM}){{1,2}}(?![\w])",
            re.IGNORECASE,
        ),
    ),
    (
        "rolled",
        re.compile(rf"(?<![\w-])(?:Квадрат|Круг)\s+{_DIM}(?![\w])", re.IGNORECASE),
    ),
)

STEEL_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(
        r"(?<![А-Яа-яA-Za-z0-9])[СC]\s*(?:235|245|255|275|285|345|355|375|390|440|550|590)(?:[КKТT]|-\d)?(?![А-Яа-яA-Za-z0-9])",
        re.IGNORECASE,
    ),
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])(?:09Г2С|10ХСНД|15ХСНД|08Х18Н10Т|12Х18Н10Т)(?:-\d+)?(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])Ст\d+(?:сп|пс|кп)?\d*(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
    re.compile(
        r"(?<![А-Яа-яA-Za-z0-9])S(?:235|275|355|420|460)(?:JR|J0|J2|K2|ML|NL)?(?![А-Яа-яA-Za-z0-9])"
    ),
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])AISI\s*\d+[A-Z]?(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
)

STANDARD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])ГОСТ\s*(?:Р\s*)?\d+(?:\.\d+)?(?:-\d{2,4})?(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])СТО\s*АСЧМ\s*\d+(?:-\d{2,4})?(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
    re.compile(r"(?<![А-Яа-яA-Za-z0-9])ТУ\s*\d+(?:[.-]\d+)+(?![А-Яа-яA-Za-z0-9])", re.IGNORECASE),
)

_NOT_STEEL_RE = re.compile(
    r"(?<![А-Яа-яA-Za-z0-9])(?:" + "|".join(re.escape(word) for word in NOT_STEEL_WORDS) + r")(?![А-Яа-яA-Za-z0-9])",
    re.IGNORECASE,
)


def fix_name(raw: str) -> str:
    """Перекодирует сырой UTF-8, прочитанный OCCT как Latin-1, если результат валиден и отличается."""
    if not raw:
        return raw
    try:
        decoded = raw.encode("latin-1").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return raw
    return decoded if decoded != raw else raw


def _first_match(patterns: tuple[re.Pattern[str], ...], text: str) -> str | None:
    for pattern in patterns:
        match = pattern.search(text)
        if match is not None:
            return " ".join(match.group(0).split())
    return None


def parse_name(name: str) -> NameHints:
    """Извлекает подсказки профиля, стали, ГОСТа и признака не-стали из названия детали."""
    text = fix_name(name).strip()
    if not text:
        return NameHints(profile=None, steel=None, standard=None, kind=None, not_steel=False)

    not_steel = _NOT_STEEL_RE.search(text) is not None

    profile: str | None = None
    kind: ProfileKind | None = None
    for candidate_kind, pattern in PROFILE_PATTERNS:
        match = pattern.search(text)
        if match is not None:
            profile = " ".join(match.group(0).split())
            kind = candidate_kind
            break

    steel = _first_match(STEEL_PATTERNS, text)
    standard = _first_match(STANDARD_PATTERNS, text)

    return NameHints(
        profile=profile,
        steel=steel,
        standard=standard,
        kind=kind,
        not_steel=not_steel,
    )
