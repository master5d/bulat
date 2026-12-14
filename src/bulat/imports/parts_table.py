"""Разбор таблицы ведомости деталей заказа (.xlsx)."""

from __future__ import annotations

import re
from io import BytesIO

from openpyxl import load_workbook

from bulat.cutting.model import PartLine
from bulat.errors import PartsImportError
from bulat.imports.estimate_table import RowError, _text
from bulat.imports.part_fields import _marks_match_quantity, _positive_int, check_part_fields

_MARK_RE = re.compile(r"^(.+?)\s*\(\s*(\d+)\s*\)$")

_REQUIRED_COLUMNS = {
    "позиция": "position",
    "профиль": "profile",
    "гостпрофиля": "standard",
    "маркастали": "steel",
    "длина,мм": "length",
    "кол-во": "quantity",
    "массадетали,кг": "weight",
}
_OPTIONAL_COLUMNS = {
    "отправочныемарки": "marks",
}


def _norm_header(value: object) -> str:
    return re.sub(r"\s+", "", _text(value)).casefold()


def _read_xlsx_rows(data: bytes, filename: str) -> list[list[object]]:
    suffix = filename.rsplit(".", 1)[-1].casefold() if "." in filename else ""
    if suffix != "xlsx":
        raise PartsImportError([RowError(1, "unsupported_format")])
    book = None
    try:
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    except Exception:
        raise PartsImportError([RowError(1, "unsupported_format")]) from None
    finally:
        if book is not None:
            book.close()


def _find_header(rows: list[list[object]]) -> tuple[int, dict[str, int]]:
    for idx, row in enumerate(rows):
        if row and _norm_header(row[0]) == "позиция":
            columns: dict[str, int] = {}
            for col_idx, cell in enumerate(row):
                key = _norm_header(cell)
                field = _REQUIRED_COLUMNS.get(key) or _OPTIONAL_COLUMNS.get(key)
                if field is not None and field not in columns:
                    columns[field] = col_idx
            if set(_REQUIRED_COLUMNS.values()).issubset(columns):
                return idx, columns
            raise PartsImportError([RowError(0, "header_missing")])
    raise PartsImportError([RowError(0, "header_missing")])


def _parse_marks(raw_marks: object) -> tuple[tuple[str, int], ...]:
    text = _text(raw_marks)
    if not text:
        return ()
    parsed: list[tuple[str, int]] = []
    for segment in text.split(";"):
        part = segment.strip()
        if not part:
            continue
        match = _MARK_RE.match(part)
        if match is None:
            raise ValueError
        mark_name = match.group(1).strip()
        count = int(match.group(2))
        if not mark_name or count <= 0:
            raise ValueError
        parsed.append((mark_name, count))
    if not parsed:
        raise ValueError
    return tuple(parsed)


def parse_parts_table(data: bytes, filename: str) -> list[PartLine]:
    """Разбирает xlsx-файл ведомости деталей в список PartLine."""
    rows = _read_xlsx_rows(data, filename)
    header_idx, columns = _find_header(rows)

    parts: list[PartLine] = []
    errors: list[RowError] = []
    seen_positions: set[int] = set()
    marks_idx = columns.get("marks")

    for row_number, raw in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        if not any(_text(cell) for cell in raw):
            continue

        pos_cell = raw[columns["position"]] if columns["position"] < len(raw) else None
        first_cell = raw[0] if raw else None
        if _text(pos_cell).rstrip(":").casefold() == "итого" or _text(first_cell).rstrip(":").casefold() == "итого":
            continue

        def cell(field: str) -> object:
            col_idx = columns[field]
            return raw[col_idx] if col_idx < len(raw) else None

        qty_cell = cell("quantity")
        fields, codes = check_part_fields(
            position=pos_cell,
            profile=cell("profile"),
            standard=cell("standard"),
            steel=cell("steel"),
            length=cell("length"),
            quantity=qty_cell,
            weight=cell("weight"),
        )

        # Позиция участвует в поиске дублей даже при ошибках в других колонках.
        if "bad_position" not in codes:
            position = fields.position if fields is not None else _positive_int(pos_cell)
            if position in seen_positions:
                codes.insert(0, "duplicate_position")
            seen_positions.add(position)

        marks: tuple[tuple[str, int], ...] = ()
        if marks_idx is not None and marks_idx < len(raw) and _text(raw[marks_idx]):
            try:
                marks = _parse_marks(raw[marks_idx])
            except ValueError:
                codes.append("marks_mismatch")
            else:
                if "bad_quantity" not in codes and "quantity_too_large" not in codes:
                    quantity = fields.quantity if fields is not None else _positive_int(qty_cell)
                    if not _marks_match_quantity(marks, quantity):
                        codes.append("marks_mismatch")

        errors.extend(RowError(row_number, code) for code in codes)
        if not errors and fields is not None:
            parts.append(
                PartLine(
                    position=fields.position,
                    profile=fields.profile,
                    standard=fields.standard,
                    steel=fields.steel,
                    length_mm=fields.length_mm,
                    quantity=fields.quantity,
                    weight_kg=fields.weight_kg,
                    marks=marks,
                )
            )

    if errors:
        raise PartsImportError(errors)
    return parts
