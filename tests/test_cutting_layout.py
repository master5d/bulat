from bulat.cutting.layout import (
    Bar,
    GroupPlan,
    Piece,
    better,
    purchased_mm,
    remnant_mm,
    splices,
    violations,
)
from bulat.cutting.model import Demand, Rule

DEFAULT_RULE = Rule(kerf_mm=3, min_piece_mm=500)


def test_two_pieces_fit_with_one_kerf():
    bar = Bar(12000, (Piece(1, 5980, 0), Piece(1, 5980, 0)))
    plan = GroupPlan((bar,), (), "optimal", 1)
    demand = [Demand(1, 5980, 2)]

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == []
    assert remnant_mm(bar, DEFAULT_RULE) == 34


def test_two_pieces_overfill_by_kerf():
    bar = Bar(12000, (Piece(1, 6020, 0), Piece(2, 5980, 0)))
    plan = GroupPlan((bar,), (), "optimal", 1)
    demand = [Demand(1, 6020, 1), Demand(2, 5980, 1)]

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["bar_overfilled"]


def test_piece_equal_to_usable_fits():
    bar = Bar(12000, (Piece(1, 12000, 0),))
    plan = GroupPlan((bar,), (), "optimal", 1)
    demand = [Demand(1, 12000, 1)]

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == []
    assert remnant_mm(bar, DEFAULT_RULE) == 0


def test_end_trim_reduces_usable():
    rule = Rule(kerf_mm=3, end_trim_mm=50, min_piece_mm=500)
    bar = Bar(12000, (Piece(1, 11960, 0),))
    plan = GroupPlan((bar,), (), "optimal", 1)
    demand = [Demand(1, 11960, 1)]

    assert violations(plan, demand, rule, allow_splice=False) == ["bar_overfilled"]


def test_unknown_stock_violation():
    bar = Bar(9000, (Piece(1, 5000, 0),))
    plan = GroupPlan((bar,), (), "heuristic", 1)
    demand = [Demand(1, 5000, 1)]

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["unknown_stock"]


def test_part_count_mismatch_violation():
    bar = Bar(12000, (Piece(1, 5000, 0),))
    plan = GroupPlan((bar,), (), "heuristic", 1)
    demand = [Demand(1, 5000, 2)]

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["part_count_mismatch"]


def test_fragment_sum_mismatch_and_unpaired():
    demand = [Demand(1, 12300, 1)]

    bad_sum = GroupPlan(
        (Bar(12000, (Piece(1, 6000, 1),)), Bar(12000, (Piece(1, 6000, 2),))),
        (),
        "heuristic",
        2,
    )
    assert violations(bad_sum, demand, DEFAULT_RULE, allow_splice=False) == ["fragment_sum_mismatch"]

    unpaired = GroupPlan(
        (Bar(12000, (Piece(1, 11800, 1),)),),
        (),
        "heuristic",
        2,
    )
    assert violations(unpaired, demand, DEFAULT_RULE, allow_splice=False) == ["fragment_sum_mismatch"]


def test_fragment_too_short_violation():
    demand = [Demand(1, 12300, 1)]
    plan = GroupPlan(
        (Bar(12000, (Piece(1, 11900, 1),)), Bar(12000, (Piece(1, 400, 2),))),
        (),
        "heuristic",
        2,
    )

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["fragment_too_short"]


def test_splice_not_allowed_when_max_splices_zero():
    rule = Rule(kerf_mm=3, max_splices=0, min_piece_mm=500)
    demand = [Demand(1, 12300, 1)]
    plan = GroupPlan(
        (Bar(12000, (Piece(1, 11800, 1),)), Bar(12000, (Piece(1, 500, 2),))),
        (),
        "heuristic",
        2,
    )

    assert violations(plan, demand, rule, allow_splice=True) == ["splice_not_allowed"]


def test_splice_not_allowed_when_part_fits_whole():
    demand = [Demand(1, 6000, 1)]
    plan = GroupPlan(
        (Bar(12000, (Piece(1, 5500, 1),)), Bar(12000, (Piece(1, 500, 2),))),
        (),
        "heuristic",
        1,
    )

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["splice_not_allowed"]
    assert violations(plan, demand, DEFAULT_RULE, allow_splice=True) == []


def test_empty_bar_violation():
    demand = [Demand(1, 5000, 1)]
    plan = GroupPlan(
        (Bar(12000, (Piece(1, 5000, 0),)), Bar(12000, ())),
        (),
        "heuristic",
        1,
    )

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=False) == ["empty_bar"]


def test_bad_piece_length_violation():
    zero_plan = GroupPlan((Bar(12000, (Piece(1, 0, 0),)),), (), "heuristic", 1)
    assert violations(zero_plan, [Demand(1, 0, 1)], DEFAULT_RULE, allow_splice=False) == [
        "bad_piece_length"
    ]

    neg_rule = Rule(kerf_mm=0, min_piece_mm=0)
    neg_plan = GroupPlan(
        (Bar(12000, (Piece(1, -100, 1),)), Bar(12000, (Piece(1, 12400, 2),))),
        (),
        "heuristic",
        2,
    )
    assert "bad_piece_length" in violations(
        neg_plan, [Demand(1, 12300, 1)], neg_rule, allow_splice=False
    )


def test_fragments_in_one_bar_violation():
    demand = [Demand(1, 6000, 1)]
    plan = GroupPlan(
        (Bar(12000, (Piece(1, 3000, 1), Piece(1, 3000, 2))),),
        (),
        "heuristic",
        1,
    )

    assert violations(plan, demand, DEFAULT_RULE, allow_splice=True) == ["fragments_in_one_bar"]

    multi_demand = [Demand(1, 6000, 2)]
    multi_plan = GroupPlan(
        (
            Bar(12000, (Piece(1, 3000, 1), Piece(1, 3000, 2))),
            Bar(12000, (Piece(1, 3000, 1), Piece(1, 3000, 2))),
        ),
        (),
        "heuristic",
        1,
    )
    assert violations(multi_plan, multi_demand, DEFAULT_RULE, allow_splice=True) == [
        "fragments_in_one_bar"
    ]


def test_splices_and_purchased_mm():
    plan = GroupPlan(
        (
            Bar(12000, (Piece(1, 6020, 0), Piece(2, 5480, 1))),
            Bar(6000, (Piece(2, 500, 2), Piece(3, 4000, 0))),
        ),
        (),
        "improved",
        2,
    )

    assert splices(plan) == 1
    assert purchased_mm(plan) == 18000


def test_better_orders_by_uncuttable_then_length_then_splices():
    p_uncut = GroupPlan((Bar(12000, (Piece(1, 5000, 0),)),), (2,), "heuristic", 1)
    p_long = GroupPlan(
        (Bar(12000, (Piece(1, 5000, 0),)), Bar(12000, (Piece(2, 5000, 0),))),
        (),
        "heuristic",
        1,
    )
    p_spliced = GroupPlan(
        (Bar(12000, (Piece(1, 5000, 0), Piece(2, 5000, 1))), Bar(6000, (Piece(2, 1000, 2),))),
        (),
        "heuristic",
        2,
    )
    p_clean = GroupPlan(
        (Bar(12000, (Piece(1, 5000, 0), Piece(2, 6000, 0))), Bar(6000, (Piece(3, 1000, 0),))),
        (),
        "optimal",
        2,
    )

    assert better(p_long, p_uncut)
    assert not better(p_uncut, p_long)

    assert better(p_spliced, p_long)
    assert not better(p_long, p_spliced)

    assert better(p_clean, p_spliced)
    assert not better(p_spliced, p_clean)
    assert not better(p_clean, p_clean)
