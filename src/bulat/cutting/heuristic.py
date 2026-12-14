"""Быстрая эвристическая раскладка 1D-раскроя проката (FFD + дозаполнение стыками)."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from bulat.cutting.layout import Bar, GroupPlan, Piece, better
from bulat.cutting.model import Demand, Rule


@dataclass
class _OpenBar:
    stock_mm: int
    pieces: list[Piece]
    pieces_sum: int
    min_stock_mm: int

    def avail(self, rule: Rule) -> int:
        return rule.usable(self.stock_mm) - self.pieces_sum - rule.kerf_mm * len(self.pieces)


def _shortest_stock(required_usable: int, sorted_stocks: list[int], rule: Rule) -> int:
    for stock_mm in sorted_stocks:
        if rule.usable(stock_mm) >= required_usable:
            return stock_mm
    return sorted_stocks[-1]


def _required_usable(pieces_sum: int, count: int, kerf_mm: int) -> int:
    return pieces_sum + kerf_mm * (count - 1)


def _split_long_part(length_mm: int, max_usable: int, rule: Rule) -> tuple[int, int] | None:
    if rule.max_splices == 0:
        return None
    min_frag = max(1, rule.min_piece_mm)
    low = max(min_frag, length_mm - max_usable)
    high = min(max_usable, length_mm - min_frag)
    if low > high:
        return None
    return high, length_mm - high


def _to_group_plan(
    bars: list[_OpenBar],
    uncuttable: tuple[int, ...],
    lower_bound_bars: int,
    sorted_stocks: list[int],
    rule: Rule,
) -> GroupPlan:
    final_bars = tuple(
        Bar(
            stock_mm=_shortest_stock(
                _required_usable(bar.pieces_sum, len(bar.pieces), rule.kerf_mm),
                sorted_stocks,
                rule,
            ),
            pieces=tuple(bar.pieces),
        )
        for bar in bars
    )
    return GroupPlan(
        bars=final_bars,
        uncuttable=uncuttable,
        method="heuristic",
        lower_bound_bars=lower_bound_bars,
    )


def _find_donor(
    bars: list[_OpenBar],
    after_idx: int,
    min_splittable_len: int,
    forbidden_positions: set[int],
) -> tuple[int, int] | None:
    for j in range(len(bars) - 1, after_idx, -1):
        pieces = bars[j].pieces
        for idx in range(len(pieces) - 1, -1, -1):
            piece = pieces[idx]
            if (
                piece.part == 0
                and piece.length_mm >= min_splittable_len
                and piece.position not in forbidden_positions
            ):
                return j, idx
    return None


def _can_accept_piece(bar: _OpenBar, piece: Piece, rule: Rule) -> bool:
    if piece.length_mm > bar.avail(rule):
        return False
    if piece.part in (1, 2):
        mate_part = 3 - piece.part
        if any(existing.position == piece.position and existing.part == mate_part for existing in bar.pieces):
            return False
    return True


def _place_remainder(
    bars: list[_OpenBar],
    skip_idx: int,
    piece: Piece,
    sorted_stocks: list[int],
    rule: Rule,
) -> _OpenBar:
    for k in range(len(bars) - 1, skip_idx, -1):
        if _can_accept_piece(bars[k], piece, rule):
            bars[k].pieces.append(piece)
            bars[k].pieces_sum += piece.length_mm
            return bars[k]
    for k in range(skip_idx - 1, -1, -1):
        if _can_accept_piece(bars[k], piece, rule):
            bars[k].pieces.append(piece)
            bars[k].pieces_sum += piece.length_mm
            return bars[k]
    max_stock = sorted_stocks[-1]
    min_stock = _shortest_stock(piece.length_mm, sorted_stocks, rule)
    new_bar = _OpenBar(stock_mm=max_stock, pieces=[piece], pieces_sum=piece.length_mm, min_stock_mm=min_stock)
    bars.append(new_bar)
    return new_bar


def _fill_with_splices(
    base_bars: list[_OpenBar],
    uncuttable: tuple[int, ...],
    lower_bound_bars: int,
    sorted_stocks: list[int],
    rule: Rule,
) -> GroupPlan | None:
    min_frag = max(1, rule.min_piece_mm)
    min_splittable_len = 2 * min_frag

    bars = [
        _OpenBar(
            stock_mm=bar.stock_mm,
            pieces=list(bar.pieces),
            pieces_sum=bar.pieces_sum,
            min_stock_mm=bar.min_stock_mm,
        )
        for bar in base_bars
    ]

    total_purchased = sum(bar.min_stock_mm for bar in bars)
    total_splices = sum(1 for bar in bars for piece in bar.pieces if piece.part == 1)
    best_score = (total_purchased, total_splices)
    best_bars: list[_OpenBar] | None = None

    i = 0
    while i < len(bars) - 1:
        while True:
            avail_i = bars[i].avail(rule)
            if avail_i < min_frag:
                break
            forbidden_positions = {p.position for p in bars[i].pieces if p.part == 2}
            donor = _find_donor(bars, i, min_splittable_len, forbidden_positions)
            if donor is None:
                break

            j, idx = donor
            donor_piece = bars[j].pieces.pop(idx)
            bars[j].pieces_sum -= donor_piece.length_mm

            a = min(avail_i, donor_piece.length_mm - min_frag)
            b = donor_piece.length_mm - a

            frag_a = Piece(donor_piece.position, a, 1)
            frag_b = Piece(donor_piece.position, b, 2)

            bars[i].pieces.append(frag_a)
            bars[i].pieces_sum += a
            total_splices += 1

            new_min_i = _shortest_stock(
                _required_usable(bars[i].pieces_sum, len(bars[i].pieces), rule.kerf_mm),
                sorted_stocks,
                rule,
            )
            total_purchased += new_min_i - bars[i].min_stock_mm
            bars[i].min_stock_mm = new_min_i

            if not bars[j].pieces:
                total_purchased -= bars[j].min_stock_mm
                bars.pop(j)
            else:
                new_min_j = _shortest_stock(
                    _required_usable(bars[j].pieces_sum, len(bars[j].pieces), rule.kerf_mm),
                    sorted_stocks,
                    rule,
                )
                total_purchased += new_min_j - bars[j].min_stock_mm
                bars[j].min_stock_mm = new_min_j

            target_bar = _place_remainder(bars, i, frag_b, sorted_stocks, rule)
            if len(target_bar.pieces) == 1:
                total_purchased += target_bar.min_stock_mm
            else:
                new_min_k = _shortest_stock(
                    _required_usable(target_bar.pieces_sum, len(target_bar.pieces), rule.kerf_mm),
                    sorted_stocks,
                    rule,
                )
                total_purchased += new_min_k - target_bar.min_stock_mm
                target_bar.min_stock_mm = new_min_k

            score = (total_purchased, total_splices)
            if score < best_score:
                best_score = score
                best_bars = [
                    _OpenBar(
                        stock_mm=bar.stock_mm,
                        pieces=list(bar.pieces),
                        pieces_sum=bar.pieces_sum,
                        min_stock_mm=bar.min_stock_mm,
                    )
                    for bar in bars
                ]
        i += 1

    if best_bars is None:
        return None
    return _to_group_plan(best_bars, uncuttable, lower_bound_bars, sorted_stocks, rule)


def pack(demand: Sequence[Demand], rule: Rule, *, allow_splice: bool) -> GroupPlan:
    """Быстрая раскладка проката методом «длинные детали первыми» (FFD)."""
    if not rule.stock_lengths_mm or any(length <= 0 for length in rule.stock_lengths_mm):
        raise ValueError("rules_invalid")
    sorted_stocks = sorted(rule.stock_lengths_mm)
    max_stock = sorted_stocks[-1]
    max_usable = max(rule.usable(stock_mm) for stock_mm in sorted_stocks)
    if max_usable <= 0:
        raise ValueError("rules_invalid")

    uncuttable_list: list[int] = []
    pieces: list[Piece] = []
    cuttable_total_mm = 0

    for item in demand:
        if item.quantity <= 0:
            continue
        if item.length_mm <= 0:
            uncuttable_list.append(item.position)
            continue
        if item.length_mm <= max_usable:
            cuttable_total_mm += item.length_mm * item.quantity
            pieces.extend(Piece(item.position, item.length_mm, 0) for _ in range(item.quantity))
        else:
            split = _split_long_part(item.length_mm, max_usable, rule)
            if split is None:
                uncuttable_list.append(item.position)
            else:
                cuttable_total_mm += item.length_mm * item.quantity
                a, b = split
                for _ in range(item.quantity):
                    pieces.append(Piece(item.position, a, 1))
                    pieces.append(Piece(item.position, b, 2))

    uncuttable = tuple(uncuttable_list)
    lower_bound_bars = (
        (cuttable_total_mm + max_usable - 1) // max_usable if cuttable_total_mm > 0 else 0
    )

    pieces.sort(key=lambda piece: (-piece.length_mm, piece.position, piece.part))

    base_bars: list[_OpenBar] = []
    for piece in pieces:
        placed = False
        for bar in base_bars:
            if _can_accept_piece(bar, piece, rule):
                bar.pieces.append(piece)
                bar.pieces_sum += piece.length_mm
                bar.min_stock_mm = _shortest_stock(
                    _required_usable(bar.pieces_sum, len(bar.pieces), rule.kerf_mm),
                    sorted_stocks,
                    rule,
                )
                placed = True
                break
        if not placed:
            min_stock = _shortest_stock(piece.length_mm, sorted_stocks, rule)
            base_bars.append(
                _OpenBar(
                    stock_mm=max_stock,
                    pieces=[piece],
                    pieces_sum=piece.length_mm,
                    min_stock_mm=min_stock,
                )
            )

    base_plan = _to_group_plan(base_bars, uncuttable, lower_bound_bars, sorted_stocks, rule)

    if not allow_splice or rule.max_splices == 0 or len(base_bars) < 2:
        return base_plan

    spliced_plan = _fill_with_splices(base_bars, uncuttable, lower_bound_bars, sorted_stocks, rule)
    if spliced_plan is not None and better(spliced_plan, base_plan):
        return spliced_plan
    return base_plan
