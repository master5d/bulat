from typing import Protocol

from bulat.errors import UnknownCountry


class CountryPackage(Protocol):
    code: str

    def validate_tax_id(self, value: str) -> bool: ...

    def validate_tax_branch_code(self, value: str) -> bool: ...

    def requires_tax_branch_code(self, tax_id: str) -> bool: ...

    def validate_vat_mode(self, value: str) -> bool: ...

    def is_vat_payer(self, vat_mode: str) -> bool: ...


def get_package(code: str) -> CountryPackage:
    if code == "ru":
        from bulat.country.ru import RU

        return RU
    raise UnknownCountry()
