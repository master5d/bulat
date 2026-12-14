from datetime import date, datetime, timezone
from decimal import Decimal
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pdfplumber
import pytest
from openpyxl import load_workbook

from bulat.domain import MetalMode, OfferStatus
from bulat.money import q2
from bulat.offers import documents
from bulat.offers.documents import (
    OfferDocumentData,
    OfferDocumentFontMissing,
    SourceRow,
    client_pdf,
    document_name,
    internal_pdf,
    internal_xlsx,
    source_rows,
)
from bulat.offers.pricing import split_client_lines, vat_amounts
from bulat.quoting.calc import OperationRef, References, price_inquiry, quote_to_json
from bulat.quoting.fingerprint import used_refs
from bulat.quoting.model import (
    InquiryHeader,
    InquiryInput,
    MetalInput,
    OperationMode,
    other_lines_from_json,
    positions_from_json,
)


def _parse_money(cell_text: str) -> Decimal:
    cleaned = (
        cell_text.replace("\u00a0", "")
        .replace(" ", "")
        .replace("₽", "")
        .replace("руб.", "")
        .replace(",", ".")
        .strip()
    )
    return Decimal(cleaned)


def _sample_snapshot() -> dict:
    load_op = uuid4()
    piece_op = uuid4()
    refs = References(
        tariffs={
            ("Балки", "Простые"): Decimal("10000.00"),
            ("Балки", "Сложные"): Decimal("12000.00"),
            ("Колонны", "Базовые"): Decimal("9000.00"),
        },
        operations={
            load_op: OperationRef("Плазменная резка", OperationMode.PER_LOAD, Decimal("1200.00"), Decimal("15")),
            piece_op: OperationRef("Сверловка", OperationMode.PER_PIECE, Decimal("800.00"), Decimal("4")),
        },
    )
    positions_raw = [
        {
            "method": "tonnage",
            "title": "Балки перекрытия",
            "product_type": "Балки",
            "class_name": "Простые",
            "alt_class_name": "Сложные",
            "mass_source": "parts",
            "marks": ["Б1", "Б2"],
        },
        {
            "method": "tonnage",
            "title": "Колонны К1",
            "product_type": "Колонны",
            "class_name": "Базовые",
            "alt_class_name": None,
            "mass_source": "manual",
            "mass_t": "2.500",
        },
        {
            "method": "operations",
            "title": "Фланцы опорные",
            "quantity": 10,
            "lines": [
                {
                    "operation_id": str(load_op),
                    "program_minutes": "30",
                    "program_origin": "program",
                    "loads": 2,
                    "setup_minutes": "20",
                    "setup_origin": "expert",
                },
                {
                    "operation_id": str(piece_op),
                    "program_minutes": "5",
                    "program_origin": "expert",
                    "default_minutes": None,
                },
            ],
            "fixture_amount": "1500.00",
        },
    ]
    positions = positions_from_json(positions_raw)
    # Подставляем массу по маркам как при расчёте заявки.
    resolved_positions = (
        type(positions[0])(
            positions[0].title,
            positions[0].product_type,
            positions[0].class_name,
            positions[0].alt_class_name,
            Decimal("3.000"),
            positions[0].mass_source,
            positions[0].marks,
        ),
        positions[1],
        positions[2],
    )
    other = other_lines_from_json([{"kind": "logistics", "amount": "4500.00", "note": "Доставка"}])
    metal = MetalInput(
        mode=MetalMode.SHOP,
        variant="splice",
        markup=Decimal("0.1000"),
        purchase=Decimal("50000.00"),
        splices=2,
        splice_price=Decimal("400.00"),
        missing=None,
        plan_fingerprint="a" * 64,
        parts_fingerprint="b" * 64,
    )
    inquiry = InquiryInput(
        inquiry_date=date(2026, 11, 20),
        load_factor=Decimal("1.0000"),
        urgency_factor=Decimal("1.0000"),
        positions=resolved_positions,
        other_lines=other,
        metal=metal,
        header=InquiryHeader("З-2026-10", "АО Заказчик Демо", "Каркас ангара", None),
    )
    quote = quote_to_json(price_inquiry(inquiry, refs))
    return {
        "inquiry": {
            "number": "З-2026-10",
            "inquiry_date": "2026-11-20",
            "title": "Каркас ангара",
        },
        "positions": positions_raw,
        "other_lines": [{"kind": "logistics", "amount": "4500.00", "note": "Доставка"}],
        "quote": quote,
        "references": used_refs(inquiry, refs),
        "metal": {
            "mode": "shop",
            "variant": "splice",
            "markup": "0.1000",
        },
    }


@pytest.mark.parametrize(("waste", "percent"), [("0.0500", "5"), ("0.0825", "8.25"), ("0.0000", "0")])
def test_metal_elements_source_text(waste, percent):
    snapshot = _sample_snapshot()
    snapshot["metal"].update(elements=[{"mark": "К1"}], km_waste=waste)
    snapshot["positions"][0]["marks"] = ["К1"]
    snapshot["quote"]["metal"][0]["label"] = "metal_elements"

    rows = source_rows(snapshot)
    line, = [row for row in rows if row.label == "металл по ведомости элементов"]
    assert line.source == f"по ведомости элементов КМ, с отходом {percent} %"
    assert rows[0].source.startswith("ведомость элементов КМ, марка К1; тариф ")


def _sample_data(*, lead_time: str | None = "20 рабочих дней", note: str | None = "Поставка партиями") -> OfferDocumentData:
    snapshot = _sample_snapshot()
    # Цена внутри вилки [total_min, total_max] с некруглым остатком для проверки суммирования.
    low = Decimal(snapshot["quote"]["total_min"])
    high = Decimal(snapshot["quote"]["total_max"])
    price_net = q2(low + Decimal("1234.57"))
    assert low <= price_net <= high
    vat_rate = Decimal("0.2000")
    vat, gross = vat_amounts(price_net, vat_rate)
    offer = SimpleNamespace(
        number="КП-2026-7",
        version=2,
        status=OfferStatus.ISSUED,
        snapshot=snapshot,
        price_net=price_net,
        vat_rate=vat_rate,
        valid_until=date(2026, 12, 31),
        lead_time=lead_time,
        payment_terms=[{"share": "40.00", "days": 0}, {"share": "60.00", "days": 14}],
        note=note,
        issued_at=datetime(2026, 11, 28, 10, 30, tzinfo=timezone.utc),
        issued_by="human:office",
    )
    legal = {
        "name": "ООО «Демо-Завод Металлоконструкций»",
        "tax_id": "0012345673",
        "requisites": {
            "address": "101000, г. Демо, ул. Сталеваров, д. 1",
            "bank_name": "ПАО «Демо-Банк»",
            "bank_account": "00702810000000000001",
            "bik": "004525001",
            "signer_name": "Иванов И. И.",
            "signer_title": "Генеральный директор",
        },
    }
    counterparty = {
        "name": "АО «Заказчик Демо»",
        "tax_id": "0098765437",
        "requisites": {
            "address": "102000, г. Демо, пр. Заводской, д. 5",
        },
    }
    client_lines = split_client_lines(
        snapshot["quote"], snapshot["positions"], price_net, snapshot["other_lines"]
    )
    return OfferDocumentData(
        offer=offer,
        legal=legal,
        counterparty=counterparty,
        inquiry_title="Каркас ангара",
        client_lines=client_lines,
        vat=vat,
        gross=gross,
    )


def test_document_name():
    assert document_name("КП-2026-1", 2, "client", "pdf") == "КП-2026-1-v2-client.pdf"
    assert document_name("КП-2026-15", 1, "internal", "xlsx") == "КП-2026-15-v1-internal.xlsx"
    assert document_name(" К П 2026/1 ", 3, "CLIENT", ".PDF") == "К-П-2026-1-v3-client.pdf"
    assert " " not in document_name("КП 2026 2", 1, "client", "pdf")


def test_source_rows_reference_manual_expert_and_missing():
    snapshot = _sample_snapshot()
    rows = source_rows(snapshot)
    position_lines_count = sum(len(pos["lines"]) for pos in snapshot["quote"]["positions"])
    extra_lines_count = (
        len(snapshot["quote"].get("work", []))
        + len(snapshot["quote"].get("metal", []))
        + len(snapshot["quote"].get("other", []))
    )
    assert len(rows) == position_lines_count + extra_lines_count
    assert all(isinstance(row, SourceRow) for row in rows)
    assert all(row.source.strip() for row in rows)
    assert sum((row.amount_min for row in rows), Decimal("0.00")) == Decimal(snapshot["quote"]["total_min"])
    assert sum((row.amount_max for row in rows), Decimal("0.00")) == Decimal(snapshot["quote"]["total_max"])

    origins = [row.origin for row in rows]
    assert set(origins) <= {"reference", "program", "expert", "manual"}
    assert "ведомость деталей, марка Б1, Б2" in rows[0].source
    assert rows[1].origin == "manual"
    assert "вручную" in rows[1].source
    assert any(row.origin == "expert" and "экспертно" in row.source for row in rows)

    # Строка с missing обязана давать source == "нет значения".
    snapshot_missing = {
        "inquiry": {"inquiry_date": "2026-11-20"},
        "positions": [
            {
                "method": "tonnage",
                "title": "Фермы",
                "product_type": "Фермы",
                "class_name": "Сложные",
                "alt_class_name": None,
                "mass_source": "manual",
                "mass_t": "1.000",
            }
        ],
        "quote": {
            "positions": [
                {
                    "index": 1,
                    "lines": [
                        {
                            "label": "tonnage",
                            "origin": "manual",
                            "amount_min": "0.00",
                            "amount_max": "0.00",
                            "missing": "no_tariff",
                        }
                    ],
                }
            ],
            "work": [],
            "metal": [],
            "other": [],
        },
        "references": {"tariffs": {"Фермы": {"Сложные": None}}, "operations": {}},
    }
    missing_rows = source_rows(snapshot_missing)
    assert len(missing_rows) == 1
    assert missing_rows[0].source == "нет значения"

    snapshot_materials = {
        "inquiry": {"inquiry_date": "2026-11-20"},
        "positions": [],
        "other_lines": [{"kind": "materials", "amount": "500.00", "note": ""}],
        "quote": {
            "positions": [],
            "work": [],
            "metal": [],
            "other": [{"label": "other", "origin": "manual", "amount_min": "500.00", "amount_max": "500.00", "missing": None}],
        },
        "references": {"tariffs": {}, "operations": {}},
    }
    mat_rows = source_rows(snapshot_materials)
    assert len(mat_rows) == 1
    assert mat_rows[0].label == "прочее: материалы"
    assert mat_rows[0].origin == "manual"


def test_client_pdf_content_cyrillic_forbidden_words_and_table_sum():
    data = _sample_data(lead_time=None)
    raw = client_pdf(data)
    assert raw.startswith(b"%PDF")

    with pdfplumber.open(BytesIO(raw)) as pdf:
        full_text = "\n".join(page.extract_text() or "" for page in pdf.pages)
        tables = [table for page in pdf.pages for table in (page.extract_tables() or [])]

    assert "КП № КП-2026-7, версия 2" in full_text
    assert "ООО «Демо-Завод Металлоконструкций»" in full_text
    assert "АО «Заказчик Демо»" in full_text
    assert "Спецификация" in full_text
    assert "нет значения" in full_text
    assert "00702810000000000001" in full_text
    assert "004525001" in full_text
    assert "Иванов И. И." in full_text
    assert "Генеральный директор" in full_text
    assert "Логистика: Доставка" in full_text

    lowered = full_text.lower()
    for forbidden in ("±", "происхождение", "тариф", "вилка", "reference", "program", "expert", "manual", "other"):
        assert forbidden not in lowered, f"unexpected token {forbidden!r} in client PDF"

    spec_table = next(
        t for t in tables
        if t and any(cell and "Сумма" in cell for cell in t[0])
    )
    sum_col = next(i for i, cell in enumerate(spec_table[0]) if cell and "Сумма" in cell)
    parsed_amounts = [_parse_money(row[sum_col]) for row in spec_table[1:] if row[sum_col]]
    assert len(parsed_amounts) == len(data.client_lines)
    assert sum(parsed_amounts, Decimal("0.00")) == data.offer.price_net


@pytest.mark.parametrize("note", [None, "", "   ", "Поставка партиями"])
def test_client_pdf_omits_empty_note_and_preserves_filled_note(note):
    raw = client_pdf(_sample_data(note=note))
    with pdfplumber.open(BytesIO(raw)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    if note and note.strip():
        assert f"Примечание: {note}" in text
    else:
        assert "Примечание" not in text


def test_client_pdf_renders_lead_time_when_present():
    data = _sample_data(lead_time="18 рабочих дней")
    raw = client_pdf(data)
    with pdfplumber.open(BytesIO(raw)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "18 рабочих дней" in text


def test_internal_pdf_contains_breakdown_and_provenance():
    data = _sample_data()
    raw = internal_pdf(data)
    assert raw.startswith(b"%PDF")
    with pdfplumber.open(BytesIO(raw)) as pdf:
        text = "\n".join(page.extract_text() or "" for page in pdf.pages)
    assert "КП № КП-2026-7, версия 2" in text
    assert "Расшифровка" in text
    assert "Сводка происхождения" in text
    assert "ведомость деталей, марка Б1, Б2" in text
    for ru_label in ("справочник", "программа", "экспертно", "вручную"):
        assert ru_label in text
    lowered = text.lower()
    for raw_code in ("reference", "program", "expert", "manual"):
        assert raw_code not in lowered, f"unexpected raw origin code {raw_code!r} in internal PDF"


def test_internal_xlsx_sheets_sources_and_provenance_totals():
    data = _sample_data()
    raw = internal_xlsx(data)
    wb = load_workbook(BytesIO(raw), data_only=True)
    assert wb.sheetnames == ["КП", "Расшифровка"]

    cp_sheet = wb["КП"]
    cp_text = "\n".join(
        str(cell)
        for row in cp_sheet.iter_rows(values_only=True)
        for cell in row
        if cell is not None
    )
    assert "КП-2026-7" in cp_text
    assert "ООО «Демо-Завод Металлоконструкций»" in cp_text
    assert "АО «Заказчик Демо»" in cp_text

    breakdown = wb["Расшифровка"]
    rows = list(breakdown.iter_rows(values_only=True))
    header = list(rows[0])
    assert "Источник" in header
    source_idx = header.index("Источник")

    expected_rows = source_rows(data.offer.snapshot)
    detail_rows = []
    for row in rows[1:]:
        if row[0] is None:
            break
        detail_rows.append(row)
    assert len(detail_rows) == len(expected_rows)
    assert all(isinstance(row[source_idx], str) and row[source_idx].strip() for row in detail_rows)

    origin_idx = header.index("Происхождение")
    expected_ru_origins = {"справочник", "программа", "экспертно", "вручную"}
    assert {row[origin_idx] for row in detail_rows} <= expected_ru_origins

    summary_start = next(
        idx for idx, row in enumerate(rows)
        if row[0] == "Сводка происхождения"
    )
    summary_rows = []
    for row in rows[summary_start + 2:]:
        if not row or row[0] is None or row[0] == "Итого":
            continue
        summary_rows.append(row)

    assert {row[0] for row in summary_rows} == expected_ru_origins

    sum_min = sum((q2(Decimal(str(row[1]))) for row in summary_rows), Decimal("0.00"))
    sum_max = sum((q2(Decimal(str(row[2]))) for row in summary_rows), Decimal("0.00"))
    assert sum_min == Decimal(data.offer.snapshot["quote"]["total_min"])
    assert sum_max == Decimal(data.offer.snapshot["quote"]["total_max"])


def test_internal_xlsx_prevents_formula_injection():
    base = _sample_data()
    snapshot = dict(base.offer.snapshot)
    snapshot["positions"] = [
        {**pos, "title": "=1+1" if idx == 0 else pos.get("title")}
        for idx, pos in enumerate(snapshot["positions"])
    ]
    snapshot["other_lines"] = [{"kind": "logistics", "amount": "4500.00", "note": "@SUM(A1)"}]
    offer = SimpleNamespace(
        **{
            **vars(base.offer),
            "number": "=1+1",
            "lead_time": "+10 дней",
            "note": "@SUM(A1)",
            "snapshot": snapshot,
        }
    )
    legal = {
        **base.legal,
        "name": "=1+1",
        "requisites": {**base.legal["requisites"], "address": "-адрес", "bank_name": "@SUM(A1)"},
    }
    counterparty = {
        **base.counterparty,
        "name": "@SUM(A1)",
        "requisites": {**base.counterparty["requisites"], "address": "+адрес"},
    }
    client_lines = [
        type(line)(line.kind, "=1+1" if idx == 0 else "@SUM(A1)", line.amount)
        for idx, line in enumerate(base.client_lines)
    ]
    data = OfferDocumentData(
        offer=offer,
        legal=legal,
        counterparty=counterparty,
        inquiry_title="=1+1",
        client_lines=client_lines,
        vat=base.vat,
        gross=base.gross,
    )

    raw = internal_xlsx(data)
    wb = load_workbook(BytesIO(raw), data_only=False)
    expected_payloads = {"=1+1", "@SUM(A1)", "+10 дней", "-адрес", "+адрес"}
    found_payloads: set[str] = set()

    for sheet in wb.worksheets:
        for row in sheet.iter_rows():
            for cell in row:
                assert cell.data_type != "f", f"formula cell detected in {sheet.title}!{cell.coordinate}: {cell.value!r}"
                if isinstance(cell.value, str):
                    assert cell.data_type == "s"
                    if cell.value in expected_payloads:
                        found_payloads.add(cell.value)
                    if cell.value.startswith(("=1+1:", "прочее: @SUM(A1)")):
                        found_payloads.add(cell.value)

    assert "=1+1" in found_payloads
    assert "@SUM(A1)" in found_payloads
    assert "+10 дней" in found_payloads
    assert "-адрес" in found_payloads
    assert "+адрес" in found_payloads
    assert "прочее: @SUM(A1)" in found_payloads


def test_missing_cyrillic_font_raises_explicit_error(monkeypatch):
    data = _sample_data()
    monkeypatch.setattr(documents, "_FONT_CANDIDATES", (("/nonexistent/NoSuchFont.ttf", None),))
    monkeypatch.setattr(documents, "_REGISTERED_FAMILY", None)
    with pytest.raises(OfferDocumentFontMissing) as exc:
        client_pdf(data)
    assert exc.value.code == "offer_font_missing"
    assert exc.value.http_status == 500
