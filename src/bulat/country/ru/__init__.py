import re


_KPP_RE = re.compile(r"^[0-9]{4}[0-9A-Z]{2}[0-9]{3}$")
_INN10_WEIGHTS = (2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_SECOND_WEIGHTS = (7, 2, 4, 10, 3, 5, 9, 4, 6, 8)
_INN12_FIRST_WEIGHTS = (3, 7, 2, 4, 10, 3, 5, 9, 4, 6, 8)


def _check_digit(value: str, weights: tuple[int, ...]) -> str:
    return str(sum(int(digit) * weight for digit, weight in zip(value, weights)) % 11 % 10)


def complete_inn(head: str) -> str:
    if len(head) == 9 and head.isascii() and head.isdigit():
        return head + _check_digit(head, _INN10_WEIGHTS)
    if len(head) == 10 and head.isascii() and head.isdigit():
        first = _check_digit(head, _INN12_SECOND_WEIGHTS)
        second = _check_digit(head + first, _INN12_FIRST_WEIGHTS)
        return head + first + second
    raise ValueError("head must contain 9 or 10 digits")


class _RU:
    code = "ru"

    @staticmethod
    def validate_tax_id(value: str) -> bool:
        if not value.isascii() or not value.isdigit() or len(value) not in (10, 12):
            return False
        if len(value) == 10:
            return value[-1] == _check_digit(value[:-1], _INN10_WEIGHTS)
        first = _check_digit(value[:10], _INN12_SECOND_WEIGHTS)
        second = _check_digit(value[:11], _INN12_FIRST_WEIGHTS)
        return value[-2:] == first + second

    @staticmethod
    def validate_tax_branch_code(value: str) -> bool:
        return _KPP_RE.fullmatch(value) is not None

    @staticmethod
    def requires_tax_branch_code(tax_id: str) -> bool:
        return len(tax_id) == 10

    @staticmethod
    def validate_vat_mode(value: str) -> bool:
        return value in {"vat", "usn"}

    @staticmethod
    def is_vat_payer(vat_mode: str) -> bool:
        return vat_mode == "vat"


RU = _RU()
