from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from enum import StrEnum
from uuid import UUID


class PayScheme(StrEnum):
    SALARY = "salary"
    HOURLY = "hourly"
    PIECE = "piece"


@dataclass(frozen=True)
class Coefficients:
    valid_from: date
    payroll_charges: Decimal
    overhead: Decimal


@dataclass(frozen=True)
class PayRate:
    valid_from: date
    scheme: PayScheme
    amount: Decimal


@dataclass(frozen=True)
class PieceRate:
    valid_from: date
    rate: Decimal


@dataclass(frozen=True)
class Entry:
    id: UUID
    worker_id: UUID
    order_id: UUID | None
    section_id: UUID
    work_date: date
    hours: Decimal
    quantity: Decimal | None


@dataclass(frozen=True)
class EntryCost:
    entry: Entry
    wages: Decimal
    charges: Decimal
    overhead: Decimal


class CostKind(StrEnum):
    MATERIALS = "materials"
    PURCHASED = "purchased"
    SUBCONTRACT = "subcontract"
    LOGISTICS = "logistics"


class AccountKind(StrEnum):
    BANK = "bank"
    CASH = "cash"


class MoneyDirection(StrEnum):
    IN = "in"
    OUT = "out"


class MoneyCategory(StrEnum):
    CLIENT_RECEIPT = "client_receipt"
    SALARY = "salary"
    PAYROLL_TAX = "payroll_tax"
    MATERIALS = "materials"
    PURCHASED = "purchased"
    SUBCONTRACT = "subcontract"
    LOGISTICS = "logistics"
    RENT = "rent"
    UTILITIES = "utilities"
    CONSUMABLES = "consumables"
    OTHER_OPERATING = "other_operating"
    EQUIPMENT = "equipment"
    LOAN = "loan"
    OWNER = "owner"
    TRANSFER = "transfer"
    TAX = "tax"


class AllocationMethod(StrEnum):
    RULE = "rule"
    MANUAL = "manual"
    AGENT = "agent"


class InvoiceStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    CANCELLED = "cancelled"


COST_KIND_BY_CATEGORY: dict[MoneyCategory, CostKind] = {
    MoneyCategory.MATERIALS: CostKind.MATERIALS,
    MoneyCategory.PURCHASED: CostKind.PURCHASED,
    MoneyCategory.SUBCONTRACT: CostKind.SUBCONTRACT,
    MoneyCategory.LOGISTICS: CostKind.LOGISTICS,
}

ORDER_CATEGORIES: frozenset[MoneyCategory] = frozenset(
    {MoneyCategory.CLIENT_RECEIPT, *COST_KIND_BY_CATEGORY}
)


class OrderStatus(StrEnum):
    DRAFT = "draft"
    ACTIVE = "active"
    CLOSED = "closed"


class InquiryStatus(StrEnum):
    DRAFT = "draft"
    REVIEW = "review"
    CONFIRMED = "confirmed"


class MetalMode(StrEnum):
    SHOP = "shop"
    CUSTOMER = "customer"


class InquiryOutcome(StrEnum):
    ORDER = "order"
    CLIENT_DECLINED = "client_declined"
    SHOP_DECLINED = "shop_declined"


class OfferStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    SENT = "sent"
    ACCEPTED = "accepted"
    DECLINED = "declined"
    REPLACED = "replaced"


class EntrySource(StrEnum):
    PHONE = "phone"
    TABLET = "tablet"
    MASTER = "master"


class EntryStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"


class TaskStatus(StrEnum):
    DRAFT = "draft"
    ISSUED = "issued"
    STARTED = "started"
    SUBMITTED = "submitted"
    ACCEPTED = "accepted"
    BLOCKED = "blocked"
    RETURNED = "returned"
    CANCELLED = "cancelled"


class CostSource(StrEnum):
    MANUAL = "manual"
    BANK = "bank"
    CUTTING = "cutting"


class UserRole(StrEnum):
    OWNER = "owner"
    STAFF = "staff"
    MASTER = "master"
    TECHNOLOGIST = "technologist"


class TokenKind(StrEnum):
    HUMAN = "human"
    AGENT = "agent"
    WORKER = "worker"
    TABLET = "tablet"
    LAB = "lab"


class FeedbackKind(StrEnum):
    BUG = "bug"
    INCONVENIENCE = "inconvenience"
    IDEA = "idea"


class FeedbackStatus(StrEnum):
    NEW = "new"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class FeedbackApp(StrEnum):
    OFFICE = "office"
    WORKER = "worker"
    MASTER = "master"


class DecisionStatus(StrEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    EXPIRED = "expired"
    FAILED = "failed"


class SectionState(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class MaterialUnit(StrEnum):
    KG = "kg"
    M = "m"


class MaterialSource(StrEnum):
    CLIENT = "client"
    STOCK = "stock"


class MovementKind(StrEnum):
    ISSUE = "issue"
    USE = "use"
    RETURN = "return"


@dataclass(frozen=True)
class OrderSectionPlan:
    section_id: UUID
    norm_hours: Decimal
    planned_rate: Decimal
    planned_quantity: Decimal | None
    planned_start: date | None
    planned_end: date | None
    completed: bool


@dataclass(frozen=True)
class CostLine:
    kind: CostKind
    amount: Decimal


@dataclass(frozen=True)
class Labor:
    wages: Decimal
    charges: Decimal
    overhead: Decimal

    @property
    def total(self) -> Decimal:
        return self.wages + self.charges + self.overhead


@dataclass(frozen=True)
class SectionEconomics:
    section_id: UUID
    state: SectionState
    readiness: Decimal | None
    method: str
    estimate: Labor
    fact: Labor | None
    forecast: Labor


@dataclass(frozen=True)
class OrderEconomics:
    price_net: Decimal
    sections: list[SectionEconomics]
    costs_estimate: dict[CostKind, Decimal]
    costs_fact: dict[CostKind, Decimal] | None
    costs_forecast: dict[CostKind, Decimal]
    estimate_total: Decimal
    fact_total: Decimal | None
    forecast_total: Decimal
    margin_estimate: Decimal
    margin_fact: Decimal | None
    margin_forecast: Decimal
