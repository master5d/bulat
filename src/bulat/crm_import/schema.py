import json
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from pathlib import PureWindowsPath
from typing import Any, TypeVar


@dataclass(frozen=True)
class Problem:
    code: str
    deal_number: int | None
    field: str | None
    detail: str


@dataclass(frozen=True)
class CrmReceipt:
    id: str
    amount: Decimal
    date: date | None
    note: str


@dataclass(frozen=True)
class CrmPayment:
    id: str
    name: str
    amount: Decimal
    due: date | None
    receipts: tuple[CrmReceipt, ...]


@dataclass(frozen=True)
class CrmMaterial:
    id: str
    material_id: str
    name: str
    source: str
    unit: str
    need: Decimal
    issued: Decimal
    used: Decimal
    returned: Decimal


@dataclass(frozen=True)
class CrmDeal:
    id: str
    number: int
    title: str
    client: str
    customer_id: str
    order_type: str
    stage: str
    owner: str
    note: str
    amount: Decimal
    due: date | None
    payments: tuple[CrmPayment, ...]
    materials: tuple[CrmMaterial, ...]
    history: tuple[tuple[date | None, str], ...]
    raw: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class CrmCustomer:
    id: str
    name: str
    contact: str
    phone: str
    inn: str
    note: str
    archived: bool
    raw: dict = field(default_factory=dict, compare=False, repr=False)


@dataclass(frozen=True)
class CrmCatalogItem:
    id: str
    name: str
    unit: str
    note: str
    archived: bool


@dataclass(frozen=True)
class CrmBackup:
    schema: int
    next_number: int
    deals: tuple[CrmDeal, ...]
    customers: tuple[CrmCustomer, ...]
    material_catalog: tuple[CrmCatalogItem, ...]
    problems: tuple[Problem, ...]
    source_doc: str = field(default="", compare=False, repr=False)


class CrmFileError(ValueError):
    def __init__(self, code: str) -> None:
        self.code = code
        super().__init__(code)


class _RowError(ValueError):
    def __init__(self, code: str, field: str) -> None:
        self.code = code
        self.field = field
        super().__init__(f"{field}: {code}")


_STAGES = {"new", "calc", "approval", "prep", "work", "done", "closed", "declined"}
# Боевая CRM хранит стадию русской подписью, фикстуры схемы 2 — ключом.
_STAGE_LABELS = {
    "новая заявка": "new", "согласование": "approval", "подготовка": "prep", "в работе": "work",
    "готово": "done", "закрыта": "closed", "отказ": "declined",
}
_SOURCES = {"client", "stock"}
_UNITS = {"кг", "м"}
_Row = dict[str, Any]
_Parsed = TypeVar("_Parsed")


def _text(row: _Row, field: str) -> str:
    value = row.get(field)
    if value is None:
        return ""
    if not isinstance(value, str):
        raise _RowError("record_invalid", field)
    return value


def _archived(row: _Row) -> bool:
    value = row.get("archived", False)
    if type(value) is not bool:
        raise _RowError("record_invalid", "archived")
    return value


def _choice(row: _Row, field: str, choices: set[str]) -> str:
    value = row.get(field)
    if not isinstance(value, str) or value not in choices:
        raise _RowError(f"{field}_unknown", field)
    return value


def _stage(row: _Row) -> str:
    value = row.get("stage")
    if isinstance(value, str):
        value = _STAGE_LABELS.get(value.strip().casefold(), value)
    return _choice({**row, "stage": value}, "stage", _STAGES)


def _decimal(row: _Row, field: str, places: int, code: str) -> Decimal:
    raw = row.get(field)
    if type(raw) not in (str, int, Decimal):
        raise _RowError(code, field)
    try:
        value = Decimal(str(raw)) if not isinstance(raw, Decimal) else raw
    except InvalidOperation:
        raise _RowError(code, field) from None
    if not value.is_finite() or value < 0 or value.as_tuple().exponent < -places:
        raise _RowError(code, field)
    return value


def _amount(row: _Row) -> Decimal:
    return _decimal(row, "amount", 2, "amount_invalid")


def _quantity(row: _Row, field: str) -> Decimal:
    return _decimal(row, field, 3, "quantity_invalid")


def _date(row: _Row, field: str) -> date | None:
    value = row.get(field)
    if value is None or value == "":
        return None
    if isinstance(value, str):
        try:
            parsed = date.fromisoformat(value)
        except ValueError:
            pass
        else:
            if parsed.isoformat() == value:
                return parsed
    raise _RowError("date_invalid", field)


def _rows(
    parent: _Row,
    field: str,
    parse: Callable[[_Row], _Parsed],
    problems: list[Problem],
    *,
    seen: set[str] | None = None,
    deal_number: int | None = None,
) -> tuple[_Parsed, ...]:
    items = parent.get(field, [])
    if not isinstance(items, list):
        problems.append(Problem("record_invalid", deal_number, field, f"{field}: record_invalid"))
        return ()
    rows = []
    for row in items:
        number = deal_number
        try:
            if not isinstance(row, dict):
                raise _RowError("record_invalid", field)
            if field == "deals" and type(row.get("number")) is int:
                number = row["number"]
            if seen is not None:
                identifier = _text(row, "id")
                if not identifier.strip():
                    raise _RowError("record_invalid", "id")
                if identifier in seen:
                    raise _RowError("duplicate_id", "id")
            parsed = parse(row)
        except _RowError as exc:
            problems.append(Problem(exc.code, number, exc.field, str(exc)))
            continue
        if seen is not None:
            seen.add(identifier)
        rows.append(parsed)
    return tuple(rows)


def _customer(row: _Row) -> CrmCustomer:
    return CrmCustomer(
        row["id"], _text(row, "name"), _text(row, "contact"), _text(row, "phone"),
        _text(row, "inn"), _text(row, "note"), _archived(row), _json_record(row),
    )


def _catalog_item(row: _Row) -> CrmCatalogItem:
    return CrmCatalogItem(
        row["id"], _text(row, "name"), _choice(row, "unit", _UNITS), _text(row, "note"), _archived(row),
    )


def _material(row: _Row) -> CrmMaterial:
    return CrmMaterial(
        row["id"], _text(row, "materialId"), _text(row, "name"),
        _choice(row, "source", _SOURCES), _choice(row, "unit", _UNITS),
        _quantity(row, "need"), _quantity(row, "issued"), _quantity(row, "used"), _quantity(row, "returned"),
    )


def _receipt(row: _Row) -> CrmReceipt:
    return CrmReceipt(row["id"], _amount(row), _date(row, "date"), _text(row, "note"))


def _history_item(row: _Row) -> tuple[date | None, str]:
    value = row.get("date")
    # Боевая CRM пишет историю моментом ISO (2026-12-07T06:05:24.846Z); в заметку идёт только день.
    if isinstance(value, str) and len(value) > 10 and value[10] == "T":
        try:
            moment = datetime.fromisoformat(value.replace("Z", "+00:00"))
        except ValueError:
            raise _RowError("date_invalid", "date") from None
        return moment.date(), _text(row, "text")
    return _date(row, "date"), _text(row, "text")


def _json_record(value):
    # Decimal remains authoritative for calculations. The snapshot has ordinary JSON types.
    if isinstance(value, Decimal):
        return float(value)
    if isinstance(value, dict):
        return {key: _json_record(item) for key, item in value.items()}
    if isinstance(value, list):
        return [_json_record(item) for item in value]
    return value


def parse_backup(raw: bytes | str, *, filename: str = "crm.json") -> CrmBackup:
    try:
        data = json.loads(raw, parse_float=Decimal, parse_constant=Decimal)
    except (ValueError, InvalidOperation, RecursionError):
        raise CrmFileError("not_json") from None
    if not isinstance(data, dict):
        raise CrmFileError("bad_root")
    if data.get("schema") != 2:
        raise CrmFileError("schema_unsupported")
    if not isinstance(data.get("deals"), list) or not isinstance(data.get("customers"), list):
        raise CrmFileError("lists_missing")

    problems: list[Problem] = []
    customer_ids: set[str] = set()
    receipt_ids: set[str] = set()
    material_ids: set[str] = set()

    def parse_deal(row: _Row) -> CrmDeal:
        number = row.get("number")
        if type(number) is not int:
            raise _RowError("record_invalid", "number")
        client = _text(row, "client")
        customer_id = _text(row, "customerId")
        if customer_id not in customer_ids and not client.strip():
            raise _RowError("customer_missing", "customerId")

        def parse_payment(payment: _Row) -> CrmPayment:
            return CrmPayment(
                payment["id"], _text(payment, "name"), _amount(payment), _date(payment, "due"),
                _rows(payment, "receipts", _receipt, problems, seen=receipt_ids, deal_number=number),
            )

        return CrmDeal(
            row["id"], number, _text(row, "title"), client, customer_id, _text(row, "orderType"),
            _stage(row), _text(row, "owner"), _text(row, "note"), _amount(row), _date(row, "due"),
            _rows(row, "payments", parse_payment, problems, seen=set(), deal_number=number),
            _rows(row, "materials", _material, problems, seen=material_ids, deal_number=number),
            _rows(row, "history", _history_item, problems, deal_number=number),
            _json_record(row),
        )

    next_number = data.get("nextNumber", 1)
    if type(next_number) is not int:
        problems.append(Problem("record_invalid", None, "nextNumber", "nextNumber: record_invalid"))
        next_number = 1
    customers = _rows(data, "customers", _customer, problems, seen=customer_ids)
    deals = _rows(data, "deals", parse_deal, problems, seen=set())
    catalog = _rows(data, "materialCatalog", _catalog_item, problems, seen=set())
    digest = sha256(raw if isinstance(raw, bytes) else raw.encode()).hexdigest()[:12]
    source_doc = f"{PureWindowsPath(filename).name}#{digest}"
    return CrmBackup(2, next_number, deals, customers, catalog, tuple(problems), source_doc)
