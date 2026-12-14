from __future__ import annotations

from dataclasses import replace
from decimal import ROUND_HALF_UP, Decimal

import pytest

from bulat.cutting import CuttingPlan, PartLine, Rule, Rules, plan_cutting
from bulat.cutting.layout import better, purchased_mm, violations
from bulat.cutting.model import Demand, rules_from_json
from bulat.cutting.summary import summarize
from bulat.demo.kmd_package import FILES, build_package, demo_rules
from bulat.imports.parts_table import parse_parts_table


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _q1(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.1"), rounding=ROUND_HALF_UP)


@pytest.fixture(scope="module")
def demo_parts() -> list[PartLine]:
    return parse_parts_table(build_package()[FILES["parts"]], FILES["parts"])


@pytest.fixture(scope="module")
def demo_plan(demo_parts: list[PartLine]) -> CuttingPlan:
    return plan_cutting(demo_parts, demo_rules(), budget_seconds=20)


def _demand_for(parts: list[PartLine], group: str, standard: str, steel: str) -> list[Demand]:
    return [
        Demand(p.position, p.length_mm, p.quantity)
        for p in parts
        if (p.group, p.standard, p.steel) == (group, standard, steel)
    ]


def test_every_part_is_cut_once(demo_parts: list[PartLine], demo_plan: CuttingPlan) -> None:
    rules = demo_rules()
    assert len(demo_plan.variants) == 2
    assert [v.key for v in demo_plan.variants] == ["no_splice", "splice"]

    for variant in demo_plan.variants:
        assert variant.uncuttable == ()
        allow_splice = variant.key == "splice"
        for grp in variant.groups:
            demand = _demand_for(demo_parts, grp.group, grp.standard, grp.steel)
            rule = rules.rule_for(grp.group, grp.steel)
            assert violations(grp.plan, demand, rule, allow_splice=allow_splice) == []


def test_long_part_spliced_in_both_variants(demo_plan: CuttingPlan) -> None:
    for variant in demo_plan.variants:
        t140 = next(g for g in variant.groups if g.group == "Труба 140x140x5")
        pieces_6 = [piece for bar in t140.plan.bars for piece in bar.pieces if piece.position == 6]
        part1 = sorted(p.length_mm for p in pieces_6 if p.part == 1)
        part2 = sorted((p.length_mm for p in pieces_6 if p.part == 2), reverse=True)
        assert not any(p.part == 0 for p in pieces_6)
        assert len(part1) == 7
        assert len(part2) == 7
        assert all(a + b == 12300 for a, b in zip(part1, part2))


def test_channel_group(demo_plan: CuttingPlan) -> None:
    no_sp, sp = demo_plan.variants
    ch_no = next(g for g in no_sp.groups if g.group == "Швеллер 20П")
    ch_sp = next(g for g in sp.groups if g.group == "Швеллер 20П")

    assert len(ch_no.plan.bars) == 36
    assert ch_no.bars_by_stock == {12000: 36}
    assert len(ch_sp.plan.bars) <= 35


def test_splice_variant_never_buys_more(demo_plan: CuttingPlan) -> None:
    no_sp, sp = demo_plan.variants
    assert sp.purchased_kg <= no_sp.purchased_kg
    for g_no, g_sp in zip(no_sp.groups, sp.groups):
        assert g_sp.purchased_kg <= g_no.purchased_kg
        assert not better(g_no.plan, g_sp.plan)


def test_totals_add_up(demo_parts: list[PartLine], demo_plan: CuttingPlan) -> None:
    summary = summarize(demo_parts)
    rolled_net = sum((s.net_kg for s in summary if not s.plate), Decimal(0))
    plate_net = sum((s.net_kg for s in summary if s.plate), Decimal(0))
    expected_plate_kg = _q2(plate_net * Decimal("1.03"))

    for variant in demo_plan.variants:
        assert variant.net_kg == rolled_net
        assert variant.purchased_kg - variant.net_kg == variant.waste_kg
        assert variant.waste_pct == _q1(variant.waste_kg / variant.purchased_kg * 100)
        assert variant.plate_kg == expected_plate_kg
        for grp in variant.groups:
            assert grp.purchased_kg - grp.net_kg == grp.waste_kg


def test_tube_80_uses_short_stock_when_cheaper(
    demo_parts: list[PartLine], demo_plan: CuttingPlan
) -> None:
    base_rules = demo_rules()
    rules_only_12m = Rules(
        default=base_rules.default,
        by_key={
            k: (replace(v, stock_lengths_mm=(12000,)) if k == ("Труба 80x80x4", None) else v)
            for k, v in base_rules.by_key.items()
        },
        flat_allowance=base_rules.flat_allowance,
        splice_price=base_rules.splice_price,
    )
    # Детерминированное сравнение на быстрой раскладке (budget_seconds=0), не зависит от скорости машины.
    plan_multi_0 = plan_cutting(demo_parts, base_rules, budget_seconds=0)
    plan_12m_0 = plan_cutting(demo_parts, rules_only_12m, budget_seconds=0)

    for variant_multi, variant_12m in zip(plan_multi_0.variants, plan_12m_0.variants):
        t80 = next(g for g in variant_multi.groups if g.group == "Труба 80x80x4")
        t80_12m = next(g for g in variant_12m.groups if g.group == "Труба 80x80x4")
        assert set(t80.bars_by_stock).issubset({12000, 6000})
        assert 6000 in t80.bars_by_stock
        assert purchased_mm(t80.plan) < purchased_mm(t80_12m.plan)

    # На демо-пакете суммарная длина «Труба 80x80x4» = 35*1480 + 20*5990 = 171600 мм,
    # поэтому при одном хлысте 12000 мм нужно минимум ceil(171600 / 12000) = 15 хлыстов (180000 мм).
    for variant in demo_plan.variants:
        t80_demo = next(g for g in variant.groups if g.group == "Труба 80x80x4")
        assert set(t80_demo.bars_by_stock).issubset({12000, 6000})
        assert purchased_mm(t80_demo.plan) < 180_000


def test_cost_and_flat_estimate(demo_parts: list[PartLine], demo_plan: CuttingPlan) -> None:
    rules = demo_rules()
    summary = summarize(demo_parts)
    rolled_net = sum((s.net_kg for s in summary if not s.plate), Decimal(0))
    multiplier = Decimal(1) + rules.flat_allowance

    expected_plate_cost = sum(
        _q2(
            _q2(item.net_kg * multiplier)
            / Decimal(1000)
            * rules.rule_for(item.group, item.steel).price_per_tonne
        )
        for item in summary
        if item.plate
    )
    expected_flat_cost = sum(
        _q2(
            _q2(item.net_kg * multiplier)
            / Decimal(1000)
            * rules.rule_for(item.group, item.steel).price_per_tonne
        )
        for item in summary
    )

    def _expected_variant_cost(variant) -> Decimal:
        rolled_cost = sum(
            _q2(
                grp.purchased_kg
                / Decimal(1000)
                * rules.rule_for(grp.group, grp.steel).price_per_tonne
            )
            for grp in variant.groups
        )
        return rolled_cost + expected_plate_cost + _q2(Decimal(variant.splices) * rules.splice_price)

    no_sp, sp = demo_plan.variants
    assert no_sp.cost_complete is True
    assert sp.cost_complete is True
    expected_no_cost = _expected_variant_cost(no_sp)
    expected_sp_cost = _expected_variant_cost(sp)
    assert no_sp.cost == expected_no_cost
    assert sp.cost == expected_sp_cost

    assert demo_plan.flat.rolled_kg == _q2(rolled_net * Decimal("1.03"))
    assert demo_plan.flat.plate_kg == no_sp.plate_kg
    assert demo_plan.flat.cost == expected_flat_cost

    assert demo_plan.recommended_by == "cost"
    expected_rec = "splice" if expected_sp_cost < expected_no_cost else "no_splice"
    assert demo_plan.recommended == expected_rec


def test_splices_forbidden(demo_parts: list[PartLine]) -> None:
    base = demo_rules()
    no_splice_rules = Rules(
        default=replace(base.default, max_splices=0),
        by_key={k: v for k, v in base.by_key.items() if k[0] != "Труба 140x140x5"},
        flat_allowance=base.flat_allowance,
        splice_price=base.splice_price,
    )
    plan = plan_cutting(demo_parts, no_splice_rules, budget_seconds=0)

    assert plan.recommended is None
    assert plan.recommended_by == "none"
    for variant in plan.variants:
        assert variant.uncuttable == (6,)
        assert len(variant.groups) == 7
        t140 = next(g for g in variant.groups if g.group == "Труба 140x140x5")
        assert len(t140.plan.bars) == 14


def test_no_prices_recommends_by_mass(demo_parts: list[PartLine]) -> None:
    base = demo_rules()
    free_rules = Rules(
        default=replace(base.default, price_per_tonne=None),
        by_key={k: replace(v, price_per_tonne=None) for k, v in base.by_key.items()},
        flat_allowance=base.flat_allowance,
        splice_price=base.splice_price,
    )
    plan = plan_cutting(demo_parts, free_rules, budget_seconds=0)

    no_sp, sp = plan.variants
    assert no_sp.cost is None
    assert sp.cost is None
    assert no_sp.cost_complete is False
    assert sp.cost_complete is False
    assert plan.flat.cost is None
    assert plan.recommended_by == "mass"
    expected_rec = "splice" if sp.purchased_kg < no_sp.purchased_kg else "no_splice"
    assert plan.recommended == expected_rec


def test_zero_budget_is_heuristic(demo_parts: list[PartLine]) -> None:
    rules = demo_rules()
    plan = plan_cutting(demo_parts, rules, budget_seconds=0)

    for variant in plan.variants:
        assert variant.uncuttable == ()
        allow_splice = variant.key == "splice"
        for grp in variant.groups:
            assert grp.plan.method == "heuristic"
            demand = _demand_for(demo_parts, grp.group, grp.standard, grp.steel)
            assert violations(grp.plan, demand, rules.rule_for(grp.group, grp.steel), allow_splice=allow_splice) == []


def test_budget_is_respected(
    demo_parts: list[PartLine], monkeypatch: pytest.MonkeyPatch
) -> None:
    import bulat.cutting.optimize as optimize_mod

    tick = 0.0
    start_tick: float | None = None
    budget = 3.0
    recorded: list[tuple[float, float]] = []

    def fake_clock() -> float:
        nonlocal tick, start_tick
        tick += 1.0
        if start_tick is None:
            start_tick = tick
        return tick

    def fake_improve(demand, rule, *, allow_splice, start, seconds):
        assert start_tick is not None
        remaining = max(0.0, budget - (tick - start_tick))
        recorded.append((seconds, remaining))
        return start

    monkeypatch.setattr(optimize_mod, "improve", fake_improve)

    plan_cutting(demo_parts, demo_rules(), budget_seconds=budget, clock=fake_clock)

    assert len(recorded) == 14
    for seconds, remaining in recorded:
        assert seconds <= remaining + 1e-12
    zero_from = next(i for i, (s, _) in enumerate(recorded) if s == 0.0)
    assert zero_from > 0
    assert all(s == 0.0 for s, _ in recorded[zero_from:])


def test_two_steels_do_not_share_bars() -> None:
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00")),
        PartLine(2, "Швеллер 20П", "ГОСТ 8240-97", "С355", 5000, 1, Decimal("92.00")),
    ]
    plan = plan_cutting(parts, demo_rules(), budget_seconds=0)

    assert len(plan.summary) == 2
    for variant in plan.variants:
        assert len(variant.groups) == 2
        assert sum(len(g.plan.bars) for g in variant.groups) == 2


def test_demo_rules_are_valid() -> None:
    rules = demo_rules()

    def _rule_dict(rule: Rule) -> dict:
        return {
            "stock_lengths_mm": list(rule.stock_lengths_mm),
            "kerf_mm": rule.kerf_mm,
            "end_trim_mm": rule.end_trim_mm,
            "max_splices": rule.max_splices,
            "min_piece_mm": rule.min_piece_mm,
            "price_per_tonne": str(rule.price_per_tonne) if rule.price_per_tonne is not None else None,
        }

    payload = {
        "default": {
            **_rule_dict(rules.default),
            "flat_allowance": str(rules.flat_allowance),
            "splice_price": str(rules.splice_price),
        },
        "rules": [
            {"group": group, "steel": steel, **_rule_dict(rule)}
            for (group, steel), rule in rules.by_key.items()
        ],
    }

    assert rules_from_json(payload) == rules


def test_partial_prices_and_tie_recommend_no_splice_by_mass() -> None:
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00")),
        PartLine(2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 1, Decimal("25.12")),
    ]
    rules = Rules(
        default=Rule(price_per_tonne=None),
        by_key={("Лист 20", "С355"): Rule(price_per_tonne=Decimal("98000"))},
        flat_allowance=Decimal("0.03"),
        splice_price=Decimal("1500"),
    )
    plan = plan_cutting(parts, rules, budget_seconds=0)

    no_sp, sp = plan.variants
    assert no_sp.cost_complete is False
    assert sp.cost_complete is False
    assert no_sp.cost is not None
    assert plan.flat.cost is not None
    assert plan.recommended_by == "mass"
    assert plan.recommended == "no_splice"


def test_layout_violation_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import bulat.cutting.optimize as optimize_mod
    from bulat.cutting.layout import Bar, GroupPlan, Piece

    parts = [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00"))]

    def bad_improve(demand, rule, *, allow_splice, start, seconds):
        return GroupPlan((Bar(12000, (Piece(1, 5000, 0), Piece(1, 5000, 0))),), (), "improved", 1)

    monkeypatch.setattr(optimize_mod, "improve", bad_improve)

    with pytest.raises(RuntimeError, match="^cutting_layout_invalid$"):
        plan_cutting(parts, demo_rules(), budget_seconds=1)


def test_splice_layout_violation_raises_runtime_error(monkeypatch: pytest.MonkeyPatch) -> None:
    import bulat.cutting.optimize as optimize_mod
    from bulat.cutting.layout import Bar, GroupPlan, Piece

    parts = [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00"))]

    def bad_splice_improve(demand, rule, *, allow_splice, start, seconds):
        if not allow_splice:
            return start
        return GroupPlan((Bar(12000, (Piece(1, 5000, 0), Piece(1, 5000, 0))),), (), "improved", 1)

    monkeypatch.setattr(optimize_mod, "improve", bad_splice_improve)

    with pytest.raises(RuntimeError, match="^cutting_layout_invalid$"):
        plan_cutting(parts, demo_rules(), budget_seconds=1)


def test_only_splice_eligible_recommends_splice(monkeypatch: pytest.MonkeyPatch) -> None:
    import bulat.cutting.heuristic as heuristic_mod
    from bulat.cutting.layout import Bar, GroupPlan, Piece

    parts = [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00"))]

    def fake_pack(demand, rule, *, allow_splice):
        if not allow_splice:
            return GroupPlan((), (1,), "heuristic", 1)
        return GroupPlan((Bar(12000, (Piece(1, 5000, 0),)),), (), "heuristic", 1)

    monkeypatch.setattr(heuristic_mod, "pack", fake_pack)

    plan_priced = plan_cutting(parts, demo_rules(), budget_seconds=0)
    assert plan_priced.variants[0].uncuttable == (1,)
    assert plan_priced.variants[1].uncuttable == ()
    assert plan_priced.recommended == "splice"
    assert plan_priced.recommended_by == "cost"

    free_rules = Rules(
        default=replace(demo_rules().default, price_per_tonne=None),
        flat_allowance=Decimal("0.03"),
        splice_price=Decimal("1500"),
    )
    plan_free = plan_cutting(parts, free_rules, budget_seconds=0)
    assert plan_free.recommended == "splice"
    assert plan_free.recommended_by == "mass"


def test_splice_method_not_optimal_when_budget_exhausted(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    # На этих длинах FFD даёт 3 хлыста (36000 мм) и без стыков, и со стыками,
    # а CP-SAT для no_splice находит оптимум в 2 хлыста (24000 мм), поэтому plan_no
    # передаётся как старт в splice; при исчерпанном бюджете splice получает seconds=0.
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 4990, 2, Decimal("91.82")),
        PartLine(2, "Швеллер 20П", "ГОСТ 8240-97", "С255", 4000, 2, Decimal("73.60")),
        PartLine(3, "Швеллер 20П", "ГОСТ 8240-97", "С255", 3000, 2, Decimal("55.20")),
    ]
    times = iter([0.0, 2.0])
    plan = plan_cutting(parts, demo_rules(), budget_seconds=1.0, clock=lambda: next(times))
    g_no = plan.variants[0].groups[0]
    g_sp = plan.variants[1].groups[0]
    assert g_no.plan.method == "optimal"
    assert g_sp.plan.method != "optimal"
    assert g_sp.plan.method == "improved"
    assert g_sp.plan is not g_no.plan

    # Также при замене худшего результата «со стыками» планом «без стыков» по better
    # метод «optimal» не переносится на вариант «со стыками».
    import bulat.cutting.optimize as optimize_mod
    from bulat.cutting.layout import Bar, GroupPlan, Piece

    one_part = [PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00"))]
    opt_no = GroupPlan((Bar(12000, (Piece(1, 5000, 0),)),), (), "optimal", 1)
    worse_sp = GroupPlan(
        (Bar(12000, (Piece(1, 3000, 1),)), Bar(12000, (Piece(1, 2000, 2),))),
        (),
        "optimal",
        1,
    )

    def fake_improve(demand, rule, *, allow_splice, start, seconds):
        return worse_sp if allow_splice else opt_no

    monkeypatch.setattr(optimize_mod, "improve", fake_improve)
    replaced = plan_cutting(one_part, demo_rules(), budget_seconds=2.0)
    assert replaced.variants[0].groups[0].plan.method == "optimal"
    assert replaced.variants[1].groups[0].plan.method == "improved"
    assert replaced.variants[1].groups[0].plan is not replaced.variants[0].groups[0].plan


def test_demo_splice_optimal_not_copied_from_no_splice(demo_plan: CuttingPlan) -> None:
    no_sp, sp = demo_plan.variants
    for g_no, g_sp in zip(no_sp.groups, sp.groups):
        if g_sp.plan.method == "optimal":
            assert g_sp.plan is not g_no.plan


def test_manual_costs_and_totals_match_hand_calculation() -> None:
    # Ручной пример: 1 группа проката (3 детали по 7000 мм, 128.80 кг/шт -> net=386.40 кг,
    # 0.0184 кг/мм; без стыков = 3 хлыста по 12000 = 36000 мм; со стыком = 2 хлыста по 12000 = 24000 мм,
    # 1 стык) и 1 группа листа (4 детали по 6.28 кг -> net=25.12 кг).
    #
    # Без стыков:
    # - purchased_kg = q2(36000 * 0.0184) = 662.40
    # - waste_kg = 662.40 - 386.40 = 276.00
    # - waste_pct = q1(276.00 / 662.40 * 100) = 41.7
    # - group.cost = q2(662.40 / 1000 * 90000) = 59616.00
    #
    # Со стыками:
    # - purchased_kg = q2(24000 * 0.0184) = 441.60
    # - waste_kg = 441.60 - 386.40 = 55.20
    # - waste_pct = q1(55.20 / 441.60 * 100) = 12.5
    # - group.cost = q2(441.60 / 1000 * 90000) = 39744.00
    # - splice_cost = q2(1 * 1500) = 1500.00
    #
    # Лист (одинаково для обоих вариантов и плоской оценки):
    # - plate_kg = q2(25.12 * 1.03) = q2(25.8736) = 25.87
    # - plate_cost = q2(25.87 / 1000 * 98000) = q2(2535.26) = 2535.26
    #   (без округления массы было бы q2(25.8736 / 1000 * 98000) = 2535.61)
    #
    # Итоги вариантов:
    # - no_splice.cost = 59616.00 + 2535.26 + 0 = 62151.26
    # - splice.cost    = 39744.00 + 2535.26 + 1500.00 = 43779.26
    #
    # Плоская оценка:
    # - flat.rolled_kg = q2(386.40 * 1.03) = q2(397.992) = 397.99
    # - flat.plate_kg  = 25.87
    # - flat.cost      = q2(397.99 / 1000 * 90000) + 2535.26 = 35819.10 + 2535.26 = 38354.36
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 7000, 3, Decimal("128.80")),
        PartLine(2, "-10x250", "ГОСТ 19903-2015", "С255", 320, 4, Decimal("6.28")),
    ]
    rules = Rules(
        default=Rule(
            stock_lengths_mm=(12000,),
            kerf_mm=0,
            end_trim_mm=0,
            max_splices=1,
            min_piece_mm=500,
            price_per_tonne=Decimal("90000"),
        ),
        by_key={("Лист 10", "С255"): Rule(price_per_tonne=Decimal("98000"))},
        flat_allowance=Decimal("0.03"),
        splice_price=Decimal("1500"),
    )

    plan = plan_cutting(parts, rules, budget_seconds=5)
    no_sp, sp = plan.variants

    assert no_sp.groups[0].purchased_kg == Decimal("662.40")
    assert no_sp.groups[0].waste_kg == Decimal("276.00")
    assert no_sp.groups[0].cost == Decimal("59616.00")
    assert no_sp.purchased_kg == Decimal("662.40")
    assert no_sp.waste_kg == Decimal("276.00")
    assert no_sp.waste_pct == Decimal("41.7")
    assert no_sp.plate_kg == Decimal("25.87")
    assert no_sp.splices == 0
    assert no_sp.cost == Decimal("62151.26")

    assert sp.groups[0].purchased_kg == Decimal("441.60")
    assert sp.groups[0].waste_kg == Decimal("55.20")
    assert sp.groups[0].cost == Decimal("39744.00")
    assert sp.purchased_kg == Decimal("441.60")
    assert sp.waste_kg == Decimal("55.20")
    assert sp.waste_pct == Decimal("12.5")
    assert sp.plate_kg == Decimal("25.87")
    assert sp.splices == 1
    assert sp.cost == Decimal("43779.26")

    assert plan.flat.rolled_kg == Decimal("397.99")
    assert plan.flat.plate_kg == Decimal("25.87")
    assert plan.flat.cost == Decimal("38354.36")
    assert plan.flat.cost_complete is True
    assert plan.recommended_by == "cost"
    assert plan.recommended == "splice"


def test_flat_cost_complete_false_on_partial_prices() -> None:
    parts = [
        PartLine(1, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5000, 1, Decimal("92.00")),
        PartLine(2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 1, Decimal("25.12")),
    ]
    partial_rules = Rules(
        default=Rule(price_per_tonne=None),
        by_key={("Лист 20", "С355"): Rule(price_per_tonne=Decimal("98000"))},
        flat_allowance=Decimal("0.03"),
    )
    partial_plan = plan_cutting(parts, partial_rules, budget_seconds=0)
    assert partial_plan.flat.cost is not None
    assert partial_plan.flat.cost_complete is False

    free_plan = plan_cutting(parts, Rules(flat_allowance=Decimal("0.03")), budget_seconds=0)
    assert free_plan.flat.cost is None
    assert free_plan.flat.cost_complete is False

    complete_rules = Rules(
        default=Rule(price_per_tonne=Decimal("90000")),
        by_key={("Лист 20", "С355"): Rule(price_per_tonne=Decimal("98000"))},
        flat_allowance=Decimal("0.03"),
    )
    complete_plan = plan_cutting(parts, complete_rules, budget_seconds=0)
    assert complete_plan.flat.cost is not None
    assert complete_plan.flat.cost_complete is True


