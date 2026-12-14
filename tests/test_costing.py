from datetime import date
from decimal import Decimal as D
from uuid import uuid4

import pytest

from bulat.costing import cost_entries, salary_unmarked_wages, salary_wages
from bulat.domain import Coefficients, Entry, PayRate, PayScheme, PieceRate
from bulat.errors import NoEffectiveRate


W, A, B, S = uuid4(), uuid4(), uuid4(), uuid4()
COEF = [Coefficients(date(2026, 1, 1), D("0.30"), D("0.50"))]
HOURLY = [PayRate(date(2026, 1, 1), PayScheme.HOURLY, D("400"))]
SALARY = [PayRate(date(2026, 1, 1), PayScheme.SALARY, D("64000"))]


def entry(day, hours, order=A, qty=None):
    return Entry(uuid4(), W, order, S, day, D(hours), None if qty is None else D(qty))


def run(entries, rates, piece=(), marked="0", coef=COEF):
    key = {(W, e.work_date.year, e.work_date.month) for e in entries}
    return cost_entries(
        entries,
        {W: rates},
        {S: list(piece)},
        coef,
        {k: D("160") for k in key},
        {k: D(marked) for k in key},
    )


def test_hourly():
    [c] = run([entry(date(2026, 11, 10), "7.5")], HOURLY)
    assert (c.wages, c.charges, c.overhead) == (D("3000"), D("900"), D("1500"))


def test_piece():
    rates, piece = [PayRate(date(2026, 1, 1), PayScheme.PIECE, D("0"))], [
        PieceRate(date(2026, 1, 1), D("2500"))
    ]
    assert run([entry(date(2026, 11, 10), "8", qty="1.2")], rates, piece)[0].wages == D("3000")
    assert run([entry(date(2026, 11, 10), "8")], rates, piece)[0].wages == 0


# ноябрь 2026: норма 160 ч
def test_salary_shares():
    a, b = run(
        [entry(date(2026, 11, 10), "80"), entry(date(2026, 11, 11), "40", order=B)],
        SALARY,
        marked="120",
    )
    assert (a.wages, b.wages) == (D("32000"), D("16000"))
    assert salary_unmarked_wages(D("64000"), D("160"), D("120")) == D("16000")


def test_salary_without_marks_goes_to_overhead():
    assert salary_unmarked_wages(D("64000"), D("160"), D("0")) == D("64000")
    assert salary_unmarked_wages(D("64000"), D("0"), D("0")) == D("64000")
    assert salary_wages(D("64000"), D("0"), D("0"), D("0")) == 0


def test_salary_overtime():
    a, b = run(
        [entry(date(2026, 11, 10), "120"), entry(date(2026, 11, 11), "80", order=B)],
        SALARY,
        marked="200",
    )
    assert (a.wages, b.wages) == (D("38400"), D("25600"))
    assert salary_unmarked_wages(D("64000"), D("160"), D("200")) == 0


def test_rate_history():
    rates = HOURLY + [PayRate(date(2026, 3, 1), PayScheme.HOURLY, D("450"))]
    old, new = run([entry(date(2026, 2, 28), "7"), entry(date(2026, 3, 1), "7")], rates)
    assert (old.wages, new.wages) == (D("2800"), D("3150"))


def test_no_effective_rate():
    with pytest.raises(NoEffectiveRate):
        run([entry(date(2025, 12, 31), "8")], HOURLY)


def test_missing_history_is_no_effective_rate():
    with pytest.raises(NoEffectiveRate):
        cost_entries(
            [entry(date(2026, 11, 10), "8")],
            {},
            {S: []},
            COEF,
            {},
            {},
        )
    with pytest.raises(NoEffectiveRate):
        cost_entries(
            [entry(date(2026, 11, 10), "8", qty="1")],
            {W: [PayRate(date(2026, 1, 1), PayScheme.PIECE, D("0"))]},
            {},
            COEF,
            {},
            {},
        )


@pytest.mark.parametrize("quantity", [None, "0"])
@pytest.mark.parametrize("piece_history", [{}, {S: []}])
def test_piece_without_quantity_needs_no_rate(quantity, piece_history):
    rates = [PayRate(date(2026, 1, 1), PayScheme.PIECE, D("0"))]
    costs = cost_entries(
        [entry(date(2026, 11, 10), "8", qty=quantity)],
        {W: rates},
        piece_history,
        COEF,
        {(W, 2026, 11): D("160")},
        {(W, 2026, 11): D("0")},
    )
    assert costs[0].wages == D("0")


def test_coefficients_history():
    coef = COEF + [Coefficients(date(2026, 7, 1), D("0.32"), D("0.50"))]
    assert run([entry(date(2026, 7, 1), "7.5")], HOURLY, coef=coef)[0].charges == D("960")
