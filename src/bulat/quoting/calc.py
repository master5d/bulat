"""Расчёт предрасчёта по справочникам, действующим на дату заявки."""

from collections.abc import Iterator, Mapping
from dataclasses import dataclass
from decimal import MAX_EMAX, MIN_EMIN, ROUND_HALF_UP, Context, Decimal, localcontext
from uuid import UUID

from bulat.domain import MetalMode
from bulat.money import q2
from bulat.quoting.model import (
    InquiryInput,
    MetalInput,
    OperationLine,
    OperationMode,
    OperationsPosition,
    Origin,
    TonnagePosition,
    inquiry_error,
)


@dataclass(frozen=True)
class OperationRef:
    name: str
    mode: OperationMode
    hour_price: Decimal | None
    default_minutes: Decimal


@dataclass(frozen=True)
class References:
    tariffs: Mapping[tuple[str, str], Decimal]
    operations: Mapping[UUID, OperationRef]


@dataclass(frozen=True)
class ElementsMetalInput(MetalInput):
    missing_marks: tuple[str, ...] = ()


@dataclass(frozen=True)
class QuoteLine:
    label: str
    origin: Origin
    base_min: Decimal
    base_max: Decimal
    amount_min: Decimal
    amount_max: Decimal
    factored: bool
    missing: str | None
    marks: tuple[str, ...] = ()


@dataclass(frozen=True)
class Comparison:
    quantity: int
    batch: Decimal
    per_piece: Decimal
    approximate: bool


@dataclass(frozen=True)
class PositionQuote:
    index: int
    lines: tuple[QuoteLine, ...]
    total_min: Decimal
    total_max: Decimal
    comparisons: tuple[Comparison, ...]


@dataclass(frozen=True)
class Quote:
    positions: tuple[PositionQuote, ...]
    work: tuple[QuoteLine, ...]  # Работы по заявке в целом.
    metal: tuple[QuoteLine, ...]
    metal_total: Decimal
    other: tuple[QuoteLine, ...]
    work_base_min: Decimal
    work_base_max: Decimal
    work_min: Decimal
    work_max: Decimal
    total_min: Decimal
    total_max: Decimal
    provenance_min: Mapping[Origin, Decimal]
    provenance_max: Mapping[Origin, Decimal]
    complete: bool


_ZERO = Decimal("0.00")
_QUOTE_CONTEXT = Context(prec=60, Emax=MAX_EMAX, Emin=MIN_EMIN)


def product_precision(*factors: Decimal) -> int:
    """Число цифр для точного произведения, включая целую часть записи без экспоненты."""
    return sum(max(len(value.as_tuple().digits), value.adjusted() + 1) for value in factors)


def tariff_keys(position: TonnagePosition) -> Iterator[tuple[str, str]]:
    yield position.product_type, position.class_name
    if position.alt_class_name is not None:
        yield position.product_type, position.alt_class_name


def operation_refs(
    position: OperationsPosition, index: int, refs: References,
) -> Iterator[tuple[OperationLine, OperationRef]]:
    for line_index, line in enumerate(position.lines, 1):
        operation = refs.operations.get(line.operation_id)
        if operation is None:
            raise inquiry_error("operation_id", "unknown_operation", position=index, line=line_index)
        if operation.mode == OperationMode.PER_LOAD and line.loads is None:
            raise inquiry_error("loads", "loads_required", position=index, line=line_index)
        if operation.mode == OperationMode.PER_PIECE and line.loads is not None:
            raise inquiry_error("loads", "loads_forbidden", position=index, line=line_index)
        yield line, operation


def _work_line(
    label: str, origin: Origin, low: Decimal, high: Decimal, factor: Decimal, missing: str | None = None,
) -> QuoteLine:
    return QuoteLine(label, origin, low, high, q2(low * factor), q2(high * factor), True, missing)


def _fixed_line(
    label: str, origin: Origin, amount: Decimal, missing: str | None = None, *, marks: tuple[str, ...] = (),
) -> QuoteLine:
    base = q2(amount)
    return QuoteLine(label, origin, base, base, base, base, False, missing, marks)


def _tonnage_line(position: TonnagePosition, refs: References, factor: Decimal) -> QuoteLine:
    origin = Origin.REFERENCE if position.mass_source == "parts" else Origin.MANUAL
    mass = position.mass_t
    if mass is None:
        return _work_line("tonnage", origin, _ZERO, _ZERO, factor, "no_mass")
    bases = []
    for key in tariff_keys(position):
        tariff = refs.tariffs.get(key)
        if tariff is None:
            return _work_line("tonnage", origin, _ZERO, _ZERO, factor, "no_tariff")
        bases.append(q2(mass * tariff))
    return _work_line("tonnage", origin, min(bases), max(bases), factor)


def _time_line(
    label: str, origin: Origin, minutes: Decimal, rate: Decimal | None, factor: Decimal, *, divisor: int = 1,
) -> QuoteLine:
    if rate is None:
        return _work_line(label, origin, _ZERO, _ZERO, factor, "no_rate")
    base = q2(minutes * rate / (60 * divisor))
    return _work_line(label, origin, base, base, factor)


def _operation_lines(
    line: OperationLine, operation: OperationRef, quantity: int, original_quantity: int, factor: Decimal,
) -> Iterator[QuoteLine]:
    rate = operation.hour_price
    default_minutes = operation.default_minutes if line.default_minutes is None else line.default_minutes
    default_origin = Origin.REFERENCE if line.default_minutes is None else Origin.EXPERT
    program_minutes = line.program_minutes * quantity
    if line.loads is None:
        yield _time_line("program", line.program_origin, program_minutes, rate, factor)
        yield _time_line("per_piece_default", default_origin, default_minutes * quantity, rate, factor)
    else:
        yield _time_line("program", line.program_origin, program_minutes, rate, factor, divisor=original_quantity)
        loads = (line.loads * quantity + original_quantity - 1) // original_quantity
        yield _time_line("loads", default_origin, default_minutes * loads, rate, factor)
    if line.setup_minutes and line.setup_origin is not None:
        yield _time_line("setup", line.setup_origin, line.setup_minutes, rate, factor)


def _position_lines(
    entries: tuple[tuple[OperationLine, OperationRef], ...],
    quantity: int,
    position: OperationsPosition,
    factor: Decimal,
) -> Iterator[QuoteLine]:
    for line, operation in entries:
        yield from _operation_lines(line, operation, quantity, position.quantity, factor)
    if position.fixture_amount:
        yield _fixed_line("fixture", Origin.EXPERT, position.fixture_amount)


def _price_position(
    index: int, position: TonnagePosition | OperationsPosition, refs: References, factor: Decimal,
) -> PositionQuote:
    if isinstance(position, TonnagePosition):
        line = _tonnage_line(position, refs, factor)
        return PositionQuote(index, (line,), line.amount_min, line.amount_max, ())

    entries = tuple(operation_refs(position, index, refs))
    lines = tuple(_position_lines(entries, position.quantity, position, factor))
    total = sum((line.amount_min for line in lines), _ZERO)
    approximate = any(operation.mode == OperationMode.PER_LOAD for _, operation in entries)
    comparisons = []
    for quantity in position.compare_quantities:
        comparison_lines = _position_lines(entries, quantity, position, factor)
        batch = sum((line.amount_min for line in comparison_lines), _ZERO)
        comparisons.append(Comparison(quantity, batch, q2(batch / quantity), approximate))
    return PositionQuote(index, lines, total, total, tuple(comparisons))


def price_inquiry(inquiry: InquiryInput, refs: References) -> Quote:
    with localcontext(_QUOTE_CONTEXT) as context:
        metal = inquiry.metal
        if metal is not None and metal.has_elements and metal.purchase is not None:
            context.prec = max(context.prec, product_precision(metal.purchase, 1 + metal.markup) + 3)
        return _price_inquiry(inquiry, refs)


def _metal_lines(inquiry: InquiryInput) -> Iterator[QuoteLine]:
    metal = inquiry.metal
    if metal is not None and (metal.has_elements or metal.has_parts):
        missing = metal.missing
        amount = _ZERO
        if metal.mode == MetalMode.SHOP and missing is None:
            if metal.purchase is None:
                missing = "no_metal_price"
            else:
                amount = metal.purchase * (1 + metal.markup)
        if metal.has_elements:
            if metal.mode == MetalMode.SHOP:
                marks = metal.missing_marks if isinstance(metal, ElementsMetalInput) else ()
                yield _fixed_line("metal_elements", Origin.REFERENCE, amount, missing, marks=marks)
        else:
            yield _fixed_line("metal_parts", Origin.REFERENCE, amount, missing)
    elif metal is not None and metal.mode == MetalMode.SHOP and any(
        isinstance(position, TonnagePosition) for position in inquiry.positions
    ):
        if metal.manual_amount is None:
            yield _fixed_line("metal_manual", Origin.MANUAL, _ZERO, "no_manual_metal")
        else:
            yield _fixed_line("metal_manual", Origin.MANUAL, metal.manual_amount)
    for position in inquiry.positions:
        if isinstance(position, OperationsPosition) and position.material_mode == "shop":
            yield _fixed_line("metal_position", Origin.MANUAL, position.material_amount)


def _price_inquiry(inquiry: InquiryInput, refs: References) -> Quote:
    factor = inquiry.load_factor * inquiry.urgency_factor
    positions = tuple(
        _price_position(index, position, refs, factor)
        for index, position in enumerate(inquiry.positions, 1)
    )
    other = tuple(_fixed_line("other", Origin.MANUAL, line.amount) for line in inquiry.other_lines)
    inquiry_work = ()
    if inquiry.metal is not None and inquiry.metal.splices:
        splice_amount = q2(inquiry.metal.splices * inquiry.metal.splice_price)
        inquiry_work = (_work_line("splices", Origin.REFERENCE, splice_amount, splice_amount, factor),)
    work = tuple(line for position in positions for line in position.lines) + inquiry_work
    work_min = sum((line.amount_min for line in work), _ZERO)
    work_max = sum((line.amount_max for line in work), _ZERO)
    metal = tuple(_metal_lines(inquiry))
    metal_total = sum((line.amount_min for line in metal), _ZERO)
    other_total = sum((line.amount_min for line in other), _ZERO)
    provenance_min = dict.fromkeys(Origin, _ZERO)
    provenance_max = dict.fromkeys(Origin, _ZERO)
    for line in (*work, *metal, *other):
        provenance_min[line.origin] += line.amount_min
        provenance_max[line.origin] += line.amount_max
    return Quote(
        positions=positions,
        work=inquiry_work,
        metal=metal,
        metal_total=metal_total,
        other=other,
        work_base_min=sum((line.base_min for line in work), _ZERO),
        work_base_max=sum((line.base_max for line in work), _ZERO),
        work_min=work_min,
        work_max=work_max,
        total_min=work_min + metal_total + other_total,
        total_max=work_max + metal_total + other_total,
        provenance_min=provenance_min,
        provenance_max=provenance_max,
        complete=all(line.missing is None for line in (*work, *metal)),
    )


def _money(value: Decimal) -> str:
    return format(value, ".2f")


def _line_to_json(line: QuoteLine) -> dict:
    return {
        "label": line.label,
        "origin": line.origin.value,
        "base_min": _money(line.base_min),
        "base_max": _money(line.base_max),
        "amount_min": _money(line.amount_min),
        "amount_max": _money(line.amount_max),
        "factored": line.factored,
        "missing": line.missing,
        **({"marks": list(line.marks)} if line.label == "metal_elements" and line.missing == "no_metal_price" else {}),
    }


def _position_to_json(position: PositionQuote) -> dict:
    return {
        "index": position.index,
        "lines": [_line_to_json(line) for line in position.lines],
        "total_min": _money(position.total_min),
        "total_max": _money(position.total_max),
        "comparisons": [
            {
                "quantity": comparison.quantity,
                "batch": _money(comparison.batch),
                "per_piece": _money(comparison.per_piece),
                "approximate": comparison.approximate,
            }
            for comparison in position.comparisons
        ],
    }


def quote_to_json(quote: Quote) -> dict:
    with localcontext(_QUOTE_CONTEXT, rounding=ROUND_HALF_UP):
        return {
            "positions": [_position_to_json(position) for position in quote.positions],
            "work": [_line_to_json(line) for line in quote.work],
            "metal": [_line_to_json(line) for line in quote.metal],
            "metal_total": _money(quote.metal_total),
            "other": [_line_to_json(line) for line in quote.other],
            "work_base_min": _money(quote.work_base_min),
            "work_base_max": _money(quote.work_base_max),
            "work_min": _money(quote.work_min),
            "work_max": _money(quote.work_max),
            "total_min": _money(quote.total_min),
            "total_max": _money(quote.total_max),
            "provenance_min": {origin.value: _money(value) for origin, value in quote.provenance_min.items()},
            "provenance_max": {origin.value: _money(value) for origin, value in quote.provenance_max.items()},
            "complete": quote.complete,
        }
