from io import BytesIO
from pathlib import Path

import pytest
from pdfplumber.page import Page
from pdfplumber.table import Table
from reportlab.pdfgen.canvas import Canvas

from bulat.errors import ProjectFileInvalid
from bulat.intake import pdf_tables
from bulat.intake.flags import Flag, intake_flags
from bulat.intake.pdf_tables import PdfRead, RawTable, read_pdf
from bulat.intake.recognize import build_intake


FIXTURES = Path(__file__).parent / "data" / "intake"
HEADER = (
    "Поз.", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во",
    "Масса ед., кг", "Масса общ., кг",
)
TUBE = ("1", "Труба 140x140x5", "ГОСТ 30245-2003", "С355", "12300", "1", "254,49", "254,49")
ANGLE_F1 = ("2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1 450", "4", "9,99", "39,96")
BEAM = ("1", "Двутавр 20Б1", "ГОСТ Р 57837-2017", "С355", "5950", "2", "126,14", "252,28")
ANGLE_F2 = ("2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1450", "2", "9,99", "19,98")


def fixture_pdf(name: str) -> bytes:
    return (FIXTURES / name).read_bytes()


def assert_read_error(data: bytes, reason: str, **limits) -> None:
    with pytest.raises(ProjectFileInvalid) as failure:
        read_pdf(data, **limits)
    assert failure.value.code == "project_file_invalid"
    assert failure.value.http_status == 422
    assert failure.value.detail == {"reason": reason}


def test_reads_two_mark_tables_as_raw_cells():
    result = read_pdf(fixture_pdf("two-marks.pdf"))

    assert isinstance(result, PdfRead)
    assert result.pages == 2
    assert result.unread_pages == ()
    assert len(result.tables) == 2
    first, second = result.tables
    assert isinstance(first, RawTable)
    assert (first.page, second.page) == (1, 2)
    assert "Ф1" in first.title
    assert "Ф2" in second.title
    assert first.rows == (HEADER, TUBE, ANGLE_F1, ("", "", "", "", "", "", "Итого:", "294,45"))
    assert second.rows == (HEADER, BEAM, ANGLE_F2, ("", "", "", "", "", "", "Итого:", "272,26"))


def test_marks_image_only_page_unread():
    result = read_pdf(fixture_pdf("scan-page.pdf"))

    assert result.pages == 2
    assert result.unread_pages == (2,)
    assert len(result.tables) == 1
    assert result.tables[0].page == 1


def test_keeps_continuation_as_separate_untitled_table():
    result = read_pdf(fixture_pdf("continuation.pdf"))

    assert result.unread_pages == ()
    assert len(result.tables) == 2
    first, continuation = result.tables
    assert (continuation.page, continuation.title) == (2, "")
    assert continuation.rows == (
        ("3", "-10x200", "ГОСТ 19903-2015", "С255", "300", "6", "4,71", "28,26"),
        ("4", "Швеллер 16П", "ГОСТ 8240-97", "С255", "2400", "2", "34,08", "68,16"),
    )
    assert len(continuation.col_x) == 8
    assert continuation.col_x == first.col_x


def test_rejects_encrypted_pdf():
    assert_read_error(fixture_pdf("encrypted.pdf"), "encrypted")


def test_rejects_non_pdf():
    assert_read_error(b"not a pdf", "not_pdf")


def test_rejects_truncated_pdf():
    data = fixture_pdf("two-marks.pdf")
    assert_read_error(data[:len(data) // 2], "damaged")


@pytest.mark.parametrize(
    ("limits", "reason"),
    [
        ({"max_pages": 1}, "too_many_pages"),
        ({"max_rows": 2}, "too_many_rows"),
        ({"max_rows": 7}, "too_many_rows"),
        ({"budget_s": 0}, "read_timeout"),
    ],
)
def test_rejects_pdf_over_limit(limits, reason):
    assert_read_error(fixture_pdf("two-marks.pdf"), reason, **limits)


def test_accepts_pdf_at_page_and_row_limits():
    result = read_pdf(fixture_pdf("two-marks.pdf"), max_pages=2, max_rows=8)

    assert result.pages == 2
    assert sum(len(table.rows) for table in result.tables) == 8


@pytest.mark.parametrize(("title_y", "expected"), [(144, "Title"), (191, "Title"), (215, ""), (27, "")])
def test_reads_nearby_title_and_flattens_cells(title_y, expected):
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(250, 250))
    pdf.rect(50, 45, 150, 85)
    pdf.line(50, 85, 200, 85)
    pdf.line(115, 85, 115, 130)
    pdf.drawString(55, title_y, "Title")
    pdf.drawString(60, 110, "Line 1")
    pdf.drawString(60, 95, "Line 2")
    pdf.drawString(120, 100, "Value")
    pdf.drawString(60, 60, "Merged")
    pdf.save()

    stamp_lines = ("Title",) if title_y < 45 else ()
    assert read_pdf(buffer.getvalue()).tables == (
        RawTable(1, expected, (("Line 1 Line 2", "Value"), ("Merged", "")), col_x=(50, 115), stamp_lines=stamp_lines),
    )


def test_checks_row_limit_before_extracting_cells(monkeypatch):
    def extract(_table):
        pytest.fail("Table cells were extracted after the row limit")

    monkeypatch.setattr(Table, "extract", extract)

    assert_read_error(fixture_pdf("two-marks.pdf"), "too_many_rows", max_rows=2)


def test_stops_counting_rows_immediately_at_the_limit(monkeypatch):
    class OversizedGrid:
        @property
        def cells(self):
            yield (0, 0, 1, 1)
            yield (0, 1, 1, 2)
            pytest.fail("Cell iteration continued after the row limit")

    monkeypatch.setattr(Page, "find_tables", lambda *args: [OversizedGrid()])
    assert_read_error(fixture_pdf("two-marks.pdf"), "too_many_rows", max_rows=1)


def test_checks_page_char_limit_before_building_grids(monkeypatch):
    def find_tables(*args):
        pytest.fail("Grids were built after the character limit")

    monkeypatch.setenv("BULAT_PROJECT_PAGE_CHARS", "10")
    monkeypatch.setattr(Page, "find_tables", find_tables)
    assert_read_error(fixture_pdf("two-marks.pdf"), "too_large")


@pytest.mark.parametrize("text_layer", [True, False])
def test_checks_combined_page_object_limit_before_building_grids(monkeypatch, text_layer):
    buffer = BytesIO()
    pdf = Canvas(buffer)
    pdf.line(50, 50, 90, 50)
    pdf.rect(50, 90, 40, 40)
    pdf.bezier(50, 150, 60, 170, 80, 170, 90, 150)
    if text_layer:
        pdf.drawString(50, 200, "Demo")
    pdf.save()

    monkeypatch.setenv("BULAT_PROJECT_PAGE_OBJECTS", "3")
    assert read_pdf(buffer.getvalue()).unread_pages == (() if text_layer else (1,))

    def find_tables(*args):
        pytest.fail("Grids were built after the graphic object limit")

    monkeypatch.setenv("BULAT_PROJECT_PAGE_OBJECTS", "2")
    monkeypatch.setattr(Page, "find_tables", find_tables)
    assert_read_error(buffer.getvalue(), "too_large")


def test_preserves_memory_error_wrapped_by_pdfplumber(monkeypatch):
    def load_document(*args, **kwargs):
        raise MemoryError

    monkeypatch.setattr(pdf_tables.pdfplumber.pdf, "PDFDocument", load_document)
    assert_read_error(fixture_pdf("two-marks.pdf"), "too_large")


def test_stamp_text_is_separate_from_table_title():
    result = read_pdf(fixture_pdf("stamp-mark.pdf"))
    table, = result.tables
    assert table.title == ""
    assert table.stamp_lines == ()
    assert result.page_stamp_lines == {1: ("Марка Ф1",)}


def test_titles_on_the_same_height_stay_above_their_own_grids():
    result = read_pdf(fixture_pdf("side-by-side.pdf"))
    left, right = result.tables
    assert left.col_x[-1] < right.col_x[0]
    assert (left.title, right.title) == ("Спецификация стали", "Марка Ф2")
    assert (left.stamp_lines, right.stamp_lines) == ((), ("Марка Ф1",))
    assert result.page_stamp_lines == {1: ("Марка Ф1",)}


def test_stamp_used_as_page_fallback_still_requires_a_review_decision():
    data = build_intake(read_pdf(fixture_pdf("side-by-side.pdf")))
    left, right = data["tables"]
    assert (left["mark"], right["mark"]) == ("Ф1", "Ф2")
    right["mark_count"] = 2
    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("mark_count_missing", True, "t1", None, 1),
    ]

    left.update(mark=None, no_mark=True)
    assert [flag for flag in intake_flags(data) if flag.blocking] == [
        Flag("double_count", True, "t1", None, 1),
    ]


def test_reads_entire_title_of_narrow_table():
    table, = read_pdf(fixture_pdf("total-only.pdf")).tables
    assert table.title == "Спецификация стали. Марка Ф1"


@pytest.mark.parametrize("is_stamp", [False, True])
def test_segment_spanning_two_grids_goes_to_the_one_with_larger_overlap(is_stamp):
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(500, 300))
    for x in (50, 190):
        pdf.rect(x, 170, 105, 60)
        pdf.line(x, 200, x + 105, 200)
    pdf.setFont("Courier", 10)
    y = 140 if is_stamp else 260
    pdf.drawString(5, y, "Margin")
    pdf.drawString(137, y, "Long caption for right grid")
    pdf.save()

    result = read_pdf(buffer.getvalue())
    left, right = result.tables
    assert (left.title, right.title) == (("", "") if is_stamp else ("", "Long caption for right grid"))
    assert (left.stamp_lines, right.stamp_lines) == ((), ("Long caption for right grid",) if is_stamp else ())
    assert result.page_stamp_lines == {}


@pytest.mark.parametrize(("font_size", "gap", "expected"), [
    (10, 18, "A B"), (10, 19, "A"), (5, 12, "A B"), (5, 13, "A"),
])
def test_title_splits_only_above_the_gap_limit(font_size, gap, expected):
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(250, 250))
    pdf.rect(50, 45, 20, 85)
    pdf.line(50, 85, 70, 85)
    pdf.setFont("Courier", font_size)
    pdf.drawString(60, 150, "A")
    pdf.drawString(60 + pdf.stringWidth("A") + gap, 150, "B")
    pdf.save()

    table, = read_pdf(buffer.getvalue()).tables
    assert table.title == expected


def test_title_in_lower_right_quarter_is_not_also_a_stamp_for_another_grid():
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(500, 300))
    for x, y, width in ((300, 160, 150), (330, 40, 60)):
        pdf.rect(x, y, width, 40)
        pdf.line(x, y + 20, x + width, y + 20)
    pdf.drawString(310, 110, "Title of lower table")
    pdf.save()

    result = read_pdf(buffer.getvalue())
    upper, lower = result.tables
    assert lower.title == "Title of lower table"
    assert upper.stamp_lines == lower.stamp_lines == ()
    assert result.page_stamp_lines == {}


def test_titles_on_different_heights_stay_above_their_own_grids():
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(500, 300))
    for x in (50, 300):
        pdf.rect(x, 170, 150, 60)
        pdf.line(x, 200, x + 150, 200)
    pdf.drawString(55, 260, "Left title")
    pdf.drawString(305, 245, "Right title")
    pdf.save()

    left, right = read_pdf(buffer.getvalue()).tables
    assert (left.title, right.title) == ("Left title", "Right title")


def test_stamp_keeps_only_words_in_the_lower_right_quarter_above_last_grid_bottom():
    buffer = BytesIO()
    pdf = Canvas(buffer, pagesize=(500, 300))
    pdf.rect(50, 45, 150, 110)
    pdf.line(50, 100, 200, 100)
    pdf.drawString(30, 125, "Note")
    pdf.drawString(300, 125, "Stamp text")
    pdf.save()

    result = read_pdf(buffer.getvalue())
    table, = result.tables
    assert table.stamp_lines == ()
    assert result.page_stamp_lines == {1: ("Stamp text",)}


def test_checks_time_before_reading_next_page(monkeypatch):
    now = 0.0
    pages_read = []
    find_tables = Page.find_tables

    def read_tables(page, *args, **kwargs):
        nonlocal now
        pages_read.append(page.page_number)
        now = 2.0
        return find_tables(page, *args, **kwargs)

    monkeypatch.setattr(pdf_tables, "monotonic", lambda: now)
    monkeypatch.setattr(Page, "find_tables", read_tables)

    assert_read_error(fixture_pdf("two-marks.pdf"), "read_timeout", budget_s=1.0)
    assert pages_read == [1]
