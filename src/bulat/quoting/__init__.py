"""Модель и расчёт предрасчёта заявки."""

from bulat.domain import MetalMode
from bulat.quoting.calc import (
    Comparison,
    OperationRef,
    PositionQuote,
    Quote,
    QuoteLine,
    References,
    price_inquiry,
    quote_to_json,
)
from bulat.quoting.fingerprint import inquiry_fingerprint, used_refs
from bulat.quoting.model import (
    MAX_MARK_NAME_LENGTH,
    MAX_TOTAL_MASS_T,
    InquiryHeader,
    InquiryInput,
    MetalInput,
    factor_from_value,
    header_from_values,
    mark_name_reason,
)

__all__ = [
    "Comparison",
    "InquiryHeader",
    "InquiryInput",
    "MAX_MARK_NAME_LENGTH",
    "MAX_TOTAL_MASS_T",
    "MetalInput",
    "MetalMode",
    "OperationRef",
    "PositionQuote",
    "Quote",
    "QuoteLine",
    "References",
    "factor_from_value",
    "header_from_values",
    "inquiry_fingerprint",
    "mark_name_reason",
    "price_inquiry",
    "quote_to_json",
    "used_refs",
]
