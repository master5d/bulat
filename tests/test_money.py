from decimal import Decimal as D

from bulat.money import q2


def test_q2_half_up():
    assert q2(D("1.005")) == D("1.01") and q2(D("-1.005")) == D("-1.01") and str(q2(D("2"))) == "2.00"
