"""Чистая генерация клиентского и внутреннего документов КП (PDF и xlsx)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal
from io import BytesIO
from pathlib import Path
import re
from typing import Any
from xml.sax.saxutils import escape

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font
from reportlab.lib import colors
from reportlab.lib.enums import TA_LEFT, TA_RIGHT
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

from bulat.errors import BulatError
from bulat.money import q2
from bulat.offers.pricing import OTHER_KIND_TITLES, ClientLine


_ZERO = Decimal("0.00")
_NO_VALUE = "нет значения"
_CYRILLIC_SAMPLE = "АБВГДЕЁЖЗИЙКЛМНОПРСТУФХЦЧШЩЪЫЬЭЮЯабвгдеёжзийклмнопрстуфхцчшщъыьэюя"

_FONT_NORMAL = "BulatSans"
_FONT_BOLD = "BulatSans-Bold"
_REGISTERED_FAMILY: tuple[str, str] | None = None
_FONT_CANDIDATES: tuple[tuple[str, str | None], ...] = (
    (
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ),
    (
        "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ),
    (
        "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/arialbd.ttf",
    ),
)

_LINE_LABELS: dict[str, str] = {
    "tonnage": "тоннаж",
    "program": "программа",
    "per_piece_default": "норма на деталь",
    "loads": "загрузки",
    "setup": "наладка",
    "fixture": "оснастка",
    "splices": "стыки",
    "metal_parts": "металл по ведомости",
    "metal_elements": "металл по ведомости элементов",
    "metal_manual": "металл вручную",
    "metal_position": "металл по позиции",
    "other": "прочее",
}
_ORIGIN_LABELS: dict[str, str] = {
    "reference": "справочник",
    "program": "программа",
    "expert": "экспертно",
    "manual": "вручную",
}
_ORIGIN_ORDER: tuple[str, ...] = ("reference", "program", "expert", "manual")
_OTHER_KIND_LABELS: dict[str, str] = {key: title.lower() for key, title in OTHER_KIND_TITLES.items()}


def _origin_label(origin: str) -> str:
    return _ORIGIN_LABELS.get(origin, origin)


class OfferDocumentFontMissing(BulatError):
    code = "offer_font_missing"
    http_status = 500


@dataclass(frozen=True)
class SourceRow:
    label: str
    origin: str
    amount_min: Decimal
    amount_max: Decimal
    source: str


@dataclass(frozen=True)
class OfferDocumentData:
    offer: Any
    legal: dict[str, Any]
    counterparty: dict[str, Any]
    inquiry_title: str
    client_lines: list[ClientLine]
    vat: Decimal
    gross: Decimal


def document_name(number: str, version: int, kind: str, ext: str) -> str:
    """Формирует имя файла документа без пробелов."""
    clean_number = re.sub(r"[\s/\\]+", "-", number.strip()).strip("-") or "КП"
    clean_kind = re.sub(r"\s+", "-", kind.strip().lower()).strip("-")
    clean_ext = ext.strip().lstrip(".").lower()
    return f"{clean_number}-v{version}-{clean_kind}.{clean_ext}"


def _supports_cyrillic(font: TTFont) -> bool:
    cmap = getattr(font.face, "charToGlyph", None) or {}
    return all(cmap.get(ord(ch), 0) != 0 for ch in _CYRILLIC_SAMPLE)


def _ensure_fonts() -> tuple[str, str]:
    global _REGISTERED_FAMILY
    if _REGISTERED_FAMILY is not None:
        return _REGISTERED_FAMILY

    for regular_path, bold_path in _FONT_CANDIDATES:
        if not Path(regular_path).is_file():
            continue
        try:
            regular_font = TTFont(_FONT_NORMAL, regular_path)
            if not _supports_cyrillic(regular_font):
                continue
            pdfmetrics.registerFont(regular_font)

            bold_loaded = False
            if bold_path and Path(bold_path).is_file():
                try:
                    bold_font = TTFont(_FONT_BOLD, bold_path)
                    if _supports_cyrillic(bold_font):
                        pdfmetrics.registerFont(bold_font)
                        bold_loaded = True
                except Exception:
                    bold_loaded = False
            if not bold_loaded:
                pdfmetrics.registerFont(TTFont(_FONT_BOLD, regular_path))

            pdfmetrics.registerFontFamily(_FONT_NORMAL, normal=_FONT_NORMAL, bold=_FONT_BOLD)
            _REGISTERED_FAMILY = (_FONT_NORMAL, _FONT_BOLD)
            return _REGISTERED_FAMILY
        except Exception:
            continue

    raise OfferDocumentFontMissing(detail={"reason": "cyrillic_font_missing"})


def _fmt_money(value: Decimal) -> str:
    return f"{q2(Decimal(value)):,.2f}".replace(",", " ").replace(".", ",")


def _fmt_percent(value: Decimal) -> str:
    text = format(Decimal(value).normalize(), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return (text or "0").replace(".", ",")


def _fmt_date(value: date | datetime | str | None) -> str:
    if value is None:
        return _NO_VALUE
    if isinstance(value, datetime):
        return value.date().strftime("%d.%m.%Y")
    if isinstance(value, date):
        return value.strftime("%d.%m.%Y")
    text = str(value).strip()
    if not text:
        return _NO_VALUE
    try:
        return date.fromisoformat(text[:10]).strftime("%d.%m.%Y")
    except ValueError:
        return text


def _text_or_missing(value: Any) -> str:
    if value is None:
        return _NO_VALUE
    text = str(value).strip()
    return text or _NO_VALUE


def _position_op_ids(pos_input: dict[str, Any]) -> list[str | None]:
    op_ids: list[str | None] = []
    for op_line in pos_input.get("lines") or []:
        op_id = op_line.get("operation_id")
        op_ids.append(None if op_id is None else str(op_id))
        op_ids.append(None if op_id is None else str(op_id))
        setup_minutes = Decimal(str(op_line.get("setup_minutes") or "0"))
        if setup_minutes > 0 and op_line.get("setup_origin") is not None:
            op_ids.append(None if op_id is None else str(op_id))
    return op_ids


def _format_tariff_entry(product_type: str, class_name: str, entry: Any, fallback_date: str | None) -> str | None:
    if entry is None:
        return None
    if isinstance(entry, dict):
        price = entry.get("price_per_t") or entry.get("price")
        valid_from = entry.get("valid_from") or fallback_date
        if price is None:
            return None
        suffix = f" (с {_fmt_date(valid_from)})" if valid_from else ""
        return f"{product_type} / {class_name}: {_fmt_money(Decimal(str(price)))} ₽/т{suffix}"
    suffix = f" (на {_fmt_date(fallback_date)})" if fallback_date else ""
    return f"{product_type} / {class_name}: {_fmt_money(Decimal(str(entry)))} ₽/т{suffix}"


def _tonnage_source(
    pos_input: dict[str, Any], origin: str, tariffs: dict[str, Any], inquiry_date: str | None, elements: bool = False,
) -> str:
    product_type = str(pos_input.get("product_type") or "")
    class_name = str(pos_input.get("class_name") or "")
    alt_class = pos_input.get("alt_class_name")
    product_tariffs = tariffs.get(product_type) or {}

    tariff_parts: list[str] = []
    if class_name:
        part = _format_tariff_entry(product_type, class_name, product_tariffs.get(class_name), inquiry_date)
        if part:
            tariff_parts.append(part)
    if alt_class:
        alt_part = _format_tariff_entry(product_type, str(alt_class), product_tariffs.get(str(alt_class)), inquiry_date)
        if alt_part:
            tariff_parts.append(alt_part)

    tariff_text = f"тариф {'; '.join(tariff_parts)}" if tariff_parts else ""
    if pos_input.get("mass_source") == "parts":
        marks = [str(mark) for mark in (pos_input.get("marks") or []) if str(mark).strip()]
        source = "ведомость элементов КМ" if elements else "ведомость деталей"
        marks_text = f"{source}, марка {', '.join(marks)}" if marks else source
        return f"{marks_text}; {tariff_text}" if tariff_text else marks_text

    prefix = _ORIGIN_LABELS.get(origin, origin) or "вручную"
    return f"{prefix}; {tariff_text}" if tariff_text else prefix


def _operation_source(
    raw_label: str,
    origin: str,
    op_id: str | None,
    operations: dict[str, Any],
    inquiry_date: str | None,
) -> str:
    op_ref = operations.get(op_id) if op_id else None
    prefix = _ORIGIN_LABELS.get(origin, origin) or "справочник"
    if not isinstance(op_ref, dict):
        return prefix

    details: list[str] = []
    op_name = op_ref.get("name")
    if op_name:
        details.append(f"операция «{op_name}»")
    hour_price = op_ref.get("hour_price")
    if hour_price is not None:
        details.append(f"ставка {_fmt_money(Decimal(str(hour_price)))} ₽/ч")
    if raw_label in ("per_piece_default", "loads") and origin == "reference" and op_ref.get("default_minutes") is not None:
        details.append(f"норма {op_ref['default_minutes']} мин")
    valid_from = op_ref.get("valid_from")
    if valid_from:
        details.append(f"с {_fmt_date(valid_from)}")
    elif inquiry_date and hour_price is not None:
        details.append(f"на {_fmt_date(inquiry_date)}")
    return f"{prefix}: {', '.join(details)}" if details else prefix


def _extra_line_source(
    line: dict[str, Any],
    index: int,
    snapshot: dict[str, Any],
) -> tuple[str, str]:
    raw_label = str(line.get("label") or "")
    origin = str(line.get("origin") or "")
    human_label = _LINE_LABELS.get(raw_label, raw_label or "строка")
    if line.get("missing"):
        return human_label, _NO_VALUE

    metal = snapshot.get("metal") or {}
    if raw_label == "metal_elements":
        percent = format((Decimal(metal["km_waste"]) * 100).normalize(), "f")
        return human_label, f"по ведомости элементов КМ, с отходом {percent} %"
    if raw_label == "splices":
        splice_price = metal.get("splice_price")
        if splice_price is not None:
            return human_label, f"правила материалов (стык {_fmt_money(Decimal(str(splice_price)))} ₽)"
        return human_label, "правила материалов (стыки)"
    if raw_label == "metal_parts":
        variant = metal.get("variant")
        if variant:
            return human_label, f"ведомость деталей и раскрой ({variant})"
        return human_label, "ведомость деталей и раскрой"
    if raw_label in ("metal_manual", "metal_position"):
        return human_label, _ORIGIN_LABELS.get(origin, "вручную")
    if raw_label == "other":
        other_items = snapshot.get("other_lines") or []
        item = other_items[index] if index < len(other_items) else {}
        note = str(item.get("note") or "").strip()
        kind = _OTHER_KIND_LABELS.get(str(item.get("kind") or ""), "")
        detail = note or kind
        prefix = _ORIGIN_LABELS.get(origin, "вручную")
        return (f"{human_label}: {detail}" if detail else human_label), prefix
    return human_label, _ORIGIN_LABELS.get(origin, origin) or _NO_VALUE


def source_rows(snapshot: dict[str, Any]) -> list[SourceRow]:
    """Строит расшифровку строк расчёта снимка со ссылками на источники."""
    quote = snapshot.get("quote") or {}
    input_positions = snapshot.get("positions") or []
    references = snapshot.get("references") or {}
    tariffs = references.get("tariffs") or {}
    operations = references.get("operations") or {}
    inquiry_date = (snapshot.get("inquiry") or {}).get("inquiry_date")
    elements = bool((snapshot.get("metal") or {}).get("elements"))

    rows: list[SourceRow] = []
    for pos_idx, pos_quote in enumerate(quote.get("positions") or []):
        pos_input = input_positions[pos_idx] if pos_idx < len(input_positions) else {}
        pos_title = str(pos_input.get("title") or f"Позиция {pos_quote.get('index', pos_idx + 1)}")
        op_ids = _position_op_ids(pos_input) if pos_input.get("method") == "operations" else []

        for line_idx, line in enumerate(pos_quote.get("lines") or []):
            raw_label = str(line.get("label") or "")
            origin = str(line.get("origin") or "")
            amount_min = q2(Decimal(str(line.get("amount_min") or "0")))
            amount_max = q2(Decimal(str(line.get("amount_max") or "0")))
            human_label = _LINE_LABELS.get(raw_label, raw_label)
            label = f"{pos_title}: {human_label}"

            if line.get("missing"):
                source = _NO_VALUE
            elif raw_label == "tonnage":
                source = _tonnage_source(pos_input, origin, tariffs, inquiry_date, elements=elements)
            elif raw_label == "fixture":
                source = _ORIGIN_LABELS.get(origin, "экспертно")
            else:
                op_id = op_ids[line_idx] if line_idx < len(op_ids) else None
                source = _operation_source(raw_label, origin, op_id, operations, inquiry_date)

            rows.append(SourceRow(
                label=label,
                origin=origin,
                amount_min=amount_min,
                amount_max=amount_max,
                source=source,
            ))

    for group_key in ("work", "metal", "other"):
        for idx, line in enumerate(quote.get(group_key) or []):
            label, source = _extra_line_source(line, idx, snapshot)
            rows.append(SourceRow(
                label=label,
                origin=str(line.get("origin") or ""),
                amount_min=q2(Decimal(str(line.get("amount_min") or "0"))),
                amount_max=q2(Decimal(str(line.get("amount_max") or "0"))),
                source=source,
            ))
    return rows


def _vat_rate_label(offer: Any) -> str:
    vat_rate = getattr(offer, "vat_rate", None)
    if vat_rate is None:
        return _NO_VALUE
    pct = Decimal(vat_rate) * Decimal(100)
    return f"{_fmt_percent(pct)} %"


def _offer_net_amount(data: OfferDocumentData) -> Decimal:
    price_net = getattr(data.offer, "price_net", None)
    if price_net is not None:
        return q2(Decimal(price_net))
    return q2(sum((line.amount for line in data.client_lines), _ZERO))


def _payment_terms_lines(offer: Any) -> list[str]:
    terms = getattr(offer, "payment_terms", None) or []
    if not terms:
        return [_NO_VALUE]
    lines: list[str] = []
    for idx, stage in enumerate(terms, 1):
        share_text = _fmt_percent(Decimal(str(stage["share"])))
        days = int(stage["days"])
        when = "в день принятия" if days == 0 else f"{days} дн. от принятия"
        lines.append(f"{idx}. {share_text} % — {when}")
    return lines


def _provenance_summary(snapshot: dict[str, Any]) -> tuple[list[tuple[str, Decimal, Decimal]], Decimal, Decimal]:
    quote = snapshot.get("quote") or {}
    p_min = quote.get("provenance_min") or {}
    p_max = quote.get("provenance_max") or {}
    keys = list(_ORIGIN_ORDER) + [k for k in p_min if k not in _ORIGIN_ORDER]
    rows: list[tuple[str, Decimal, Decimal]] = []
    sum_min = _ZERO
    sum_max = _ZERO
    for key in keys:
        if key not in p_min and key not in p_max:
            continue
        val_min = q2(Decimal(str(p_min.get(key, "0"))))
        val_max = q2(Decimal(str(p_max.get(key, "0"))))
        sum_min += val_min
        sum_max += val_max
        rows.append((key, val_min, val_max))
    return rows, q2(sum_min), q2(sum_max)


def _pdf_styles(normal_font: str, bold_font: str) -> dict[str, ParagraphStyle]:
    return {
        "title": ParagraphStyle(
            "Title",
            fontName=bold_font,
            fontSize=14,
            leading=18,
            spaceAfter=4,
            textColor=colors.HexColor("#111827"),
        ),
        "heading": ParagraphStyle(
            "Heading",
            fontName=bold_font,
            fontSize=11,
            leading=14,
            spaceBefore=8,
            spaceAfter=4,
            textColor=colors.HexColor("#111827"),
        ),
        "body": ParagraphStyle(
            "Body",
            fontName=normal_font,
            fontSize=9,
            leading=12,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#1F2937"),
        ),
        "body_bold": ParagraphStyle(
            "BodyBold",
            fontName=bold_font,
            fontSize=9,
            leading=12,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#111827"),
        ),
        "small": ParagraphStyle(
            "Small",
            fontName=normal_font,
            fontSize=8,
            leading=10.5,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#1F2937"),
        ),
        "small_bold": ParagraphStyle(
            "SmallBold",
            fontName=bold_font,
            fontSize=8,
            leading=10.5,
            alignment=TA_LEFT,
            textColor=colors.HexColor("#111827"),
        ),
        "num": ParagraphStyle(
            "Num",
            fontName=normal_font,
            fontSize=9,
            leading=12,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#1F2937"),
        ),
        "num_bold": ParagraphStyle(
            "NumBold",
            fontName=bold_font,
            fontSize=9,
            leading=12,
            alignment=TA_RIGHT,
            textColor=colors.HexColor("#111827"),
        ),
    }


def _p(text: str, style: ParagraphStyle) -> Paragraph:
    return Paragraph(escape(text).replace("\n", "<br/>"), style)


def _party_paragraph(title: str, party: dict[str, Any], *, is_legal: bool, styles: dict[str, ParagraphStyle]) -> Paragraph:
    req = party.get("requisites") or {}
    lines = [
        f"<b>{escape(title)}</b>",
        escape(_text_or_missing(party.get("name"))),
        f"ИНН: {escape(_text_or_missing(party.get('tax_id')))}",
        f"Адрес: {escape(_text_or_missing(req.get('address')))}",
    ]
    if is_legal:
        lines.extend([
            f"Банк: {escape(_text_or_missing(req.get('bank_name')))}",
            f"Р/с: {escape(_text_or_missing(req.get('bank_account')))}",
            f"БИК: {escape(_text_or_missing(req.get('bik')))}",
        ])
    return Paragraph("<br/>".join(lines), styles["small"])


def _build_common_story(
    data: OfferDocumentData,
    styles: dict[str, ParagraphStyle],
    *,
    internal: bool,
) -> list[Any]:
    offer = data.offer
    legal = data.legal or {}
    counterparty = data.counterparty or {}
    legal_req = legal.get("requisites") or {}
    net = _offer_net_amount(data)
    vat_label = _vat_rate_label(offer)

    title_suffix = " (внутренняя форма)" if internal else ""
    story: list[Any] = [
        _p(f"КП № {offer.number}, версия {offer.version}{title_suffix}", styles["title"]),
        _p(
            f"Дата выпуска: {_fmt_date(getattr(offer, 'issued_at', None))}   |   "
            f"Действует до: {_fmt_date(getattr(offer, 'valid_until', None))}",
            styles["body"],
        ),
    ]
    if data.inquiry_title.strip():
        story.append(_p(f"Объект / заявка: {data.inquiry_title.strip()}", styles["body"]))
    story.append(Spacer(1, 6))

    parties = Table(
        [[
            _party_paragraph("Исполнитель", legal, is_legal=True, styles=styles),
            _party_paragraph("Заказчик", counterparty, is_legal=False, styles=styles),
        ]],
        colWidths=[90 * mm, 90 * mm],
    )
    parties.setStyle(TableStyle([
        ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#D1D5DB")),
        ("INNERGRID", (0, 0), (-1, -1), 0.5, colors.HexColor("#D1D5DB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 6),
        ("RIGHTPADDING", (0, 0), (-1, -1), 6),
        ("TOPPADDING", (0, 0), (-1, -1), 5),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 5),
    ]))
    story.append(parties)
    story.append(Spacer(1, 8))

    story.append(_p("Спецификация", styles["heading"]))
    spec_rows: list[list[Any]] = [[
        _p("№", styles["body_bold"]),
        _p("Наименование", styles["body_bold"]),
        _p("Сумма", styles["num_bold"]),
    ]]
    for idx, line in enumerate(data.client_lines, 1):
        spec_rows.append([
            _p(str(idx), styles["body"]),
            _p(line.title, styles["body"]),
            _p(_fmt_money(line.amount), styles["num"]),
        ])
    spec_table = Table(spec_rows, colWidths=[14 * mm, 124 * mm, 42 * mm], repeatRows=1)
    spec_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#9CA3AF")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 4),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
    ]))
    story.append(spec_table)
    story.append(Spacer(1, 6))

    # Итоги отдельной таблицей, чтобы столбец «Сумма» спецификации суммировался строго в итог без НДС.
    totals_rows = [
        [_p("Итого без НДС", styles["body_bold"]), _p(_fmt_money(net), styles["num_bold"])],
        [_p(f"НДС ({vat_label})", styles["body"]), _p(_fmt_money(data.vat), styles["num"])],
        [_p("Итого с НДС", styles["body_bold"]), _p(_fmt_money(data.gross), styles["num_bold"])],
    ]
    totals_table = Table(totals_rows, colWidths=[138 * mm, 42 * mm])
    totals_table.setStyle(TableStyle([
        ("LINEABOVE", (0, 2), (-1, 2), 0.6, colors.HexColor("#9CA3AF")),
        ("LEFTPADDING", (0, 0), (-1, -1), 5),
        ("RIGHTPADDING", (0, 0), (-1, -1), 5),
        ("TOPPADDING", (0, 0), (-1, -1), 2),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 2),
    ]))
    story.append(totals_table)
    story.append(Spacer(1, 8))

    story.append(_p(f"Срок изготовления: {_text_or_missing(getattr(offer, 'lead_time', None))}", styles["body"]))
    story.append(Spacer(1, 4))
    story.append(_p("Условия оплаты:", styles["body_bold"]))
    for term_line in _payment_terms_lines(offer):
        story.append(_p(term_line, styles["body"]))
    story.append(Spacer(1, 4))
    note = getattr(offer, "note", None)
    if note and note.strip():
        story.append(_p(f"Примечание: {note.strip()}", styles["body"]))
    story.append(Spacer(1, 12))

    signer_title = _text_or_missing(legal_req.get("signer_title"))
    signer_name = _text_or_missing(legal_req.get("signer_name"))
    story.append(_p(f"{signer_title}   ____________________   / {signer_name} /", styles["body_bold"]))
    return story


def _render_pdf(story: list[Any], *, title: str) -> bytes:
    with BytesIO() as buf:
        doc = SimpleDocTemplate(
            buf,
            pagesize=A4,
            leftMargin=15 * mm,
            rightMargin=15 * mm,
            topMargin=15 * mm,
            bottomMargin=15 * mm,
            title=title,
        )
        doc.build(story)
        return buf.getvalue()


def client_pdf(data: OfferDocumentData) -> bytes:
    """Генерирует клиентский PDF без ставок, тарифов, вилки и происхождения."""
    normal_font, bold_font = _ensure_fonts()
    styles = _pdf_styles(normal_font, bold_font)
    story = _build_common_story(data, styles, internal=False)
    return _render_pdf(story, title=f"КП {data.offer.number} v{data.offer.version}")


def internal_pdf(data: OfferDocumentData) -> bytes:
    """Генерирует внутренний PDF с расшифровкой строк и сводкой происхождения."""
    normal_font, bold_font = _ensure_fonts()
    styles = _pdf_styles(normal_font, bold_font)
    story = _build_common_story(data, styles, internal=True)

    snapshot = getattr(data.offer, "snapshot", None) or {}
    quote = snapshot.get("quote") or {}
    if "total_min" in quote and "total_max" in quote:
        story.append(Spacer(1, 6))
        story.append(_p(
            f"Диапазон предрасчёта без НДС: {_fmt_money(Decimal(str(quote['total_min'])))} — "
            f"{_fmt_money(Decimal(str(quote['total_max'])))}",
            styles["body"],
        ))

    story.append(Spacer(1, 10))
    story.append(_p("Расшифровка", styles["heading"]))
    rows = source_rows(snapshot)
    breakdown_data: list[list[Any]] = [[
        _p("Строка", styles["small_bold"]),
        _p("Происхождение", styles["small_bold"]),
        _p("Мин.", styles["num_bold"]),
        _p("Макс.", styles["num_bold"]),
        _p("Источник", styles["small_bold"]),
    ]]
    for row in rows:
        breakdown_data.append([
            _p(row.label, styles["small"]),
            _p(_origin_label(row.origin), styles["small"]),
            _p(_fmt_money(row.amount_min), styles["num"]),
            _p(_fmt_money(row.amount_max), styles["num"]),
            _p(row.source, styles["small"]),
        ])
    breakdown_table = Table(
        breakdown_data,
        colWidths=[40 * mm, 31 * mm, 23 * mm, 23 * mm, 63 * mm],
        repeatRows=1,
    )
    breakdown_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#9CA3AF")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(breakdown_table)

    story.append(Spacer(1, 8))
    story.append(_p("Сводка происхождения", styles["heading"]))
    prov_rows, sum_min, sum_max = _provenance_summary(snapshot)
    prov_data: list[list[Any]] = [[
        _p("Происхождение", styles["small_bold"]),
        _p("Мин.", styles["num_bold"]),
        _p("Макс.", styles["num_bold"]),
    ]]
    for origin_key, val_min, val_max in prov_rows:
        prov_data.append([
            _p(_origin_label(origin_key), styles["small"]),
            _p(_fmt_money(val_min), styles["num"]),
            _p(_fmt_money(val_max), styles["num"]),
        ])
    prov_data.append([
        _p("Итого", styles["small_bold"]),
        _p(_fmt_money(sum_min), styles["num_bold"]),
        _p(_fmt_money(sum_max), styles["num_bold"]),
    ])
    prov_table = Table(prov_data, colWidths=[96 * mm, 42 * mm, 42 * mm], repeatRows=1)
    prov_table.setStyle(TableStyle([
        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#F3F4F6")),
        ("BACKGROUND", (0, -1), (-1, -1), colors.HexColor("#F9FAFB")),
        ("BOX", (0, 0), (-1, -1), 0.6, colors.HexColor("#9CA3AF")),
        ("INNERGRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#D1D5DB")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ("LEFTPADDING", (0, 0), (-1, -1), 4),
        ("RIGHTPADDING", (0, 0), (-1, -1), 4),
        ("TOPPADDING", (0, 0), (-1, -1), 3),
        ("BOTTOMPADDING", (0, 0), (-1, -1), 3),
    ]))
    story.append(prov_table)
    return _render_pdf(story, title=f"КП {data.offer.number} v{data.offer.version} (внутренняя)")


def _write_text_cell(cell: Any, value: str) -> None:
    """Записывает строку в ячейку как чистый текст без распознавания формул."""
    cell.value = value
    cell.data_type = "s"


def _append_row(sheet: Any, values: Sequence[Any]) -> int:
    """Добавляет строку в лист, пропуская все строковые значения через текстовый помощник."""
    sheet.append(list(values))
    row_idx = sheet.max_row
    for col_idx, value in enumerate(values, 1):
        if isinstance(value, str):
            _write_text_cell(sheet.cell(row_idx, col_idx), value)
    return row_idx


def _set_money_cells(sheet: Any, row_idx: int, cols: tuple[int, ...]) -> None:
    for col in cols:
        sheet.cell(row_idx, col).number_format = "0.00"


def internal_xlsx(data: OfferDocumentData) -> bytes:
    """Генерирует внутреннюю книгу xlsx с листами «КП» и «Расшифровка»."""
    offer = data.offer
    legal = data.legal or {}
    counterparty = data.counterparty or {}
    legal_req = legal.get("requisites") or {}
    cp_req = counterparty.get("requisites") or {}
    snapshot = getattr(offer, "snapshot", None) or {}
    quote = snapshot.get("quote") or {}
    net = _offer_net_amount(data)
    vat_label = _vat_rate_label(offer)

    bold = Font(bold=True)
    header_font = Font(bold=True)

    with BytesIO() as output:
        book = Workbook()

        cp_sheet = book.active
        cp_sheet.title = "КП"
        _append_row(cp_sheet, [f"КП № {offer.number}, версия {offer.version}"])
        cp_sheet.cell(1, 1).font = Font(bold=True, size=12)
        _append_row(cp_sheet, ["Номер КП", str(offer.number)])
        _append_row(cp_sheet, ["Версия", int(offer.version)])
        _append_row(cp_sheet, ["Дата выпуска", _fmt_date(getattr(offer, "issued_at", None))])
        _append_row(cp_sheet, ["Действует до", _fmt_date(getattr(offer, "valid_until", None))])
        _append_row(cp_sheet, ["Объект / заявка", data.inquiry_title.strip() or _NO_VALUE])
        _append_row(cp_sheet, [])

        row_idx = _append_row(cp_sheet, ["Исполнитель", _text_or_missing(legal.get("name"))])
        cp_sheet.cell(row_idx, 1).font = bold
        _append_row(cp_sheet, ["ИНН исполнителя", _text_or_missing(legal.get("tax_id"))])
        _append_row(cp_sheet, ["Адрес исполнителя", _text_or_missing(legal_req.get("address"))])
        _append_row(cp_sheet, ["Банк", _text_or_missing(legal_req.get("bank_name"))])
        _append_row(cp_sheet, ["Расчётный счёт", _text_or_missing(legal_req.get("bank_account"))])
        _append_row(cp_sheet, ["БИК", _text_or_missing(legal_req.get("bik"))])
        _append_row(cp_sheet, [
            "Подписант",
            f"{_text_or_missing(legal_req.get('signer_title'))} — {_text_or_missing(legal_req.get('signer_name'))}",
        ])
        _append_row(cp_sheet, [])

        row_idx = _append_row(cp_sheet, ["Заказчик", _text_or_missing(counterparty.get("name"))])
        cp_sheet.cell(row_idx, 1).font = bold
        _append_row(cp_sheet, ["ИНН заказчика", _text_or_missing(counterparty.get("tax_id"))])
        _append_row(cp_sheet, ["Адрес заказчика", _text_or_missing(cp_req.get("address"))])
        _append_row(cp_sheet, [])

        row_idx = _append_row(cp_sheet, ["Спецификация"])
        cp_sheet.cell(row_idx, 1).font = bold
        row_idx = _append_row(cp_sheet, ["№", "Наименование", "Сумма"])
        for col in range(1, 4):
            cp_sheet.cell(row_idx, col).font = header_font
        for idx, line in enumerate(data.client_lines, 1):
            row_idx = _append_row(cp_sheet, [idx, line.title, q2(line.amount)])
            _set_money_cells(cp_sheet, row_idx, (3,))

        row_idx = _append_row(cp_sheet, [None, "Итого без НДС", net])
        cp_sheet.cell(row_idx, 2).font = bold
        _set_money_cells(cp_sheet, row_idx, (3,))
        row_idx = _append_row(cp_sheet, [None, f"НДС ({vat_label})", q2(data.vat)])
        _set_money_cells(cp_sheet, row_idx, (3,))
        row_idx = _append_row(cp_sheet, [None, "Итого с НДС", q2(data.gross)])
        cp_sheet.cell(row_idx, 2).font = bold
        _set_money_cells(cp_sheet, row_idx, (3,))

        if "total_min" in quote and "total_max" in quote:
            row_idx = _append_row(cp_sheet, [None, "Предрасчёт мин. без НДС", q2(Decimal(str(quote["total_min"])))])
            _set_money_cells(cp_sheet, row_idx, (3,))
            row_idx = _append_row(cp_sheet, [None, "Предрасчёт макс. без НДС", q2(Decimal(str(quote["total_max"])))])
            _set_money_cells(cp_sheet, row_idx, (3,))

        _append_row(cp_sheet, [])
        _append_row(cp_sheet, ["Срок изготовления", _text_or_missing(getattr(offer, "lead_time", None))])
        _append_row(cp_sheet, ["Условия оплаты", "; ".join(_payment_terms_lines(offer))])
        _append_row(cp_sheet, ["Примечание", _text_or_missing(getattr(offer, "note", None))])

        cp_sheet.column_dimensions["A"].width = 24
        cp_sheet.column_dimensions["B"].width = 48
        cp_sheet.column_dimensions["C"].width = 18

        detail_sheet = book.create_sheet("Расшифровка")
        _append_row(detail_sheet, ["Строка", "Происхождение", "Сумма мин.", "Сумма макс.", "Источник"])
        for col in range(1, 6):
            detail_sheet.cell(1, col).font = header_font

        for row in source_rows(snapshot):
            row_idx = _append_row(
                detail_sheet,
                [row.label, _origin_label(row.origin), row.amount_min, row.amount_max, row.source],
            )
            _set_money_cells(detail_sheet, row_idx, (3, 4))
            detail_sheet.cell(row_idx, 5).alignment = Alignment(wrap_text=True)

        _append_row(detail_sheet, [])
        row_idx = _append_row(detail_sheet, ["Сводка происхождения"])
        detail_sheet.cell(row_idx, 1).font = bold
        row_idx = _append_row(detail_sheet, ["Происхождение", "Сумма мин.", "Сумма макс."])
        for col in range(1, 4):
            detail_sheet.cell(row_idx, col).font = header_font

        prov_rows, sum_min, sum_max = _provenance_summary(snapshot)
        for origin_key, val_min, val_max in prov_rows:
            row_idx = _append_row(detail_sheet, [_origin_label(origin_key), val_min, val_max])
            _set_money_cells(detail_sheet, row_idx, (2, 3))
        row_idx = _append_row(detail_sheet, ["Итого", sum_min, sum_max])
        detail_sheet.cell(row_idx, 1).font = bold
        _set_money_cells(detail_sheet, row_idx, (2, 3))

        detail_sheet.column_dimensions["A"].width = 36
        detail_sheet.column_dimensions["B"].width = 18
        detail_sheet.column_dimensions["C"].width = 16
        detail_sheet.column_dimensions["D"].width = 16
        detail_sheet.column_dimensions["E"].width = 56

        book.save(output)
        book.close()
        return output.getvalue()


__all__ = [
    "OTHER_KIND_TITLES",
    "OfferDocumentData",
    "OfferDocumentFontMissing",
    "SourceRow",
    "client_pdf",
    "document_name",
    "internal_pdf",
    "internal_xlsx",
    "source_rows",
]
