import re
import zipfile
from decimal import Decimal as D
from io import BytesIO
from uuid import uuid4

import pytest
from openpyxl import Workbook
from sqlalchemy import select

from bulat.db.models import OrderCostLine, OrderSection
from bulat.domain import CostKind, CostLine
from bulat.errors import EstimateImportError
from bulat.imports.estimate_table import HEADER, EstimateImport, estimate_template_xlsx, parse_estimate_table
from factories import make_order, make_section


ZAG = uuid4()
SB = uuid4()
SECTIONS = {"заготовка": ZAG, "сборка": SB}
OK = ("тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
      "участок;Заготовка;100;400;;;;\nучасток;Сборка;200;;10;т;;\n"
      "материалы;;;;;;300 000,00;лист\nсубподряд;;;;;;60000;покраска\n")
OK_ROWS = [HEADER, ["участок", "Заготовка", 100, 400, None, None, None, None],
           ["участок", "Сборка", 200, None, 10, "т", None, None],
           ["материалы", None, None, None, None, None, 300000, "лист"],
           ["субподряд", None, None, None, None, None, 60000, "покраска"]]


def _xlsx(rows, dimension=None):
    book = Workbook()
    sheet = book.active
    for row in rows:
        sheet.append(row)
    data = BytesIO()
    book.save(data)
    if dimension is None:
        return data.getvalue()
    # Как у части генераторов xlsx: элемент <dimension> не совпадает с реальным размером листа.
    source, patched = zipfile.ZipFile(BytesIO(data.getvalue())), BytesIO()
    with zipfile.ZipFile(patched, "w", zipfile.ZIP_DEFLATED) as target:
        for item in source.infolist():
            content = source.read(item.filename)
            if item.filename == "xl/worksheets/sheet1.xml":
                content = re.sub(rb'<dimension ref="[^"]*"\s*/>', f'<dimension ref="{dimension}"/>'.encode(), content)
            target.writestr(item, content)
    return patched.getvalue()


def _rows(text, filename="x.csv"):
    with pytest.raises(EstimateImportError) as e:
        parse_estimate_table(text.encode("utf-8") if isinstance(text, str) else text, filename, SECTIONS)
    return e.value.detail["rows"]


def test_csv_semicolon_decimal_comma():
    r = parse_estimate_table(OK.encode("utf-8"), "smeta.csv", {"заготовка": ZAG, "сборка": SB})
    assert [(p.section_id, p.norm_hours, p.planned_rate) for p in r.plans] == [(ZAG, D("100"), D("400")), (SB, D("200"), None)]
    assert (r.plans[1].planned_quantity, r.plans[1].unit) == (D("10"), "т")
    assert r.cost_lines == [CostLine(CostKind.MATERIALS, D("300000")), CostLine(CostKind.SUBCONTRACT, D("60000"))]


def test_errors_are_collected_with_row_numbers():
    bad = ("тип;участок;нормо-часы;ставка;объём;ед;сумма;примечание\n"
           "участок;Покраска;10;;;;;\nучасток;Сборка;-5;;;;;\nпрочее;;;;;;100;\n")
    with pytest.raises(EstimateImportError) as e:
        parse_estimate_table(bad.encode(), "x.csv", {"сборка": SB})
    assert e.value.detail["rows"] == [{"row": 2, "code": "unknown_section"}, {"row": 3, "code": "invalid_number"},
                                      {"row": 4, "code": "invalid_type"}]


def test_csv_with_bom():
    r = parse_estimate_table(OK.encode("utf-8-sig"), "SMETA.CSV", {"заготовка": ZAG, "сборка": SB})
    assert r == parse_estimate_table(OK.encode("utf-8"), "smeta.csv", {"заготовка": ZAG, "сборка": SB})


def test_xlsx_roundtrip():
    r = parse_estimate_table(_xlsx(OK_ROWS), "smeta.XLSX", SECTIONS)
    assert r == parse_estimate_table(OK.encode("utf-8"), "smeta.csv", SECTIONS)


def test_xlsx_with_wrong_dimension():
    # Режим read_only доверяет <dimension>: с ref="A1" без сброса размеров читается одна ячейка, и верный файл
    # отказывает bad_header; при ref="A1:H1" прочёлся бы один заголовок, и пустой импорт стёр бы план заказа.
    for dimension in ("A1", "A1:H1"):
        assert parse_estimate_table(_xlsx(OK_ROWS, dimension), "smeta.xlsx", SECTIONS) == parse_estimate_table(_xlsx(OK_ROWS), "smeta.xlsx", SECTIONS)


def test_template_parses_empty():
    assert parse_estimate_table(estimate_template_xlsx(), "estimate.xlsx", {}) == EstimateImport([], [])


def test_header_case_spaces_and_comma_delimiter():
    text = " ТИП ,Участок,Нормо-часы,ставка,объём,ед,сумма,примечание\nучасток,Сборка,200,,,,,\n"
    assert [(p.section_id, p.norm_hours) for p in parse_estimate_table(text.encode(), "x.csv", SECTIONS).plans] == [(SB, D("200"))]


@pytest.mark.parametrize("value, expected", [
    ("1 234,50", D("1234.50")),   # неразрывный пробел — так выгружает Excel
    ("1 234,5", D("1234.5")),     # узкий неразрывный пробел
    ("1 234.50", D("1234.50")),
])
def test_number_formats(value, expected):
    r = parse_estimate_table(f"{';'.join(HEADER)}\nучасток;Сборка;{value};;;;;\n".encode(), "x.csv", SECTIONS)
    assert r.plans[0].norm_hours == expected


@pytest.mark.parametrize("row", [
    "участок;Сборка;NaN;;;;;",
    "участок;Сборка;Infinity;;;;;",
    "участок;Сборка;1_000;;;;;",
    "участок;Сборка;1e5;;;;;",
    "участок;Сборка;1,234.50;;;;;",
    "участок;Сборка;;;;;;",            # пустые нормо-часы
    "участок;Сборка;10;0;;;;",          # ставка, если задана, больше 0
    "участок;Сборка;10;;-1;т;;",        # объём, если задан, больше 0
    "материалы;;;;;;;",                 # пустая сумма
    "материалы;;;;;;abc;",
])
def test_invalid_numbers(row):
    assert _rows(f"{';'.join(HEADER)}\n{row}\n") == [{"row": 2, "code": "invalid_number"}]


def test_empty_rows_keep_file_numbering():
    assert _rows(f"{';'.join(HEADER)}\n\n;;;;;;;\nучасток;Покраска;10;;;;;\n") == [{"row": 4, "code": "unknown_section"}]


@pytest.mark.parametrize("data, filename, code", [
    (b"anything", "smeta.txt", "unsupported_format"),
    (b"not a zip", "smeta.xlsx", "unsupported_format"),
    (";".join(HEADER).encode("cp1251"), "smeta.csv", "bad_encoding"),
    (b"", "smeta.csv", "bad_header"),
    (b"a;b;c\n", "smeta.csv", "bad_header"),
])
def test_rejected_files(data, filename, code):
    assert _rows(data, filename) == [{"row": 1, "code": code}]


def test_csv_cr_line_endings():
    # «CSV (Macintosh)»: строки разделены одним CR.
    assert (parse_estimate_table(OK.replace("\n", "\r").encode("utf-8"), "smeta.csv", SECTIONS)
            == parse_estimate_table(OK.encode("utf-8"), "smeta.csv", SECTIONS))


# Поле длиннее предела модуля csv (131072 знака) на строке 6: разбор встаёт там же.
OVERSIZED = OK + "материалы;;;;;;1;" + "x" * 140_000 + "\n"


def test_csv_parser_error_is_row_error():
    assert _rows(OVERSIZED) == [{"row": 6, "code": "unsupported_format"}]


def test_api_csv_parser_error_422(client, session):
    order = make_order(session)
    session.commit()
    response = client.post(f"/api/v1/orders/{order.id}/estimate-import",
                           files={"file": ("smeta.csv", OVERSIZED.encode("utf-8"), "text/csv")})
    assert (response.status_code, response.json()) == (
        422, {"error": "estimate_import_error", "detail": {"rows": [{"row": 6, "code": "unsupported_format"}]}})
    assert session.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all() == []


def test_api_import(client, session):
    zag = make_section(session, "Заготовка", position=1, planned_rate=D("400"))
    sb = make_section(session, "Сборка", position=2, planned_rate=D("450"))
    order = make_order(session)
    response = client.post(f"/api/v1/orders/{order.id}/estimate-import",
                           files={"file": ("smeta.csv", OK.encode("utf-8"), "text/csv")})
    assert response.status_code == 200
    assert response.json() == {"sections": 2, "cost_lines": 2}
    plans = session.scalars(select(OrderSection).where(OrderSection.order_id == order.id).order_by(OrderSection.position)).all()
    # У Сборки ставка в файле пустая — план берёт ставку участка (450).
    assert [(p.section_id, p.position, p.norm_hours, p.planned_rate) for p in plans] == [(zag.id, 1, D("100"), D("400")), (sb.id, 2, D("200"), D("450"))]
    lines = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()
    assert sorted((line.kind, line.amount) for line in lines) == [(CostKind.MATERIALS, D("300000")), (CostKind.SUBCONTRACT, D("60000"))]


def test_api_import_errors(client, anon_client, session):
    make_section(session, "Сборка")
    order = make_order(session)
    # Фабрики пишут в общую сессию фикстуры: фиксируем их, чтобы откат первого неудачного запроса не снёс заказ.
    session.commit()
    upload = {"file": ("smeta.csv", OK.encode("utf-8"), "text/csv")}
    missing = client.post(f"/api/v1/orders/{uuid4()}/estimate-import", files=upload)
    assert (missing.status_code, missing.json()) == (404, {"error": "not_found"})
    anonymous = anon_client.post(f"/api/v1/orders/{order.id}/estimate-import", files=upload)
    assert (anonymous.status_code, anonymous.json()) == (401, {"error": "auth_required"})
    # В цехе нет «Заготовки»: ошибка разбора приходит с номером строки, план не пишется.
    rejected = client.post(f"/api/v1/orders/{order.id}/estimate-import", files=upload)
    assert (rejected.status_code, rejected.json()) == (422, {"error": "estimate_import_error", "detail": {"rows": [{"row": 2, "code": "unknown_section"}]}})
    assert session.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all() == []


def test_api_empty_import_keeps_plan(client, session):
    # Пустая смета (шаблон без строк) не затирает план и смету заказа: отказ 422 empty_estimate.
    make_section(session, "Заготовка", position=1)
    make_section(session, "Сборка", position=2)
    order = make_order(session)
    assert client.post(f"/api/v1/orders/{order.id}/estimate-import", files={"file": ("smeta.csv", OK.encode("utf-8"), "text/csv")}).status_code == 200
    empty = client.post(f"/api/v1/orders/{order.id}/estimate-import", files={"file": ("estimate.xlsx", estimate_template_xlsx(), "application/octet-stream")})
    assert (empty.status_code, empty.json()) == (422, {"error": "empty_estimate"})
    assert len(session.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all()) == 2
    assert len(session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all()) == 2


def test_estimate_over_limit_413(client, session):
    # Файл больше 5 МиБ отклоняется до разбора: план и смета заказа не пишутся.
    order = make_order(session)
    session.commit()
    response = client.post(f"/api/v1/orders/{order.id}/estimate-import",
                           files={"file": ("smeta.xlsx", b"\0" * (5 * 1024 * 1024 + 1), "application/octet-stream")})
    assert (response.status_code, response.json()) == (413, {"error": "file_too_large", "detail": {"max_bytes": 5242880}})
    assert session.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all() == []
    assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []


def test_estimate_at_limit_is_parsed(client, session):
    # Ровно 5 МиБ ещё разбираются: мусор получает ответ разбора, а не 413.
    order = make_order(session)
    session.commit()
    response = client.post(f"/api/v1/orders/{order.id}/estimate-import",
                           files={"file": ("smeta.xlsx", b"\0" * (5 * 1024 * 1024), "application/octet-stream")})
    assert response.status_code != 413
    assert response.json()["error"] == "estimate_import_error"


def test_api_template(client):
    response = client.get("/api/v1/templates/estimate.xlsx")
    assert response.status_code == 200
    assert response.headers["content-type"] == "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    assert response.headers["content-disposition"] == 'attachment; filename="estimate.xlsx"'
    assert parse_estimate_table(response.content, "estimate.xlsx", {}) == EstimateImport([], [])
