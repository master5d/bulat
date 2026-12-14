from dataclasses import FrozenInstanceError
from decimal import Decimal

import pytest

from bulat.imports.part_fields import PartFields, check_marks, check_part_fields


VALID_FIELDS = {
    "position": "2",
    "profile": " Труба 140x140x5 ",
    "standard": None,
    "steel": " С355 ",
    "length": "1 450",
    "quantity": 3,
    "weight": "254,49",
}


def test_valid_fields_are_typed_and_frozen():
    fields, errors = check_part_fields(**VALID_FIELDS)

    assert errors == []
    assert fields == PartFields(2, "Труба 140x140x5", "", "С355", 1450, 3, Decimal("254.49"))
    assert type(fields.position) is int
    assert type(fields.length_mm) is int
    assert type(fields.quantity) is int
    assert type(fields.weight_kg) is Decimal
    with pytest.raises(FrozenInstanceError):
        fields.quantity = 4


@pytest.mark.parametrize(
    ("field", "value", "code"),
    [
        ("position", "1.5", "bad_position"),
        ("profile", "  ", "profile_missing"),
        ("profile", "П" * 129, "profile_too_long"),
        ("standard", "Г" * 129, "standard_too_long"),
        ("steel", None, "steel_missing"),
        ("steel", "С" * 65, "steel_too_long"),
        ("length", "1.450,5", "bad_length"),
        ("length", 2_147_483_648, "length_too_large"),
        ("quantity", 0, "bad_quantity"),
        ("quantity", 2_147_483_648, "quantity_too_large"),
        ("weight", "-1", "bad_weight"),
        ("weight", "10000000.0001", "weight_too_large"),
        ("weight", "254.4901", "weight_too_precise"),
        ("weight", "1.450,5", "bad_weight"),
    ],
    ids=[
        "bad_position", "profile_missing", "profile_too_long", "standard_too_long",
        "steel_missing", "steel_too_long", "bad_length", "length_too_large", "bad_quantity",
        "quantity_too_large", "bad_weight", "weight_too_large", "weight_too_precise", "weight_thousands_dot_and_comma",
    ],
)
def test_field_error(field, value, code):
    assert check_part_fields(**{**VALID_FIELDS, field: value}) == (None, [code])


def test_reports_all_invalid_fields_in_column_order():
    assert check_part_fields(
        position=0, profile=None, standard="Г" * 129, steel=" ", length=0, quantity=0, weight=0,
    ) == (None, [
        "bad_position", "profile_missing", "standard_too_long", "steel_missing",
        "bad_length", "bad_quantity", "bad_weight",
    ])


@pytest.mark.parametrize(
    ("marks", "valid"),
    [
        ((), True),
        ((("Ф1", 1), ("Ф2", 2)), True),
        ((("Ф1", 1),), False),
        (((" ", 3),), False),
        ((("Ф\t1", 3),), False),
        ((("Ф1", 3), ("Ф2", 0)), False),
    ],
)
def test_marks(marks, valid):
    assert check_marks(marks, 3) is valid
