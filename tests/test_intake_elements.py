from decimal import Decimal

import pytest

from bulat.intake.elements import ElementLine, consolidate_elements, elements_from_json, elements_to_json, has_elements
from bulat.intake.flags import Flag, intake_flags
from bulat.intake.headers import ELEMENT_FIELDS, FIELDS, element_key, map_element_columns, valid_element_mapping
from bulat.intake.model_work import pending_columns
from bulat.intake.pdf_tables import PdfRead, RawTable
from bulat.intake.recognize import apply_mapping, build_intake
from test_intake_recognize import HEADER, PART

PILOT_HEADER = ("Марка элемента", "эскиз", "поз.", "состав", "Наименование или марка металла",
                "Примечание (Общий вес, кг)")
PILOT_ROWS = (
    ("К1", "▢", "", "Гн.□150×6", "С245", "515"),
    ("К2", "▢", "", "Гн.□120×4", "С245", "640"),
    ("Б1", "工", "", "30Б1", "С255", "720"),
    ("Ф1", "\\ \\", "", "слож.", "С245", "430"),
    ("Р", "▢", "", "Гн.□80×4", "С245", ""),
)
WEIGHT_HEADER = ("Марка элемента", "Сечение", "Марка стали", "Кол-во", "Масса 1 шт., кг", "Общий вес, кг")


def _read(rows=PILOT_ROWS, header=PILOT_HEADER):
    return build_intake(PdfRead(1, (), (RawTable(1, "Ведомость элементов", (header, *rows)),)))


def test_pilot_table_is_elements():
    table, = _read()["tables"]
    assert table["kind"] == "elements"
    assert table["mapping"] == {"mark": 0, "profile": 3, "steel": 4, "total": 5}
    assert table["mapped_by"] == "dictionary"
    assert table["mark"] is None
    assert table["rows"][0]["fields"] == {
        "mark": "К1", "profile": "Гн.□150×6", "steel": "С245", "quantity": "", "weight": "", "total": "515",
    }


def test_pilot_only_row_r_blocks():
    data = _read()
    assert [(flag.code, flag.table, flag.row) for flag in intake_flags(data) if flag.blocking] == [
        ("weight_missing", "t1", "t1r5"),
    ]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)
    data["tables"][0]["rows"][4]["excluded"] = True
    assert not any(flag.blocking for flag in intake_flags(data))
    lines, result = consolidate_elements(data)
    assert len(lines) == 4
    assert sum(line.total_kg for line in lines) == Decimal("2305")
    assert lines[0] == ElementLine("К1", "Гн.□150×6", "С245", Decimal("515"), "t1", "t1r1", 1)
    assert result == [
        {"position": position, "rows": [f"t1r{position}"], "pages": [1]} for position in range(1, 5)
    ]


def test_continuation_row_joins_mark():
    data = _read((PILOT_ROWS[0], ("", "", "", "Гн.□100×4", "С245", "")))
    assert intake_flags(data) == [Flag("mixed_profiles", False, "t1", "t1r2", 1)]
    lines, result = consolidate_elements(data)
    assert lines == [ElementLine("К1", "Гн.□150×6", "С245", Decimal("515"), "t1", "t1r1", 1)]
    assert result == [{"position": 1, "rows": ["t1r1", "t1r2"], "pages": [1, 1]}]
    data["tables"][0]["rows"][1]["fields"]["total"] = "10"
    assert [flag for flag in intake_flags(data) if flag.blocking] == [Flag("bad_total", True, "t1", "t1r2", 1)]


def test_first_row_without_mark_is_mark_missing():
    data = _read((("", *PILOT_ROWS[0][1:]),))
    assert intake_flags(data) == [Flag("mark_missing", True, "t1", "t1r1", 1)]


def test_excluded_opening_row_owns_its_continuations():
    data = _read((("А7", ""), ("Б8", ""), ("", "123")), ("Марка элемента", "Масса марки"))
    table, = data["tables"]
    table["rows"][1]["excluded"] = True
    assert intake_flags(data) == [Flag("weight_missing", True, "t1", "t1r1", 1)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)
    table["rows"][0]["excluded"] = True
    assert not has_elements(data)


def test_lookalike_marks_repeat():
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Ведомость элементов", (PILOT_HEADER, PILOT_ROWS[0])),
        RawTable(2, "Ведомость элементов", (PILOT_HEADER, ("K1", *PILOT_ROWS[1][1:]))),
    )))
    assert intake_flags(data) == [
        Flag("mark_repeated", True, "t1", "t1r1", 1), Flag("mark_repeated", True, "t2", "t2r1", 2),
    ]
    data["tables"][1]["rows"][0]["excluded"] = True
    assert intake_flags(data) == []


def test_weight_and_quantity_give_mass():
    row = ("К1", "20П", "С255", "2", "100", "205")
    data = _read((row,), WEIGHT_HEADER)
    assert intake_flags(data) == [Flag("total_mismatch", False, "t1", "t1r1", 1)]
    assert consolidate_elements(data)[0][0].total_kg == Decimal("205")
    assert consolidate_elements(_read((row[:-1],), WEIGHT_HEADER[:-1]))[0][0].total_kg == Decimal("200")


def test_exact_two_percent_difference_is_not_a_mismatch():
    data = _read((("К1", "20П", "С255", "2", "98", "200"),), WEIGHT_HEADER)
    assert intake_flags(data) == []
    assert consolidate_elements(data)[0][0].total_kg == Decimal("200")


@pytest.mark.parametrize(("weight", "quantity"), [("нет", "2"), ("1", "нет"), ("0", "2"), ("-1", "-2")])
def test_invalid_weight_quantity_pair_blocks(weight, quantity):
    data = _read((("К1", "20П", "С255", quantity, weight),), WEIGHT_HEADER[:-1])
    assert intake_flags(data) == [Flag("bad_total", True, "t1", "t1r1", 1)]


@pytest.mark.parametrize("total_header", ["Общий вес, т", "Общий вес (тн.)", "Примечание (Общий вес, т)"])
def test_tonnes_in_header_is_unit_suspect(total_header):
    data = _read((PILOT_ROWS[0],), (*PILOT_HEADER[:-1], total_header))
    assert intake_flags(data) == [Flag("unit_suspect", True, "t1", None, 1)]


@pytest.mark.parametrize("unit", ["г", "g", "t", "tn", "кг", "kg"])
@pytest.mark.parametrize("field", ["weight", "total"])
def test_mass_header_requires_kilograms_when_unit_is_explicit(unit, field):
    row = ("К1", "20П", "С255", "2", "100")
    if field == "weight":
        data = _read((row,), (*WEIGHT_HEADER[:4], f"Масса 1 шт., {unit}"))
    else:
        data = _read(((*row, "200"),), (*WEIGHT_HEADER[:-1], f"Общий вес, {unit}"))
    table, = data["tables"]
    assert table["kind"] == "elements"
    assert table["mapping"][field] == (4 if field == "weight" else 5)
    if unit in {"кг", "kg"}:
        assert intake_flags(data) == []
        assert consolidate_elements(data)[0][0].total_kg == Decimal("200")
    else:
        assert intake_flags(data) == [Flag("unit_suspect", True, "t1", None, 1)]
        with pytest.raises(ValueError, match="^intake_blocked$"):
            consolidate_elements(data)


@pytest.mark.parametrize(("field", "label", "initial_kind"), [
    ("total", "Масса марки [т]", "elements"), ("total", "Масса марки т", "elements"),
    ("weight", "Вес элемента [тн.]", "elements"), ("total", "Масса, т.", "unknown"),
])
def test_element_tonne_suffix_blocks(field, label, initial_kind):
    header = ("Марка элемента", "Количество", label)
    data = _read((("С7", "2", "3"),), header)
    table, = data["tables"]
    assert table["kind"] == initial_kind
    apply_mapping(table, {"mark": 0, "quantity": 1, field: 2}, kind="elements")
    assert table["kind"] == "elements"
    assert intake_flags(data) == [Flag("unit_suspect", True, "t1", None, 1)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)


@pytest.mark.parametrize("label", ["Общий вес [т]", "Общий вес т", "Общий вес, т.", "Общий вес, кг"])
def test_element_dictionary_maps_total_and_checks_its_unit(label):
    data = _read((("Л9", "2", "7", "14"),), ("Марка элемента", "Количество", "Вес элемента", label))
    table, = data["tables"]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == (
        "elements", "dictionary", {"mark": 0, "quantity": 1, "weight": 2, "total": 3},
    )
    if label == "Общий вес, кг":
        assert intake_flags(data) == []
        assert consolidate_elements(data)[0][0].total_kg == Decimal("14")
    else:
        assert intake_flags(data) == [Flag("unit_suspect", True, "t1", None, 1)]
        with pytest.raises(ValueError, match="^intake_blocked$"):
            consolidate_elements(data)


def test_mass_over_100000_is_unit_suspect():
    data = _read(((*PILOT_ROWS[0][:-1], "100001"),))
    assert intake_flags(data) == [Flag("unit_suspect", True, "t1", "t1r1", 1)]


@pytest.mark.parametrize("exclude_index", [0, 1])
def test_mixed_kinds_blocks_until_one_kind_excluded(exclude_index):
    data = build_intake(PdfRead(1, (), (
        RawTable(1, "Марка Ф2", (HEADER, PART)), RawTable(1, "Ведомость элементов", (PILOT_HEADER, PILOT_ROWS[0])),
    )))
    data["tables"][0]["mark_count"] = 1
    assert intake_flags(data) == [Flag("mixed_kinds", True, None, None, None)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)
    data["tables"][exclude_index]["excluded"] = True
    assert intake_flags(data) == []


def test_elements_table_has_no_table_mark_flags():
    data = build_intake(PdfRead(1, (), (
        RawTable(1, "Марка Ф2", (HEADER, PART)),
        RawTable(1, "Ведомость элементов. Марка Ф3", (PILOT_HEADER, PILOT_ROWS[0]), stamp_lines=("Марка Ф3",)),
    ), page_stamp_lines={1: ("Марка Ф3",)}))
    data["tables"][0]["mark_count"] = 1
    assert data["tables"][1]["mark"] is None
    assert intake_flags(data) == [Flag("mixed_kinds", True, None, None, None)]


def test_plain_marka_stays_steel_in_spec():
    table, = build_intake(PdfRead(1, (), (
        RawTable(1, "Спецификация", ((*HEADER[:3], "Марка", *HEADER[4:]), PART)),
    )))["tables"]
    assert table["kind"] == "spec"
    assert table["mapping"]["steel"] == 3


def test_spec_mapping_takes_priority_over_elements():
    table, = build_intake(PdfRead(1, (), (
        RawTable(1, "Спецификация", (
            (*HEADER, "Марка элемента", "Общий вес, кг"), (*PART, "К1", "515"),
        )),
    )))["tables"]
    assert table["kind"] == "spec"
    assert table["mapping"] == dict(zip(FIELDS, range(8), strict=True))


def test_manual_elements_mapping():
    data = _read((PILOT_ROWS[0],), ("Обозначение марки", *PILOT_HEADER[1:]))
    table, = data["tables"]
    assert table["kind"] == "unknown"
    apply_mapping(table, {"mark": 0, "total": 5}, kind="elements")
    assert table["kind"] == "elements"
    assert set(table["rows"][0]["fields"]) == set(ELEMENT_FIELDS)
    assert valid_element_mapping({"mark": 0}, 6) is False
    assert valid_element_mapping({"mark": 0, "weight": 1, "quantity": 2}, 6) is True
    assert not valid_element_mapping({"mark": 0, "total": 0}, 6)
    assert not valid_element_mapping({"mark": 0, "total": 6}, 6)
    assert not valid_element_mapping({"mark": 0, "total": 5, "length": 1}, 6)


def test_elements_json_roundtrip():
    lines, _ = consolidate_elements(_read((PILOT_ROWS[0],)))
    payload = elements_to_json(lines)
    assert payload == [{
        "mark": "К1", "profile": "Гн.□150×6", "steel": "С245", "total_kg": "515",
        "source": {"table": "t1", "row": "t1r1", "page": 1},
    }]
    assert elements_from_json(payload) == lines


def test_shop_words_use_element_keys():
    header = ("Обозначение марки", "Вес! (кг)")
    extra = {"Обозначение_марки": "mark", "Вес!, кг": "total", "Вес! (кг)": "length"}
    assert element_key("  ВЕС! (кг). ") == "вес"
    assert map_element_columns(header, extra) == ({"mark": 0, "total": 1}, "shop")
    table, = build_intake(PdfRead(1, (), (RawTable(1, "", (header, ("К1", "515"))),)), extra)["tables"]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == ("elements", "shop", {"mark": 0, "total": 1})


def test_saved_shop_header_with_space_before_unit_still_maps():
    header = ("Марка элемента", "Вес секции т")
    data = build_intake(PdfRead(1, (), (RawTable(1, "", (header, ("Л7", "15"))),)), {"вессекциит": "total"})
    table, = data["tables"]
    assert (table["kind"], table["mapped_by"], table["mapping"]) == ("elements", "shop", {"mark": 0, "total": 1})
    assert intake_flags(data) == [Flag("unit_suspect", True, "t1", None, 1)]


def test_has_elements_requires_an_enabled_table_and_row():
    data = _read((PILOT_ROWS[0],))
    table, = data["tables"]
    assert has_elements(data)
    table["rows"][0]["excluded"] = True
    assert not has_elements(data)
    table["rows"][0]["excluded"] = False
    table["excluded"] = True
    assert not has_elements(data)


@pytest.mark.parametrize("total", ["ошибка", "0", "-1"])
def test_bad_total_blocks_even_if_no_other_numeric_cells(total):
    data = _read(((*PILOT_ROWS[0][:-1], total),))
    assert intake_flags(data) == [Flag("bad_total", True, "t1", "t1r1", 1)]


def test_invalid_mark_blocks():
    data = _read((("К" * 256, *PILOT_ROWS[0][1:]),))
    assert intake_flags(data) == [Flag("bad_mark", True, "t1", "t1r1", 1)]


def test_mass_on_continuation_keeps_opening_row_and_tracks_both_pages():
    columns = (50, 80, 150, 220, 260, 300)
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "", (PILOT_HEADER, (*PILOT_ROWS[0][:-1], "")), col_x=columns),
        RawTable(2, "", (("", "", "", "", "", "515"),), col_x=columns),
    )))
    assert consolidate_elements(data) == (
        [ElementLine("К1", "Гн.□150×6", "С245", Decimal("515"), "t1", "t1r1", 1)],
        [{"position": 1, "rows": ["t1r1", "t1r2"], "pages": [1, 2]}],
    )


@pytest.mark.parametrize("columns", [(50, 80, 150, 220, 260, 300), ()])
@pytest.mark.parametrize(("total", "code"), [("", "weight_missing"), ("ошибка", "bad_total")])
def test_elements_continuation_keeps_rows_without_numeric_cells(columns, total, code):
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Ведомость элементов", (PILOT_HEADER, PILOT_ROWS[0]), col_x=columns),
        RawTable(2, "", ((*PILOT_ROWS[1][:-1], total),), col_x=columns),
    )))
    table, = data["tables"]
    assert [(row["id"], row["page"], row["fields"]["mark"]) for row in table["rows"]] == [
        ("t1r1", 1, "К1"), ("t1r2", 2, "К2"),
    ]
    assert intake_flags(data) == [Flag(code, True, "t1", "t1r2", 2)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)


@pytest.mark.parametrize("label", ["Итого", "ИТОГО"])
def test_elements_continuation_with_total_keeps_row_without_mass(label):
    columns = (50, 80, 150, 220, 260, 300)
    footer = (label, "", "", "", "", "")
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Ведомость элементов", (PILOT_HEADER, PILOT_ROWS[0]), col_x=columns),
        RawTable(2, "", ((*PILOT_ROWS[1][:-1], ""), footer), col_x=columns),
    )))
    table, = data["tables"]
    assert [(row["id"], row["page"], row["fields"]["mark"]) for row in table["rows"]] == [
        ("t1r1", 1, "К1"), ("t1r2", 2, "К2"),
    ]
    assert table["total_cells"] == list(footer)
    assert intake_flags(data) == [Flag("weight_missing", True, "t1", "t1r2", 2)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)


def test_mark_suffix_on_element_continuation():
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "", (("Марка элемента", "Масса марки"), ("К7", "17"))),
        RawTable(2, "", (("К2а", ""),)),
    )))
    table, = data["tables"]
    assert table["rows"][-1]["fields"]["mark"] == "К2а"
    assert intake_flags(data) == [Flag("weight_missing", True, "t1", "t1r2", 2)]


def test_footer_only_grid_does_not_bridge_element_pages():
    columns = (50, 80, 150, 220, 260, 300)
    data = build_intake(PdfRead(3, (), (
        RawTable(1, "Ведомость элементов", (PILOT_HEADER, (*PILOT_ROWS[0][:-1], "")), col_x=columns),
        RawTable(2, "", (("Итого", "", "", "", "", ""),), col_x=columns),
        RawTable(3, "", (("", "", "", "", "", "125"),), col_x=columns),
    )))
    assert [flag for flag in intake_flags(data) if flag.blocking] == [Flag("weight_missing", True, "t1", "t1r1", 1)]
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)
    elements, separate = data["tables"]
    assert "total_cells" not in elements
    assert (separate["kind"], separate["page"], separate["rows"][0]["cells"][-1]) == ("unknown", 3, "125")


@pytest.mark.parametrize(("heading", "body_mark"), [
    ("Примечания", "Монтаж по схеме"),
    ("К2", "текст"),
    ("К2", "К1234567890"),
    ("К2", "К\t3"),
])
def test_non_numeric_grid_with_non_mark_text_requires_review(heading, body_mark):
    columns = (50, 80, 150, 220, 260, 300)
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Ведомость элементов", (PILOT_HEADER, PILOT_ROWS[0]), col_x=columns),
        RawTable(2, "", (
            (heading, "Описание", "", "", "", ""),
            (body_mark, "Текст", "", "", "", ""),
        ), col_x=columns),
    )))
    table, unknown = data["tables"]
    assert [row["id"] for row in table["rows"]] == ["t1r1"]
    assert (unknown["kind"], unknown["page"], unknown["excluded"]) == ("unknown", 2, False)
    assert [row["cells"][0] for row in unknown["rows"]] == [heading, body_mark]
    assert Flag("table_unknown", True, "t2", None, 2) in intake_flags(data)
    assert pending_columns(data) == []
    with pytest.raises(ValueError, match="^intake_blocked$"):
        consolidate_elements(data)
    unknown["excluded"] = True
    assert intake_flags(data) == []
    assert consolidate_elements(data) == (
        [ElementLine("К1", "Гн.□150×6", "С245", Decimal("515"), "t1", "t1r1", 1)],
        [{"position": 1, "rows": ["t1r1"], "pages": [1]}],
    )
    unknown["excluded"] = False
    apply_mapping(unknown, {"mark": 0, "total": 5}, kind="elements")
    assert all(flag.code != "table_unknown" for flag in intake_flags(data))
