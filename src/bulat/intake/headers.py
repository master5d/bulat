"""Словари и правила опознания колонок спецификации и ведомости элементов."""

from collections.abc import Callable, Mapping, Sequence
import re

FIELDS = ("position", "profile", "standard", "steel", "length", "quantity", "weight", "total")
ELEMENT_FIELDS = ("mark", "profile", "steel", "quantity", "weight", "total")

HEADER_WORDS: dict[str, str] = {
    "поз": "position",
    "позиция": "position",
    "№поз": "position",
    "профиль": "profile",
    "сечение": "profile",
    "наименование": "profile",
    "гост": "standard",
    "гостпрофиля": "standard",
    "обозначение": "standard",
    "маркастали": "steel",
    "сталь": "steel",
    "марка": "steel",
    "длина": "length",
    "длинамм": "length",
    "длина,мм": "length",
    "l,мм": "length",
    "кол": "quantity",
    "кол-во": "quantity",
    "количество": "quantity",
    "шт": "quantity",
    "массаед": "weight",
    "массадетали": "weight",
    "масса1шт": "weight",
    "массаед,кг": "weight",
    "массаобщ": "total",
    "массаобщая": "total",
    "общаямасса": "total",
    "массаобщ,кг": "total",
}

ELEMENT_HEADER_WORDS: dict[str, str] = {
    "маркаэлемента": "mark",
    "маркаэл": "mark",
    "состав": "profile",
    "сечение": "profile",
    "профиль": "profile",
    "наименованиеилимаркаметалла": "steel",
    "маркаметалла": "steel",
    "маркастали": "steel",
    "сталь": "steel",
    "колво": "quantity",
    "количество": "quantity",
    "кол": "quantity",
    "шт": "quantity",
    "массаэлемента": "weight",
    "весэлемента": "weight",
    "масса1шт": "weight",
    "массаед": "weight",
    "общийвес": "total",
    "общийвескг": "total",
    "примечаниеобщийвес": "total",
    "примечаниеобщийвескг": "total",
    "массамарки": "total",
    "весмарки": "total",
    "весмаркикг": "total",
    "общаямасса": "total",
    "массаобщ": "total",
}

_REQUIRED = frozenset({"position", "profile", "steel", "length", "quantity"})
_MASS_FIELDS = frozenset({"weight", "total"})


_UNIT = re.compile(r"(?:,|\()\s*(мм|см|дм|м|кг|тн|т|г|mm|m|kg|t)\.?\)?\s*$", re.IGNORECASE)
_ELEMENT_KEY_UNIT = re.compile(r"(?:,|\()\s*(мм|см|дм|м|кг|тн|т|г|mm|m|kg|tn|t|g)\.?\)?\s*$", re.IGNORECASE)
_ELEMENT_MASS_UNIT = re.compile(r"[,.\[(\s]\s*(мм|см|дм|м|кг|тн|т|г|mm|m|kg|tn|t|g)[\s)\].]*$", re.IGNORECASE)
_GOOD_UNITS = {"length": frozenset({"мм", "mm"}), "weight": frozenset({"кг", "kg"}), "total": frozenset({"кг", "kg"})}


def fields_of(kind: str) -> tuple[str, ...]:
    return ELEMENT_FIELDS if kind == "elements" else FIELDS


def _valid_columns(mapping: Mapping[str, int], width: int) -> bool:
    columns = set(mapping.values())
    return len(columns) == len(mapping) and all(0 <= index < width for index in columns)


def valid_mapping(mapping: Mapping[str, int], width: int) -> bool:
    return (
        _REQUIRED <= mapping.keys() <= set(FIELDS)
        and bool(_MASS_FIELDS & mapping.keys())
        and _valid_columns(mapping, width)
    )


def valid_element_mapping(mapping: Mapping[str, int], width: int) -> bool:
    return (
        "mark" in mapping
        and mapping.keys() <= set(ELEMENT_FIELDS)
        and ("total" in mapping or {"weight", "quantity"} <= mapping.keys())
        and _valid_columns(mapping, width)
    )


def unit_suspects(header: Sequence[str], mapping: Mapping[str, int]) -> list[str]:
    """Поля длины и массы, в шапке которых названа единица не мм / не кг. Нет единицы — нет подозрения."""
    suspects = []
    for field, good in _GOOD_UNITS.items():
        index = mapping.get(field)
        if index is None or not 0 <= index < len(header):
            continue
        found = _UNIT.search(header[index])
        if found is not None and found.group(1).casefold() not in good:
            suspects.append(field)
    return suspects


def element_mass_unit_suspect(header: Sequence[str], mapping: Mapping[str, int]) -> bool:
    mapped_mass = {index for field, index in mapping.items() if field in _MASS_FIELDS}
    for index, cell in enumerate(header):
        unit = _ELEMENT_MASS_UNIT.search(cell)
        if unit and unit.group(1).casefold() not in _GOOD_UNITS["weight"]:
            if index in mapped_mass or _element_dictionary_field(cell) in _MASS_FIELDS:
                return True
    return False


def norm_header(text: str) -> str:
    return re.sub(r"[\s.]+", "", text).casefold()


def element_key(text: str) -> str:
    return re.sub(r"[\W_]+", "", _ELEMENT_KEY_UNIT.sub("", norm_header(text)))


def _element_dictionary_field(text: str) -> str | None:
    key = re.sub(r"[\W_]+", "", _ELEMENT_MASS_UNIT.sub("", text).casefold())
    return ELEMENT_HEADER_WORDS.get(key)


def shop_headers_for(kind: str, headers: Mapping[str, str]) -> dict[str, str]:
    """Выбирает слова вида. Прямые вызовы распознавателя также принимают простой словарь."""
    words = {}
    for key, field in headers.items():
        scope, separator, header = key.partition("\0")
        if not separator:
            words[key] = field
        elif scope == kind:
            words[header] = field
    return words


def _mapping(
    fields: Sequence[str | None], validate: Callable[[Mapping[str, int], int], bool],
) -> dict[str, int] | None:
    columns = {}
    for index, field in enumerate(fields):
        if field is not None:
            if field in columns:
                return None
            columns[field] = index
    return columns if validate(columns, len(fields)) else None


def _shop_words(extra: Mapping[str, str]) -> dict[str, str]:
    remembered = {}
    for text, field in extra.items():
        if field in FIELDS and (key := norm_header(text)):
            remembered[key] = field
    return remembered


def _select_mapping(
    fields: Sequence[str | None], overrides: Sequence[str | None], validate: Callable[[Mapping[str, int], int], bool],
) -> tuple[dict[str, int] | None, str | None]:
    dictionary = _mapping(fields, validate)
    if any(overrides):
        shop = _mapping([override or field for field, override in zip(fields, overrides, strict=True)], validate)
        if shop is not None and shop != dictionary:
            return shop, "shop"
    if dictionary is not None:
        return dictionary, "dictionary"
    return None, None


def _map_columns(
    header: Sequence[str], remembered: Mapping[str, str],
) -> tuple[dict[str, int] | None, str | None]:
    keys = [norm_header(cell) for cell in header]
    return _select_mapping([HEADER_WORDS.get(key) for key in keys], [remembered.get(key) for key in keys], valid_mapping)


def map_columns(
    header: Sequence[str], extra: Mapping[str, str] = {},
) -> tuple[dict[str, int] | None, str | None]:
    return _map_columns(header, _shop_words(extra))


def map_element_columns(
    header: Sequence[str], extra: Mapping[str, str] = {},
) -> tuple[dict[str, int] | None, str | None]:
    remembered = {
        key: field for text, field in extra.items()
        if field in ELEMENT_FIELDS and (key := element_key(text))
    }
    return _select_mapping(
        [_element_dictionary_field(cell) for cell in header],
        [remembered.get(element_key(cell)) for cell in header],
        valid_element_mapping,
    )
