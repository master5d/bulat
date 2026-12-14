"""Точное улучшение карты 1D-раскроя проката решателем OR-Tools CP-SAT."""

from __future__ import annotations

import time
from collections.abc import Sequence
from dataclasses import dataclass

from ortools.sat.python import cp_model

from bulat.cutting.layout import Bar, GroupPlan, Piece, better, purchased_mm, violations
from bulat.cutting.model import Demand, Rule

MAX_EXACT_PIECES: int = 100
_RANDOM_SEED: int = 42


@dataclass(frozen=True)
class _CuttingVars:
    used: list[cp_model.IntVar]
    use_stock: dict[tuple[int, int], cp_model.IntVar]
    w: dict[tuple[int, int], cp_model.IntVar]
    p1: dict[tuple[int, int], cp_model.IntVar]
    p2: dict[tuple[int, int], cp_model.IntVar]
    pl1: dict[tuple[int, int], cp_model.IntVar]
    pl2: dict[tuple[int, int], cp_model.IntVar]
    y: dict[tuple[int, int, int], cp_model.IntVar]
    l1: dict[tuple[int, int, int], cp_model.IntVar]
    z: dict[tuple[int, int], cp_model.IntVar]
    bounds: dict[int, tuple[int, int]]
    sorted_stocks: tuple[int, ...]
    cuttable: tuple[Demand, ...]
    max_usable: int


def _validate_rule(rule: Rule) -> tuple[int, ...]:
    if (
        not rule.stock_lengths_mm
        or any(length <= 0 for length in rule.stock_lengths_mm)
        or rule.kerf_mm < 0
        or rule.end_trim_mm < 0
        or rule.min_piece_mm < 0
        or rule.max_splices not in (0, 1)
    ):
        return ()
    return tuple(sorted({s for s in rule.stock_lengths_mm if rule.usable(s) > 0}))


def _shortest_stock(required_usable: int, sorted_stocks: tuple[int, ...], rule: Rule) -> int:
    for stock_mm in sorted_stocks:
        if rule.usable(stock_mm) >= required_usable:
            return stock_mm
    return sorted_stocks[-1]


def _is_splittable(
    length_mm: int,
    max_usable: int,
    min_frag: int,
    rule: Rule,
    *,
    allow_splice: bool,
) -> tuple[bool, int, int]:
    can_split = (rule.max_splices >= 1) and (length_mm > max_usable or allow_splice)
    min_a = max(min_frag, length_mm - max_usable)
    max_a = min(max_usable, length_mm - min_frag)
    return (can_split and min_a <= max_a), min_a, max_a


def _build_model(
    cuttable: tuple[Demand, ...],
    rule: Rule,
    sorted_stocks: tuple[int, ...],
    *,
    allow_splice: bool,
    bar_count: int,
    max_purchased_mm: int | None,
    deadline: float | None = None,
) -> tuple[cp_model.CpModel, _CuttingVars] | None:
    model = cp_model.CpModel()
    max_usable = max(rule.usable(s) for s in sorted_stocks)
    min_frag = max(1, rule.min_piece_mm)

    use_stock: dict[tuple[int, int], cp_model.IntVar] = {}
    used = [model.new_bool_var(f"u_{b}") for b in range(bar_count)]
    bar_stock: list[cp_model.LinearExpr] = []
    bar_usable: list[cp_model.LinearExpr] = []
    stock_usables = [rule.usable(s) for s in sorted_stocks]

    for b in range(bar_count):
        u = used[b]
        if len(sorted_stocks) == 1:
            stock_0 = sorted_stocks[0]
            use_stock[b, stock_0] = u
            bar_stock.append(stock_0 * u)
            bar_usable.append(stock_usables[0] * u)
        else:
            s_vars = [model.new_bool_var(f"s_{b}_{s}") for s in sorted_stocks]
            for stock_mm, sv in zip(sorted_stocks, s_vars):
                use_stock[b, stock_mm] = sv
            model.add(cp_model.LinearExpr.sum(s_vars) == u)
            bar_stock.append(cp_model.LinearExpr.weighted_sum(s_vars, list(sorted_stocks)))
            bar_usable.append(cp_model.LinearExpr.weighted_sum(s_vars, stock_usables))

    for b in range(bar_count - 1):
        model.add(used[b] >= used[b + 1])

    w: dict[tuple[int, int], cp_model.IntVar] = {}
    p1: dict[tuple[int, int], cp_model.IntVar] = {}
    p2: dict[tuple[int, int], cp_model.IntVar] = {}
    pl1: dict[tuple[int, int], cp_model.IntVar] = {}
    pl2: dict[tuple[int, int], cp_model.IntVar] = {}
    y: dict[tuple[int, int, int], cp_model.IntVar] = {}
    l1: dict[tuple[int, int, int], cp_model.IntVar] = {}
    z: dict[tuple[int, int], cp_model.IntVar] = {}
    bounds: dict[int, tuple[int, int]] = {}

    for i, item in enumerate(cuttable):
        if deadline is not None and time.perf_counter() >= deadline:
            return None
        length = item.length_mm
        qty = item.quantity
        if length <= 0:
            return None
        if length <= max_usable:
            max_w = min(qty, (max_usable + rule.kerf_mm) // (length + rule.kerf_mm))
            for b in range(bar_count):
                w[b, i] = model.new_int_var(0, max_w, "")

        splittable, min_a, max_a = _is_splittable(
            length, max_usable, min_frag, rule, allow_splice=allow_splice
        )
        if bar_count >= 2 and splittable:
            bounds[i] = (min_a, max_a)
            if qty == 1:
                p1_list: list[cp_model.IntVar] = []
                p2_list: list[cp_model.IntVar] = []
                pl1_list: list[cp_model.IntVar] = []
                pl2_list: list[cp_model.IntVar] = []
                for b in range(bar_count):
                    p1v = model.new_bool_var("")
                    p2v = model.new_bool_var("")
                    pl1v = model.new_int_var(0, max_a, "")
                    pl2v = model.new_int_var(0, max_a, "")
                    p1[b, i] = p1v
                    p2[b, i] = p2v
                    pl1[b, i] = pl1v
                    pl2[b, i] = pl2v
                    p1_list.append(p1v)
                    p2_list.append(p2v)
                    pl1_list.append(pl1v)
                    pl2_list.append(pl2v)
                    model.add(p1v + p2v <= used[b])
                    model.add(pl1v >= min_a * p1v)
                    model.add(pl1v <= max_a * p1v)
                    model.add(pl2v >= min_a * p2v)
                    model.add(pl2v <= max_a * p2v)
                sum_p1 = cp_model.LinearExpr.sum(p1_list)
                sum_p2 = cp_model.LinearExpr.sum(p2_list)
                model.add(sum_p1 == sum_p2)
                model.add(sum_p1 <= 1)
                model.add(
                    cp_model.LinearExpr.sum(pl1_list) + cp_model.LinearExpr.sum(pl2_list)
                    == length * sum_p1
                )
            else:
                max_f = min(qty, (max_usable + rule.kerf_mm) // (min_a + rule.kerf_mm))
                for b1 in range(bar_count):
                    if deadline is not None and time.perf_counter() >= deadline:
                        return None
                    for b2 in range(bar_count):
                        if b1 == b2:
                            continue
                        yv = model.new_int_var(0, max_f, "")
                        lv = model.new_int_var(0, max_f * max_a, "")
                        y[b1, b2, i] = yv
                        l1[b1, b2, i] = lv
                        model.add(lv >= min_a * yv)
                        model.add(lv <= max_a * yv)
                for b in range(bar_count):
                    zb = model.new_bool_var("")
                    z[b, i] = zb
                    model.add(
                        cp_model.LinearExpr.sum([y[b, b2, i] for b2 in range(bar_count) if b2 != b])
                        <= max_f * zb
                    )
                    model.add(
                        cp_model.LinearExpr.sum([y[b1, b, i] for b1 in range(bar_count) if b1 != b])
                        <= max_f * (used[b] - zb)
                    )

    for i, item in enumerate(cuttable):
        terms: list[cp_model.IntVar] = [w[b, i] for b in range(bar_count) if (b, i) in w]
        if i in bounds:
            if item.quantity == 1:
                terms.extend(p1[b, i] for b in range(bar_count))
            else:
                terms.extend(
                    y[b1, b2, i] for b1 in range(bar_count) for b2 in range(bar_count) if b1 != b2
                )
        if not terms:
            return None
        model.add(cp_model.LinearExpr.sum(terms) == item.quantity)

    possible_piece_lengths = [
        item.length_mm for i, item in enumerate(cuttable) if (0, i) in w
    ] + [bounds[i][0] for i in bounds]
    if not possible_piece_lengths:
        return None
    min_possible_piece = min(possible_piece_lengths)
    total_max_pieces = sum(item.quantity * (2 if i in bounds else 1) for i, item in enumerate(cuttable))
    max_pieces_bar = min(
        (max_usable + rule.kerf_mm) // (min_possible_piece + rule.kerf_mm),
        total_max_pieces,
    )

    for b in range(bar_count):
        if deadline is not None and time.perf_counter() >= deadline:
            return None
        cnt_terms: list[cp_model.IntVar] = []
        len_vars: list[cp_model.IntVar] = []
        len_coeffs: list[int] = []
        for i, item in enumerate(cuttable):
            if (b, i) in w:
                cnt_terms.append(w[b, i])
                len_vars.append(w[b, i])
                len_coeffs.append(item.length_mm)
            if i in bounds:
                if item.quantity == 1:
                    cnt_terms.append(p1[b, i])
                    cnt_terms.append(p2[b, i])
                    len_vars.append(pl1[b, i])
                    len_coeffs.append(1)
                    len_vars.append(pl2[b, i])
                    len_coeffs.append(1)
                else:
                    length = item.length_mm
                    for b2 in range(bar_count):
                        if b2 == b:
                            continue
                        cnt_terms.append(y[b, b2, i])
                        len_vars.append(l1[b, b2, i])
                        len_coeffs.append(1)
                        cnt_terms.append(y[b2, b, i])
                        len_vars.append(y[b2, b, i])
                        len_coeffs.append(length)
                        len_vars.append(l1[b2, b, i])
                        len_coeffs.append(-1)
        cnt_b = cp_model.LinearExpr.sum(cnt_terms)
        len_b = cp_model.LinearExpr.weighted_sum(len_vars, len_coeffs)
        model.add(len_b + rule.kerf_mm * cnt_b <= bar_usable[b] + rule.kerf_mm * used[b])
        model.add(cnt_b >= used[b])
        model.add(cnt_b <= max_pieces_bar * used[b])

    splittable_qty = sum(cuttable[i].quantity for i in bounds)
    whole_of_splittable = [w[b, i] for i in bounds for b in range(bar_count) if (b, i) in w]
    total_splices = splittable_qty - (
        cp_model.LinearExpr.sum(whole_of_splittable) if whole_of_splittable else 0
    )

    total_len = sum(item.length_mm * item.quantity for item in cuttable)
    total_qty = sum(item.quantity for item in cuttable)
    total_used = cp_model.LinearExpr.sum(used)
    total_usable = cp_model.LinearExpr.sum(bar_usable)
    model.add(total_usable >= total_len + rule.kerf_mm * (total_qty + total_splices - total_used))

    if len(sorted_stocks) == 1:
        lb_bars = (total_len + max_usable - 1) // max_usable
        model.add(total_used >= lb_bars)

    total_purchased = cp_model.LinearExpr.sum(bar_stock)
    if max_purchased_mm is not None:
        model.add(total_purchased <= max_purchased_mm)

    model.minimize(total_purchased * (splittable_qty + 1) + total_splices)

    return model, _CuttingVars(
        used=used,
        use_stock=use_stock,
        w=w,
        p1=p1,
        p2=p2,
        pl1=pl1,
        pl2=pl2,
        y=y,
        l1=l1,
        z=z,
        bounds=bounds,
        sorted_stocks=sorted_stocks,
        cuttable=cuttable,
        max_usable=max_usable,
    )


def _apply_start_hint(
    model: cp_model.CpModel,
    vars_: _CuttingVars,
    start: GroupPlan,
) -> None:
    cuttable = vars_.cuttable
    model_bar_count = len(vars_.used)
    start_bar_count = len(start.bars)
    pos_to_idx = {item.position: idx for idx, item in enumerate(cuttable)}
    p1_entries: dict[int, list[tuple[int, int]]] = {idx: [] for idx in vars_.bounds}
    p2_entries: dict[int, list[tuple[int, int]]] = {idx: [] for idx in vars_.bounds}

    for b in range(model_bar_count):
        if b < start_bar_count:
            bar = start.bars[b]
            model.add_hint(vars_.used[b], 1)
            if len(vars_.sorted_stocks) > 1:
                for stock_mm in vars_.sorted_stocks:
                    model.add_hint(vars_.use_stock[b, stock_mm], 1 if stock_mm == bar.stock_mm else 0)
            whole_counts = [0] * len(cuttable)
            for piece in bar.pieces:
                idx = pos_to_idx[piece.position]
                if piece.part == 0:
                    whole_counts[idx] += 1
                elif piece.part == 1:
                    p1_entries[idx].append((b, piece.length_mm))
                elif piece.part == 2:
                    p2_entries[idx].append((b, piece.length_mm))
            for idx in range(len(cuttable)):
                if (b, idx) in vars_.w:
                    model.add_hint(vars_.w[b, idx], whole_counts[idx])
        else:
            model.add_hint(vars_.used[b], 0)
            if len(vars_.sorted_stocks) > 1:
                for stock_mm in vars_.sorted_stocks:
                    model.add_hint(vars_.use_stock[b, stock_mm], 0)
            for idx in range(len(cuttable)):
                if (b, idx) in vars_.w:
                    model.add_hint(vars_.w[b, idx], 0)

    for idx in vars_.bounds:
        p1s = sorted(p1_entries[idx], key=lambda item: item[1])
        p2s = sorted(p2_entries[idx], key=lambda item: -item[1])
        if cuttable[idx].quantity == 1:
            p1_bar_len = {b: length for b, length in p1s}
            p2_bar_len = {b: length for b, length in p2s}
            for b in range(model_bar_count):
                len1 = p1_bar_len.get(b, 0)
                len2 = p2_bar_len.get(b, 0)
                model.add_hint(vars_.p1[b, idx], 1 if b in p1_bar_len else 0)
                model.add_hint(vars_.p2[b, idx], 1 if b in p2_bar_len else 0)
                model.add_hint(vars_.pl1[b, idx], len1)
                model.add_hint(vars_.pl2[b, idx], len2)
            continue

        pair_cnt: dict[tuple[int, int], int] = {}
        pair_l1: dict[tuple[int, int], int] = {}
        b1_has: set[int] = set()
        for (b1, len_1), (b2, _) in zip(p1s, p2s):
            pair_cnt[b1, b2] = pair_cnt.get((b1, b2), 0) + 1
            pair_l1[b1, b2] = pair_l1.get((b1, b2), 0) + len_1
            b1_has.add(b1)
        for b in range(model_bar_count):
            model.add_hint(vars_.z[b, idx], 1 if b in b1_has else 0)
        for b1 in range(model_bar_count):
            for b2 in range(model_bar_count):
                if b1 == b2:
                    continue
                model.add_hint(vars_.y[b1, b2, idx], pair_cnt.get((b1, b2), 0))
                model.add_hint(vars_.l1[b1, b2, idx], pair_l1.get((b1, b2), 0))


def _extract_plan(
    solver: cp_model.CpSolver,
    vars_: _CuttingVars,
    rule: Rule,
    uncuttable: tuple[int, ...],
    lower_bound_bars: int,
    method: str,
) -> GroupPlan:
    bar_count = len(vars_.used)
    bar_pieces: list[list[Piece]] = [[] for _ in range(bar_count)]

    for b in range(bar_count):
        if not solver.value(vars_.used[b]):
            continue
        for i, item in enumerate(vars_.cuttable):
            if (b, i) in vars_.w:
                cnt = int(solver.value(vars_.w[b, i]))
                for _ in range(cnt):
                    bar_pieces[b].append(Piece(item.position, item.length_mm, 0))

    for i in vars_.bounds:
        length = vars_.cuttable[i].length_mm
        pos = vars_.cuttable[i].position
        if vars_.cuttable[i].quantity == 1:
            for b in range(bar_count):
                if solver.value(vars_.p1[b, i]):
                    bar_pieces[b].append(Piece(pos, int(solver.value(vars_.pl1[b, i])), 1))
                if solver.value(vars_.p2[b, i]):
                    bar_pieces[b].append(Piece(pos, int(solver.value(vars_.pl2[b, i])), 2))
            continue

        for b1 in range(bar_count):
            for b2 in range(bar_count):
                if b1 == b2:
                    continue
                cnt = int(solver.value(vars_.y[b1, b2, i]))
                if cnt <= 0:
                    continue
                tot_l1 = int(solver.value(vars_.l1[b1, b2, i]))
                q_len, rem_len = divmod(tot_l1, cnt)
                for k in range(cnt):
                    part1_len = q_len + (1 if k < rem_len else 0)
                    part2_len = length - part1_len
                    bar_pieces[b1].append(Piece(pos, part1_len, 1))
                    bar_pieces[b2].append(Piece(pos, part2_len, 2))

    bars: list[Bar] = []
    for b in range(bar_count):
        if not bar_pieces[b]:
            continue
        pieces = tuple(bar_pieces[b])
        required = sum(piece.length_mm for piece in pieces) + rule.kerf_mm * (len(pieces) - 1)
        stock_mm = _shortest_stock(required, vars_.sorted_stocks, rule)
        bars.append(Bar(stock_mm=stock_mm, pieces=pieces))

    return GroupPlan(
        bars=tuple(bars),
        uncuttable=uncuttable,
        method=method,
        lower_bound_bars=lower_bound_bars,
    )


def improve(
    demand: Sequence[Demand],
    rule: Rule,
    *,
    allow_splice: bool,
    start: GroupPlan,
    seconds: float,
) -> GroupPlan:
    """Улучшает стартовую раскладку группы решателем CP-SAT в пределах бюджета времени."""
    t0 = time.perf_counter()
    if not (seconds > 0):
        return start

    uncuttable_set = set(start.uncuttable)
    cuttable = tuple(
        item for item in demand if item.quantity > 0 and item.position not in uncuttable_set
    )
    piece_count = sum(item.quantity for item in cuttable)
    if piece_count > MAX_EXACT_PIECES:
        return start

    sorted_stocks = _validate_rule(rule)
    if not sorted_stocks:
        return start

    start_valid = not violations(start, demand, rule, allow_splice=allow_splice)

    if not cuttable:
        if start.bars:
            if not start_valid:
                empty_improved = GroupPlan(
                    bars=(),
                    uncuttable=start.uncuttable,
                    method="improved",
                    lower_bound_bars=start.lower_bound_bars,
                )
                if not violations(empty_improved, demand, rule, allow_splice=allow_splice):
                    return empty_improved
            return start
        empty_plan = GroupPlan(
            bars=(),
            uncuttable=start.uncuttable,
            method="optimal" if start_valid else "improved",
            lower_bound_bars=start.lower_bound_bars,
        )
        if violations(empty_plan, demand, rule, allow_splice=allow_splice):
            return start
        return empty_plan

    max_usable = max(rule.usable(s) for s in sorted_stocks)
    min_frag = max(1, rule.min_piece_mm)
    max_possible_pieces = 0
    for item in cuttable:
        if item.length_mm <= 0:
            return start
        splittable, _, _ = _is_splittable(
            item.length_mm, max_usable, min_frag, rule, allow_splice=allow_splice
        )
        if item.length_mm > max_usable and not splittable:
            return start
        max_possible_pieces += item.quantity * (2 if splittable else 1)

    if start_valid:
        min_stock = sorted_stocks[0]
        start_purchased = purchased_mm(start)
        bar_count = min(start_purchased // min_stock, max_possible_pieces)
        max_purchased_mm: int | None = start_purchased
        can_prove_optimal = True
    else:
        bar_count = len(start.bars)
        max_purchased_mm = None
        can_prove_optimal = False

    if bar_count <= 0:
        return start

    deadline = t0 + float(seconds)
    if time.perf_counter() >= deadline:
        return start

    built = _build_model(
        cuttable,
        rule,
        sorted_stocks,
        allow_splice=allow_splice,
        bar_count=bar_count,
        max_purchased_mm=max_purchased_mm,
        deadline=deadline,
    )
    if built is None:
        return start
    model, vars_ = built

    if start_valid and all(bar.stock_mm in sorted_stocks for bar in start.bars):
        _apply_start_hint(model, vars_, start)

    remaining = deadline - time.perf_counter()
    if remaining <= 0:
        return start

    solver = cp_model.CpSolver()
    solver.parameters.max_time_in_seconds = remaining
    solver.parameters.num_search_workers = 1
    solver.parameters.random_seed = _RANDOM_SEED

    status = solver.solve(model)
    if status not in (cp_model.OPTIMAL, cp_model.FEASIBLE):
        return start

    method = "optimal" if (can_prove_optimal and status == cp_model.OPTIMAL) else "improved"
    candidate = _extract_plan(
        solver,
        vars_,
        rule,
        start.uncuttable,
        start.lower_bound_bars,
        method,
    )

    if violations(candidate, demand, rule, allow_splice=allow_splice):
        return start
    if not start_valid:
        return candidate
    if better(candidate, start):
        return candidate
    if can_prove_optimal and status == cp_model.OPTIMAL and not better(start, candidate):
        return GroupPlan(
            bars=start.bars,
            uncuttable=start.uncuttable,
            method="optimal",
            lower_bound_bars=start.lower_bound_bars,
        )
    return start
