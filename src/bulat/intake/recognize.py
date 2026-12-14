"""Строит данные разбора и заполняет поля строк по разметке колонок."""

from collections import defaultdict
from collections.abc import Iterator, Mapping, Sequence
import re

from bulat.intake.headers import _map_columns, _shop_words, fields_of, map_element_columns, shop_headers_for
from bulat.intake.pdf_tables import PdfRead
from bulat.quoting import mark_name_reason

_MARK = re.compile(r"\bмарка\b\s*[:№]?\s*([^\s,;:()]+)", re.IGNORECASE)
_NUMBER = re.compile(r"[+-]?(?:\d{1,3}(?:[ \u00a0\u202f]\d{3})+|\d+)(?:[.,]\d+)?")
_ELEMENT_NUMERIC_FIELDS = frozenset({"quantity", "weight", "total"})
_NUMERIC_FIELDS = _ELEMENT_NUMERIC_FIELDS | {"position", "length"}
_COLUMN_TOLERANCE_PT = 3
_CONTINUATION_MARK_MAX_LENGTH = 10


def _marks(text: str) -> Iterator[str]:
    for match in _MARK.finditer(text):
        mark = match.group(1).strip("«»\"“”")
        if mark_name_reason(mark) is None:
            yield mark


def mark_from_title(title: str) -> str | None:
    return next(_marks(title), None)


def _stamp_marks(lines: Sequence[str]) -> set[str]:
    return {mark for line in lines for mark in _marks(line)}


def _single_mark(marks: set[str]) -> str | None:
    return next(iter(marks)) if len(marks) == 1 else None


def _normalized_number(value: str | None) -> str | None:
    if value is None or _NUMBER.fullmatch(value.strip()) is None:
        return None
    return "".join(value.split()).replace(",", ".")


def _fields(cells: Sequence[str], mapping: Mapping[str, int], kind: str = "spec") -> dict[str, str]:
    fields = dict.fromkeys(fields_of(kind), "")
    numeric_fields = _ELEMENT_NUMERIC_FIELDS if kind == "elements" else _NUMERIC_FIELDS
    for field, index in mapping.items():
        if index < len(cells):
            value = cells[index]
            fields[field] = (_normalized_number(value) or value) if field in numeric_fields else value
    return fields


def apply_mapping(table: dict, mapping: Mapping[str, int], *, by: str = "human", kind: str = "spec") -> bool:
    """Размечает таблицу (человек или модель) и сообщает, были ли сброшены правки строк."""
    table["mapped_by"] = by
    if kind == "elements":
        table["mark"] = None
    if table["kind"] == kind and table["mapping"] == mapping:
        return False

    reset = any(row["edited"] for row in table["rows"])
    for row in table["rows"]:
        fields = _fields(row["cells"], mapping, kind)
        if row["fields"] != fields and row["origin"] == "vision":
            row["confirmed"] = False
        row["fields"] = fields
        row["edited"] = False
    table.update(kind=kind, mapping=dict(mapping))
    if "total_cells" in table:
        table["declared_total"] = _declared_total(table["total_cells"], mapping)
    return reset


def _has_number(cells: Sequence[str]) -> bool:
    return any(_normalized_number(cell) is not None for cell in cells)


def _fits_element_mark(value: str) -> bool:
    mark = value.strip()
    return not mark or (
        len(mark) <= _CONTINUATION_MARK_MAX_LENGTH
        and (not any(character.islower() for character in mark) or any(character.isdigit() for character in mark))
        and mark_name_reason(value) is None
    )


def _is_total(cells: Sequence[str]) -> bool:
    first = next((cell.strip() for cell in cells if cell.strip()), "")
    return first.casefold().startswith("итого")


def _declared_total(cells: Sequence[str], mapping: Mapping[str, int] | None) -> str | None:
    index = mapping.get("total") if mapping is not None else None
    if index is not None:
        return _normalized_number(cells[index]) if index < len(cells) else None
    return _normalized_number(next((cell for cell in reversed(cells) if cell.strip()), None))


def _append_rows(table: dict, rows: Sequence[Sequence[str]], page: int) -> None:
    for cells in rows:
        if _is_total(cells):
            table["total_cells"] = list(cells)
            table["declared_total"] = _declared_total(cells, table["mapping"])
            continue
        table["rows"].append({
            "id": f"{table['id']}r{len(table['rows']) + 1}",
            "page": page,
            "cells": list(cells),
            "fields": _fields(cells, table["mapping"], table["kind"]) if table["mapping"] is not None else None,
            "origin": "text",
            "edited": False,
            "confirmed": False,
            "excluded": False,
        })


def build_intake(read: PdfRead, shop_headers: Mapping[str, str] = {}) -> dict:
    remembered = _shop_words(shop_headers_for("spec", shop_headers))
    element_headers = shop_headers_for("elements", shop_headers)
    tables: list[dict] = []
    stamped_pages: dict[int, list[tuple[dict, set[str]]]] = defaultdict(list)
    page = 0
    last_on_page: tuple[dict, tuple[float, ...]] | None = None
    for raw in read.tables:
        # Только первая сетка соседней страницы может продолжить предыдущую таблицу.
        continuation = last_on_page if raw.page == page + 1 else None
        page = raw.page

        rows = tuple(row for row in raw.rows if any(cell.strip() for cell in row))
        last_on_page = None
        if not rows:
            continue

        header = rows[0]
        mapping, mapped_by = _map_columns(header, remembered)
        kind = "spec" if mapping is not None else "unknown"
        if mapping is None:
            mapping, mapped_by = map_element_columns(header, element_headers)
            if mapping is not None:
                kind = "elements"
        has_number = any(_has_number(row) for row in rows)
        unresolved_continuation = False
        if continuation is not None and not raw.title and mapping is None:
            previous, previous_col_x = continuation
            follows_elements = previous["kind"] == "elements"
            same_width = len(previous["header"]) == len(header)
            aligned = (
                len(header) == len(raw.col_x) == len(previous_col_x)
                and all(abs(x - previous_x) <= _COLUMN_TOLERANCE_PT
                        for x, previous_x in zip(raw.col_x, previous_col_x))
            )
            width_only = follows_elements and not (raw.col_x or previous_col_x)
            if follows_elements and same_width and not has_number:
                data_rows = [row for row in rows if not _is_total(row)]
                unresolved_continuation = bool(data_rows)
                mark_column = previous["mapping"]["mark"]
                follows_elements = unresolved_continuation and all(
                    mark_column >= len(row) or _fits_element_mark(row[mark_column]) for row in data_rows
                )
            if same_width and (aligned or width_only) and (has_number or follows_elements):
                _append_rows(previous, rows, page)
                last_on_page = previous, raw.col_x
                continue
        if not has_number and not unresolved_continuation and not (kind == "elements" and len(rows) > 1):
            continue

        body = rows[1:]
        if mapping is None and (unresolved_continuation or _has_number(header) or _is_total(header)):
            # У отдельной таблицы без шапки сохраняем первую строку для ручной разметки.
            header = ("",) * len(header)
            body = rows
        stamp_marks = _stamp_marks(raw.stamp_lines) if kind != "elements" else set()
        table = {
            "id": f"t{len(tables) + 1}",
            "page": page,
            "title": raw.title,
            "kind": kind,
            "header": list(header),
            "mapping": mapping,
            "mapped_by": mapped_by,
            "mark": (mark_from_title(raw.title) or _single_mark(stamp_marks)) if kind != "elements" else None,
            "mark_count": None,
            "excluded": False,
            "declared_total": None,
            "rows": [],
        }
        _append_rows(table, body, page)
        if unresolved_continuation:
            # Сетку оставляем в редакторе колонок до решения человека.
            table["model"] = "manual_review"
        tables.append(table)
        if kind != "elements" and page in read.page_stamp_lines:
            stamped_pages[page].append((table, stamp_marks))
        last_on_page = table, raw.col_x

    for page, sources in stamped_pages.items():
        # Штамп листа может стоять в стороне от сетки. Учитываем его один раз, если адресат однозначен.
        mark = _single_mark(_stamp_marks(read.page_stamp_lines[page]))
        if mark is None or any(table["mark"] == mark for table, _ in sources):
            continue
        unresolved = [(table, marks) for table, marks in sources if table["mark"] is None]
        if len(unresolved) == 1:
            table, marks = unresolved[0]
            if not marks:
                table["mark"] = mark

    return {"pages": read.pages, "unread_pages": list(read.unread_pages), "tables": tables, "result": None}
