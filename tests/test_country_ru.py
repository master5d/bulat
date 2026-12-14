import pytest

from bulat.country import get_package
from bulat.country.ru import RU, complete_inn
from bulat.errors import UnknownCountry

# Синтетические ИНН и КПП с «00»: налогового органа с таким кодом нет, реальных лиц за номерами нет.
# 0010000000 — случай, когда сумма mod 11 = 10 и контрольная цифра = 0.

@pytest.mark.parametrize(
    "inn,ok",
    [
        ("0012345673", True),
        ("0010000000", True),
        ("001234567887", True),
        ("0012345674", False),
        ("001234567886", False),
        ("00123456731", False),
        ("00123456a3", False),
        ("00123456²3", False),
        ("００１２３４５６７3", False),
        ("", False),
    ],
)
def test_inn(inn, ok):
    assert RU.validate_tax_id(inn) is ok


@pytest.mark.parametrize(
    "kpp,ok",
    [
        ("001601001", True),
        ("0016AB001", True),
        ("00160100", False),
        ("0016ab001", False),
        ("٠٠١٦01001", False),
    ],
)
def test_kpp(kpp, ok):
    assert RU.validate_tax_branch_code(kpp) is ok


def test_complete_inn():
    assert complete_inn("001234567") == "0012345673" and complete_inn("0012345678") == "001234567887"


@pytest.mark.parametrize("head", ["00123456²", "００１２３４５６７"])
def test_complete_inn_rejects_non_ascii_digits(head):
    with pytest.raises(ValueError, match="^head must contain 9 or 10 digits$"):
        complete_inn(head)


def test_get_package():
    assert get_package("ru") is RU
    with pytest.raises(UnknownCountry):
        get_package("zz")


def test_tax_branch_code_required_only_for_organizations():
    assert RU.requires_tax_branch_code("0012345673") is True
    assert RU.requires_tax_branch_code(complete_inn("0012345678")) is False


def test_vat_modes():
    assert RU.validate_vat_mode("vat") is True
    assert RU.validate_vat_mode("usn") is True
    assert RU.validate_vat_mode("standard") is False
    assert RU.validate_vat_mode("") is False
    assert RU.validate_vat_mode("VAT") is False
    assert RU.is_vat_payer("vat") is True
    assert RU.is_vat_payer("usn") is False
