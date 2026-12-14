"""Собирает вымышленные PDF и эталонную ведомость для тестов и демо разбора проекта (план 17).

Запуск из корня: uv run python scripts/make_intake_fixtures.py <путь к TTF-шрифту с кириллицей>
Для пересборки только demo-project.pdf добавьте --demo-only.
Для сборки только фикстур финального ревью добавьте --review-only.
Для сборки двух фикстур второй волны финального ревью добавьте --final-fix-only.
Для пересборки только side-by-side.pdf добавьте --side-by-side-only.
Для сборки только части файлов (остальные остаются прежними побайтно) добавьте --only scan-spec demo (имена из ONLY).
Шрифт в репозиторий не кладётся: его подмножество встраивается в PDF. Файлы детерминированы по содержимому таблиц,
но не побайтно (в PDF есть дата создания) — пересобирать только при смене описаний ниже.
"""
import argparse
import io
from pathlib import Path

from openpyxl import Workbook
from PIL import Image as PilImage
from PIL import ImageDraw, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A3, landscape
from reportlab.lib.styles import ParagraphStyle
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.pdfgen.canvas import Canvas
from reportlab.platypus import Image, PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "tests" / "data" / "intake"
DEMO = ROOT / "src" / "bulat" / "demo" / "data"

HEAD = ["Поз.", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во", "Масса ед., кг", "Масса общ., кг"]
ODD_HEAD = ["Номер", "Сортамент", "Документ", "Материал", "Размер", "Штук", "Вес 1", "Вес всего"]
TUBE = ["1", "Труба 140x140x5", "ГОСТ 30245-2003", "С355", "12300", "1", "254,49", "254,49"]
ANGLE_F1 = ["2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1 450", "4", "9,99", "39,96"]
BEAM = ["1", "Двутавр 20Б1", "ГОСТ Р 57837-2017", "С355", "5950", "2", "126,14", "252,28"]
ANGLE_F2 = ["2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1450", "2", "9,99", "19,98"]
PLATE = ["3", "-10x200", "ГОСТ 19903-2015", "С255", "300", "6", "4,71", "28,26"]
CHANNEL = ["4", "Швеллер 16П", "ГОСТ 8240-97", "С255", "2400", "2", "34,08", "68,16"]


# Одинаковая сетка колонок на всех страницах: так продолжение таблицы выглядит в настоящих проектах.
WIDTHS = [40, 150, 130, 80, 80, 60, 90, 90]


def total(value: str) -> list[str]:
    return ["", "", "", "", "", "", "Итого:", value]


F1 = ("Спецификация стали. Марка Ф1", [HEAD, TUBE, ANGLE_F1, total("294,45")])
F2 = ("Спецификация стали. Марка Ф2", [HEAD, BEAM, ANGLE_F2, total("272,26")])
F3_PICTURE = ("Спецификация стали. Марка Ф3", [HEAD, PLATE, CHANNEL])

# Путь к TTF-шрифту для картинок; задаётся в main() из аргумента командной строки.
FONT_PATH: str | None = None
# Ширины колонок картинки-спецификации (px): сумма вместе с полями даёт 2000 px.
PICTURE_WIDTHS = [90, 330, 340, 230, 190, 130, 320, 320]


def picture() -> io.BytesIO:
    """Страница-картинка: таблица нарисована точками, текстового слоя нет."""
    image = PilImage.new("RGB", (1400, 500), "white")
    draw = ImageDraw.Draw(image)
    for y in range(40, 461, 60):
        draw.line((40, y, 1360, y), fill="black", width=2)
    for x in range(40, 1361, 165):
        draw.line((x, 40, x, 460), fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def spec_picture(rows: list[list[str]], title: str) -> io.BytesIO:
    """Таблица со строками rows и заголовком title, нарисованная Pillow: чёрное на белом, шрифт 30 px, ширина 2000 px.
    Текстового слоя у такой картинки нет, читать её может только модель зрения."""
    font = ImageFont.truetype(FONT_PATH, 30)
    margin, title_height, row_height = 25, 90, 70
    width = margin * 2 + sum(PICTURE_WIDTHS)
    height = title_height + row_height * len(rows) + margin
    image = PilImage.new("RGB", (width, height), "white")
    draw = ImageDraw.Draw(image)
    draw.text((margin, 30), title, fill="black", font=font)
    xs = [margin]
    for column in PICTURE_WIDTHS:
        xs.append(xs[-1] + column)
    for number, row in enumerate(rows):
        top = title_height + number * row_height
        for x, cell in zip(xs, row):
            draw.text((x + 10, top + 18), cell, fill="black", font=font)
    for number in range(len(rows) + 1):
        y = title_height + number * row_height
        draw.line((margin, y, xs[-1], y), fill="black", width=2)
    for x in xs:
        draw.line((x, title_height, x, title_height + row_height * len(rows)), fill="black", width=2)
    buffer = io.BytesIO()
    image.save(buffer, format="PNG")
    buffer.seek(0)
    return buffer


def grid_table(rows: list[list[str]], widths=WIDTHS) -> Table:
    table = Table(rows, colWidths=widths[:len(rows[0])])
    table.setStyle(TableStyle([
        ("FONT", (0, 0), (-1, -1), "Fixture", 9),
        ("GRID", (0, 0), (-1, -1), 0.5, colors.black),
    ]))
    return table


def build(path: Path, pages: list, *, encrypt: str | None = None, stamp: str | None = None, widths=WIDTHS) -> None:
    """pages: список страниц; страница — список блоков: (заголовок | None, строки) или "picture"."""
    title_style = ParagraphStyle("title", fontName="Fixture", fontSize=12, spaceAfter=8)
    story = []
    for number, blocks in enumerate(pages):
        if number:
            story.append(PageBreak())
        for block in blocks:
            if block == "picture":
                story.append(Image(picture(), width=700, height=250))
                continue
            if isinstance(block, io.BytesIO):
                width, height = PilImage.open(block).size
                block.seek(0)
                story.append(Image(block, width=1000, height=1000 * height / width))
                continue
            if isinstance(block, Spacer):
                story.append(block)
                continue
            title, rows = block
            if title:
                story.append(Paragraph(title, title_style))
            story.append(grid_table(rows, widths))
    path.parent.mkdir(parents=True, exist_ok=True)
    def draw_stamp(canvas, document):
        if stamp:
            canvas.setFont("Fixture", 12)
            canvas.drawRightString(document.pagesize[0] - 72, 72, stamp)

    document = SimpleDocTemplate(str(path), pagesize=landscape(A3), encrypt=encrypt, title="Вымышленный проект")
    document.build(story, onFirstPage=draw_stamp)
    print("ok", path.relative_to(ROOT), path.stat().st_size)


def reference_xlsx(path: Path) -> None:
    """Эталон для two-marks.pdf при числе марок Ф1 = 2, Ф2 = 3."""
    book = Workbook()
    sheet = book.active
    sheet.append(["Позиция", "Профиль", "ГОСТ профиля", "Марка стали", "Длина, мм", "Кол-во", "Масса детали, кг",
                  "Отправочные марки"])
    sheet.append([1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12300, 2, 254.49, "Ф1 (2)"])
    sheet.append([2, "Уголок 75x6", "ГОСТ 8509-93", "С255", 1450, 14, 9.99, "Ф1 (8); Ф2 (6)"])
    sheet.append([3, "Двутавр 20Б1", "ГОСТ Р 57837-2017", "С355", 5950, 6, 126.14, "Ф2 (6)"])
    book.save(path)
    print("ok", path.relative_to(ROOT))


def build_test_fixtures() -> None:
    build_km_elements()
    build(OUT / "two-marks.pdf", [[F1], [F2]])
    reference_xlsx(OUT / "two-marks.xlsx")
    build(OUT / "unknown-headers.pdf", [[("Спецификация стали. Марка Ф1", [ODD_HEAD, TUBE, ANGLE_F1])]])
    build(OUT / "bad-total.pdf", [[("Спецификация стали. Марка Ф1", [HEAD, TUBE, ANGLE_F1, total("304,45")])]])
    build(OUT / "general-and-marks.pdf", [[("Ведомость деталей", [HEAD, TUBE, ANGLE_F1])], [F1]])
    build(OUT / "continuation.pdf", [[("Спецификация стали. Марка Ф1", [HEAD, TUBE, ANGLE_F1])],
                                     [(None, [PLATE, CHANNEL])]])
    build(OUT / "scan-page.pdf", [[F1], ["picture"]])
    build(OUT / "total-only.pdf", [[("Спецификация стали. Марка Ф1",
                                     [HEAD[:6] + HEAD[7:], TUBE[:6] + TUBE[7:], ANGLE_F1[:6] + ANGLE_F1[7:]])]])
    build(OUT / "encrypted.pdf", [[F1]], encrypt="fixture-password")


def build_scan_spec() -> None:
    """scan-spec.pdf: стр. 1 — таблица Ф1 текстом, стр. 2 — картинка с таблицей Ф3."""
    build(OUT / "scan-spec.pdf", [[F1], [spec_picture(F3_PICTURE[1], F3_PICTURE[0])]])


def build_demo() -> None:
    title, rows = F2
    demo_f2 = (title, [*rows[:-1], total("280,00")])
    build(DEMO / "demo-project.pdf", [[F1], [demo_f2], [spec_picture(F3_PICTURE[1], F3_PICTURE[0])]])


def build_km_elements() -> None:
    header = ["Марка элемента", "эскиз", "поз.", "состав", "Наименование или марка металла",
              "Примечание (Общий вес, кг)"]
    rows = [
        ["К1", "", "", "Гн.□150×6", "С245", "515"],
        ["К2", "", "", "Гн.□120×4", "С245", "614"],
        ["Б1", "", "", "30Б1", "С255", "720"],
        ["Б2", "", "", "25Б1", "С255", "380"],
        ["С1", "", "", "Уголок 75×6", "С255", "145"],
        ["С2", "", "", "Уголок 63×5", "С255", "112"],
        ["П1", "", "", "Швеллер 16П", "С245", "238"],
        ["Р", "", "", "Гн.□80×4", "С245", ""],
    ]
    build(OUT / "km-elements.pdf", [[("Ведомость элементов", [header, *rows])]],
          widths=[110, 50, 40, 130, 210, 170])


ONLY = {"scan-spec": build_scan_spec, "demo": build_demo, "km-elements": build_km_elements}


def build_review_fixtures() -> None:
    build(OUT / "stamp-mark.pdf", [[("Спецификация стали", F1[1])]], stamp="Марка Ф1")
    build(OUT / "two-unmarked.pdf", [[("Спецификация стали", rows)] for _, rows in (F1, F2)])
    build_final_fix_fixtures()


def build_final_fix_fixtures() -> None:
    build(OUT / "continuation-after-own.pdf", [[F1], [F2, Spacer(1, 36), (None, [PLATE, CHANNEL])]])
    build_side_by_side()


def build_side_by_side() -> None:
    path = OUT / "side-by-side.pdf"
    margin = 72
    grid_width = sum(WIDTHS)
    page_width = 2 * grid_width + 3 * margin
    page_height = landscape(A3)[1]
    pdf = Canvas(str(path), pagesize=(page_width, page_height))
    pdf.setTitle("Вымышленный проект")
    grid_top = page_height - 2 * margin
    right_x = 2 * margin + grid_width
    for x, rows in ((margin, F1[1]), (right_x, F2[1])):
        table = grid_table(rows)
        _, height = table.wrapOn(pdf, grid_width, grid_top)
        table.drawOn(pdf, x, grid_top - height)
    pdf.setFont("Fixture", 12)
    pdf.drawString(margin, grid_top + 32, "Спецификация стали")
    pdf.drawString(right_x, grid_top + 32, "Марка Ф2")
    pdf.drawRightString(page_width - margin, margin, "Марка Ф1")
    pdf.save()
    print("ok", path.relative_to(ROOT), path.stat().st_size)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("font", help="Путь к TTF-шрифту с кириллицей")
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--demo-only", action="store_true", help="Пересобрать только демо-PDF")
    mode.add_argument("--review-only", action="store_true", help="Собрать только фикстуры финального ревью")
    mode.add_argument("--final-fix-only", action="store_true", help="Собрать только фикстуры второй волны ревью")
    mode.add_argument("--side-by-side-only", action="store_true", help="Собрать только side-by-side.pdf")
    mode.add_argument("--only", nargs="+", choices=sorted(ONLY), help="Собрать только названные файлы")
    args = parser.parse_args()

    global FONT_PATH
    FONT_PATH = args.font
    pdfmetrics.registerFont(TTFont("Fixture", args.font))
    if args.only:
        for name in args.only:
            ONLY[name]()
        return
    if args.side_by_side_only:
        build_side_by_side()
        return
    if args.review_only:
        build_review_fixtures()
        return
    if args.final_fix_only:
        build_final_fix_fixtures()
        return
    if not args.demo_only:
        build_test_fixtures()
        build_scan_spec()
    build_demo()


if __name__ == "__main__":
    main()
