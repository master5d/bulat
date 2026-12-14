import json
from decimal import Decimal, localcontext
from uuid import UUID

import pytest

from bulat.domain import CostKind
from bulat.errors import InquiryInvalid
from bulat.quoting import MetalInput, MetalMode
from bulat.quoting.model import (
    InquiryHeader,
    OperationLine,
    OperationsPosition,
    Origin,
    OtherLine,
    TonnagePosition,
    factor_from_value,
    header_from_values,
    other_lines_from_json,
    other_lines_to_json,
    positions_from_json,
    positions_to_json,
)


def test_header_trims_names_and_preserves_multiline_note():
    note = "  Демонстрационная\nзаявка\t  "
    assert header_from_values(" D" + "0" * 31 + " ", " " + "К" * 255, "О" * 255, note) == (
        InquiryHeader("D" + "0" * 31, "К" * 255, "О" * 255, note)
    )
    assert header_from_values("D-1", "Демо", "Опора", None).note is None


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("number", "Д" * 33, "too_long"),
    ("client_name", "К" * 256, "too_long"),
    ("title", "О" * 256, "too_long"),
    ("number", "", "empty"),
    ("client_name", "   ", "empty"),
    ("title", "Опора\n", "control_character"),
    ("note", "Демо\x00", "control_character"),
    ("title", "Опора\ud800", "invalid_text"),
    ("client_name", 5, "invalid_type"),
    ("note", [], "invalid_type"),
])
def test_invalid_header_names_field_and_reason(field, value, reason):
    values = {"number": "D-1", "client_name": "Демо", "title": "Опора", "note": None}
    with pytest.raises(InquiryInvalid) as error:
        header_from_values(**{**values, field: value})
    assert error.value.detail == {"position": None, "line": None, "field": field, "reason": reason}


@pytest.mark.parametrize(("value", "expected"), [
    ("0.000100", "0.0001"),
    (Decimal("99.999900"), "99.9999"),
    (1, "1.0000"),
])
def test_factor_normalizes_exact_values(value, expected):
    with localcontext() as context:
        context.prec = 2
        assert str(factor_from_value(value, "load_factor")) == expected


@pytest.mark.parametrize("field", ["load_factor", "urgency_factor"])
@pytest.mark.parametrize(("value", "reason"), [
    (0, "out_of_range"),
    ("-1", "out_of_range"),
    ("100", "too_large"),
    ("100.0001", "too_large"),
    ("0.00001", "precision"),
    ("1.00001", "precision"),
    ("NaN", "invalid"),
    (Decimal("Infinity"), "invalid"),
    ("bad", "invalid"),
    (True, "invalid_type"),
    (None, "invalid_type"),
    (1.25, "decimal_as_string_required"),
])
def test_invalid_factor_names_field_and_reason(field, value, reason):
    with pytest.raises(InquiryInvalid) as error:
        factor_from_value(value, field)
    assert error.value.detail == {
        "position": None, "line": None, "field": field, "reason": reason,
    }


OPERATION_ID = UUID("e235c1b3-1038-4e2f-98df-414a52cdb45e")
TONNAGE = {
    "method": "tonnage",
    "title": "Frame",
    "product_type": "Weldment",
    "class_name": "Standard",
    "alt_class_name": "Complex",
    "mass_t": "2.345",
    "mass_source": "manual",
}
LINE = {
    "operation_id": str(OPERATION_ID),
    "program_minutes": "12.5",
    "program_origin": "program",
    "default_minutes": "0.75",
    "loads": 3,
    "setup_minutes": "1.25",
    "setup_origin": "expert",
}
OPERATIONS = {
    "method": "operations",
    "title": "Brackets",
    "quantity": 8,
    "lines": [LINE],
    "fixture_amount": "32.40",
    "compare_quantities": [4, 16],
}
OTHER = {"kind": "logistics", "amount": "19.99", "note": "Sample delivery"}


def test_roundtrip():
    positions = (
        TonnagePosition("Frame", "Weldment", "Standard", "Complex", Decimal("2.345"), "manual"),
        OperationsPosition(
            "Brackets",
            8,
            (OperationLine(
                OPERATION_ID, Decimal("12.5"), Origin.PROGRAM, Decimal("0.75"),
                3, Decimal("1.25"), Origin.EXPERT,
            ),),
            Decimal("32.40"),
            (4, 16),
        ),
    )
    other_lines = (
        OtherLine(CostKind.LOGISTICS, Decimal("19.99"), "Sample delivery"),
        OtherLine(CostKind.PURCHASED, Decimal("0"), None),
        OtherLine(CostKind.SUBCONTRACT, Decimal("1.50"), None),
    )
    assert positions_from_json([TONNAGE, OPERATIONS]) == positions
    assert other_lines_from_json([OTHER, {"kind": "purchased", "amount": 0},
                                  {"kind": "subcontract", "amount": Decimal("1.50")}]) == other_lines

    encoded_positions = positions_to_json(positions)
    encoded_others = other_lines_to_json(other_lines)
    assert encoded_positions[0] == {**TONNAGE, "marks": []}
    assert encoded_positions[1] == {**OPERATIONS, "material_mode": "none", "material_amount": "0"}
    assert type(encoded_positions[1]["lines"][0]["program_origin"]) is str
    assert encoded_others[0] == OTHER
    assert type(encoded_others[0]["kind"]) is str
    assert positions_from_json(encoded_positions) == positions
    assert other_lines_from_json(encoded_others) == other_lines


def test_json_roundtrip_through_text():
    positions = positions_from_json([TONNAGE, OPERATIONS])
    decoded_positions = json.loads(json.dumps(positions_to_json(positions)))
    assert decoded_positions == [
        {**TONNAGE, "marks": []},
        {**OPERATIONS, "material_mode": "none", "material_amount": "0"},
    ]
    assert positions_from_json(decoded_positions) == positions

    other_lines = other_lines_from_json([OTHER])
    decoded_other_lines = json.loads(json.dumps(other_lines_to_json(other_lines)))
    assert decoded_other_lines == [OTHER]
    assert other_lines_from_json(decoded_other_lines) == other_lines


def _parse_with_override(entry, field, value):
    parsers_and_inputs = {
        "tonnage": (positions_from_json, [{**TONNAGE, field: value}]),
        "operations": (positions_from_json, [{**OPERATIONS, field: value}]),
        "operation": (positions_from_json, [{**OPERATIONS, "lines": [{**LINE, field: value}]}]),
        "other": (other_lines_from_json, [{**OTHER, field: value}]),
    }
    parse, raw = parsers_and_inputs[entry]
    return parse(raw)


@pytest.fixture(params=[
    ("tonnage", "title", 255, 1, None),
    ("tonnage", "product_type", 255, 1, None),
    ("tonnage", "class_name", 255, 1, None),
    ("tonnage", "alt_class_name", 255, 1, None),
    ("other", "note", 1000, None, 1),
], ids=lambda case: case[1])
def text_field_case(request):
    return request.param


@pytest.mark.parametrize("character", ["\x00", "\x1b", "\x85"])
def test_rejects_control_characters(text_field_case, character):
    entry, field, _, position, line = text_field_case
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, f"Test{character}value")
    assert error.value.detail == {
        "position": position, "line": line, "field": field, "reason": "control_character",
    }


def test_rejects_lone_surrogate(text_field_case):
    entry, field, _, position, line = text_field_case
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, "Test\ud800value")
    assert error.value.detail == {
        "position": position, "line": line, "field": field, "reason": "invalid_text",
    }


def test_note_allows_line_breaks():
    note = "Доставка\nУпаковка\r\n\tПоддоны"
    raw = [{**OTHER, "note": note}]
    lines = other_lines_from_json(raw)
    assert lines[0].note == note
    assert other_lines_to_json(lines) == raw
    assert other_lines_from_json(other_lines_to_json(lines)) == lines


@pytest.mark.parametrize("field", ["title", "product_type", "class_name", "alt_class_name"])
def test_position_text_rejects_line_breaks(field):
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json([{**TONNAGE, field: "Frame\nSupport"}])
    assert error.value.detail == {
        "position": 1, "line": None, "field": field, "reason": "control_character",
    }


def test_rejects_too_long_text(text_field_case):
    entry, field, limit, position, line = text_field_case
    text = "Я" * limit
    parsed, = _parse_with_override(entry, field, text)
    assert getattr(parsed, field) == text
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, text + "Я")
    assert error.value.detail == {
        "position": position, "line": line, "field": field, "reason": "too_long",
    }


@pytest.fixture(params=[
    ("tonnage", "mass_t", "100000.000", "100000.001", 1, None),
    ("operation", "program_minutes", "100000.00", "100000.01", 1, 1),
    ("operation", "default_minutes", "100000.00", "100000.01", 1, 1),
    ("operation", "setup_minutes", "100000.00", "100000.01", 1, 1),
    ("operations", "quantity", 100000, 100001, 1, None),
    ("operations", "compare_quantities", [4, 100000], [4, 100001], 1, None),
    ("operation", "loads", 100000, 100001, 1, 1),
    ("operations", "fixture_amount", "999999999.99", "1000000000.00", 1, None),
    ("other", "amount", "999999999.99", "1000000000.00", None, 1),
], ids=lambda case: case[1])
def upper_bound_case(request):
    return request.param


def test_rejects_too_large(upper_bound_case):
    entry, field, _, too_large, position, line = upper_bound_case
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, too_large)
    assert error.value.detail == {
        "position": position, "line": line, "field": field, "reason": "too_large",
    }


def test_accepts_upper_bounds(upper_bound_case):
    entry, field, limit, _, _, _ = upper_bound_case
    parsed, = _parse_with_override(entry, field, limit)
    if entry == "operation":
        parsed = parsed.lines[0]
    if isinstance(limit, str):
        limit = Decimal(limit)
    elif isinstance(limit, list):
        limit = tuple(limit)
    assert getattr(parsed, field) == limit


def test_rejects_huge_exponent():
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override("operations", "fixture_amount", "1e60")
    assert error.value.detail == {
        "position": 1, "line": None, "field": "fixture_amount", "reason": "too_large",
    }


@pytest.mark.parametrize(
    ("entry", "field", "value"),
    [
        ("tonnage", "mass_t", 0),
        ("tonnage", "mass_t", "-0.001"),
        ("tonnage", "mass_t", "0.0001"),
        ("tonnage", "mass_t", True),
        ("tonnage", "mass_t", "Infinity"),
        ("tonnage", "mass_t", "NaN"),
        ("tonnage", "mass_source", "reference"),
        ("tonnage", "alt_class_name", "Standard"),
        ("tonnage", "title", ""),
        ("tonnage", "title", " "),
        ("tonnage", "product_type", None),
        ("tonnage", "class_name", ""),
        ("tonnage", "method", "unknown"),
        ("tonnage", "extra", 1),
        ("operations", "quantity", 0),
        ("operations", "quantity", 1.5),
        ("operations", "quantity", "8"),
        ("operations", "quantity", True),
        ("operations", "fixture_amount", -1),
        ("operations", "fixture_amount", "0.001"),
        ("operations", "compare_quantities", [0, 1]),
        ("operations", "compare_quantities", [4, 4]),
        ("operations", "compare_quantities", ["4"]),
        ("operations", "compare_quantities", [4.0]),
        ("operations", "compare_quantities", [True]),
        ("operations", "compare_quantities", "4"),
        ("operation", "program_minutes", -1),
        ("operation", "program_minutes", "0.001"),
        ("operation", "program_origin", "reference"),
        ("operation", "default_minutes", "-0.01"),
        ("operation", "default_minutes", "0.001"),
        ("operation", "setup_origin", None),
        ("operation", "setup_origin", "manual"),
        ("operation", "setup_minutes", "-0.01"),
        ("operation", "setup_minutes", "0.001"),
        ("operation", "loads", 0),
        ("operation", "loads", "3"),
        ("operation", "loads", 3.0),
        ("operation", "loads", False),
        ("operation", "operation_id", "invalid"),
        ("operation", "extra", 1),
        ("other", "amount", -1),
        ("other", "amount", "0.001"),
        ("other", "amount", True),
        ("other", "kind", "materials"),
        ("other", "extra", 1),
    ],
)
def test_rejects(entry, field, value):
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, value)
    assert error.value.code == "inquiry_invalid"
    assert error.value.detail["field"] == field


@pytest.mark.parametrize(
    ("entry", "field"),
    [
        ("tonnage", "mass_t"),
        ("operation", "program_minutes"),
        ("operation", "default_minutes"),
        ("operation", "setup_minutes"),
        ("operations", "fixture_amount"),
        ("other", "amount"),
    ],
)
def test_rejects_float(entry, field):
    with pytest.raises(InquiryInvalid) as error:
        _parse_with_override(entry, field, 1.5)
    assert error.value.detail["field"] == field
    assert error.value.detail["reason"] == "decimal_as_string_required"


def test_error_names_position_and_line():
    raw = [TONNAGE, TONNAGE, {**OPERATIONS, "lines": [LINE, {**LINE, "loads": 0}]}]
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json(raw)
    assert error.value.detail == {
        "position": 3, "line": 2, "field": "loads", "reason": "out_of_range",
    }
    with pytest.raises(InquiryInvalid) as error:
        other_lines_from_json([OTHER, {**OTHER, "kind": "materials"}])
    assert error.value.detail == {
        "position": None, "line": 2, "field": "kind", "reason": "invalid",
    }


@pytest.mark.parametrize(
    ("raw", "position", "field"),
    [([TONNAGE] * 201, None, "positions"),
     ([{**OPERATIONS, "lines": [LINE] * 201}], 1, "lines")],
)
def test_limits(raw, position, field):
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json(raw)
    assert error.value.detail == {
        "position": position, "line": None, "field": field, "reason": "too_many",
    }
    assert positions_from_json([TONNAGE] * 200) == (positions_from_json([TONNAGE])[0],) * 200
    assert len(positions_from_json([{**OPERATIONS, "lines": [LINE] * 200}])[0].lines) == 200


def test_compare_quantity_limit():
    quantities = list(range(1, 11))
    raw = [TONNAGE, {**OPERATIONS, "compare_quantities": quantities}]
    assert positions_from_json(raw)[1].compare_quantities == tuple(quantities)
    raw[1]["compare_quantities"].append(11)
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json(raw)
    assert error.value.detail == {
        "position": 2, "line": None, "field": "compare_quantities", "reason": "too_many",
    }


def test_other_lines_limit():
    assert len(other_lines_from_json([OTHER] * 200)) == 200
    with pytest.raises(InquiryInvalid) as error:
        other_lines_from_json([OTHER] * 201)
    assert error.value.detail == {
        "position": None, "line": None, "field": "other_lines", "reason": "too_many",
    }


def test_position_names_are_stripped():
    fields = ("title", "product_type", "class_name", "alt_class_name")
    padded = {**TONNAGE, **{field: f"  {TONNAGE[field]}  " for field in fields}}
    assert positions_from_json([padded, {**OPERATIONS, "title": "  Brackets  "}]) == positions_from_json(
        [TONNAGE, OPERATIONS],
    )


def test_position_classes_must_differ_after_stripping():
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json([{**TONNAGE, "class_name": "  Standard", "alt_class_name": "Standard  "}])
    assert error.value.detail == {
        "position": 1, "line": None, "field": "alt_class_name", "reason": "duplicate",
    }


def test_defaults_and_empty_draft():
    operation = {"operation_id": str(OPERATION_ID), "program_minutes": 0, "program_origin": "expert"}
    tonnage = {key: value for key, value in TONNAGE.items() if key != "alt_class_name"}
    positions = positions_from_json([tonnage, {
        "method": "operations", "title": "Brackets", "quantity": 1, "lines": [operation],
    }])
    assert positions[0].alt_class_name is None
    assert positions[1] == OperationsPosition(
        "Brackets", 1, (OperationLine(OPERATION_ID, Decimal(0), Origin.EXPERT, None, None, Decimal(0), None),),
        Decimal(0), (),
    )
    assert positions_from_json([]) == other_lines_from_json([]) == ()


def test_decimal_precision_beyond_context():
    amount = "123456789.12"
    with localcontext() as context:
        context.prec = 6
        lines = other_lines_from_json([{**OTHER, "amount": amount}])
        assert lines[0].amount == Decimal(amount)
        assert other_lines_to_json(lines)[0]["amount"] == amount


@pytest.mark.parametrize("omit_mass", [False, True])
def test_parts_mass_roundtrip(omit_mass):
    raw = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": [" К1 ", "К2"]}
    if omit_mass:
        del raw["mass_t"]
    position, = positions_from_json([raw])
    assert position.mass_t is None
    assert position.marks == ("К1", "К2")
    encoded = positions_to_json((position,))
    assert encoded == [{**raw, "mass_t": None, "marks": ["К1", "К2"]}]
    assert positions_from_json(encoded) == (position,)


@pytest.mark.parametrize("values, field, reason", [
    ({"mass_source": "parts", "mass_t": None}, "marks", "required"),
    ({"mass_source": "parts", "mass_t": None, "marks": ["К1", " К1 "]}, "marks", "duplicate"),
    ({"mass_source": "parts", "marks": ["К1"]}, "mass_t", "forbidden"),
    ({"marks": ["К1"]}, "marks", "forbidden"),
])
def test_rejects_invalid_mass_source_inputs(values, field, reason):
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json([{**TONNAGE, **values}])
    assert error.value.detail == {"position": 1, "line": None, "field": field, "reason": reason}


@pytest.mark.parametrize("mark, reason", [
    pytest.param("", "empty", id="empty"),
    pytest.param("  ", "empty", id="whitespace"),
    pytest.param("К" * 255, None, id="at-limit"),
    pytest.param(" К" + "К" * 254 + " ", None, id="trimmed-at-limit"),
    pytest.param("К" * 256, "too_long", id="over-limit"),
    pytest.param("К\t1", "control_chars", id="control"),
    pytest.param("\tК1", "control_chars", id="leading-control"),
    pytest.param("К\ud800", "not_utf8", id="non-utf8"),
])
def test_mark_name_rule_matches_parts_position(mark, reason):
    from bulat.quoting.model import mark_name_reason

    raw = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": [mark]}
    if reason is None:
        position, = positions_from_json([raw])
        assert position.marks == (mark.strip(),)
    else:
        with pytest.raises(InquiryInvalid) as error:
            positions_from_json([raw])
        assert error.value.detail == {"position": 1, "line": None, "field": "marks", "reason": reason}
    assert mark_name_reason(mark) == reason


def test_mark_name_rule_is_exported():
    from bulat.quoting import MAX_MARK_NAME_LENGTH, mark_name_reason
    from bulat.quoting import model

    assert MAX_MARK_NAME_LENGTH == model.MAX_MARK_NAME_LENGTH == 255
    assert mark_name_reason is model.mark_name_reason


def test_rejects_non_string_mark():
    raw = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": [42]}
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json([raw])
    assert error.value.detail == {"position": 1, "line": None, "field": "marks", "reason": "invalid_type"}


def test_operations_material_roundtrip():
    raw = {**OPERATIONS, "material_mode": "shop", "material_amount": "999999999.99"}
    position, = positions_from_json([raw])
    assert position.material_mode == "shop"
    assert position.material_amount == Decimal("999999999.99")
    assert positions_to_json((position,)) == [raw]


@pytest.mark.parametrize("mode, amount, field, reason", [
    ("none", "2500.00", "material_amount", "forbidden"),
    ("customer", "2500.00", "material_amount", "forbidden"),
    ("shop", "-0.01", "material_amount", "out_of_range"),
    ("shop", "1000000000.00", "material_amount", "too_large"),
    ("shop", 1.5, "material_amount", "decimal_as_string_required"),
    ("shop", "0.001", "material_amount", "precision"),
    ("shop", "NaN", "material_amount", "invalid"),
    ("invalid", "0", "material_mode", "invalid"),
])
def test_rejects_invalid_operations_material(mode, amount, field, reason):
    with pytest.raises(InquiryInvalid) as error:
        positions_from_json([{**OPERATIONS, "material_mode": mode, "material_amount": amount}])
    assert error.value.detail == {"position": 1, "line": None, "field": field, "reason": reason}


@pytest.mark.parametrize("markup, reason", [
    (Decimal("-0.0001"), "out_of_range"),
    (Decimal("100"), "too_large"),
    (Decimal("0.15001"), "precision"),
    (Decimal("0.15000"), "precision"),
    (Decimal("NaN"), "invalid"),
    (0.05, "decimal_as_string_required"),
])
def test_rejects_invalid_metal_markup(markup, reason):
    with pytest.raises(InquiryInvalid) as error:
        MetalInput(MetalMode.SHOP, "no_splice", markup, None, 0, Decimal(0), None, None)
    assert error.value.detail == {
        "position": None, "line": None, "field": "markup", "reason": reason,
    }


@pytest.mark.parametrize("markup", [Decimal(0), Decimal("99.9999")])
def test_accepts_metal_markup_bounds(markup):
    metal = MetalInput(MetalMode.SHOP, "no_splice", markup, None, 0, Decimal(0), None, None)
    assert metal.markup == markup


@pytest.mark.parametrize("amount, reason", [
    (Decimal("-0.01"), "out_of_range"),
    (Decimal("1.000"), "precision"),
    (Decimal("1000000000000.00"), "too_large"),
    (Decimal("NaN"), "invalid"),
])
def test_rejects_invalid_manual_metal_amount(amount, reason):
    with pytest.raises(InquiryInvalid) as error:
        MetalInput(MetalMode.SHOP, "no_splice", Decimal(0), None, 0, Decimal(0), None, None,
                   has_parts=False, manual_amount=amount)
    assert error.value.detail == {"position": None, "line": None, "field": "manual_amount", "reason": reason}


@pytest.mark.parametrize("amount", [None, Decimal(0), Decimal("999999999999.99")])
def test_accepts_manual_metal_amount_bounds(amount):
    metal = MetalInput(MetalMode.SHOP, "no_splice", Decimal(0), None, 0, Decimal(0), None, None,
                       has_parts=False, manual_amount=amount)
    assert metal.manual_amount == amount
