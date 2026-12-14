from pathlib import Path

import pytest

from bulat.intake.flags import Flag, intake_flags
from bulat.intake.headers import FIELDS, map_columns, norm_header
from bulat.intake.pdf_tables import PdfRead, RawTable, read_pdf
from bulat.intake.recognize import apply_mapping, build_intake, mark_from_title

FIXTURES = Path(__file__).parent / "data" / "intake"
MAPPING = dict(zip(FIELDS, range(8), strict=True))
SHOP_HEADER = ("Номер", "Сортамент", "Документ", "Материал", "Размер", "Штук", "Вес 1", "Вес всего")
HEADER = ("Поз.", "Профиль", "ГОСТ профиля", "Марка стали",
          "Длина, мм", "Кол-во", "Масса ед., кг", "Масса общ., кг")
PART = ("1", "Профиль А", "", "С255", "1 450", "4", "254,49", "")
COL_X = (50, 80, 150, 220, 260, 300, 340, 380)


def test_recognizes_two_mark_tables():
    data = build_intake(read_pdf((FIXTURES / "two-marks.pdf").read_bytes()))
    assert data["pages"] == 2
    assert data["unread_pages"] == []
    assert data["result"] is None
    first, second = data["tables"]
    assert [table["id"] for table in (first, second)] == ["t1", "t2"]
    assert [table["mark"] for table in (first, second)] == ["Ф1", "Ф2"]
    for table in (first, second):
        assert (table["kind"], table["mapped_by"], table["mark_count"]) == ("spec", "dictionary", None)
        assert table["mapping"] == MAPPING
        assert not table["excluded"]
    assert first["declared_total"] == "294.45"
    tube, angle = first["rows"]
    assert tube["fields"] == {
        "position": "1", "profile": "Труба 140x140x5", "standard": "ГОСТ 30245-2003",
        "steel": "С355", "length": "12300", "quantity": "1", "weight": "254.49", "total": "254.49",
    }
    assert angle["cells"][4] == "1 450"
    assert angle["fields"]["length"] == "1450"
    assert (tube["id"], tube["origin"]) == ("t1r1", "text")
    assert not (tube["edited"] or tube["confirmed"] or tube["excluded"])


def test_unknown_shop_and_manual_mappings():
    read = read_pdf((FIXTURES / "unknown-headers.pdf").read_bytes())
    unknown, = build_intake(read)["tables"]
    assert unknown["kind"] == "unknown"
    assert unknown["mapping"] is None
    assert unknown["mapped_by"] is None
    assert unknown["header"] == list(SHOP_HEADER)
    assert len(unknown["rows"]) == 2
    assert all(row["fields"] is None for row in unknown["rows"])

    shop_headers = dict(zip(map(norm_header, SHOP_HEADER), FIELDS, strict=True))
    remembered, = build_intake(read, shop_headers)["tables"]
    assert (remembered["kind"], remembered["mapped_by"]) == ("spec", "shop")
    assert remembered["mapping"] == MAPPING

    mapping = MAPPING.copy()
    apply_mapping(unknown, mapping)
    assert (unknown["kind"], unknown["mapped_by"]) == ("spec", "human")
    assert unknown["mapping"] == mapping
    mapping.clear()
    assert unknown["mapping"] == MAPPING

    known = build_intake(read_pdf((FIXTURES / "two-marks.pdf").read_bytes()))["tables"][0]
    assert [r["fields"] for r in unknown["rows"]] == [r["fields"] for r in known["rows"]]
    assert unknown["rows"] == remembered["rows"]


def test_continuation_keeps_first_row_of_next_page():
    data = build_intake(read_pdf((FIXTURES / "continuation.pdf").read_bytes()))
    table, = data["tables"]
    assert (table["page"], table["mark"], table["kind"]) == (1, "Ф1", "spec")
    assert [(row["id"], row["fields"]["position"]) for row in table["rows"]] == [
        ("t1r1", "1"), ("t1r2", "2"), ("t1r3", "3"), ("t1r4", "4"),
    ]
    assert [row["page"] for row in table["rows"]] == [1, 1, 2, 2]


def test_reads_mark_from_stamp_when_title_has_no_mark():
    table, = build_intake(read_pdf((FIXTURES / "stamp-mark.pdf").read_bytes()))["tables"]
    assert (table["title"], table["mark"]) == ("", "Ф1")


@pytest.mark.parametrize(("title", "stamp_lines", "mark"), [
    ("Спецификация", ("Марка Ф1", "марка: Ф1"), "Ф1"),
    ("Спецификация", ("Марка Ф1", "Марка Ф2"), None),
    ("Спецификация", ("Марка Ф1 и марка Ф2",), None),
    ("Марка Ф3", ("Марка Ф1", "Марка Ф2"), "Ф3"),
])
def test_stamp_mark_is_used_only_when_unambiguous_and_needed(title, stamp_lines, mark):
    data = build_intake(PdfRead(1, (), (
        RawTable(1, title, (HEADER, PART), col_x=COL_X, stamp_lines=stamp_lines),
    )))
    table, = data["tables"]
    assert table["mark"] == mark
    assert intake_flags(data) == [Flag("mark_missing" if mark is None else "mark_count_missing", True, "t1", None, 1)]


def test_same_height_titles_use_their_own_mark_sources():
    data = build_intake(read_pdf((FIXTURES / "side-by-side.pdf").read_bytes()))
    assert [(table["kind"], table["title"], table["mark"]) for table in data["tables"]] == [
        ("spec", "Спецификация стали", "Ф1"), ("spec", "Марка Ф2", "Ф2"),
    ]
    assert [table["mark_count"] for table in data["tables"]] == [None, None]


def test_recognizes_mark_in_title_wider_than_narrow_grid():
    table, = build_intake(read_pdf((FIXTURES / "total-only.pdf").read_bytes()))["tables"]
    assert (table["kind"], table["title"], table["mark"]) == ("spec", "Спецификация стали. Марка Ф1", "Ф1")


@pytest.mark.parametrize(("titles", "stamps", "marks"), [
    (("", "Марка Ф2"), ((), ()), ("Ф1", "Ф2")),
    (("", ""), ((), ()), (None, None)),
    (("", "Марка Ф1"), ((), ()), (None, "Ф1")),
    (("", "Марка Ф2"), (("Марка Ф3", "Марка Ф4"), ()), (None, "Ф2")),
])
def test_page_stamp_only_supplies_a_mark_to_an_unambiguous_table(titles, stamps, marks):
    read = PdfRead(1, (), tuple(
        RawTable(1, title, (HEADER, PART), stamp_lines=lines) for title, lines in zip(titles, stamps, strict=True)
    ), page_stamp_lines={1: ("Марка Ф1",)})
    assert tuple(table["mark"] for table in build_intake(read)["tables"]) == marks


def test_headerless_grid_after_own_specification_remains_separate():
    data = build_intake(read_pdf((FIXTURES / "continuation-after-own.pdf").read_bytes()))
    first, second, unknown = data["tables"]
    assert (first["mark"], second["mark"]) == ("Ф1", "Ф2")
    assert [row["fields"]["position"] for row in first["rows"]] == ["1", "2"]
    assert [(row["page"], row["fields"]["position"]) for row in second["rows"]] == [(2, "1"), (2, "2")]
    assert (unknown["page"], unknown["kind"], unknown["mark"], unknown["mapping"]) == (2, "unknown", None, None)
    assert unknown["header"] == [""] * len(HEADER)
    assert [(row["page"], row["cells"][0], row["fields"]) for row in unknown["rows"]] == [
        (2, "3", None), (2, "4", None),
    ]


def test_unknown_header_below_specification_on_same_sheet_remains_a_header():
    first, unknown = build_intake(PdfRead(1, (), (
        RawTable(1, "Марка Ф1", (HEADER, PART), col_x=COL_X),
        RawTable(1, "", (SHOP_HEADER, PART), col_x=COL_X),
    )))["tables"]
    assert len(first["rows"]) == 1
    assert (unknown["kind"], unknown["mapping"], unknown["mark"]) == ("unknown", None, None)
    assert unknown["header"] == list(SHOP_HEADER)
    row, = unknown["rows"]
    assert row["cells"] == list(PART)
    assert row["fields"] is None


@pytest.mark.parametrize("first_grid", [(SHOP_HEADER, PART), (("Справка",) * len(HEADER),)])
def test_only_the_first_grid_on_the_page_can_continue_a_table(first_grid):
    first, *separate = build_intake(PdfRead(2, (), (
        RawTable(1, "Марка Ф1", (HEADER, PART), col_x=COL_X),
        RawTable(2, "Вставка", first_grid, col_x=COL_X),
        RawTable(2, "", (PART,), col_x=COL_X),
    )))["tables"]
    assert [row["page"] for row in first["rows"]] == [1]
    assert len(separate) == (2 if first_grid[0] == SHOP_HEADER else 1)
    assert all(table["kind"] == "unknown" for table in separate)
    assert separate[-1]["rows"][0]["cells"] == list(PART)


def test_own_header_invalidates_previous_page_even_when_its_columns_do_not_match():
    shifted = tuple(x + 10 for x in COL_X)
    first, second, third = build_intake(PdfRead(2, (), (
        RawTable(1, "Марка Ф1", (HEADER, PART), col_x=COL_X),
        RawTable(2, "Марка Ф2", (HEADER, PART), col_x=shifted),
        RawTable(2, "", (PART,), col_x=COL_X),
    )))["tables"]
    assert [table["kind"] for table in (first, second, third)] == ["spec", "spec", "unknown"]
    assert all(len(table["rows"]) == 1 for table in (first, second, third))


def test_normalizes_shop_header_only_once_per_build(monkeypatch):
    from bulat.intake import headers

    calls = []
    normalize = headers.norm_header

    def record(text):
        if text == "Словарь цеха":
            calls.append(text)
        return normalize(text)

    monkeypatch.setattr(headers, "norm_header", record)
    data = build_intake(read_pdf((FIXTURES / "two-marks.pdf").read_bytes()), {"Словарь цеха": "profile"})
    assert len(data["tables"]) == 2
    assert calls == ["Словарь цеха"]


def test_continuation_chains_and_extracts_declared_total_from_its_column():
    data = build_intake(PdfRead(3, (), (
        RawTable(1, "Марка А1", (HEADER, PART), col_x=COL_X),
        RawTable(2, "", (PART,), col_x=tuple(x + 3 for x in COL_X)),
        RawTable(3, "", (PART, ("", "ИтОгО (3 строки)", "8", "", "", "", "", "3 053,88")),
                 col_x=tuple(x + 6 for x in COL_X)),
    )))
    table, = data["tables"]
    assert [row["id"] for row in table["rows"]] == ["t1r1", "t1r2", "t1r3"]
    assert table["declared_total"] == "3053.88"


@pytest.mark.parametrize(
    ("page", "title", "rows"),
    [(3, "", (PART,)), (2, "Другая ведомость", (PART,)),
     (2, "", (HEADER, PART)), (2, "", (PART[:-1],))],
)
def test_does_not_join_gaps_titled_tables_headers_or_different_widths(page, title, rows):
    data = build_intake(PdfRead(3, (), (
        RawTable(1, "Марка А1", (HEADER, PART), col_x=COL_X),
        RawTable(page, title, rows, col_x=COL_X[:len(rows[0])]),
    )))
    first, second = data["tables"]
    assert len(first["rows"]) == len(second["rows"]) == 1


@pytest.mark.parametrize("col_x", [tuple(x + 20 for x in COL_X), (*COL_X[:-1], COL_X[-1] + 20)])
def test_does_not_join_table_with_shifted_columns(col_x):
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Марка А1", (HEADER, PART), col_x=COL_X),
        RawTable(2, "", (PART,), col_x=col_x),
    )))
    first, second = data["tables"]
    assert len(first["rows"]) == 1
    assert second["kind"] == "unknown"
    assert second["rows"][0]["cells"] == list(PART)


def test_discards_text_table_before_trying_to_join_it():
    data = build_intake(PdfRead(2, (), (
        RawTable(1, "Марка А1", (HEADER, PART), col_x=COL_X),
        RawTable(2, "", (("Справка", "Пояснение", "", "", "", "", "", ""),), col_x=COL_X),
    )))
    table, = data["tables"]
    row, = table["rows"]
    assert row["cells"] == list(PART)


def test_declared_total_without_mapped_total_uses_last_nonempty_cell():
    rows = (HEADER[:-1], PART[:-1], ("Итого (3 строки)", "8", "1 017,96", "", "", "", ""))
    table, = build_intake(PdfRead(1, (), (RawTable(1, "", rows),)))["tables"]
    assert table["declared_total"] == "1017.96"


def test_manual_mapping_rechecks_declared_total_in_mapped_column():
    rows = (SHOP_HEADER, PART, ("Итого (3 строки)", "", "", "", "", "", "1 017,96", ""))
    table, = build_intake(PdfRead(1, (), (RawTable(1, "", rows),)))["tables"]
    assert table["declared_total"] == "1017.96"
    apply_mapping(table, MAPPING)
    assert table["declared_total"] is None


def test_repeated_mapping_keeps_vision_edits_and_changed_fields_require_confirmation_again():
    same_numbers = (*PART[:4], "4", *PART[5:])
    table, = build_intake(PdfRead(1, (), (RawTable(1, "", (HEADER, PART, same_numbers)),)))["tables"]
    edited, unchanged = table["rows"]
    for row in table["rows"]:
        row.update(origin="vision", edited=True, confirmed=True)
    edited["fields"]["length"] = "1500"

    apply_mapping(table, MAPPING)
    assert table["mapped_by"] == "human"
    assert edited["fields"]["length"] == "1500"
    assert (edited["edited"], edited["confirmed"]) == (True, True)
    assert (unchanged["edited"], unchanged["confirmed"]) == (True, True)

    swapped = {**MAPPING, "length": MAPPING["quantity"], "quantity": MAPPING["length"]}
    apply_mapping(table, swapped)
    assert edited["fields"]["length"] == "4"
    assert edited["fields"]["quantity"] == "1450"
    assert (edited["edited"], edited["confirmed"]) == (False, False)
    assert edited["cells"] == list(PART)
    assert (unchanged["edited"], unchanged["confirmed"]) == (False, True)


def test_keeps_malformed_number_and_ignores_table_without_numbers():
    part = (*PART[:4], "1.450,5", *PART[5:])
    data = build_intake(PdfRead(1, (), (
        RawTable(1, "Справка", (("Документ", "Тип"), ("Текст", "Пояснение"))),
        RawTable(1, "", (HEADER, part)),
    )))
    table, = data["tables"]
    row, = table["rows"]
    assert row["fields"]["length"] == "1.450,5"


@pytest.mark.parametrize("name", ["Длина, мм", "  ДЛИНА\u00a0ММ.", "L,мм"])
def test_column_aliases_allow_missing_standard_and_either_mass_column(name):
    assert norm_header("  ГоСт.\u00a0профиля\n") == "гостпрофиля"
    assert map_columns(("№ поз.", "Сечение", "Марка", name, "шт.", "Общая масса")) == (
        {"position": 0, "profile": 1, "steel": 2, "length": 3, "quantity": 4, "total": 5}, "dictionary",
    )
    assert map_columns(("Поз", "Позиция", "Профиль", "Сталь", name, "Кол", "Масса ед.")) == (None, None)


@pytest.mark.parametrize(("title", "mark"), [
    ("Спецификация стали. Марка Ф1", "Ф1"), ("мАрКа: Ф-2.1", "Ф-2.1"),
    ("Ведомость Ф1", None), ("Подмарка Ф1", None), ("Марка", None),
])
def test_mark_from_title_uses_a_whole_word(title, mark):
    assert mark_from_title(title) == mark
