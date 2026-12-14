from __future__ import annotations

from dataclasses import replace
from decimal import Decimal

from bulat.cutting.fingerprint import input_fingerprint
from bulat.cutting.model import PartLine, Rule, Rules
from bulat.demo.kmd_package import demo_rules


def test_fingerprint_stable_and_sensitive() -> None:
    parts = [
        PartLine(
            1,
            "Швеллер 20П",
            "ГОСТ 8240-97",
            "С255",
            5980,
            48,
            Decimal("110.03"),
            marks=(("П1", 48),),
        ),
        PartLine(
            2,
            "-20x400",
            "ГОСТ 19903-2015",
            "С355",
            400,
            14,
            Decimal("25.12"),
            marks=(("К1", 14),),
        ),
    ]
    rules = demo_rules()

    base = input_fingerprint(parts, rules)
    assert len(base) == 64
    assert all(ch in "0123456789abcdef" for ch in base)

    # Тот же вход в другом порядке строк — тот же отпечаток.
    assert input_fingerprint(list(reversed(parts)), rules) == base

    # Порядок правил в by_key не влияет на отпечаток.
    reordered_rules = Rules(
        default=rules.default,
        by_key=dict(reversed(list(rules.by_key.items()))),
        flat_allowance=rules.flat_allowance,
        splice_price=rules.splice_price,
    )
    assert input_fingerprint(parts, reordered_rules) == base

    # Смена отправочных марок не меняет отпечаток.
    changed_marks = [replace(parts[0], marks=(("П99", 48),)), replace(parts[1], marks=())]
    assert input_fingerprint(changed_marks, rules) == base

    # Смена длины, количества, стали, цены, реза меняет отпечаток.
    assert input_fingerprint([replace(parts[0], length_mm=5990), parts[1]], rules) != base
    assert input_fingerprint([replace(parts[0], quantity=47), parts[1]], rules) != base
    assert input_fingerprint([replace(parts[0], steel="С355"), parts[1]], rules) != base

    changed_price = Rules(
        default=replace(rules.default, price_per_tonne=Decimal("91000")),
        by_key=rules.by_key,
        flat_allowance=rules.flat_allowance,
        splice_price=rules.splice_price,
    )
    assert input_fingerprint(parts, changed_price) != base

    changed_kerf = Rules(
        default=replace(rules.default, kerf_mm=4),
        by_key=rules.by_key,
        flat_allowance=rules.flat_allowance,
        splice_price=rules.splice_price,
    )
    assert input_fingerprint(parts, changed_kerf) != base


def test_fingerprint_invariant_to_decimal_representation_and_db_roundtrip(session) -> None:
    from io import BytesIO
    from openpyxl import Workbook

    from bulat.cutting.model import rules_from_json, rules_to_json
    from bulat.imports.parts_table import parse_parts_table
    from bulat.services.materials import order_parts, replace_order_parts
    from factories import SYS, make_order

    book = Workbook()
    sheet = book.active
    sheet.append([
        "Позиция",
        "Профиль",
        "ГОСТ профиля",
        "Марка стали",
        "Длина, мм",
        "Кол-во",
        "Масса детали, кг",
        "Отправочные марки",
    ])
    sheet.append([1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 2, "92.0", "П1 (2)"])
    sheet.append([2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 4, "25.100", "К1 (4)"])
    buf = BytesIO()
    book.save(buf)
    book.close()

    parsed = parse_parts_table(buf.getvalue(), "parts.xlsx")
    order = make_order(session)
    replace_order_parts(session, SYS, order.id, parsed)
    session.flush()
    from_db = order_parts(session, order.id)

    rules = demo_rules()
    assert input_fingerprint(parsed, rules) == input_fingerprint(from_db, rules)

    r_short = Rules(
        default=Rule(price_per_tonne=Decimal("90000")),
        by_key={("Швеллер 20П", "С255"): Rule(price_per_tonne=Decimal("92"))},
        flat_allowance=Decimal("0.03"),
        splice_price=Decimal("0"),
    )
    r_trailing = Rules(
        default=Rule(price_per_tonne=Decimal("90000.00")),
        by_key={("Швеллер 20П", "С255"): Rule(price_per_tonne=Decimal("92.000"))},
        flat_allowance=Decimal("0.030"),
        splice_price=Decimal("0.00"),
    )
    assert input_fingerprint(parsed, r_short) == input_fingerprint(parsed, r_trailing)
    assert rules_to_json(r_short) == rules_to_json(r_trailing)
    assert rules_to_json(r_trailing)["default"]["price_per_tonne"] == "90000"
    assert rules_to_json(r_trailing)["default"]["flat_allowance"] == "0.03"
    assert rules_to_json(r_trailing)["default"]["splice_price"] == "0"
    assert rules_to_json(r_trailing)["rules"][0]["price_per_tonne"] == "92"
    assert rules_from_json(rules_to_json(r_trailing)) == r_trailing

    r_different = Rules(
        default=Rule(price_per_tonne=Decimal("90000.01")),
        by_key=r_short.by_key,
        flat_allowance=r_short.flat_allowance,
        splice_price=r_short.splice_price,
    )
    assert input_fingerprint(parsed, r_short) != input_fingerprint(parsed, r_different)
    assert input_fingerprint(parsed, r_short) != input_fingerprint(
        [replace(parsed[0], weight_kg=Decimal("92.01")), parsed[1]],
        r_short,
    )
