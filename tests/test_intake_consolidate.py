from copy import deepcopy
from decimal import Decimal
from pathlib import Path

import pytest

from bulat.imports.parts_table import parse_parts_table
from bulat.intake.consolidate import consolidate
from bulat.intake.flags import Flag, intake_flags
from bulat.intake.pdf_tables import PdfRead, RawTable, read_pdf
from bulat.intake.recognize import build_intake

FIXTURES = Path(__file__).parent / "data" / "intake"


def _read(name):
    return build_intake(read_pdf((FIXTURES / name).read_bytes()))


def test_matches_independent_xlsx_and_names_every_source_row():
    data = _read("two-marks.pdf")
    data["tables"][0]["mark_count"] = 2
    data["tables"][1]["mark_count"] = 3
    original = deepcopy(data)

    parts, result = consolidate(data)

    fixture = FIXTURES / "two-marks.xlsx"
    assert parts == parse_parts_table(fixture.read_bytes(), fixture.name)
    assert result == [
        {"position": 1, "rows": ["t1r1"], "pages": [1]},
        {"position": 2, "rows": ["t1r2", "t2r2"], "pages": [1, 2]},
        {"position": 3, "rows": ["t2r1"], "pages": [2]},
    ]
    assert data == original


def test_blocking_flag_prevents_consolidation():
    with pytest.raises(ValueError):
        consolidate(_read("two-marks.pdf"))


def test_does_not_consolidate_two_unmarked_specifications():
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(_read("two-unmarked.pdf"))


def test_unrecognized_grid_after_own_specification_blocks_consolidation_until_excluded():
    data = _read("continuation-after-own.pdf")
    first, second, unknown = data["tables"]
    first["mark_count"], second["mark_count"] = 2, 3
    assert intake_flags(data) == [
        Flag("double_count", True, unknown["id"], None, 2),
        Flag("table_unknown", False, unknown["id"], None, 2),
    ]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)

    unknown["excluded"] = True
    parts, result = consolidate(data)
    fixture = FIXTURES / "two-marks.xlsx"
    assert parts == parse_parts_table(fixture.read_bytes(), fixture.name)
    assert result == [
        {"position": 1, "rows": ["t1r1"], "pages": [1]},
        {"position": 2, "rows": ["t1r2", "t2r2"], "pages": [1, 2]},
        {"position": 3, "rows": ["t2r1"], "pages": [2]},
    ]


def test_invalid_total_prevents_consolidation_with_unit_weight():
    data = _read("two-marks.pdf")
    for table in data["tables"]:
        table["mark_count"] = 1
    data["tables"][0]["rows"][0]["fields"].update(weight="254.49", total="1.450,5")
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)


def test_quantity_limit_checks_multiplier_only_after_mark_count_is_set():
    data = _read("total-only.pdf")
    table, = data["tables"]
    table["rows"][0]["fields"].update(quantity="2000000000", weight="1", total="")
    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("mark_count_missing", True, "t1", None, 1),
    ]

    table["mark_count"] = 2
    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("quantity_too_large", True, "t1", "t1r1", 1),
    ]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)


@pytest.mark.parametrize("within_mark", [True, False])
def test_quantity_limit_flags_each_contributor_after_summing(within_mark):
    data = _read("two-marks.pdf")
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    row = first["rows"][1]
    if within_mark:
        second["rows"][1]["excluded"] = True
        other = deepcopy(row)
        other["id"] = "t1r3"
        other["fields"]["position"] = "3"
        first["rows"].append(other)
        table_id = "t1"
    else:
        other = second["rows"][1]
        table_id = "t2"
    row["fields"]["quantity"] = "2000000000"
    other["fields"]["quantity"] = "147483648"

    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("quantity_too_large", True, "t1", "t1r2", 1),
        Flag("quantity_too_large", True, table_id, other["id"], 1 if within_mark else 2),
    ]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)

    other["fields"]["quantity"] = "147483647"
    parts, _ = consolidate(data)
    assert parts[1].quantity == 2_147_483_647


def test_result_uses_source_pages_for_continued_rows():
    data = _read("continuation.pdf")
    data["tables"][0]["mark_count"] = 1
    _, result = consolidate(data)
    assert result == [
        {"position": 1, "rows": ["t1r1"], "pages": [1]},
        {"position": 2, "rows": ["t1r2"], "pages": [1]},
        {"position": 3, "rows": ["t1r3"], "pages": [2]},
        {"position": 4, "rows": ["t1r4"], "pages": [2]},
    ]


def test_aligned_grids_use_the_continued_rows_source_pages():
    header = ("Поз.", "Профиль", "Сталь", "Длина", "Кол-во", "Масса ед.")
    col_x = (50, 75, 175, 225, 275, 325)
    first = ("1", "Уголок 75х6", "С255", "1450", "4", "9.99")
    second = ("2", *first[1:])
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Марка Ф1", (header, first), col_x=col_x),
        RawTable(2, "", (second,), col_x=col_x),
    )))
    table, = data["tables"]
    table["mark_count"] = 1
    parts, result = consolidate(data)

    assert parts[0].quantity == 8
    assert result == [{"position": 1, "rows": ["t1r1", "t1r2"], "pages": [1, 2]}]
    table["rows"][1]["fields"]["length"] = ""
    assert intake_flags(data) == [Flag("bad_length", True, "t1", "t1r2", 2)]


def test_derived_mass_rounds_and_repeated_part_accumulates_same_mark():
    data = _read("total-only.pdf")
    table, = data["tables"]
    table["mark_count"] = 2
    row = table["rows"][0]
    row["fields"].update(total="2.469", quantity="2")
    duplicate = deepcopy(row)
    duplicate["id"] = "t1r3"
    table["rows"].append(duplicate)

    parts, result = consolidate(data)

    assert parts[0].weight_kg == Decimal("1.235")
    assert parts[0].quantity == 8
    assert parts[0].marks == (("Ф1", 8),)
    assert result[0] == {"position": 1, "rows": ["t1r1", "t1r3"], "pages": [1, 1]}


def test_excludes_rows_and_tables_and_accepts_unmarked_summary():
    data = _read("general-and-marks.pdf")
    general, marked = data["tables"]
    marked["excluded"] = True
    general["rows"][0]["excluded"] = True
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)

    general["no_mark"] = True
    parts, result = consolidate(data)

    part, = parts
    assert (part.position, part.quantity, part.marks) == (1, 4, ())
    assert result == [{"position": 1, "rows": ["t1r2"], "pages": [1]}]


def test_confirmed_unmarked_summary_cannot_be_consolidated_with_a_marked_spec():
    data = _read("general-and-marks.pdf")
    general, marked = data["tables"]
    general["no_mark"] = True
    marked["mark_count"] = 2

    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate(data)


def test_unknown_tables_do_not_contribute_parts():
    data = _read("unknown-headers.pdf")
    data["tables"][0]["mark_count"] = 1
    assert consolidate(data) == ([], [])


def _twin_steel_data(first_vision):
    data = _read("two-marks.pdf")
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    text_row, other = first["rows"][0], second["rows"][0]
    other["fields"] = deepcopy(text_row["fields"])
    cyrillic, latin = "С255", "C255"
    if first_vision:
        text_row["fields"]["steel"], other["fields"]["steel"] = latin, cyrillic
        vision = text_row
    else:
        text_row["fields"]["steel"], other["fields"]["steel"] = cyrillic, latin
        vision = other
    vision["origin"] = "vision"
    vision["confirmed"] = True
    return data


@pytest.mark.parametrize("first_vision", [False, True])
def test_vision_latin_steel_merges_with_text_row(first_vision):
    data = _twin_steel_data(first_vision)
    original = deepcopy(data)
    parts, result = consolidate(data)
    group = next(item for item in result if item["rows"] == ["t1r1", "t2r1"])
    part = parts[group["position"] - 1]
    assert part.steel == "С255"
    assert part.quantity == 2 * int(original["tables"][0]["rows"][0]["fields"]["quantity"])
    assert data == original


def test_lookalike_flag_does_not_block_consolidation():
    data = _read("two-marks.pdf")
    for table in data["tables"]:
        table["mark_count"] = 1
    data["tables"][0]["rows"][0]["fields"]["standard"] = "ГOCT 8509"
    assert any(flag.code == "lookalike_letters" for flag in intake_flags(data))
    consolidate(data)


def test_plain_latin_is_not_merged():
    data = _read("two-marks.pdf")
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    other = second["rows"][0]
    other["fields"] = deepcopy(first["rows"][0]["fields"])
    first["rows"][0]["fields"]["steel"] = "S235JR"
    other["fields"]["steel"] = "S235JR"
    _, result = consolidate(data)
    assert any(item["rows"] == ["t1r1", "t2r1"] for item in result)
    other["fields"]["steel"] = "S355JR"
    _, result = consolidate(data)
    assert not any("t1r1" in item["rows"] and "t2r1" in item["rows"] for item in result)


def _same_part_rows(variants):
    """Строки t1r1, t1r2, t2r1 — одна деталь; variants задаёт значения полей по строкам."""
    data = _read("two-marks.pdf")
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    base = deepcopy(first["rows"][0]["fields"])
    rows = [first["rows"][0], first["rows"][1], second["rows"][0]]
    for row, changes in zip(rows, variants):
        row["fields"] = {**base, **changes}
    return data, int(base["quantity"])


def _lookalike_flags(data):
    return [flag for flag in intake_flags(data) if flag.code == "lookalike_letters" and flag.row]


def _merged_quantity(data):
    parts, result = consolidate(data)
    group = next(item for item in result if item["rows"] == ["t1r1", "t1r2", "t2r1"])
    return parts[group["position"] - 1]


def test_profile_x_variants_merge_into_one_part_with_soft_flag():
    variants = [{"profile": f"-10{x}200"} for x in ("x", "×", "х")]
    data, quantity = _same_part_rows(variants)
    flags = _lookalike_flags(data)
    assert {flag.row for flag in flags} == {"t1r1", "t1r2", "t2r1"}
    assert not any(flag.blocking for flag in flags)
    part = _merged_quantity(data)
    assert part.quantity == 3 * quantity
    assert part.profile == "-10x200"


def test_case_twin_steel_merges_and_is_flagged():
    data, quantity = _same_part_rows([{"steel": "Ст3"}, {"steel": "Ст3"}, {"steel": "СТ3"}])
    assert {flag.row for flag in _lookalike_flags(data)} == {"t1r1", "t1r2", "t2r1"}
    assert _merged_quantity(data).quantity == 3 * quantity


def test_space_twin_standard_merges_into_one_part():
    data, quantity = _same_part_rows([{"standard": "AISI 304"}, {"standard": "AISI 304"}, {"standard": "AISI  304"}])
    assert {flag.row for flag in _lookalike_flags(data)} == {"t1r1", "t1r2", "t2r1"}
    assert _merged_quantity(data).quantity == 3 * quantity


def _split_parts_data(first_vision, field, text_value, vision_value):
    """Две разные детали (длина 300 и 2400): у одной поле из текста, у другой из скана."""
    data = _read("two-marks.pdf")
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    text_row, other = first["rows"][0], second["rows"][0]
    other["fields"] = deepcopy(text_row["fields"])
    text_row["fields"]["length"], other["fields"]["length"] = "300", "2400"
    vision = text_row if first_vision else other
    plain = other if first_vision else text_row
    plain["fields"][field], vision["fields"][field] = text_value, vision_value
    vision["origin"] = "vision"
    vision["confirmed"] = True
    return data


@pytest.mark.parametrize("first_vision", [False, True])
@pytest.mark.parametrize("field, text_value, vision_value, expected", [
    ("steel", "С255", "C255", "С255"),
    ("profile", "-10х200", "-10x200", "-10х200"),
])
def test_spelling_is_chosen_across_the_whole_intake(first_vision, field, text_value, vision_value, expected):
    data = _split_parts_data(first_vision, field, text_value, vision_value)
    parts, _ = consolidate(data)
    pair = [part for part in parts if part.length_mm in (300, 2400)]
    assert len(pair) == 2
    assert {getattr(part, field) for part in pair} == {expected}
