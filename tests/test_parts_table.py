from decimal import Decimal
from io import BytesIO

import pytest
from openpyxl import Workbook

from bulat.demo.kmd_package import FILES, build_package
from bulat.errors import PartsImportError
from bulat.imports.estimate_table import RowError
from bulat.imports.parts_table import parse_parts_table


HEADER = [
    "Позиция",
    "Профиль",
    "ГОСТ профиля",
    "Марка стали",
    "Длина, мм",
    "Кол-во",
    "Масса детали, кг",
    "Отправочные марки",
]


def _xlsx(rows: list[list[object]]) -> bytes:
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    buf = BytesIO()
    book.save(buf)
    book.close()
    return buf.getvalue()


def test_parses_demo_package():
    parts = parse_parts_table(build_package()[FILES["parts"]], "p.xlsx")

    assert len(parts) == 17
    by_pos = {part.position: part for part in parts}
    assert by_pos[13].quantity == 160
    assert by_pos[13].marks == (("П1", 96), ("П2", 24), ("РС1", 40))
    assert by_pos[6].length_mm == 12_300


def test_skips_title_block_blank_rows_and_total():
    rows = [
        ["Ведомость деталей"],
        ["Заказ: ДЕМО-002"],
        [],
        HEADER,
        [1, "I30Б1", "ГОСТ Р 57837-2017", "С355", 8400, 2, 276.36, "К1 (2)"],
        [],
        [2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 4, 25.12, "К1 (4)"],
        ["Итого", None, None, None, None, 6, None],
    ]
    parts = parse_parts_table(_xlsx(rows), "parts.xlsx")

    assert len(parts) == 2
    assert [p.position for p in parts] == [1, 2]


def test_numbers_as_text():
    header_no_marks = HEADER[:-1]
    rows = [
        header_no_marks,
        ["1", "Швеллер 20П", "ГОСТ 8240-97", "С255", "5 980", "48", "110,03"],
        ["2", "Швеллер 20П", "ГОСТ 8240-97", "С255", "6\xa0020", "12", "110.77"],
    ]
    parts = parse_parts_table(_xlsx(rows), "parts.xlsx")

    assert parts[0].length_mm == 5980
    assert parts[0].weight_kg == Decimal("110.03")
    assert parts[0].marks == ()
    assert parts[1].length_mm == 6020


def test_row_errors_carry_row_numbers():
    with pytest.raises(PartsImportError) as no_hdr:
        parse_parts_table(_xlsx([["Заголовок"], ["прочее"]]), "bad.xlsx")
    assert no_hdr.value.code == "parts_import_error"
    assert no_hdr.value.errors == [RowError(0, "header_missing")]

    rows = [
        ["Титул"],
        HEADER,
        [1, "I30Б1", "ГОСТ", "С355", 6000, 2, 100, "К1 (2)"],      # row 3: ok
        ["1.5", "I30Б1", "ГОСТ", "С355", 6000, 2, 100, "К1 (2)"],  # row 4: bad_position
        [2, "", "ГОСТ", "С355", 6000, 2, 100, "К1 (2)"],           # row 5: profile_missing
        [3, "I30Б1", "ГОСТ", "", 6000, 2, 100, "К1 (2)"],          # row 6: steel_missing
        [4, "I30Б1", "ГОСТ", "С355", 0, 2, 100, "К1 (2)"],         # row 7: bad_length (0)
        [5, "I30Б1", "ГОСТ", "С355", 10.5, 2, 100, "К1 (2)"],      # row 8: bad_length (fractional)
        [6, "I30Б1", "ГОСТ", "С355", 6000, 0, 100, ""],            # row 9: bad_quantity
        [7, "I30Б1", "ГОСТ", "С355", 6000, 2, 0, "К1 (2)"],        # row 10: bad_weight
        [1, "I30Б1", "ГОСТ", "С355", 6000, 2, 100, "К1 (2)"],      # row 11: duplicate_position
        [8, "I30Б1", "ГОСТ", "С355", 6000, 5, 100, "К1 (2)"],      # row 12: marks_mismatch
    ]
    with pytest.raises(PartsImportError) as exc:
        parse_parts_table(_xlsx(rows), "errors.xlsx")

    assert exc.value.errors == [
        RowError(4, "bad_position"),
        RowError(5, "profile_missing"),
        RowError(6, "steel_missing"),
        RowError(7, "bad_length"),
        RowError(8, "bad_length"),
        RowError(9, "bad_quantity"),
        RowError(10, "bad_weight"),
        RowError(11, "duplicate_position"),
        RowError(12, "marks_mismatch"),
    ]


def test_not_xlsx_refused():
    with pytest.raises(PartsImportError) as exc:
        parse_parts_table(b"a;b;c\n", "p.csv")

    assert exc.value.code == "parts_import_error"
    assert exc.value.errors == [RowError(1, "unsupported_format")]


def test_column_limits_enforced():
    header_no_marks = HEADER[:-1]

    # Граничные допустимые значения принимаются.
    valid_rows = [
        header_no_marks,
        [1, "A" * 128, "G" * 128, "S" * 64, 2_147_483_647, 2_147_483_647, "9999999.999"],
        [2, "Швеллер 20П", "ГОСТ", "С255", 5000, 1, "10.1230"],
    ]
    parsed = parse_parts_table(_xlsx(valid_rows), "valid_limits.xlsx")
    assert len(parsed) == 2
    assert parsed[0].weight_kg == Decimal("9999999.999")
    assert parsed[1].weight_kg == Decimal("10.1230")

    bad_rows = [
        header_no_marks,
        [1, "A" * 129, "ГОСТ", "С255", 6000, 1, "10"],                 # row 2: profile > 128
        [2, "Швеллер", "G" * 129, "С255", 6000, 1, "10"],              # row 3: standard > 128
        [3, "Швеллер", "ГОСТ", "S" * 65, 6000, 1, "10"],               # row 4: steel > 64
        [4, "Швеллер", "ГОСТ", "С255", 2_147_483_648, 1, "10"],        # row 5: length > int4 max
        [5, "Швеллер", "ГОСТ", "С255", 6000, 2_147_483_648, "10"],     # row 6: quantity > int4 max
        [6, "Швеллер", "ГОСТ", "С255", 6000, 1, "10.1234"],            # row 7: weight > 3 decimal places
        [7, "Швеллер", "ГОСТ", "С255", 6000, 1, "10000000"],           # row 8: weight >= 10_000_000
    ]
    with pytest.raises(PartsImportError) as exc:
        parse_parts_table(_xlsx(bad_rows), "bad_limits.xlsx")

    assert exc.value.code == "parts_import_error"
    assert exc.value.errors == [
        RowError(2, "profile_too_long"),
        RowError(3, "standard_too_long"),
        RowError(4, "steel_too_long"),
        RowError(5, "length_too_large"),
        RowError(6, "quantity_too_large"),
        RowError(7, "weight_too_precise"),
        RowError(8, "weight_too_large"),
    ]


def test_duplicate_and_marks_errors_keep_their_order_with_invalid_fields():
    rows = [
        HEADER,
        [1, "", "ГОСТ", "С355", 1000, 2, 10, "К1 (1)"],
        [1, "Труба", "ГОСТ", "С355", 0, 2, 10, "К1 (1)"],
        [2, "Труба", "ГОСТ", "С355", 1000, 0, 10, "К1 (1)"],
        [3, "Труба", "ГОСТ", "С355", 1000, 2_147_483_648, 10, "К1 (1)"],
        [4, "Труба", "ГОСТ", "С355", 1000, 0, 10, "К1"],
    ]

    with pytest.raises(PartsImportError) as exc:
        parse_parts_table(_xlsx(rows), "errors.xlsx")

    assert exc.value.errors == [
        RowError(2, "profile_missing"),
        RowError(2, "marks_mismatch"),
        RowError(3, "duplicate_position"),
        RowError(3, "bad_length"),
        RowError(3, "marks_mismatch"),
        RowError(4, "bad_quantity"),
        RowError(5, "quantity_too_large"),
        RowError(6, "bad_quantity"),
        RowError(6, "marks_mismatch"),
    ]
