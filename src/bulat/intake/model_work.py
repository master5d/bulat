"""Что в разборе ждёт модель и как ответ модели применяется к данным разбора (без базы и сети)."""

from collections.abc import Mapping, Sequence

from bulat.intake.headers import FIELDS, valid_element_mapping, valid_mapping
from bulat.intake.recognize import _fields, apply_mapping
from bulat.quoting import mark_name_reason

SAMPLE_ROWS = 5
SAMPLE_COLUMNS = 30
SAMPLE_CELL_CHARS = 80
VISION_MAX_TABLES = 10
VISION_MAX_ROWS = 200
VISION_CELL_CHARS = 255
VISION_HEADER = ("Поз.", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во",
                 "Масса ед., кг", "Масса общ., кг")   # порядок FIELDS

_COLUMN_OUTCOMES = ("mapped", "not_spec", "failed")
_COLUMN_VALIDATORS = {"spec": valid_mapping, "elements": valid_element_mapping}
_VISION_OUTCOMES = ("rows", "empty", "failed")
_IDENTITY = {field: index for index, field in enumerate(FIELDS)}


class ModelWorkRejected(Exception):
    """reason: not_pending | bad_mapping | bad_rows."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


def _is_pending(table: dict) -> bool:
    return (
        table["kind"] == "unknown"
        and not table["excluded"]
        and not table.get("model")
        and len(table["header"]) <= SAMPLE_COLUMNS
        and bool(table["rows"])
    )


def pending_columns(data: dict) -> list[dict]:
    """Неопознанные таблицы, которые ещё не видела модель: шапка и первые строки с обрезанными ячейками."""
    return [
        {
            "table": table["id"],
            "header": [cell[:SAMPLE_CELL_CHARS] for cell in table["header"]],
            "rows": [[cell[:SAMPLE_CELL_CHARS] for cell in row["cells"]] for row in table["rows"][:SAMPLE_ROWS]],
        }
        for table in data["tables"] if _is_pending(table)
    ]


def pending_pages(data: dict) -> list[int]:
    verdicts = data.get("vision", {})
    return sorted(page for page in data["unread_pages"] if str(page) not in verdicts)


def apply_model_columns(
    data: dict, table_id: str, outcome: str, mapping: Mapping[str, int] | None, kind: str = "spec",
) -> None:
    if outcome not in _COLUMN_OUTCOMES:
        raise ValueError(f"unknown outcome: {outcome!r}")
    table = next((item for item in data["tables"] if item["id"] == table_id and _is_pending(item)), None)
    if table is None:
        raise ModelWorkRejected("not_pending")
    if outcome != "mapped":
        table["model"] = outcome
        return
    validate = _COLUMN_VALIDATORS.get(kind)
    if (
        validate is None
        or mapping is None
        or not all(type(index) is int for index in mapping.values())
        or not validate(mapping, len(table["header"]))
    ):
        raise ModelWorkRejected("bad_mapping")
    apply_mapping(table, mapping, by="model", kind=kind)


def _checked_tables(tables: Sequence[Mapping]) -> list[tuple[str | None, bool, list[Mapping]]]:
    if not isinstance(tables, Sequence) or isinstance(tables, str) or not 1 <= len(tables) <= VISION_MAX_TABLES:
        raise ModelWorkRejected("bad_rows")
    checked = []
    for table in tables:
        if not isinstance(table, Mapping):
            raise ModelWorkRejected("bad_rows")
        mark, units_ok, rows = table.get("mark"), table.get("units_ok"), table.get("rows")
        if (
            not (mark is None or isinstance(mark, str))
            or not isinstance(units_ok, bool)
            or not isinstance(rows, Sequence) or isinstance(rows, str)
            or not 1 <= len(rows) <= VISION_MAX_ROWS
        ):
            raise ModelWorkRejected("bad_rows")
        for row in rows:
            if not isinstance(row, Mapping) or not set(row) <= set(FIELDS):
                raise ModelWorkRejected("bad_rows")
            if not all(isinstance(value, str) and len(value) <= VISION_CELL_CHARS for value in row.values()):
                raise ModelWorkRejected("bad_rows")
        checked.append((mark, units_ok, list(rows)))
    return checked


def apply_vision(data: dict, page: int, outcome: str, tables: Sequence[Mapping]) -> None:
    if outcome not in _VISION_OUTCOMES:
        raise ValueError(f"unknown outcome: {outcome!r}")
    if page not in pending_pages(data):
        raise ModelWorkRejected("not_pending")
    if outcome != "rows":
        data.setdefault("vision", {})[str(page)] = outcome
        return
    checked = _checked_tables(tables)

    new_tables = []
    for mark, units_ok, rows in checked:
        table_id = f"t{len(data['tables']) + len(new_tables) + 1}"
        table = {
            "id": table_id,
            "page": page,
            "title": "",
            "kind": "spec",
            "header": list(VISION_HEADER),
            "mapping": dict(_IDENTITY),
            "mapped_by": "vision",
            "mark": mark.strip() if mark is not None and mark_name_reason(mark) is None else None,
            "mark_count": None,
            "excluded": False,
            "declared_total": None,
            "rows": [],
        }
        if not units_ok:
            table["unit_suspect"] = True
        for number, row in enumerate(rows, 1):
            cells = [row.get(field, "") for field in FIELDS]
            table["rows"].append({
                "id": f"{table_id}r{number}",
                "page": page,
                "cells": cells,
                "fields": _fields(cells, _IDENTITY),
                "origin": "vision",
                "edited": False,
                "confirmed": False,
                "excluded": False,
            })
        new_tables.append(table)
    data["tables"].extend(new_tables)
    data.setdefault("vision", {})[str(page)] = "read"
