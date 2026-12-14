from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Context, Decimal, InvalidOperation
from enum import StrEnum
from unicodedata import category
from uuid import UUID

from bulat.domain import CostKind, MetalMode
from bulat.errors import InquiryInvalid


class Origin(StrEnum):
    REFERENCE = "reference"
    PROGRAM = "program"
    EXPERT = "expert"
    MANUAL = "manual"


class OperationMode(StrEnum):
    PER_LOAD = "per_load"
    PER_PIECE = "per_piece"


@dataclass(frozen=True)
class TonnagePosition:
    title: str
    product_type: str
    class_name: str
    alt_class_name: str | None
    mass_t: Decimal | None
    mass_source: str
    marks: tuple[str, ...] = ()


@dataclass(frozen=True)
class OperationLine:
    operation_id: UUID
    program_minutes: Decimal
    program_origin: Origin
    default_minutes: Decimal | None
    loads: int | None
    setup_minutes: Decimal
    setup_origin: Origin | None


@dataclass(frozen=True)
class OperationsPosition:
    title: str
    quantity: int
    lines: tuple[OperationLine, ...]
    fixture_amount: Decimal
    compare_quantities: tuple[int, ...]
    material_mode: str = "none"
    material_amount: Decimal = Decimal(0)


Position = TonnagePosition | OperationsPosition


@dataclass(frozen=True)
class OtherLine:
    kind: CostKind
    amount: Decimal
    note: str | None


@dataclass(frozen=True)
class InquiryHeader:
    number: str
    client_name: str
    title: str
    note: str | None


@dataclass(frozen=True)
class MetalInput:
    mode: MetalMode
    variant: str
    markup: Decimal
    purchase: Decimal | None
    splices: int
    splice_price: Decimal
    missing: str | None
    plan_fingerprint: str | None
    parts_fingerprint: str | None = None
    has_parts: bool = True
    manual_amount: Decimal | None = None
    has_elements: bool = False
    elements_fingerprint: str | None = None

    def __post_init__(self) -> None:
        markup = _Location().decimal(self.markup, "markup", maximum=_MAX_FACTOR, scale=4)
        object.__setattr__(self, "markup", markup)
        if self.manual_amount is not None:
            object.__setattr__(self, "manual_amount", manual_metal_amount_from_value(self.manual_amount))


@dataclass(frozen=True)
class InquiryInput:
    inquiry_date: date
    load_factor: Decimal
    urgency_factor: Decimal
    positions: tuple[Position, ...]
    other_lines: tuple[OtherLine, ...]
    metal: MetalInput | None = None
    header: InquiryHeader | None = None


MAX_MARK_NAME_LENGTH = 255
MAX_TOTAL_MASS_T = Decimal("9999999.999")  # orders.mass_t, Numeric(10, 3)

_MAX_POSITIONS = 200
_MAX_OPERATION_LINES = 200
_MAX_COMPARE_QUANTITIES = 10
_MAX_OTHER_LINES = 200
_MAX_COUNT = 100000
_MAX_MASS_T = Decimal("100000")
_MAX_MINUTES = Decimal("100000")
_MAX_AMOUNT = Decimal("999999999.99")
_MAX_FACTOR = Decimal("99.9999")
_FACTOR_STEP = Decimal("0.0001")
_TONNAGE_FIELDS = {"method", "title", "product_type", "class_name", "alt_class_name", "mass_t", "mass_source", "marks"}
_OPERATIONS_FIELDS = {
    "method", "title", "quantity", "lines", "fixture_amount", "compare_quantities",
    "material_mode", "material_amount",
}
_OPERATION_FIELDS = {
    "operation_id", "program_minutes", "program_origin", "default_minutes",
    "loads", "setup_minutes", "setup_origin",
}
_OTHER_FIELDS = {"kind", "amount", "note"}
_TIME_ORIGINS = (Origin.PROGRAM, Origin.EXPERT)
_OTHER_KINDS = (CostKind.PURCHASED, CostKind.SUBCONTRACT, CostKind.LOGISTICS)


def inquiry_error(
    field: str, reason: str, *, position: int | None = None, line: int | None = None,
) -> InquiryInvalid:
    return InquiryInvalid({"position": position, "line": line, "field": field, "reason": reason})


def checked_total_mass_t(positions: tuple[Position, ...]) -> Decimal:
    total = sum(
        (position.mass_t for position in positions
         if isinstance(position, TonnagePosition) and position.mass_t is not None),
        Decimal(0),
    )
    if total > MAX_TOTAL_MASS_T:
        raise inquiry_error("mass_t", "total_out_of_range")
    return total


@dataclass(frozen=True)
class _Location:
    position: int | None = None
    line: int | None = None

    def error(self, field: str, reason: str) -> InquiryInvalid:
        return inquiry_error(field, reason, position=self.position, line=self.line)

    def array(self, raw: object, field: str, *, limit: int | None = None) -> list:
        if not isinstance(raw, list):
            raise self.error(field, "invalid_type")
        if limit is not None and len(raw) > limit:
            raise self.error(field, "too_many")
        return raw

    def object(self, raw: object, field: str) -> dict:
        if not isinstance(raw, dict) or any(not isinstance(key, str) for key in raw):
            raise self.error(field, "invalid_type")
        return raw

    def check_fields(self, values: dict, allowed: set[str]) -> None:
        extra = values.keys() - allowed
        if extra:
            raise self.error(min(extra), "unknown_field")

    def text(
        self, value: object, field: str, *, limit: int = 255, allow_empty: bool = False,
    ) -> str:
        if not isinstance(value, str):
            raise self.error(field, "invalid_type")
        if allow_empty:
            validate_inquiry_text(value, field, position=self.position, line=self.line)
        else:
            value = normalize_inquiry_name(value, field, position=self.position, line=self.line)
        if len(value) > limit:
            raise self.error(field, "too_long")
        return value

    def mark_name(self, value: object) -> str:
        if not isinstance(value, str):
            raise self.error("marks", "invalid_type")
        reason = mark_name_reason(value)
        if reason is not None:
            raise self.error("marks", reason)
        return value.strip()

    def positive_int(self, value: object, field: str) -> int:
        if isinstance(value, bool) or not isinstance(value, int):
            raise self.error(field, "invalid_type")
        if value < 1:
            raise self.error(field, "out_of_range")
        if value > _MAX_COUNT:
            raise self.error(field, "too_large")
        return value

    def decimal(
        self, value: object, field: str, *, maximum: Decimal, scale: int | None = 2, positive: bool = False,
    ) -> Decimal:
        if isinstance(value, float):
            raise self.error(field, "decimal_as_string_required")
        if isinstance(value, bool) or not isinstance(value, (str, int, Decimal)):
            raise self.error(field, "invalid_type")
        try:
            result = Decimal(value)
        except InvalidOperation:
            raise self.error(field, "invalid") from None
        if not result.is_finite():
            raise self.error(field, "invalid")
        if result < 0 or (positive and result == 0):
            raise self.error(field, "out_of_range")
        if result > maximum:
            raise self.error(field, "too_large")
        if scale is not None and result.as_tuple().exponent < -scale:
            raise self.error(field, "precision")
        return result

    def time_origin(self, value: object, field: str) -> Origin:
        if value not in _TIME_ORIGINS:
            raise self.error(field, "invalid")
        return Origin(value)


def validate_inquiry_text(
    value: str, field: str, *, position: int | None = None, line: int | None = None,
) -> None:
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        raise _Location(position, line).error(field, "invalid_text") from None
    allowed_controls = "\n\r\t" if field == "note" else ""
    if any(category(character) == "Cc" and character not in allowed_controls for character in value):
        raise _Location(position, line).error(field, "control_character")


def normalize_inquiry_name(
    value: str, field: str, *, position: int | None = None, line: int | None = None,
) -> str:
    stripped = value.strip()
    if not stripped:
        raise _Location(position, line).error(field, "empty")
    validate_inquiry_text(value, field, position=position, line=line)
    return stripped


def mark_name_reason(value: str) -> str | None:
    """Validate a mark name, measuring its length after trimming whitespace."""
    stripped = value.strip()
    if not stripped:
        return "empty"
    try:
        value.encode("utf-8")
    except UnicodeEncodeError:
        return "not_utf8"
    if any(category(character) == "Cc" for character in value):
        return "control_chars"
    if len(stripped) > MAX_MARK_NAME_LENGTH:
        return "too_long"
    return None


def header_from_values(number: object, client_name: object, title: object, note: object) -> InquiryHeader:
    location = _Location()
    number = location.text(number, "number", limit=32)
    client_name = location.text(client_name, "client_name")
    title = location.text(title, "title")
    if note is not None:
        if not isinstance(note, str):
            raise location.error("note", "invalid_type")
        validate_inquiry_text(note, "note")
    return InquiryHeader(number, client_name, title, note)


def factor_from_value(value: object, field: str) -> Decimal:
    location = _Location()
    result = location.decimal(value, field, maximum=_MAX_FACTOR, scale=None, positive=True)
    stored = result.quantize(_FACTOR_STEP, context=Context(prec=6, traps=[InvalidOperation]))
    if stored != result:
        raise location.error(field, "precision")
    return stored


def manual_metal_amount_from_value(value: object) -> Decimal:
    return _Location().decimal(value, "manual_amount", maximum=Decimal("999999999999.99"))


def _tonnage_from_json(values: dict, location: _Location) -> TonnagePosition:
    location.check_fields(values, _TONNAGE_FIELDS)
    title = location.text(values.get("title"), "title")
    product_type = location.text(values.get("product_type"), "product_type")
    class_name = location.text(values.get("class_name"), "class_name")
    alt_class_name = values.get("alt_class_name")
    if alt_class_name is not None:
        alt_class_name = location.text(alt_class_name, "alt_class_name")
        if alt_class_name == class_name:
            raise location.error("alt_class_name", "duplicate")
    mass_source = values.get("mass_source")
    if mass_source not in ("manual", "parts"):
        raise location.error("mass_source", "invalid")
    raw_marks = location.array(values.get("marks", []), "marks")
    raw_mass = values.get("mass_t")
    if mass_source == "parts":
        if raw_mass is not None:
            raise location.error("mass_t", "forbidden")
        if not raw_marks:
            raise location.error("marks", "required")
        marks = tuple(location.mark_name(mark) for mark in raw_marks)
        if len(set(marks)) != len(marks):
            raise location.error("marks", "duplicate")
        mass = None
    else:
        if raw_marks:
            raise location.error("marks", "forbidden")
        marks = ()
        mass = location.decimal(raw_mass, "mass_t", maximum=_MAX_MASS_T, scale=3, positive=True)
    return TonnagePosition(title, product_type, class_name, alt_class_name, mass, mass_source, marks)


def _operation_from_json(raw: object, location: _Location) -> OperationLine:
    values = location.object(raw, "lines")
    location.check_fields(values, _OPERATION_FIELDS)
    operation_id = values.get("operation_id")
    if not isinstance(operation_id, str):
        raise location.error("operation_id", "invalid_type")
    try:
        operation_id = UUID(operation_id)
    except ValueError:
        raise location.error("operation_id", "invalid") from None

    program_minutes = location.decimal(values.get("program_minutes"), "program_minutes", maximum=_MAX_MINUTES)
    program_origin = location.time_origin(values.get("program_origin"), "program_origin")
    default_minutes = values.get("default_minutes")
    if default_minutes is not None:
        default_minutes = location.decimal(default_minutes, "default_minutes", maximum=_MAX_MINUTES)
    loads = values.get("loads")
    if loads is not None:
        loads = location.positive_int(loads, "loads")
    setup_minutes = location.decimal(values.get("setup_minutes", 0), "setup_minutes", maximum=_MAX_MINUTES)
    setup_origin = values.get("setup_origin")
    if setup_origin is not None:
        setup_origin = location.time_origin(setup_origin, "setup_origin")
    elif setup_minutes > 0:
        raise location.error("setup_origin", "required")

    return OperationLine(
        operation_id, program_minutes, program_origin, default_minutes, loads, setup_minutes, setup_origin,
    )


def _operations_from_json(values: dict, location: _Location) -> OperationsPosition:
    location.check_fields(values, _OPERATIONS_FIELDS)
    title = location.text(values.get("title"), "title")
    quantity = location.positive_int(values.get("quantity"), "quantity")
    raw_lines = location.array(values.get("lines"), "lines", limit=_MAX_OPERATION_LINES)
    lines = tuple(
        _operation_from_json(line, _Location(position=location.position, line=index))
        for index, line in enumerate(raw_lines, 1)
    )
    fixture_amount = location.decimal(values.get("fixture_amount", 0), "fixture_amount", maximum=_MAX_AMOUNT)
    raw_quantities = location.array(
        values.get("compare_quantities", []), "compare_quantities", limit=_MAX_COMPARE_QUANTITIES,
    )
    compare_quantities = tuple(
        location.positive_int(quantity, "compare_quantities")
        for quantity in raw_quantities
    )
    if len(set(compare_quantities)) != len(compare_quantities):
        raise location.error("compare_quantities", "duplicate")
    material_mode = values.get("material_mode", "none")
    if material_mode not in ("none", "shop", "customer"):
        raise location.error("material_mode", "invalid")
    material_amount = location.decimal(values.get("material_amount", 0), "material_amount", maximum=_MAX_AMOUNT)
    if material_mode != "shop" and material_amount:
        raise location.error("material_amount", "forbidden")
    return OperationsPosition(title, quantity, lines, fixture_amount, compare_quantities, material_mode, material_amount)


def positions_from_json(raw: object) -> tuple[Position, ...]:
    positions: list[Position] = []
    for index, entry in enumerate(_Location().array(raw, "positions", limit=_MAX_POSITIONS), 1):
        location = _Location(position=index)
        values = location.object(entry, "positions")
        method = values.get("method")
        if method == "tonnage":
            positions.append(_tonnage_from_json(values, location))
        elif method == "operations":
            positions.append(_operations_from_json(values, location))
        else:
            raise location.error("method", "invalid")
    return tuple(positions)


def _operation_to_json(line: OperationLine, decimal_text: Callable[[Decimal], str]) -> dict:
    return {
        "operation_id": str(line.operation_id),
        "program_minutes": decimal_text(line.program_minutes),
        "program_origin": line.program_origin.value,
        "default_minutes": None if line.default_minutes is None else decimal_text(line.default_minutes),
        "loads": line.loads,
        "setup_minutes": decimal_text(line.setup_minutes),
        "setup_origin": None if line.setup_origin is None else line.setup_origin.value,
    }


def positions_to_json(
    positions: tuple[Position, ...], *, decimal_text: Callable[[Decimal], str] = str,
) -> list[dict]:
    result = []
    for position in positions:
        if isinstance(position, TonnagePosition):
            mass = position.mass_t if position.mass_source == "manual" else None
            result.append({
                "method": "tonnage",
                "title": position.title,
                "product_type": position.product_type,
                "class_name": position.class_name,
                "alt_class_name": position.alt_class_name,
                "mass_t": None if mass is None else decimal_text(mass),
                "mass_source": position.mass_source,
                "marks": list(position.marks),
            })
        else:
            result.append({
                "method": "operations",
                "title": position.title,
                "quantity": position.quantity,
                "lines": [_operation_to_json(line, decimal_text) for line in position.lines],
                "fixture_amount": decimal_text(position.fixture_amount),
                "compare_quantities": list(position.compare_quantities),
                "material_mode": position.material_mode,
                "material_amount": decimal_text(position.material_amount),
            })
    return result


def other_lines_from_json(raw: object) -> tuple[OtherLine, ...]:
    lines = []
    for index, entry in enumerate(_Location().array(raw, "other_lines", limit=_MAX_OTHER_LINES), 1):
        location = _Location(line=index)
        values = location.object(entry, "other_lines")
        location.check_fields(values, _OTHER_FIELDS)
        kind = values.get("kind")
        if kind not in _OTHER_KINDS:
            raise location.error("kind", "invalid")
        amount = location.decimal(values.get("amount"), "amount", maximum=_MAX_AMOUNT)
        note = values.get("note")
        if note is not None:
            note = location.text(note, "note", limit=1000, allow_empty=True)
        lines.append(OtherLine(CostKind(kind), amount, note))
    return tuple(lines)


def other_lines_to_json(
    lines: tuple[OtherLine, ...], *, decimal_text: Callable[[Decimal], str] = str,
) -> list[dict]:
    return [{"kind": line.kind.value, "amount": decimal_text(line.amount), "note": line.note} for line in lines]
