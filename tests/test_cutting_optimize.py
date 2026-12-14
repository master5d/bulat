import random
from collections import deque
from itertools import groupby

import pytest
from ortools.sat.python import cp_model

from bulat.cutting.heuristic import pack
from bulat.cutting.layout import Bar, GroupPlan, Piece, better, purchased_mm, splices, violations
from bulat.cutting.model import Demand, Rule
from bulat.cutting.optimize import MAX_EXACT_PIECES, improve
from bulat.demo.kmd_package import part_rows

DEFAULT_RULE = Rule(kerf_mm=3, min_piece_mm=500)


def test_beats_first_fit_decreasing() -> None:
    rule = Rule(stock_lengths_mm=(6100,), kerf_mm=0)
    lengths = [4400, 2400, 2400, 2200, 2100, 1700, 800, 800, 600, 600]
    demand = [Demand(pos, length, 1) for pos, length in enumerate(lengths, start=1)]

    start = pack(demand, rule, allow_splice=False)
    assert len(start.bars) == 4

    result = improve(demand, rule, allow_splice=False, start=start, seconds=10)
    assert len(result.bars) == 3
    assert result.method == "optimal"
    assert purchased_mm(result) == 18300
    assert violations(result, demand, rule, allow_splice=False) == []


def test_splice_saves_a_bar() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0, min_piece_mm=500)
    demand = [Demand(1, 7000, 3)]

    start_no = pack(demand, rule, allow_splice=False)
    res_no = improve(demand, rule, allow_splice=False, start=start_no, seconds=10)
    assert len(res_no.bars) == 3
    assert splices(res_no) == 0
    assert res_no.method == "optimal"
    assert violations(res_no, demand, rule, allow_splice=False) == []

    start_sp = pack(demand, rule, allow_splice=True)
    res_sp = improve(demand, rule, allow_splice=True, start=start_sp, seconds=10)
    assert len(res_sp.bars) == 2
    assert splices(res_sp) == 1
    assert res_sp.method == "optimal"
    assert violations(res_sp, demand, rule, allow_splice=True) == []


def test_equal_length_prefers_fewer_splices() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0, min_piece_mm=500)
    demand = [Demand(1, 6000, 2)]

    start = pack(demand, rule, allow_splice=True)
    result = improve(demand, rule, allow_splice=True, start=start, seconds=10)

    assert len(result.bars) == 1
    assert splices(result) == 0
    assert result.method == "optimal"
    assert violations(result, demand, rule, allow_splice=True) == []


def test_mixed_stock_minimises_length() -> None:
    rule = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=0, min_piece_mm=500)
    demand = [Demand(1, 5000, 1), Demand(2, 7000, 1)]

    start = pack(demand, rule, allow_splice=False)
    result = improve(demand, rule, allow_splice=False, start=start, seconds=10)

    assert len(result.bars) == 1
    assert result.bars[0].stock_mm == 12000
    assert purchased_mm(result) == 12000
    assert result.method == "optimal"
    assert violations(result, demand, rule, allow_splice=False) == []


def test_demo_channel_with_splices() -> None:
    demand = [
        Demand(row.position, row.length_mm, row.quantity)
        for row in part_rows()
        if row.profile == "Швеллер 20П"
    ]
    assert len(demand) == 2
    start = pack(demand, DEFAULT_RULE, allow_splice=True)
    result = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=2)

    assert 30 <= len(result.bars) <= 35
    assert not better(start, result)
    assert result.lower_bound_bars == start.lower_bound_bars
    assert violations(result, demand, DEFAULT_RULE, allow_splice=True) == []


def test_zero_budget_returns_start() -> None:
    demand = [Demand(1, 7000, 3)]
    start = pack(demand, DEFAULT_RULE, allow_splice=True)

    result_zero = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=0)
    result_neg = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=-1.0)

    assert result_zero is start
    assert result_zero.method == "heuristic"
    assert result_neg is start


def test_oversized_group_returns_start(monkeypatch: pytest.MonkeyPatch) -> None:
    demand = [Demand(1, 5000, MAX_EXACT_PIECES + 1)]
    start = pack(demand, DEFAULT_RULE, allow_splice=True)

    def _fail_solver(*args: object, **kwargs: object) -> object:
        raise AssertionError("CpSolver must not be called for oversized group")

    monkeypatch.setattr(cp_model, "CpSolver", _fail_solver)

    result = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=10)
    assert result is start
    assert result.method == "heuristic"


def test_uncuttable_preserved() -> None:
    demand = [Demand(1, 25000, 1), Demand(2, 5000, 2)]
    start = pack(demand, DEFAULT_RULE, allow_splice=True)
    result = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=5)

    assert result.uncuttable == (1,)
    assert len(result.bars) == 1
    assert result.method == "optimal"
    assert violations(result, demand, DEFAULT_RULE, allow_splice=True) == []


def test_empty_and_all_uncuttable_demand() -> None:
    empty_start = pack([], DEFAULT_RULE, allow_splice=False)
    empty_res = improve([], DEFAULT_RULE, allow_splice=False, start=empty_start, seconds=2)
    assert empty_res.bars == ()
    assert empty_res.uncuttable == ()
    assert empty_res.method == "optimal"

    uncut_demand = [Demand(1, 25000, 1)]
    uncut_start = pack(uncut_demand, DEFAULT_RULE, allow_splice=True)
    uncut_res = improve(uncut_demand, DEFAULT_RULE, allow_splice=True, start=uncut_start, seconds=2)
    assert uncut_res.bars == ()
    assert uncut_res.uncuttable == (1,)
    assert uncut_res.method == "optimal"
    assert violations(uncut_res, uncut_demand, DEFAULT_RULE, allow_splice=True) == []


def test_long_part_unobvious_split_is_optimal() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0, min_piece_mm=600)
    demand = [Demand(1, 12100, 1)]
    start = pack(demand, rule, allow_splice=False)

    result = improve(demand, rule, allow_splice=False, start=start, seconds=5)
    assert result.uncuttable == ()
    assert splices(result) == 1
    assert result.method == "optimal"
    assert violations(result, demand, rule, allow_splice=False) == []


def test_piece_equal_to_usable_with_kerf() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=3, end_trim_mm=20, min_piece_mm=500)
    demand = [Demand(1, 11980, 1)]
    start = pack(demand, rule, allow_splice=False)

    result = improve(demand, rule, allow_splice=False, start=start, seconds=5)
    assert len(result.bars) == 1
    assert result.method == "optimal"
    assert violations(result, demand, rule, allow_splice=False) == []


def test_mixed_stock_chooses_shortest_bar_for_content() -> None:
    rule = Rule(stock_lengths_mm=(12000, 6000), kerf_mm=3, min_piece_mm=500)
    demand = [Demand(1, 3000, 1)]
    start = pack(demand, rule, allow_splice=False)

    result = improve(demand, rule, allow_splice=False, start=start, seconds=5)
    assert len(result.bars) == 1
    assert result.bars[0].stock_mm == 6000
    assert result.method == "optimal"
    assert violations(result, demand, rule, allow_splice=False) == []


def test_reproducible_across_calls() -> None:
    demand = [Demand(1, 4400, 1), Demand(2, 2400, 2), Demand(3, 2200, 1), Demand(4, 2100, 1), Demand(5, 1700, 1)]
    rule = Rule(stock_lengths_mm=(6100,), kerf_mm=0)
    start = pack(demand, rule, allow_splice=False)

    r1 = improve(demand, rule, allow_splice=False, start=start, seconds=5)
    r2 = improve(demand, rule, allow_splice=False, start=start, seconds=5)
    assert r1 == r2


def test_never_worse_and_valid_on_random() -> None:
    for seed in range(40):
        rng = random.Random(seed)
        rule = (
            DEFAULT_RULE
            if seed % 2 == 0
            else Rule(stock_lengths_mm=(12000, 6000), kerf_mm=3, end_trim_mm=20, min_piece_mm=500)
        )
        count = rng.randint(1, 12)
        demand = [
            Demand(
                position=pos,
                length_mm=rng.randint(300, 2 * 11980),
                quantity=rng.randint(1, 6),
            )
            for pos in range(1, count + 1)
        ]
        for allow in (False, True):
            start = pack(demand, rule, allow_splice=allow)
            result = improve(demand, rule, allow_splice=allow, start=start, seconds=0.3)
            assert violations(result, demand, rule, allow_splice=allow) == []
            assert not better(start, result)
            assert result.uncuttable == start.uncuttable
            assert result.lower_bound_bars == start.lower_bound_bars


def test_mixed_stock_allows_more_short_bars_for_optimal() -> None:
    rule = Rule(stock_lengths_mm=(10000, 4000), kerf_mm=0)
    demand = [Demand(1, 3900, 5)]

    start_no = pack(demand, rule, allow_splice=False)
    assert len(start_no.bars) == 3
    assert purchased_mm(start_no) == 24000

    res_no = improve(demand, rule, allow_splice=False, start=start_no, seconds=5)
    assert len(res_no.bars) == 5
    assert all(bar.stock_mm == 4000 for bar in res_no.bars)
    assert purchased_mm(res_no) == 20000
    assert splices(res_no) == 0
    assert res_no.method == "optimal"
    assert violations(res_no, demand, rule, allow_splice=False) == []

    start_sp = pack(demand, rule, allow_splice=True)
    assert len(start_sp.bars) == 2
    assert purchased_mm(start_sp) == 20000
    assert splices(start_sp) == 1

    res_sp = improve(demand, rule, allow_splice=True, start=start_sp, seconds=5)
    assert len(res_sp.bars) == 5
    assert all(bar.stock_mm == 4000 for bar in res_sp.bars)
    assert purchased_mm(res_sp) == 20000
    assert splices(res_sp) == 0
    assert res_sp.method == "optimal"
    assert violations(res_sp, demand, rule, allow_splice=True) == []


def test_invalid_start_caps_at_start_bars_and_never_optimal() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0)
    demand_one = [Demand(1, 5000, 1)]
    invalid_unknown_stock = GroupPlan(
        bars=(Bar(9000, (Piece(1, 5000, 0),)),),
        uncuttable=(),
        method="heuristic",
        lower_bound_bars=1,
    )
    repaired = improve(demand_one, rule, allow_splice=False, start=invalid_unknown_stock, seconds=5)
    assert repaired.method != "optimal"
    assert len(repaired.bars) <= len(invalid_unknown_stock.bars)
    assert violations(repaired, demand_one, rule, allow_splice=False) == []

    demand_two = [Demand(1, 7000, 2)]
    invalid_overfilled = GroupPlan(
        bars=(Bar(12000, (Piece(1, 7000, 0), Piece(1, 7000, 0))),),
        uncuttable=(),
        method="heuristic",
        lower_bound_bars=2,
    )
    kept = improve(demand_two, rule, allow_splice=False, start=invalid_overfilled, seconds=5)
    assert kept is invalid_overfilled
    assert kept.method != "optimal"

    invalid_empty = GroupPlan(
        bars=(Bar(12000, ()),),
        uncuttable=(),
        method="heuristic",
        lower_bound_bars=0,
    )
    empty_res = improve([], rule, allow_splice=False, start=invalid_empty, seconds=5)
    assert empty_res.method != "optimal"


def test_invalid_rules_return_start_without_raising() -> None:
    demand = [Demand(1, 5000, 2)]
    pack_accepted_bad_rules = [
        Rule(stock_lengths_mm=(12000,), kerf_mm=-1),
        Rule(stock_lengths_mm=(12000,), end_trim_mm=-5),
        Rule(stock_lengths_mm=(12000,), min_piece_mm=-10),
        Rule(stock_lengths_mm=(12000,), max_splices=2),
        Rule(stock_lengths_mm=(12000,), max_splices=-1),
    ]
    for bad_rule in pack_accepted_bad_rules:
        start = pack(demand, bad_rule, allow_splice=False)
        assert improve(demand, bad_rule, allow_splice=False, start=start, seconds=0) is start
        assert improve(demand, bad_rule, allow_splice=False, start=start, seconds=1) is start

    fallback_start = pack(demand, DEFAULT_RULE, allow_splice=False)
    unusable_rules = [
        Rule(stock_lengths_mm=()),
        Rule(stock_lengths_mm=(0,)),
        Rule(stock_lengths_mm=(-12000,)),
        Rule(stock_lengths_mm=(1000,), end_trim_mm=1000),
        Rule(stock_lengths_mm=(1000,), end_trim_mm=1500),
    ]
    for bad_rule in unusable_rules:
        assert improve(demand, bad_rule, allow_splice=False, start=fallback_start, seconds=0) is fallback_start
        assert improve(demand, bad_rule, allow_splice=False, start=fallback_start, seconds=1) is fallback_start

    oversized_demand = [Demand(1, 5000, MAX_EXACT_PIECES + 1)]
    oversized_start = pack(oversized_demand, pack_accepted_bad_rules[0], allow_splice=False)
    assert improve(oversized_demand, pack_accepted_bad_rules[0], allow_splice=False, start=oversized_start, seconds=1) is oversized_start


def test_short_whole_pieces_not_capped_by_min_piece_mm() -> None:
    rule = Rule(stock_lengths_mm=(12000,), kerf_mm=0, min_piece_mm=500)
    demand = [Demand(1, 300, 40)]

    start_pack = pack(demand, rule, allow_splice=False)
    res_pack = improve(demand, rule, allow_splice=False, start=start_pack, seconds=5)
    assert len(res_pack.bars) == 1
    assert res_pack.bars[0].stock_mm == 12000
    assert res_pack.method == "optimal"
    assert violations(res_pack, demand, rule, allow_splice=False) == []

    start_two_bars = GroupPlan(
        bars=(
            Bar(12000, tuple(Piece(1, 300, 0) for _ in range(20))),
            Bar(12000, tuple(Piece(1, 300, 0) for _ in range(20))),
        ),
        uncuttable=(),
        method="heuristic",
        lower_bound_bars=1,
    )
    res_two = improve(demand, rule, allow_splice=False, start=start_two_bars, seconds=5)
    assert len(res_two.bars) == 1
    assert res_two.bars[0].stock_mm == 12000
    assert res_two.method == "optimal"
    assert violations(res_two, demand, rule, allow_splice=False) == []


def test_model_build_counts_toward_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    demand = [Demand(i + 1, 5000 + i * 250, 8 if i < 8 else 9) for i in range(12)]
    assert sum(item.quantity for item in demand) == 100
    start = pack(demand, DEFAULT_RULE, allow_splice=True)

    def _fail_solver(*args: object, **kwargs: object) -> object:
        raise AssertionError("CpSolver must not be called when build exhausts budget")

    monkeypatch.setattr(cp_model, "CpSolver", _fail_solver)

    result = improve(demand, DEFAULT_RULE, allow_splice=True, start=start, seconds=0.001)
    assert result is start


def _solve_split_flow(
    bars_whole: list[list[tuple[int, int]]],
    splits: list[tuple[int, int, int, int, int, int]],
    stocks: tuple[int, ...],
    rule: Rule,
) -> list[tuple[int, int]] | None:
    nb = len(stocks)
    m = len(splits)
    caps: list[int] = []
    for b in range(nb):
        cnt = len(bars_whole[b])
        used_len = sum(length for _, length in bars_whole[b])
        for _, _, b1, b2, min_a, _ in splits:
            if b1 == b or b2 == b:
                cnt += 1
                used_len += min_a
        if cnt == 0:
            return None
        cap = rule.usable(stocks[b]) - used_len - rule.kerf_mm * (cnt - 1)
        if cap < 0:
            return None
        caps.append(cap)
    if m == 0:
        return []

    sink = m + nb + 1
    num_nodes = sink + 1
    adj: list[list[list[int]]] = [[] for _ in range(num_nodes)]

    def add_edge(u: int, v: int, cap: int) -> None:
        adj[u].append([v, cap, len(adj[v])])
        adj[v].append([u, 0, len(adj[u]) - 1])

    total_excess = 0
    split_edges: list[tuple[int, int]] = []
    for k, (_, _, b1, b2, _, excess_k) in enumerate(splits):
        total_excess += excess_k
        split_node = 1 + k
        add_edge(0, split_node, excess_k)
        edge_idx_b1 = len(adj[split_node])
        add_edge(split_node, 1 + m + b1, excess_k)
        add_edge(split_node, 1 + m + b2, excess_k)
        split_edges.append((split_node, edge_idx_b1))
    for b in range(nb):
        if caps[b] > 0:
            add_edge(1 + m + b, sink, caps[b])

    flow = 0
    while flow < total_excess:
        parent: list[tuple[int, int] | None] = [None] * num_nodes
        parent[0] = (-1, -1)
        queue = deque([0])
        while queue and parent[sink] is None:
            u = queue.popleft()
            for edge_idx, (v, cap, _) in enumerate(adj[u]):
                if cap > 0 and parent[v] is None:
                    parent[v] = (u, edge_idx)
                    queue.append(v)
        if parent[sink] is None:
            return None
        push = total_excess - flow
        v = sink
        while v != 0:
            node = parent[v]
            assert node is not None
            u, edge_idx = node
            push = min(push, adj[u][edge_idx][1])
            v = u
        v = sink
        while v != 0:
            node = parent[v]
            assert node is not None
            u, edge_idx = node
            rev_idx = adj[u][edge_idx][2]
            adj[u][edge_idx][1] -= push
            adj[v][rev_idx][1] += push
            v = u
        flow += push

    lengths: list[tuple[int, int]] = []
    for k, (_, length, _, _, min_a, excess_k) in enumerate(splits):
        split_node, edge_idx_b1 = split_edges[k]
        rem_cap = adj[split_node][edge_idx_b1][1]
        xk = excess_k - rem_cap
        a_k = min_a + xk
        lengths.append((a_k, length - a_k))
    return lengths


def _brute_force_best(demand: list[Demand], rule: Rule, *, allow_splice: bool) -> GroupPlan:
    valid_stocks = tuple(sorted({s for s in rule.stock_lengths_mm if rule.usable(s) > 0}))
    max_usable = max(rule.usable(s) for s in valid_stocks)
    min_frag = max(1, rule.min_piece_mm)
    kerf = rule.kerf_mm

    items: list[tuple[int, int, bool, bool]] = []
    uncut: list[int] = []
    for item in demand:
        if item.quantity <= 0:
            continue
        if item.length_mm <= 0:
            uncut.append(item.position)
            continue
        if item.length_mm <= max_usable:
            can_split = (
                allow_splice
                and rule.max_splices >= 1
                and min_frag <= item.length_mm - min_frag
            )
            for _ in range(item.quantity):
                items.append((item.position, item.length_mm, True, can_split))
        else:
            min_a = max(min_frag, item.length_mm - max_usable)
            max_a = min(max_usable, item.length_mm - min_frag)
            if rule.max_splices >= 1 and min_a <= max_a:
                for _ in range(item.quantity):
                    items.append((item.position, item.length_mm, False, True))
            else:
                uncut.append(item.position)

    items.sort(key=lambda entry: (-entry[1], entry[0]))
    n = len(items)
    if n == 0:
        return GroupPlan((), tuple(uncut), "optimal", 0)

    forced_splits = sum(1 for _, _, can_w, _ in items if not can_w)
    max_possible_splits = sum(1 for _, _, _, can_s in items if can_s)
    max_bars = n + max_possible_splits
    total_raw_len = sum(entry[1] for entry in items)

    suffix_len = [0] * (n + 1)
    suffix_forced_splits = [0] * (n + 1)
    for idx in range(n - 1, -1, -1):
        suffix_len[idx] = suffix_len[idx + 1] + items[idx][1]
        suffix_forced_splits[idx] = suffix_forced_splits[idx + 1] + (0 if items[idx][2] else 1)

    def try_stocks_and_splices(stocks: tuple[int, ...], max_splices: int) -> GroupPlan | None:
        nb = len(stocks)
        usables = [rule.usable(s) for s in stocks]
        total_usable = sum(usables)
        if total_usable < total_raw_len:
            return None

        bars_whole: list[list[tuple[int, int]]] = [[] for _ in range(nb)]
        bars_p1_pos: list[set[int]] = [set() for _ in range(nb)]
        bars_p2_pos: list[set[int]] = [set() for _ in range(nb)]
        bars_min_len = [0] * nb
        bars_cnt = [0] * nb
        splits: list[tuple[int, int, int, int, int, int]] = []

        def can_fit_extra(b: int, extra_len: int) -> bool:
            if bars_cnt[b] == 0:
                return extra_len <= usables[b]
            return bars_min_len[b] + kerf * bars_cnt[b] + extra_len <= usables[b]

        def dfs(
            idx: int,
            cur_splices: int,
            placed_len: int,
            kerf_placed: int,
            prev_place: tuple[int, int, int],
        ) -> GroupPlan | None:
            if cur_splices + suffix_forced_splits[idx] > max_splices:
                return None
            if placed_len + suffix_len[idx] + kerf_placed > total_usable:
                return None
            empty_bars = sum(1 for c in bars_cnt if c == 0)
            rem_max_pieces = (n - idx) + (max_splices - cur_splices)
            if rem_max_pieces < empty_bars:
                return None
            if idx == n:
                if empty_bars > 0:
                    return None
                lens = _solve_split_flow(bars_whole, splits, stocks, rule)
                if lens is None:
                    return None
                bp = [[Piece(pos, length, 0) for pos, length in bars_whole[b]] for b in range(nb)]
                for (pos, _, b1, b2, _, _), (ak, bk) in zip(splits, lens):
                    bp[b1].append(Piece(pos, ak, 1))
                    bp[b2].append(Piece(pos, bk, 2))
                bars = tuple(Bar(stocks[b], tuple(bp[b])) for b in range(nb))
                plan = GroupPlan(bars, tuple(uncut), "optimal", 0)
                assert violations(plan, demand, rule, allow_splice=allow_splice) == []
                return plan

            pos, length, can_whole, can_split = items[idx]
            same_as_prev = idx > 0 and items[idx - 1][:2] == (pos, length)

            if can_whole:
                for b in range(nb):
                    if b > 0 and stocks[b] == stocks[b - 1] and bars_cnt[b - 1] == 0:
                        continue
                    place = (0, b, -1)
                    if same_as_prev and place < prev_place:
                        continue
                    if not can_fit_extra(b, length):
                        continue
                    dk = kerf if bars_cnt[b] > 0 else 0
                    bars_whole[b].append((pos, length))
                    bars_min_len[b] += length
                    bars_cnt[b] += 1
                    res = dfs(idx + 1, cur_splices, placed_len + length, kerf_placed + dk, place)
                    if res is not None:
                        return res
                    bars_whole[b].pop()
                    bars_min_len[b] -= length
                    bars_cnt[b] -= 1

            if can_split and cur_splices < max_splices:
                min_a = max(min_frag, length - max_usable)
                max_a = min(max_usable, length - min_frag)
                if min_a <= max_a:
                    excess_k = max_a - min_a
                    for b1 in range(nb):
                        if b1 > 0 and stocks[b1] == stocks[b1 - 1] and bars_cnt[b1 - 1] == 0:
                            continue
                        if same_as_prev and (1, b1, nb) < prev_place:
                            continue
                        if pos in bars_p2_pos[b1]:
                            continue
                        if not can_fit_extra(b1, min_a):
                            continue
                        dk1 = kerf if bars_cnt[b1] > 0 else 0
                        had1 = pos in bars_p1_pos[b1]
                        bars_p1_pos[b1].add(pos)
                        bars_min_len[b1] += min_a
                        bars_cnt[b1] += 1
                        for b2 in range(nb):
                            if b2 == b1:
                                continue
                            if b2 > 0 and stocks[b2] == stocks[b2 - 1] and bars_cnt[b2 - 1] == 0:
                                continue
                            place = (1, b1, b2)
                            if same_as_prev and place < prev_place:
                                continue
                            if pos in bars_p1_pos[b2]:
                                continue
                            if not can_fit_extra(b2, min_a):
                                continue
                            dk2 = kerf if bars_cnt[b2] > 0 else 0
                            had2 = pos in bars_p2_pos[b2]
                            bars_p2_pos[b2].add(pos)
                            bars_min_len[b2] += min_a
                            bars_cnt[b2] += 1
                            splits.append((pos, length, b1, b2, min_a, excess_k))
                            res = dfs(
                                idx + 1,
                                cur_splices + 1,
                                placed_len + length,
                                kerf_placed + dk1 + dk2,
                                place,
                            )
                            if res is not None:
                                return res
                            splits.pop()
                            if not had2:
                                bars_p2_pos[b2].remove(pos)
                            bars_min_len[b2] -= min_a
                            bars_cnt[b2] -= 1
                        if not had1:
                            bars_p1_pos[b1].remove(pos)
                        bars_min_len[b1] -= min_a
                        bars_cnt[b1] -= 1
            return None

        return dfs(0, 0, 0, 0, (-1, -1, -1))

    multisets: list[tuple[int, tuple[int, ...]]] = []
    desc_stocks = tuple(sorted(valid_stocks, reverse=True))

    def gen_multisets(s_idx: int, chosen: list[int]) -> None:
        if chosen and sum(rule.usable(s) for s in chosen) >= total_raw_len:
            multisets.append((sum(chosen), tuple(chosen)))
        if len(chosen) == max_bars:
            return
        for j in range(s_idx, len(desc_stocks)):
            chosen.append(desc_stocks[j])
            gen_multisets(j, chosen)
            chosen.pop()

    gen_multisets(0, [])
    multisets.sort(key=lambda entry: (entry[0], len(entry[1])))

    for _, group in groupby(multisets, key=lambda entry: entry[0]):
        group_stocks = [entry[1] for entry in group]
        for target_splices in range(forced_splits, max_possible_splits + 1):
            for stocks in group_stocks:
                if len(stocks) > n + target_splices:
                    continue
                res = try_stocks_and_splices(stocks, target_splices)
                if res is not None:
                    return res
    raise AssertionError("No valid cutting plan found in exhaustive search")


def _naive_valid_start(demand: list[Demand], rule: Rule) -> GroupPlan:
    valid_stocks = tuple(sorted({s for s in rule.stock_lengths_mm if rule.usable(s) > 0}))
    max_stock = valid_stocks[-1]
    max_usable = rule.usable(max_stock)
    min_frag = max(1, rule.min_piece_mm)
    bars: list[Bar] = []
    uncut: list[int] = []
    for item in demand:
        if item.quantity <= 0:
            continue
        if item.length_mm <= 0:
            uncut.append(item.position)
            continue
        if item.length_mm <= max_usable:
            for _ in range(item.quantity):
                bars.append(Bar(max_stock, (Piece(item.position, item.length_mm, 0),)))
        else:
            min_a = max(min_frag, item.length_mm - max_usable)
            max_a = min(max_usable, item.length_mm - min_frag)
            if rule.max_splices >= 1 and min_a <= max_a:
                for _ in range(item.quantity):
                    bars.append(Bar(max_stock, (Piece(item.position, max_a, 1),)))
                    bars.append(Bar(max_stock, (Piece(item.position, item.length_mm - max_a, 2),)))
            else:
                uncut.append(item.position)
    return GroupPlan(tuple(bars), tuple(uncut), "heuristic", 0)


def test_optimal_matches_independent_exhaustive_search() -> None:
    rng = random.Random(20261118)
    rules = [
        Rule(stock_lengths_mm=(10000, 4000), kerf_mm=3, end_trim_mm=20, min_piece_mm=500),
        Rule(stock_lengths_mm=(12000, 6000), kerf_mm=5, end_trim_mm=0, min_piece_mm=600),
    ]
    optimal_checked = 0
    for case_idx in range(40):
        rule = rules[case_idx % len(rules)]
        allow_splice = bool((case_idx // 2) % 2)
        max_usable = max(rule.usable(s) for s in rule.stock_lengths_mm)
        rem = 6 if case_idx % 3 != 0 else 5
        demand: list[Demand] = []
        pos = 1
        while rem > 0 and pos <= 4:
            qty = rng.randint(1, min(3, rem))
            if pos == 1:
                # Обязательно включаем детали короче min_piece_mm
                length = rng.randint(200, rule.min_piece_mm - 1)
            elif pos == 2 and case_idx % 4 == 0:
                # Длинные детали (> max_usable), делимые только со стыком
                length = rng.randint(max_usable + 50, max_usable + 3000)
            else:
                length = rng.randint(300, max_usable + 1500)
            demand.append(Demand(pos, length, qty))
            rem -= qty
            pos += 1

        exact = _brute_force_best(demand, rule, allow_splice=allow_splice)
        assert violations(exact, demand, rule, allow_splice=allow_splice) == []

        start = _naive_valid_start(demand, rule)
        assert violations(start, demand, rule, allow_splice=allow_splice) == []
        result = improve(demand, rule, allow_splice=allow_splice, start=start, seconds=1.0)

        assert violations(result, demand, rule, allow_splice=allow_splice) == []
        assert not better(start, result)
        assert not better(result, exact)
        if result.method == "optimal":
            optimal_checked += 1
            assert purchased_mm(result) == purchased_mm(exact)
            assert splices(result) == splices(exact)

    assert optimal_checked >= 30
