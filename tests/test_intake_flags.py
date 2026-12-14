from decimal import Decimal
from pathlib import Path

import pytest

from bulat.intake.flags import Flag, intake_flags
from bulat.intake.headers import FIELDS, unit_suspects
from bulat.intake.pdf_tables import PdfRead, RawTable, read_pdf
from bulat.intake.recognize import apply_mapping, build_intake

FIXTURES = Path(__file__).parent / "data" / "intake"


def _read(name="two-marks.pdf", *, counts=True):
    data = build_intake(read_pdf((FIXTURES / name).read_bytes()))
    if counts:
        for table in data["tables"]:
            if table["mark"]:
                table["mark_count"] = 1
    return data


@pytest.mark.parametrize(("field", "value", "code"), [
    ("position", "", "bad_position"),
    ("profile", "", "profile_missing"),
    ("profile", "А" * 129, "profile_too_long"),
    ("standard", "А" * 129, "standard_too_long"),
    ("steel", "", "steel_missing"),
    ("steel", "А" * 65, "steel_too_long"),
    ("length", "1.450,5", "bad_length"),
    ("length", "2147483648", "length_too_large"),
    ("quantity", "0", "bad_quantity"),
    ("quantity", "2147483648", "quantity_too_large"),
    ("weight", "abc", "bad_weight"),
    ("weight", "10000000", "weight_too_large"),
    ("weight", "1.0001", "weight_too_precise"),
])
def test_shared_row_validation_codes(field, value, code):
    data = _read()
    data["tables"][0]["rows"][0]["fields"][field] = value
    assert [flag for flag in intake_flags(data) if flag.blocking] == [Flag(code, True, "t1", "t1r1", 1)]


def test_weight_missing_has_its_own_code():
    data = _read()
    data["tables"][0]["rows"][0]["fields"].update(weight="", total="")
    assert intake_flags(data) == [Flag("weight_missing", True, "t1", "t1r1", 1)]


def test_weight_derived_is_nonblocking_for_total_only_pdf():
    data = _read("total-only.pdf", counts=False)
    soft_flags = [
        Flag("weight_derived", False, "t1", "t1r1", 1), Flag("weight_derived", False, "t1", "t1r2", 1),
    ]
    assert intake_flags(data) == [Flag("mark_count_missing", True, "t1", None, 1), *soft_flags]
    data["tables"][0]["mark_count"] = 2
    assert intake_flags(data) == soft_flags


@pytest.mark.parametrize("field", ["length", "quantity"])
@pytest.mark.parametrize(("value", "expected"), [
    ("12 34", None), ("1 45", None), ("1 450", "1450"), ("12 300", "12300"),
    ("1\u00a0234\u202f567", "1234567"), ("1234 567", None), ("1  450", None),
])
def test_thousand_groups_are_required_for_spaces_inside_numbers(field, value, expected):
    raw = read_pdf((FIXTURES / "two-marks.pdf").read_bytes()).tables[0]
    cells = list(raw.rows[1])
    cells[{"length": 4, "quantity": 5}[field]] = value
    data = build_intake(PdfRead(1, (), (RawTable(1, raw.title, (raw.rows[0], tuple(cells))),)))
    table, = data["tables"]
    table["mark_count"] = 1
    row, = table["rows"]
    assert row["fields"][field] == (value if expected is None else expected)
    assert [flag for flag in intake_flags(data) if flag.blocking] == (
        [Flag(f"bad_{field}", True, "t1", "t1r1", 1)] if expected is None else []
    )


@pytest.mark.parametrize(("total", "blocking_code"), [
    ("1.450,5", "bad_weight"), ("0", "bad_weight"), ("9999999999999999999999999999", "weight_too_large"),
])
def test_invalid_weight_fallback_blocks_intake(total, blocking_code):
    data = _read("total-only.pdf")
    data["tables"][0]["rows"][0]["fields"]["total"] = total
    expected = [Flag(blocking_code, True, "t1", "t1r1", 1)]
    if total == "1.450,5":
        expected.append(Flag("bad_total", True, "t1", "t1r1", 1))
    assert [flag for flag in intake_flags(data) if flag.row == "t1r1"] == expected


def test_invalid_total_blocks_even_with_valid_unit_weight():
    data = _read()
    data["tables"][0]["rows"][0]["fields"].update(weight="254.49", total="1.450,5")
    assert intake_flags(data) == [Flag("bad_total", True, "t1", "t1r1", 1)]


@pytest.mark.parametrize("total", ["1.450,5", "", "Итого (3 строки)"])
def test_unreadable_declared_total_is_soft_and_does_not_use_earlier_cells(total):
    raw = read_pdf((FIXTURES / "two-marks.pdf").read_bytes()).tables[0]
    rows = (*raw.rows[:-1], ("Итого (3 строки)", "8", "", "", "", "", "", total))
    data = build_intake(PdfRead(1, (), (RawTable(1, raw.title, rows),)))
    table, = data["tables"]
    table["mark_count"] = 1
    assert len(table["rows"]) == 2
    assert table["declared_total"] is None
    assert intake_flags(data) == [Flag("total_unreadable", False, "t1", None, 1)]


def test_flags_use_the_page_of_a_continued_row():
    data = _read("continuation.pdf")
    data["tables"][0]["rows"][2]["fields"]["length"] = ""
    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("bad_length", True, "t1", "t1r3", 2),
    ]


@pytest.mark.parametrize(("total", "mismatch"), [("40.00", False), ("40.001", True)])
def test_weight_mismatch_uses_a_strict_per_item_tolerance(total, mismatch):
    data = _read()
    data["tables"][0]["rows"][1]["fields"]["total"] = total
    flags = intake_flags(data)
    assert flags == ([Flag("weight_mismatch", False, "t1", "t1r2", 1)] if mismatch else [])


def test_total_mismatch_checks_declared_total_at_table_level():
    data = _read("bad-total.pdf")
    assert intake_flags(data) == [Flag("total_mismatch", False, "t1", None, 1)]
    data["tables"][0]["declared_total"] = "294.50"
    assert intake_flags(data) == []
    data["tables"][0]["declared_total"] = str(Decimal("294.50") + Decimal("0.001"))
    assert intake_flags(data) == [Flag("total_mismatch", False, "t1", None, 1)]


def test_duplicate_position_is_numeric_and_local_to_a_table():
    data = _read()
    data["tables"][0]["rows"][1]["fields"]["position"] = "01"
    assert intake_flags(data) == [Flag("duplicate_position", False, "t1", "t1r2", 1)]


def test_vision_row_is_blocking_until_confirmed():
    data = _read()
    row = data["tables"][0]["rows"][0]
    row["origin"] = "vision"
    assert intake_flags(data) == [Flag("vision_row", True, "t1", "t1r1", 1)]
    row["confirmed"] = True
    assert intake_flags(data) == []


def test_mark_count_missing_is_blocking_on_each_marked_table():
    assert intake_flags(_read(counts=False)) == [
        Flag("mark_count_missing", True, "t1", None, 1), Flag("mark_count_missing", True, "t2", None, 2),
    ]


def test_mark_repeated_skips_excluded_table():
    data = _read()
    second = data["tables"][1]
    second["mark"] = "Ф1"
    assert intake_flags(data) == [
        Flag("mark_repeated", True, "t1", None, 1), Flag("mark_repeated", True, "t2", None, 2),
    ]
    second["excluded"] = True
    assert intake_flags(data) == []


@pytest.mark.parametrize("exclude_index", [0, 1])
def test_double_count_is_on_unmarked_table_and_skips_excluded_tables(exclude_index):
    data = _read("general-and-marks.pdf")
    assert intake_flags(data) == [Flag("mark_missing", True, "t1", None, 1), Flag("double_count", True, "t1", None, 1)]
    data["tables"][exclude_index]["excluded"] = True
    expected = [] if exclude_index == 0 else [Flag("mark_missing", True, "t1", None, 1)]
    assert intake_flags(data) == expected


def test_flags_each_unmarked_spec_until_confirmed_or_excluded():
    data = _read("two-unmarked.pdf")
    assert intake_flags(data) == [Flag("mark_missing", True, "t1", None, 1), Flag("mark_missing", True, "t2", None, 2)]
    data["tables"][0]["excluded"] = True
    assert intake_flags(data) == [Flag("mark_missing", True, "t2", None, 2)]
    data["tables"][1]["no_mark"] = True
    assert intake_flags(data) == []


def test_confirmation_of_unmarked_spec_does_not_remove_double_count():
    data = _read("general-and-marks.pdf")
    data["tables"][0]["no_mark"] = True
    assert intake_flags(data) == [Flag("double_count", True, "t1", None, 1)]


def test_unknown_table_is_nonblocking():
    assert intake_flags(_read("unknown-headers.pdf")) == [Flag("table_unknown", False, "t1", None, 1)]


def test_unmarked_grid_blocks_before_and_after_manual_mapping():
    data = _read("continuation-after-own.pdf")
    unknown = data["tables"][2]
    double_count = Flag("double_count", True, "t3", None, 2)
    assert intake_flags(data) == [double_count, Flag("table_unknown", False, "t3", None, 2)]

    apply_mapping(unknown, dict(zip(FIELDS, range(len(FIELDS)), strict=True)))

    assert intake_flags(data) == [
        Flag("mark_missing", True, "t3", None, 2), double_count,
    ]


def test_unread_page_is_nonblocking():
    assert intake_flags(_read("scan-page.pdf")) == [Flag("page_unread", False, None, None, 2)]


def test_excluded_row_gives_no_row_flags_and_is_omitted_from_total():
    data = _read()
    row = data["tables"][0]["rows"][0]
    row.update(excluded=True, origin="vision")
    row["fields"]["length"] = ""
    assert intake_flags(data) == [Flag("total_mismatch", False, "t1", None, 1)]


def test_clean_pdf_with_mark_counts_has_no_flags():
    assert intake_flags(_read()) == []


def _unit_table(length_header="Длина, м", *, by="human", weight_header="Масса ед., кг"):
    header = ("Поз.", "Профиль", "ГОСТ", "Марка стали", length_header, "Кол-во", weight_header, "Масса общ., кг")
    rows = (
        header,
        ("1", "Труба 140x140x5", "ГОСТ 30245-2003", "С355", "12300", "1", "254,49", "254,49"),
        ("2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1 450", "4", "9,99", "39,96"),
    )
    data = build_intake(PdfRead(1, (), (RawTable(1, "Спецификация стали. Марка Ф1", rows),)))
    table = data["tables"][0]
    table["mark_count"] = 1
    if table["kind"] == "unknown":
        apply_mapping(table, dict(zip(FIELDS, range(8))), by=by)
    return data


@pytest.mark.parametrize(("header", "mapping", "expected"), [
    (["Длина, м"], {"length": 0}, ["length"]),
    (["Масса общ. (т)"], {"total": 0}, ["total"]),
    (["Длина, мм"], {"length": 0}, []),
    (["L, mm"], {"length": 0}, []),
    (["Масса ед., кг"], {"weight": 0}, []),
    (["Масса марки [т]"], {"total": 0}, []),
    (["Вес тн."], {"weight": 0}, []),
    (["Длина"], {"length": 0}, []),
])
def test_unit_suspects(header, mapping, expected):
    assert unit_suspects(header, mapping) == expected


@pytest.mark.parametrize("by", ["human", "model"])
def test_unit_suspect_blocks_until_rows_are_confirmed(by):
    data = _unit_table(by=by)
    assert data["tables"][0]["rows"][1]["fields"]["length"] == "1450"
    assert Flag("unit_suspect", True, "t1", None, 1) in intake_flags(data)
    for row in data["tables"][0]["rows"]:
        row["confirmed"] = True
    assert "unit_suspect" not in {flag.code for flag in intake_flags(data)}


def test_unit_suspect_gone_with_excluded_table():
    data = _unit_table()
    data["tables"][0]["excluded"] = True
    assert "unit_suspect" not in {flag.code for flag in intake_flags(data)}


def test_unit_suspect_absent_for_right_units():
    data = _unit_table("Длина, мм")
    assert "unit_suspect" not in {flag.code for flag in intake_flags(data)}


def test_unit_suspect_ignores_g_notation_in_manually_mapped_spec():
    data = _unit_table("Длина, мм", weight_header="Масса детали (G)")
    table, = data["tables"]
    apply_mapping(table, dict(zip(FIELDS, range(8))))
    assert (table["kind"], table["mapped_by"], table["mapping"]["weight"]) == ("spec", "human", 6)
    assert intake_flags(data) == []


def test_unit_suspect_from_vision_flag():
    data = _unit_table("Длина, мм")
    data["tables"][0]["unit_suspect"] = True
    assert Flag("unit_suspect", True, "t1", None, 1) in intake_flags(data)


CYR_S = "С"  # кириллическая С
LAT_C = "C"


def _lookalike(data):
    return [flag for flag in intake_flags(data) if flag.code == "lookalike_letters"]


def _set(data, table, row, **fields):
    data["tables"][table]["rows"][row]["fields"].update(fields)


def test_twin_marks_are_repeated():
    data = _read()
    data["tables"][0]["mark"] = "К1"
    data["tables"][1]["mark"] = "K1"
    flags = intake_flags(data)
    assert Flag("mark_repeated", True, "t1", None, 1) in flags
    assert Flag("mark_repeated", True, "t2", None, 2) in flags
    assert _lookalike(data) == [
        Flag("lookalike_letters", False, "t1", None, 1), Flag("lookalike_letters", False, "t2", None, 2),
    ]


def test_case_twin_marks_are_repeated_and_flagged():
    data = _read()
    data["tables"][0]["mark"] = "К1"
    data["tables"][1]["mark"] = "к1"
    flags = intake_flags(data)
    assert Flag("mark_repeated", True, "t1", None, 1) in flags
    assert Flag("mark_repeated", True, "t2", None, 2) in flags
    assert _lookalike(data) == [
        Flag("lookalike_letters", False, "t1", None, 1), Flag("lookalike_letters", False, "t2", None, 2),
    ]


def test_lookalike_flag_on_mixed_word():
    data = _read()
    _set(data, 0, 0, standard="ГOCT 8509")
    assert _lookalike(data) == [Flag("lookalike_letters", False, "t1", "t1r1", 1)]
    assert not any(flag.blocking for flag in intake_flags(data))


def test_lookalike_flag_on_twin_spelling():
    data = _read()
    _set(data, 0, 0, steel=CYR_S + "255")
    _set(data, 1, 0, steel=LAT_C + "255")
    flags = _lookalike(data)
    assert Flag("lookalike_letters", False, "t1", "t1r1", 1) in flags
    assert Flag("lookalike_letters", False, "t2", "t2r1", 2) in flags
    assert len(flags) == len(set(flags))


def test_one_flag_per_row_even_if_several_fields_match():
    data = _read()
    _set(data, 0, 0, steel=CYR_S + "255", standard="ГOCT 8509")
    _set(data, 1, 0, steel=LAT_C + "255")
    flags = _lookalike(data)
    assert len(flags) == len(set(flags))
    assert [flag.row for flag in flags].count("t1r1") == 1


def test_no_flag_for_plain_latin():
    data = _read()
    _set(data, 0, 0, steel="S235JR", profile="I20Б1", standard="AISI 304")
    _set(data, 1, 0, steel="AISI 304")
    assert _lookalike(data) == []


def test_excluded_rows_ignored():
    data = _read()
    _set(data, 0, 0, steel=CYR_S + "255")
    _set(data, 1, 0, steel=LAT_C + "255")
    data["tables"][1]["rows"][0]["excluded"] = True
    assert _lookalike(data) == []
    data["tables"][1]["rows"][0]["excluded"] = False
    data["tables"][1]["excluded"] = True
    assert _lookalike(data) == []


def test_excluded_table_mark_ignored():
    data = _read()
    data["tables"][0]["mark"] = "К1"
    data["tables"][1]["mark"] = "K1"
    data["tables"][1]["excluded"] = True
    assert _lookalike(data) == []


@pytest.mark.parametrize("value", ["", None, "255"])
def test_empty_fields_no_flag(value):
    data = _read()
    _set(data, 0, 0, profile=value, standard=value, steel="255")
    assert _lookalike(data) == []


def test_profile_x_variants_sum_quantity_limit():
    data = _read()
    first, second = data["tables"]
    first["mark_count"] = second["mark_count"] = 1
    for table, row, x in ((0, 0, "x"), (0, 1, "×"), (1, 0, "х")):
        _set(data, table, row, profile=f"-10{x}200", steel="Б2", standard="", length="1000", weight="1")
    _set(data, 0, 0, quantity="2000000000")
    _set(data, 0, 1, quantity="100000000")
    _set(data, 1, 0, quantity="47483648")
    too_large = [flag for flag in intake_flags(data) if flag.code == "quantity_too_large"]
    assert len(too_large) == 3
    _set(data, 1, 0, quantity="47483647")
    assert not [flag for flag in intake_flags(data) if flag.code == "quantity_too_large"]


def test_step_mass_from_geometry_is_nonblocking_and_skips_excluded():
    data = _read()
    row = data["tables"][0]["rows"][0]
    row["origin"] = "step"
    assert intake_flags(data) == [Flag("step_mass_from_geometry", False, "t1", "t1r1", 1)]
    row["excluded"] = True
    assert "step_mass_from_geometry" not in {flag.code for flag in intake_flags(data)}


def test_material_not_steel_is_nonblocking_and_skips_excluded():
    data = _read()
    row = data["tables"][0]["rows"][0]
    row["material_hint"] = "not_steel"
    assert intake_flags(data) == [Flag("material_not_steel", False, "t1", "t1r1", 1)]
    row["excluded"] = True
    assert "material_not_steel" not in {flag.code for flag in intake_flags(data)}

