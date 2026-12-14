from decimal import Decimal

import pytest

from bulat.cutting.model import (
    Demand,
    PartLine,
    Rule,
    Rules,
    rules_from_json,
    rules_have_twins,
    rules_to_json,
)
from bulat.cutting.summary import GroupSummary, kg_per_mm, summarize
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.imports.parts_table import parse_parts_table


def test_plate_group_by_thickness():
    plate = PartLine(1, "-20x400", "ГОСТ 19903-2015", "С355", 400, 14, Decimal("25.12"))
    rolled = PartLine(2, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5980, 48, Decimal("110.03"))

    assert plate.is_plate is True
    assert plate.group == "Лист 20"
    assert rolled.is_plate is False
    assert rolled.group == "Швеллер 20П"


def test_rule_lookup_order():
    r_specific = Rule(stock_lengths_mm=(6000,), price_per_tonne=Decimal("95000"))
    r_group = Rule(stock_lengths_mm=(12000,), kerf_mm=3)
    r_default = Rule(stock_lengths_mm=(12000,), kerf_mm=5)
    rules = Rules(
        default=r_default,
        by_key={
            ("Труба 80x80x4", "С355"): r_specific,
            ("Труба 80x80x4", None): r_group,
        },
    )

    assert rules.rule_for("Труба 80x80x4", "С355") == r_specific
    assert rules.rule_for("Труба 80x80x4", "С255") == r_group
    assert rules.rule_for("Уголок 100x8", "С255") == r_default


def test_usable_length():
    assert Rule(end_trim_mm=20).usable(12000) == 11980


def test_rules_from_json_roundtrip_and_errors():
    payload = {
        "default": {
            "stock_lengths_mm": [12000, 9000],
            "kerf_mm": 3,
            "end_trim_mm": 20,
            "max_splices": 1,
            "min_piece_mm": 500,
            "price_per_tonne": "85000",
            "flat_allowance": "0.03",
            "splice_price": "1500",
        },
        "rules": [
            {
                "group": "Труба 80x80x4",
                "steel": "С355",
                "stock_lengths_mm": [12000],
                "kerf_mm": 2,
                "end_trim_mm": 0,
                "max_splices": 0,
                "min_piece_mm": 300,
                "price_per_tonne": "98000",
            },
            {
                "group": "Лист 20",
                "steel": None,
                "price_per_tonne": "92000",
            },
        ],
    }

    rules = rules_from_json(payload)

    assert rules.default == Rule(
        stock_lengths_mm=(12000, 9000),
        kerf_mm=3,
        end_trim_mm=20,
        max_splices=1,
        min_piece_mm=500,
        price_per_tonne=Decimal("85000"),
    )
    assert rules.flat_allowance == Decimal("0.03")
    assert rules.splice_price == Decimal("1500")
    assert rules.rule_for("Труба 80x80x4", "С355").max_splices == 0
    assert rules.rule_for("Лист 20", "С355").price_per_tonne == Decimal("92000")
    assert Demand(1, 5980, 48).length_mm == 5980

    bad_defaults = [
        {"stock_lengths_mm": []},
        {"stock_lengths_mm": [0]},
        {"kerf_mm": -1},
        {"end_trim_mm": -1},
        {"min_piece_mm": -1},
        {"max_splices": 2},
        {"stock_lengths_mm": [12000], "end_trim_mm": 12000},
        {"unknown_field": 1},
    ]
    for bad in bad_defaults:
        with pytest.raises(ValueError, match="^rules_invalid$"):
            rules_from_json({"default": bad, "rules": []})

    with pytest.raises(ValueError, match="^rules_invalid$"):
        rules_from_json({"default": {}, "rules": [{"group": "I30Б1", "unknown": 1}]})


def test_summary_of_demo_package():
    parts = parse_parts_table(build_package()[FILES["parts"]], "p.xlsx")
    summary = summarize(parts)

    assert len(summary) == 11
    by_key = {(item.group, item.steel): item for item in summary}

    ch20 = by_key[("Швеллер 20П", "С255")]
    assert isinstance(ch20, GroupSummary)
    assert ch20.plate is False
    assert ch20.parts == 60
    assert ch20.length_mm == 359_280
    assert ch20.net_kg == Decimal("6610.68")
    assert kg_per_mm(ch20) == Decimal("6610.68") / Decimal(359_280)

    t140 = by_key[("Труба 140x140x5", "С355")]
    assert t140.parts == 21
    assert t140.length_mm == 212_800

    assert sum((item.net_kg for item in summary), Decimal(0)) == Decimal("22554.26")

    plate = by_key[("Лист 20", "С355")]
    assert plate.plate is True
    with pytest.raises(ValueError):
        kg_per_mm(plate)


def test_same_profile_two_steels_two_groups():
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 6000, 4, Decimal("110.40")),
        PartLine(2, "Швеллер 20П", "ГОСТ 8240-97", "С355", 5000, 2, Decimal("92.00")),
    ]
    summary = summarize(parts)

    assert len(summary) == 2
    assert [(s.group, s.steel, s.parts, s.length_mm, s.net_kg) for s in summary] == [
        ("Швеллер 20П", "С255", 4, 24000, Decimal("441.60")),
        ("Швеллер 20П", "С355", 2, 10000, Decimal("184.00")),
    ]


def test_rules_roundtrip():
    import json

    for original in (demo_rules(), Rules()):
        serialized = rules_to_json(original)
        encoded = json.dumps(serialized, ensure_ascii=False)
        assert rules_from_json(json.loads(encoded)) == original

    # Порядок ключей в by_key не меняет JSON-представление.
    r1 = Rules(
        by_key={
            ("Швеллер 20П", "С255"): Rule(price_per_tonne=Decimal("90000")),
            ("Лист 10", None): Rule(price_per_tonne=Decimal("85000")),
        }
    )
    r2 = Rules(
        by_key={
            ("Лист 10", None): Rule(price_per_tonne=Decimal("85000")),
            ("Швеллер 20П", "С255"): Rule(price_per_tonne=Decimal("90000")),
        }
    )
    assert rules_to_json(r1) == rules_to_json(r2)


def test_rule_for_latin_steel_finds_cyrillic_rule():
    r_specific = Rule(kerf_mm=7)
    r_group = Rule(kerf_mm=3)
    rules = Rules(by_key={("Труба 80x80x4", "С355"): r_specific, ("Труба 80x80x4", None): r_group})

    assert rules.rule_for("Труба 80x80x4", "C355") is r_specific


def test_rule_for_group_key():
    r_specific = Rule(kerf_mm=7)
    rules = Rules(by_key={("Труба 80x80x4", "С355"): r_specific})

    assert rules.rule_for("Труба 80х80х4", "С355") is r_specific


def test_rule_for_group_only_by_key():
    r_group = Rule(kerf_mm=3)
    rules = Rules(default=Rule(kerf_mm=5), by_key={("Лист 10", None): r_group})

    assert rules.rule_for("Лиcт 10", "С255") is r_group


def test_stored_twins_are_tolerated():
    data = {
        "default": {},
        "rules": [
            {"group": "Лист 10", "steel": "С255", "kerf_mm": 1},
            {"group": "Лист 10", "steel": "C255", "kerf_mm": 2},
            {"group": "Лист 10", "steel": None, "kerf_mm": 3},
        ],
    }
    rules = rules_from_json(data)

    assert rules.rule_for("Лист 10", "С255").kerf_mm == 1
    assert rules.rule_for("Лист 10", "C255").kerf_mm == 2
    assert rules.rule_for("Лист 10", "c255").kerf_mm == 3
    assert rules_to_json(rules_from_json(rules_to_json(rules))) == rules_to_json(rules)


def test_rules_have_twins():
    twins = Rules(by_key={("Лист 10", "С255"): Rule(), ("Лист 10", "C255"): Rule(kerf_mm=1)})
    clean = Rules(by_key={("Лист 10", "С255"): Rule(), ("Лист 10", "С355"): Rule(kerf_mm=1)})

    assert rules_have_twins(twins) is True
    assert rules_have_twins(clean) is False
    assert rules_have_twins(Rules()) is False
