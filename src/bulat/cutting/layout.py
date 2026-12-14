"""Структуры и проверка карты реза 1D-раскроя проката."""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass

from bulat.cutting.model import Demand, Rule


@dataclass(frozen=True)
class Piece:
    """Кусок детали в карте реза; part=0 — целиком, 1 и 2 — части со стыком."""

    position: int
    length_mm: int
    part: int


@dataclass(frozen=True)
class Bar:
    """Один хлыст в карте реза."""

    stock_mm: int
    pieces: tuple[Piece, ...]


@dataclass(frozen=True)
class GroupPlan:
    """План раскроя одной группы проката."""

    bars: tuple[Bar, ...]
    uncuttable: tuple[int, ...]
    method: str
    lower_bound_bars: int


def remnant_mm(bar: Bar, rule: Rule) -> int:
    """Остаток хлыста с учётом торцовки и резов после каждого куска (не меньше нуля)."""
    usable = rule.usable(bar.stock_mm)
    pieces_sum = sum(piece.length_mm for piece in bar.pieces)
    return max(0, usable - pieces_sum - rule.kerf_mm * len(bar.pieces))


def splices(plan: GroupPlan) -> int:
    """Число стыков в плане (количество кусков с part == 1)."""
    return sum(1 for bar in plan.bars for piece in bar.pieces if piece.part == 1)


def purchased_mm(plan: GroupPlan) -> int:
    """Суммарная длина закупаемых хлыстов в миллиметрах."""
    return sum(bar.stock_mm for bar in plan.bars)


def _record(codes: list[str], seen: set[str], code: str) -> None:
    if code not in seen:
        seen.add(code)
        codes.append(code)


def violations(
    plan: GroupPlan,
    demand: Sequence[Demand],
    rule: Rule,
    *,
    allow_splice: bool,
) -> list[str]:
    """Проверяет карту реза на соответствие правилу и ведомости; пустой список — карта верна."""
    codes: list[str] = []
    seen: set[str] = set()

    stock_set = set(rule.stock_lengths_mm)
    max_usable = max((rule.usable(length) for length in rule.stock_lengths_mm), default=0)
    demand_by_pos = {item.position: item for item in demand}

    whole_counts: dict[int, int] = defaultdict(int)
    part1_lengths: dict[int, list[int]] = defaultdict(list)
    part2_lengths: dict[int, list[int]] = defaultdict(list)

    for bar in plan.bars:
        if bar.stock_mm not in stock_set:
            _record(codes, seen, "unknown_stock")
        if not bar.pieces:
            _record(codes, seen, "empty_bar")
            continue

        pieces_sum = sum(piece.length_mm for piece in bar.pieces)
        required = pieces_sum + rule.kerf_mm * (len(bar.pieces) - 1)
        if required > rule.usable(bar.stock_mm):
            _record(codes, seen, "bar_overfilled")

        bar_part1_positions: set[int] = set()
        bar_part2_positions: set[int] = set()

        for piece in bar.pieces:
            if piece.length_mm <= 0:
                _record(codes, seen, "bad_piece_length")
            if piece.part == 1:
                bar_part1_positions.add(piece.position)
            elif piece.part == 2:
                bar_part2_positions.add(piece.position)

            item = demand_by_pos.get(piece.position)
            if item is None:
                _record(codes, seen, "part_count_mismatch")
                continue

            if piece.part == 0:
                if piece.length_mm != item.length_mm:
                    _record(codes, seen, "part_count_mismatch")
                else:
                    whole_counts[piece.position] += 1
            elif piece.part in (1, 2):
                if piece.length_mm < rule.min_piece_mm:
                    _record(codes, seen, "fragment_too_short")
                if rule.max_splices == 0 or (not allow_splice and item.length_mm <= max_usable):
                    _record(codes, seen, "splice_not_allowed")
                if piece.part == 1:
                    part1_lengths[piece.position].append(piece.length_mm)
                else:
                    part2_lengths[piece.position].append(piece.length_mm)
            else:
                _record(codes, seen, "fragment_sum_mismatch")

        if bar_part1_positions & bar_part2_positions:
            _record(codes, seen, "fragments_in_one_bar")

    uncuttable_set = set(plan.uncuttable)
    if len(uncuttable_set) != len(plan.uncuttable):
        _record(codes, seen, "part_count_mismatch")
    if any(pos not in demand_by_pos for pos in uncuttable_set):
        _record(codes, seen, "part_count_mismatch")

    for item in demand:
        pos = item.position
        w = whole_counts[pos]
        p1 = part1_lengths[pos]
        p2 = part2_lengths[pos]
        if pos in uncuttable_set:
            if w > 0 or p1 or p2:
                _record(codes, seen, "part_count_mismatch")
            continue

        if len(p1) != len(p2):
            _record(codes, seen, "fragment_sum_mismatch")
        elif p1:
            if any(a + b != item.length_mm for a, b in zip(sorted(p1), sorted(p2, reverse=True))):
                _record(codes, seen, "fragment_sum_mismatch")

        if w + max(len(p1), len(p2)) != item.quantity:
            _record(codes, seen, "part_count_mismatch")

    return codes


def better(a: GroupPlan, b: GroupPlan) -> bool:
    """Истина, если план a строго лучше плана b по (uncuttable, purchased_mm, splices)."""
    rank_a = (len(a.uncuttable), purchased_mm(a), splices(a))
    rank_b = (len(b.uncuttable), purchased_mm(b), splices(b))
    return rank_a < rank_b
