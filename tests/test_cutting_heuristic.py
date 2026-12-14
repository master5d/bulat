import random

import pytest

from bulat.cutting.heuristic import pack
from bulat.cutting.layout import better, purchased_mm, splices, violations
from bulat.cutting.model import Demand, Rule

DEFAULT_RULE = Rule(kerf_mm=3, min_piece_mm=500)
MIXED_RULE = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=3, end_trim_mm=20, min_piece_mm=500)


def test_demo_channel_without_splices():
    demand = [Demand(1, 5980, 48), Demand(2, 6020, 12)]
    plan = pack(demand, DEFAULT_RULE, allow_splice=False)

    assert plan.method == "heuristic"
    assert plan.uncuttable == ()
    assert len(plan.bars) == 36
    assert splices(plan) == 0
    assert plan.lower_bound_bars == 30
    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == []


def test_long_part_is_spliced_even_without_allow():
    demand = [Demand(1, 12300, 1)]
    plan = pack(demand, DEFAULT_RULE, allow_splice=False)

    assert plan.uncuttable == ()
    assert len(plan.bars) == 2
    assert splices(plan) == 1
    pieces = [piece for bar in plan.bars for piece in bar.pieces]
    assert len(pieces) == 2
    assert all(piece.length_mm >= 500 for piece in pieces)
    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == []


def test_long_part_with_tight_min_piece():
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0, min_piece_mm=600)
    demand = [Demand(1, 12100, 1)]
    plan = pack(demand, rule, allow_splice=False)

    assert plan.uncuttable == ()
    assert splices(plan) == 1
    assert violations(plan, demand, rule, allow_splice=False) == []


def test_splice_forbidden_marks_uncuttable():
    rule = Rule(kerf_mm=3, max_splices=0, min_piece_mm=500)
    demand = [Demand(1, 12300, 1), Demand(2, 5000, 1)]
    plan = pack(demand, rule, allow_splice=True)

    assert plan.uncuttable == (1,)
    assert len(plan.bars) == 1
    assert plan.bars[0].pieces[0].position == 2
    assert violations(plan, demand, rule, allow_splice=True) == []


def test_part_longer_than_two_bars_is_uncuttable():
    demand = [Demand(1, 25000, 1)]
    plan = pack(demand, DEFAULT_RULE, allow_splice=True)

    assert plan.uncuttable == (1,)
    assert plan.bars == ()
    assert plan.lower_bound_bars == 0
    assert violations(plan, demand, DEFAULT_RULE, allow_splice=True) == []


def test_picks_shorter_stock():
    rule = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=3, min_piece_mm=500)
    demand = [Demand(1, 5000, 1)]
    plan = pack(demand, rule, allow_splice=False)

    assert len(plan.bars) == 1
    assert plan.bars[0].stock_mm == 6000
    assert purchased_mm(plan) == 6000
    assert violations(plan, demand, rule, allow_splice=False) == []


def test_mixed_stock_three_pieces_share_long_bar():
    rule = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=3, min_piece_mm=500)
    demand = [Demand(1, 3900, 3)]
    plan = pack(demand, rule, allow_splice=False)

    assert len(plan.bars) == 1
    assert plan.bars[0].stock_mm == 12000
    assert purchased_mm(plan) == 12000
    assert violations(plan, demand, rule, allow_splice=False) == []


def test_mixed_stock_keeps_short_bar_for_single_piece():
    rule = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=0, min_piece_mm=500)
    demand = [Demand(1, 5000, 1), Demand(2, 11000, 1)]
    plan = pack(demand, rule, allow_splice=False)

    assert sorted(bar.stock_mm for bar in plan.bars) == [6000, 12000]
    assert purchased_mm(plan) == 18000
    assert violations(plan, demand, rule, allow_splice=False) == []


def test_allow_splice_never_worse():
    demand = [Demand(1, 5980, 48), Demand(2, 6020, 12)]
    no_splice = pack(demand, DEFAULT_RULE, allow_splice=False)
    with_splice = pack(demand, DEFAULT_RULE, allow_splice=True)

    assert violations(with_splice, demand, DEFAULT_RULE, allow_splice=True) == []
    assert not better(no_splice, with_splice)
    assert purchased_mm(with_splice) <= purchased_mm(no_splice)


def test_splices_save_bars_on_demo_channel():
    demand = [Demand(1, 5980, 48), Demand(2, 6020, 12)]
    no_splice = pack(demand, DEFAULT_RULE, allow_splice=False)
    with_splice = pack(demand, DEFAULT_RULE, allow_splice=True)

    assert violations(with_splice, demand, DEFAULT_RULE, allow_splice=True) == []
    assert len(with_splice.bars) < len(no_splice.bars)
    assert len(with_splice.bars) >= 30


def test_empty_stock_lengths_refused():
    with pytest.raises(ValueError, match="rules_invalid"):
        pack([Demand(1, 5000, 1)], Rule(stock_lengths_mm=()), allow_splice=False)


def test_random_instances_are_valid():
    for seed in range(50):
        rng = random.Random(seed)
        rule = DEFAULT_RULE if seed % 2 == 0 else MIXED_RULE
        count = rng.randint(1, 40)
        demand = [
            Demand(
                position=pos,
                length_mm=rng.randint(300, 2 * 11980),
                quantity=rng.randint(1, 30),
            )
            for pos in range(1, count + 1)
        ]
        for allow in (False, True):
            plan = pack(demand, rule, allow_splice=allow)
            assert plan.uncuttable == ()
            assert violations(plan, demand, rule, allow_splice=allow) == []
