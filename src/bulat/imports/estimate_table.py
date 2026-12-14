import csv
import re
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation
from io import BytesIO, StringIO
from collections.abc import Mapping
from uuid import UUID

from openpyxl import Workbook, load_workbook

from bulat.domain import CostKind, CostLine
from bulat.errors import EstimateImportError
from bulat.services.orders import OrderSectionInput


HEADER = ["тип", "участок", "нормо-часы", "ставка", "объём", "ед", "сумма", "примечание"]


@dataclass(frozen=True)
class RowError:
    row: int
    code: str


@dataclass(frozen=True)
class EstimateImport:
    plans: list[OrderSectionInput]
    cost_lines: list[CostLine]


_SECTION = "участок"
_COST_TYPES = {
    "материалы": CostKind.MATERIALS,
    "покупные": CostKind.PURCHASED,
    "субподряд": CostKind.SUBCONTRACT,
    "логистика": CostKind.LOGISTICS,
}


def _text(value) -> str:
    return "" if value is None else str(value).strip()


def _key(value) -> str:
    return _text(value).casefold()


def _number(value, *, required: bool) -> Decimal | None:
    text = _text(value)
    if not text:
        if required:
            raise ValueError
        return None
    text = "".join(char for char in text if not char.isspace()).replace(",", ".")
    if re.fullmatch(r"[+-]?\d+(\.\d+)?", text) is None:
        raise ValueError
    try:
        result = Decimal(text)
    except (InvalidOperation, ValueError):
        raise ValueError from None
    if not result.is_finite():
        raise ValueError
    return result


def _error(rows: list[RowError]) -> EstimateImportError:
    return EstimateImportError({"rows": [asdict(item) for item in rows]})


def _read_rows(data: bytes, filename: str) -> list[list[object]]:
    suffix = filename.rsplit(".", 1)[-1].casefold() if "." in filename else ""
    if suffix == "csv":
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise _error([RowError(1, "bad_encoding")]) from None
        first = text.splitlines()[0] if text.splitlines() else ""
        delimiter = ";" if ";" in first else ","
        # newline="" — как велит документация csv: так разбираются и CR («CSV (Macintosh)»), и смешанные переводы строк.
        reader = csv.reader(StringIO(text, newline=""), delimiter=delimiter)
        try:
            return [list(row) for row in reader]
        except csv.Error:
            # Поле длиннее предела модуля или иной сбой разбора: номер физической строки, на которой встал разбор.
            raise _error([RowError(reader.line_num or 1, "unsupported_format")]) from None
    if suffix != "xlsx":
        raise _error([RowError(1, "unsupported_format")])
    book = None
    try:
        book = load_workbook(BytesIO(data), read_only=True, data_only=True)
        sheet = book.worksheets[0]
        sheet.reset_dimensions()
        return [list(row) for row in sheet.iter_rows(values_only=True)]
    except Exception:
        raise _error([RowError(1, "unsupported_format")]) from None
    finally:
        if book is not None:
            book.close()


def parse_estimate_table(data: bytes, filename: str, sections_by_name: Mapping[str, UUID]) -> EstimateImport:
    rows = _read_rows(data, filename)
    if not rows:
        raise _error([RowError(1, "bad_header")])
    header = [_key(value) for value in rows[0]]
    while header and not header[-1]:
        header.pop()
    if header != [_key(value) for value in HEADER]:
        raise _error([RowError(1, "bad_header")])

    plans: list[OrderSectionInput] = []
    cost_lines: list[CostLine] = []
    errors: list[RowError] = []
    for row_number, raw in enumerate(rows[1:], 2):
        values = list(raw[:len(HEADER)]) + [None] * max(0, len(HEADER) - len(raw))
        if not any(_text(value) for value in values):
            continue
        kind = _key(values[0])
        if kind == _SECTION:
            section_id = sections_by_name.get(_key(values[1]))
            if section_id is None:
                errors.append(RowError(row_number, "unknown_section"))
                continue
            try:
                norm_hours = _number(values[2], required=True)
                if norm_hours <= 0:
                    raise ValueError
            except ValueError:
                errors.append(RowError(row_number, "invalid_number"))
                continue
            try:
                planned_rate = _number(values[3], required=False)
                planned_quantity = _number(values[4], required=False)
                if planned_rate is not None and planned_rate <= 0:
                    raise ValueError
                if planned_quantity is not None and planned_quantity <= 0:
                    raise ValueError
            except ValueError:
                errors.append(RowError(row_number, "invalid_number"))
                continue
            plans.append(OrderSectionInput(
                section_id=section_id,
                position=len(plans) + 1,
                norm_hours=norm_hours,
                planned_rate=planned_rate,
                planned_quantity=planned_quantity,
                unit=_text(values[5]) or None,
            ))
        elif kind in _COST_TYPES:
            try:
                amount = _number(values[6], required=True)
                if amount <= 0:
                    raise ValueError
            except ValueError:
                errors.append(RowError(row_number, "invalid_number"))
                continue
            cost_lines.append(CostLine(_COST_TYPES[kind], amount))
        else:
            errors.append(RowError(row_number, "invalid_type"))
    if errors:
        raise _error(errors)
    return EstimateImport(plans, cost_lines)


def estimate_template_xlsx() -> bytes:
    book = Workbook()
    sheet = book.active
    sheet.append(HEADER)
    output = BytesIO()
    book.save(output)
    book.close()
    return output.getvalue()
