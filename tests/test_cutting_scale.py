from __future__ import annotations

import os
import random
import time
from decimal import Decimal

from bulat.cutting import Demand, PartLine, Rule, Rules, plan_cutting
from bulat.cutting.layout import violations

_ALLOWED_METHODS = frozenset({"optimal", "improved", "heuristic"})


def test_large_order_within_budget() -> None:
    rng = random.Random(10)
    length_choices = range(400, 11801, 10)
    group_count = 40
    lengths_per_group = 15
    total_lines = group_count * lengths_per_group
    target_total_parts = 20_000

    # Случайные количества по 600 строкам, нормированные ровно к 20 000 деталей.
    raw_weights = [rng.randint(15, 50) for _ in range(total_lines)]
    total_raw = sum(raw_weights)
    quantities = [max(1, (w * target_total_parts) // total_raw) for w in raw_weights]
    diff = target_total_parts - sum(quantities)
    while diff != 0:
        idx = rng.randrange(total_lines)
        if diff > 0:
            quantities[idx] += 1
            diff -= 1
        elif quantities[idx] > 1:
            quantities[idx] -= 1
            diff += 1

    parts: list[PartLine] = []
    position = 1
    line_idx = 0
    for n in range(1, group_count + 1):
        profile = f"П{n}"
        group_lengths = rng.sample(length_choices, lengths_per_group)
        for length_mm in group_lengths:
            qty = quantities[line_idx]
            line_idx += 1
            weight_kg = (Decimal(length_mm) * Decimal("0.02")).quantize(Decimal("0.01"))
            parts.append(
                PartLine(
                    position=position,
                    profile=profile,
                    standard="ГОСТ 1",
                    steel="С255",
                    length_mm=length_mm,
                    quantity=qty,
                    weight_kg=weight_kg,
                )
            )
            position += 1

    assert sum(part.quantity for part in parts) == target_total_parts

    rule = Rule(kerf_mm=3, min_piece_mm=500)
    rules = Rules(default=rule)
    budget = float(os.environ.get("BULAT_CUTTING_BENCH_BUDGET", "5"))

    t0 = time.monotonic()
    plan = plan_cutting(parts, rules, budget_seconds=budget)
    elapsed = time.monotonic() - t0

    assert elapsed <= budget + 40.0
    assert len(plan.summary) == group_count

    parts_by_profile: dict[str, list[Demand]] = {}
    for part in parts:
        parts_by_profile.setdefault(part.profile, []).append(
            Demand(part.position, part.length_mm, part.quantity)
        )

    for variant in plan.variants:
        assert variant.uncuttable == ()
        assert len(variant.groups) == group_count
        allow_splice = variant.key == "splice"
        for grp in variant.groups:
            assert grp.plan.method in _ALLOWED_METHODS
            assert violations(grp.plan, parts_by_profile[grp.group], rule, allow_splice=allow_splice) == []
