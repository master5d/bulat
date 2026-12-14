"""Ключ сравнения латинских двойников кириллицы: только для сравнения, хранимые значения не меняются."""

import re
import unicodedata
from types import MappingProxyType

LOOKALIKE_LATIN = MappingProxyType({
    "a": "а", "c": "с", "e": "е", "o": "о", "p": "р", "x": "х", "y": "у", "k": "к", "m": "м",
    "t": "т", "b": "в", "h": "н", "×": "х",
})

# Мягкий перенос, нулевой пробел и соединители, word joiner, BOM, селекторы вариантов.
_INVISIBLE = dict.fromkeys(
    [0x00AD, 0x200B, 0x200C, 0x200D, 0x2060, 0xFEFF, *range(0xFE00, 0xFE10)]
)
_SPACES = re.compile(r"\s+")
_WORD = re.compile(r"[^\W_]+")


def lookalike_key(text: str) -> str:
    """Ключ: NFKC, без невидимых знаков, casefold, один пробел, латинские двойники заменены кириллицей."""
    s = unicodedata.normalize("NFKC", text).translate(_INVISIBLE).casefold()
    s = _SPACES.sub(" ", s).strip()
    return "".join(LOOKALIKE_LATIN.get(ch, ch) for ch in s)


def has_mixed_word(text: str) -> bool:
    """Есть слово с кириллической буквой и латинской буквой-двойником."""
    for word in _WORD.findall(text):
        cyr = any(unicodedata.name(ch, "").startswith("CYRILLIC") for ch in word)
        lat = any(
            unicodedata.name(ch, "").startswith("LATIN") and ch.casefold() in LOOKALIKE_LATIN for ch in word
        )
        if cyr and lat:
            return True
    return False
