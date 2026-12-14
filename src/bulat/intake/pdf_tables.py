"""Извлекает ячейки таблиц с сеткой из текстового слоя PDF."""

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from io import BytesIO
from os import getenv
from time import monotonic

import pdfplumber
from pdfminer.pdfdocument import PDFEncryptionError
from pdfminer.pdfpage import PDFPage
from pdfplumber.page import Page
from pdfplumber.pdf import PDF
from pdfplumber.utils import DEFAULT_Y_TOLERANCE, cluster_objects, get_bbox_overlap, obj_to_bbox
from pdfplumber.utils.exceptions import PdfminerException

from bulat.errors import ProjectFileInvalid


DEFAULT_READ_SECONDS = 30.0
MAX_PAGE_CHARS = 200_000
MAX_PAGE_OBJECTS = 50_000

_Box = tuple[float, float, float, float]


@dataclass(frozen=True)
class RawTable:
    page: int
    title: str
    rows: tuple[tuple[str, ...], ...]
    col_x: tuple[float, ...] = ()
    stamp_lines: tuple[str, ...] = ()


@dataclass(frozen=True)
class PdfRead:
    pages: int
    unread_pages: tuple[int, ...]
    tables: tuple[RawTable, ...]
    page_stamp_lines: dict[int, tuple[str, ...]] = field(default_factory=dict)


def _check_budget(deadline: float) -> None:
    if monotonic() >= deadline:
        raise ProjectFileInvalid("read_timeout")


def _text_segment(words: list[dict]) -> tuple[_Box, str]:
    bbox = (
        words[0]["x0"], min(word["top"] for word in words),
        max(word["x1"] for word in words), max(word["bottom"] for word in words),
    )
    return bbox, " ".join(word["text"] for word in words)


def _text_segments(words: list[dict]) -> Iterator[tuple[_Box, str]]:
    for line in cluster_objects(words, "top", DEFAULT_Y_TOLERANCE):
        ordered = sorted(line, key=lambda word: word["x0"])
        width = sum(word["x1"] - word["x0"] for word in ordered)
        characters = sum(len(word["text"]) for word in ordered)
        gap_limit = max(3 * width / max(1, characters), 12)
        start = 0
        for index, word in enumerate(ordered[1:], start=1):
            if word["x0"] - ordered[index - 1]["x1"] > gap_limit:
                yield _text_segment(ordered[start:index])
                start = index
        yield _text_segment(ordered[start:])


def _title_floor(bbox: _Box, grid_boxes: list[_Box]) -> float:
    left, top, right, _ = bbox
    return max(
        (bottom for x0, _, x1, bottom in grid_boxes if top - 60 < bottom <= top and x0 < right and x1 > left),
        default=top - 60,
    )


def _best_overlap(bbox: _Box, candidates: Iterable[tuple[int, _Box]]) -> int | None:
    left, _, right, _ = bbox
    best_width = 0.0
    owner = None
    for index, (x0, _, x1, _) in candidates:
        width = min(right, x1) - max(left, x0)
        if width > best_width:
            best_width, owner = width, index
        elif width == best_width:
            owner = None
    return owner


def _table_text(
    words: list[dict], grid_boxes: list[_Box], page_box: _Box,
) -> tuple[list[str], list[list[str]], tuple[str, ...]]:
    title_floors = [_title_floor(bbox, grid_boxes) for bbox in grid_boxes]
    title_choices = [(float("-inf"), "") for _ in grid_boxes]
    stamps: list[list[str]] = [[] for _ in grid_boxes]
    page_stamp = []
    last_bottom = max(bbox[3] for bbox in grid_boxes)
    left, top, right, bottom = page_box
    mid_x, mid_y = (left + right) / 2, (top + bottom) / 2

    for bbox, value in _text_segments(words):
        x0, y0, _, y1 = bbox
        owner = _best_overlap(bbox, (
            (index, grid) for index, grid in enumerate(grid_boxes) if title_floors[index] <= y1 <= grid[1]
        ))
        if owner is not None:
            if y1 > title_choices[owner][0]:
                title_choices[owner] = y1, value
            continue

        in_page_stamp = x0 >= mid_x and y0 >= mid_y
        if in_page_stamp:
            page_stamp.append(value)
        if y0 >= last_bottom or in_page_stamp:
            owner = _best_overlap(bbox, enumerate(grid_boxes))
            if owner is not None:
                stamps[owner].append(value)

    return [value for _, value in title_choices], stamps, tuple(page_stamp)


def _read_tables(
    pdf: PDF, max_pages: int, max_rows: int, max_page_chars: int, max_page_objects: int, deadline: float,
) -> PdfRead:
    # PDF.pages строит весь список сразу. Ограничиваем обход дерева страниц до чтения текста.
    pages = []
    for pdf_page in PDFPage.create_pages(pdf.doc):
        _check_budget(deadline)
        if len(pages) >= max_pages:
            raise ProjectFileInvalid("too_many_pages")
        pages.append(pdf_page)
    if not pages:
        raise ProjectFileInvalid("damaged")

    unread_pages = []
    tables = []
    page_stamp_lines: dict[int, tuple[str, ...]] = {}
    remaining_rows = max_rows
    for number, pdf_page in enumerate(pages, start=1):
        _check_budget(deadline)
        # Координаты заголовков и ячеек используются только внутри страницы.
        page = Page(pdf, pdf_page, page_number=number, initial_doctop=0)
        try:
            chars = page.chars
            if len(chars) > max_page_chars or sum(len(char["text"]) for char in chars) > max_page_chars:
                raise ProjectFileInvalid("too_large")
            if len(page.lines) + len(page.rects) + len(page.curves) > max_page_objects:
                raise ProjectFileInvalid("too_large")
            if not chars:
                unread_pages.append(number)
                continue

            _check_budget(deadline)
            grids = page.find_tables({"vertical_strategy": "lines", "horizontal_strategy": "lines"})
            _check_budget(deadline)
            if not grids:
                continue

            for grid in grids:
                # pdfplumber группирует строки по верхней координате ячейки.
                row_tops = set()
                for _, top, _, _ in grid.cells:
                    if top not in row_tops:
                        remaining_rows -= 1
                        if remaining_rows < 0:
                            raise ProjectFileInvalid("too_many_rows")
                        row_tops.add(top)

            grid_boxes = [grid.bbox for grid in grids]
            words = []
            for word in page.extract_words():
                word_bbox = obj_to_bbox(word)
                if not any(get_bbox_overlap(word_bbox, bbox) for bbox in grid_boxes):
                    words.append(word)
            titles, stamps, page_stamp = _table_text(words, grid_boxes, page.bbox)
            if page_stamp:
                page_stamp_lines[number] = page_stamp
            for grid, title, stamp_lines in zip(grids, titles, stamps, strict=True):
                _check_budget(deadline)
                rows = tuple(
                    tuple((cell or "").replace("\r\n", " ").replace("\r", " ").replace("\n", " ") for cell in row)
                    for row in grid.extract()
                )
                col_x = tuple(column.bbox[0] for column in grid.columns)
                tables.append(RawTable(number, title, rows, col_x, tuple(stamp_lines)))
        finally:
            page.close()

    _check_budget(deadline)
    return PdfRead(len(pages), tuple(unread_pages), tuple(tables), page_stamp_lines)


def read_pdf(
    data: bytes, *, max_pages: int = 300, max_rows: int = 20_000, budget_s: float = DEFAULT_READ_SECONDS,
) -> PdfRead:
    deadline = monotonic() + budget_s
    if not data.startswith(b"%PDF-"):
        raise ProjectFileInvalid("not_pdf")
    _check_budget(deadline)
    eof = data.rfind(b"%%EOF")
    if eof == -1 or data[eof + len(b"%%EOF"):].strip(b"\0\t\n\f\r "):
        raise ProjectFileInvalid("damaged")

    max_page_chars = int(getenv("BULAT_PROJECT_PAGE_CHARS", str(MAX_PAGE_CHARS)))
    max_page_objects = int(getenv("BULAT_PROJECT_PAGE_OBJECTS", str(MAX_PAGE_OBJECTS)))
    try:
        # Управляем потоком сами: PDF.close() материализует PDF.pages целиком.
        with BytesIO(data) as stream:
            pdf = pdfplumber.open(stream, strict_metadata=True)
            if pdf.doc.encryption is not None:
                raise ProjectFileInvalid("encrypted")
            return _read_tables(pdf, max_pages, max_rows, max_page_chars, max_page_objects, deadline)
    except ProjectFileInvalid:
        raise
    except MemoryError:
        raise ProjectFileInvalid("too_large") from None
    except PDFEncryptionError:
        raise ProjectFileInvalid("encrypted") from None
    except PdfminerException as error:
        cause = error.args[0] if error.args else None
        if isinstance(cause, MemoryError):
            raise ProjectFileInvalid("too_large") from None
        if isinstance(cause, PDFEncryptionError):
            raise ProjectFileInvalid("encrypted") from None
        raise ProjectFileInvalid("damaged") from None
    except Exception:
        raise ProjectFileInvalid("damaged") from None
