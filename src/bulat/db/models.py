from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, Boolean, CheckConstraint, Date, DateTime, ForeignKey, Identity, Index, Integer, LargeBinary, Numeric, SmallInteger, String, Text, Time, UniqueConstraint, func, text
from sqlalchemy.dialects.postgresql import JSONB, UUID as PGUUID
from sqlalchemy.orm import Mapped, mapped_column, relationship, validates
from sqlalchemy.types import Enum as SAEnum

from bulat.domain import (
    AccountKind, AllocationMethod, CostKind, CostSource, DecisionStatus, EntrySource, EntryStatus,
    FeedbackApp, FeedbackKind, FeedbackStatus,
    InquiryOutcome, InquiryStatus, InvoiceStatus, MaterialSource, MaterialUnit, MetalMode, MoneyCategory,
    MoneyDirection, MovementKind, OfferStatus, OrderStatus, PayScheme, TaskStatus, TokenKind, UserRole,
)
from bulat.quoting.model import OperationMode
from .base import Base


__all__ = [
    "ShopSettings",
    "Holiday",
    "CostCoefficients",
    "LegalEntity",
    "Counterparty",
    "TonnageTariff",
    "Operation",
    "OperationRate",
    "Inquiry",
    "InquiryPart",
    "InquiryCuttingPlan",
    "InquiryFile",
    "InquiryIntake",
    "IntakeHeader",
    "IntakeSeq",
    "Section",
    "PieceRate",
    "Worker",
    "PayRate",
    "Order",
    "OrderType",
    "OrderSection",
    "OrderCostLine",
    "OrderPart",
    "OrderCuttingPlan",
    "OrderMaterialLine",
    "OrderMaterialMovement",
    "PaymentStage",
    "TimeEntry",
    "WorkTask",
    "BlockReason",
    "OrderCost",
    "JournalEntry",
    "MoneyAccount",
    "MoneyStatement",
    "MoneyOperation",
    "MoneyAllocation",
    "Invoice",
    "AllocationRule",
    "User",
    "ApiToken",
    "ActionStage",
    "Decision",
    "Outbox",
    "AllocationRun",
    "WorkerCredential",
    "ExternalLink",
    "Offer",
    "Feedback",
    "FeedbackFile",
]


def enum_type(cls: type[Enum]) -> SAEnum:
    return SAEnum(cls, native_enum=False, length=16, values_callable=lambda e: [m.value for m in e])


def uuid_col() -> Mapped[UUID]:
    return mapped_column(PGUUID(as_uuid=True), primary_key=True, default=uuid4, active_history=True)


DEFAULT_SHOP_TIMEZONE = "Europe/Moscow"


class ShopSettings(Base):
    __tablename__ = "shop_settings"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, default=1, autoincrement=False, active_history=True)
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    timezone: Mapped[str] = mapped_column(String(64), default=DEFAULT_SHOP_TIMEZONE, active_history=True)
    country: Mapped[str] = mapped_column(String(2), default="ru", active_history=True)
    currency: Mapped[str] = mapped_column(String(3), default="RUB", active_history=True)
    unpaid_breaks: Mapped[Any] = mapped_column(JSONB, default=list, active_history=True)
    shift_start: Mapped[time | None] = mapped_column(Time, active_history=True)
    started_on: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    decision_ttl_days: Mapped[int] = mapped_column(Integer, server_default="30", active_history=True)
    material_rules: Mapped[Any] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        active_history=True,
    )
    load_factor_default: Mapped[Decimal] = mapped_column(Numeric(6, 4), server_default="1", active_history=True)
    metal_markup: Mapped[Decimal] = mapped_column(Numeric(6, 4), server_default="0", active_history=True)
    km_waste: Mapped[Decimal] = mapped_column(Numeric(5, 4), server_default="0.05", active_history=True)
    __table_args__ = (
        CheckConstraint("id = 1", name="shop_settings_singleton"),
        CheckConstraint("decision_ttl_days BETWEEN 1 AND 365", name="decision_ttl_range"),
        CheckConstraint("load_factor_default > 0 AND load_factor_default <> 'NaN'", name="load_factor_default_positive"),
        CheckConstraint("metal_markup >= 0 AND metal_markup <> 'NaN'", name="metal_markup_nonnegative"),
        CheckConstraint("km_waste >= 0 AND km_waste <= 0.5", name="km_waste_range"),
    )


class Holiday(Base):
    __tablename__ = "holidays"
    day: Mapped[date] = mapped_column(Date, primary_key=True, active_history=True)
    name: Mapped[str] = mapped_column(String(255), active_history=True)


class CostCoefficients(Base):
    __tablename__ = "cost_coefficients"
    id: Mapped[UUID] = uuid_col()
    valid_from: Mapped[date] = mapped_column(Date, unique=True, active_history=True)
    payroll_charges: Mapped[Decimal] = mapped_column(Numeric(6, 4), active_history=True)
    overhead: Mapped[Decimal] = mapped_column(Numeric(6, 4), active_history=True)


class LegalEntity(Base):
    __tablename__ = "legal_entities"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    tax_id: Mapped[str | None] = mapped_column(String(12), nullable=True, active_history=True)
    tax_branch_code: Mapped[str | None] = mapped_column(String(9), nullable=True, active_history=True)
    vat_mode: Mapped[str] = mapped_column(String(32), active_history=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    requisites: Mapped[dict] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        active_history=True,
    )


class Counterparty(Base):
    __tablename__ = "counterparties"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    tax_id: Mapped[str | None] = mapped_column(String(12), nullable=True, active_history=True)
    tax_branch_code: Mapped[str | None] = mapped_column(String(9), nullable=True, active_history=True)
    requisites: Mapped[dict] = mapped_column(
        JSONB,
        default=dict,
        server_default=text("'{}'::jsonb"),
        active_history=True,
    )


class TonnageTariff(Base):
    __tablename__ = "tonnage_tariffs"
    id: Mapped[UUID] = uuid_col()
    product_type: Mapped[str] = mapped_column(String(128), active_history=True)
    class_name: Mapped[str] = mapped_column(String(128), active_history=True)
    description: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    valid_from: Mapped[date] = mapped_column(Date, active_history=True)
    price_per_t: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    __table_args__ = (
        UniqueConstraint("product_type", "class_name", "valid_from"),
        CheckConstraint("price_per_t >= 0 AND price_per_t <> 'NaN'", name="price_per_t_nonnegative"),
    )


class Operation(Base):
    __tablename__ = "operations"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(128), unique=True, active_history=True)
    mode: Mapped[OperationMode] = mapped_column(enum_type(OperationMode), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    __table_args__ = (CheckConstraint("mode IN ('per_load', 'per_piece')", name="mode_known"),)


class OperationRate(Base):
    __tablename__ = "operation_rates"
    id: Mapped[UUID] = uuid_col()
    operation_id: Mapped[UUID] = mapped_column(ForeignKey("operations.id"), active_history=True)
    valid_from: Mapped[date] = mapped_column(Date, active_history=True)
    hour_price: Mapped[Decimal] = mapped_column(Numeric(12, 2), active_history=True)
    default_minutes: Mapped[Decimal] = mapped_column(
        Numeric(8, 2), default=Decimal("0"), server_default="0", active_history=True,
    )
    __table_args__ = (
        UniqueConstraint("operation_id", "valid_from"),
        CheckConstraint("hour_price >= 0 AND hour_price <> 'NaN'", name="hour_price_nonnegative"),
        CheckConstraint("default_minutes >= 0 AND default_minutes <> 'NaN'", name="default_minutes_nonnegative"),
    )


class Inquiry(Base):
    __tablename__ = "inquiries"
    id: Mapped[UUID] = uuid_col()
    number: Mapped[str] = mapped_column(String(32), unique=True, active_history=True)
    inquiry_date: Mapped[date] = mapped_column(Date, active_history=True)
    client_name: Mapped[str] = mapped_column(String(255), active_history=True)
    counterparty_id: Mapped[UUID | None] = mapped_column(ForeignKey("counterparties.id"), nullable=True, active_history=True)
    legal_entity_id: Mapped[UUID | None] = mapped_column(ForeignKey("legal_entities.id"), nullable=True, active_history=True)
    title: Mapped[str] = mapped_column(String(255), active_history=True)
    reply_due: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    status: Mapped[InquiryStatus] = mapped_column(
        enum_type(InquiryStatus), default=InquiryStatus.DRAFT, server_default=InquiryStatus.DRAFT.value, active_history=True,
    )
    load_factor: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), default=Decimal("1"), server_default="1", active_history=True,
    )
    urgency_factor: Mapped[Decimal] = mapped_column(
        Numeric(6, 4), default=Decimal("1"), server_default="1", active_history=True,
    )
    positions: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), active_history=True)
    elements: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), active_history=True)
    other_lines: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default=text("'[]'::jsonb"), active_history=True)
    metal_mode: Mapped[MetalMode] = mapped_column(
        enum_type(MetalMode), server_default=MetalMode.SHOP.value, active_history=True,
    )
    metal_variant: Mapped[str] = mapped_column(String(16), server_default="no_splice", active_history=True)
    revision: Mapped[int] = mapped_column(Integer, server_default="1", active_history=True)
    metal_manual_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), active_history=True)
    last_edited_by: Mapped[str | None] = mapped_column(String(128), active_history=True)
    submitted_by: Mapped[str | None] = mapped_column(String(128), active_history=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    review_note: Mapped[str | None] = mapped_column(Text, active_history=True)
    confirmed_by: Mapped[str | None] = mapped_column(String(128), active_history=True)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    confirmed_fingerprint: Mapped[str | None] = mapped_column(String(64), active_history=True)
    snapshot: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True), active_history=True)
    outcome: Mapped[InquiryOutcome | None] = mapped_column(enum_type(InquiryOutcome), active_history=True)
    outcome_reason: Mapped[str | None] = mapped_column(Text, active_history=True)
    outcome_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), active_history=True)
    __table_args__ = (
        CheckConstraint("status IN ('draft', 'review', 'confirmed')", name="status_known"),
        CheckConstraint("load_factor > 0 AND load_factor <> 'NaN'", name="load_factor_positive"),
        CheckConstraint("urgency_factor > 0 AND urgency_factor <> 'NaN'", name="urgency_factor_positive"),
        CheckConstraint("metal_mode IN ('shop', 'customer')", name="metal_mode_known"),
        CheckConstraint("metal_variant IN ('no_splice', 'splice')", name="metal_variant_known"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint(
            "metal_manual_amount >= 0 AND metal_manual_amount <> 'NaN'", name="metal_manual_amount_nonnegative",
        ),
        CheckConstraint(
            "(confirmed_by IS NULL AND confirmed_at IS NULL AND confirmed_fingerprint IS NULL)"
            " OR (confirmed_by IS NOT NULL AND confirmed_at IS NOT NULL AND confirmed_fingerprint IS NOT NULL)",
            name="confirmed_all_or_none",
        ),
        CheckConstraint(
            "((confirmed_by IS NOT NULL OR outcome IS NOT NULL) = (snapshot IS NOT NULL))"
            " AND (snapshot IS NULL OR snapshot <> 'null'::jsonb)",
            name="snapshot_required_for_confirmation_or_outcome",
        ),
        CheckConstraint("outcome IN ('order', 'client_declined', 'shop_declined')", name="outcome_known"),
        CheckConstraint("(outcome IS NOT DISTINCT FROM 'order') = (order_id IS NOT NULL)", name="outcome_order_link"),
        CheckConstraint("(outcome IS NOT NULL) = (outcome_at IS NOT NULL)", name="outcome_at_present"),
    )

    @validates("snapshot")
    def _snapshot_without_revision(self, _key: str, snapshot: dict[str, Any] | None) -> dict[str, Any] | None:
        if snapshot is None or "inquiry" not in snapshot:
            return snapshot
        # Снимок строится из карточки. Версия нужна для редактирования живой заявки.
        return {
            **snapshot,
            "inquiry": {
                field: value for field, value in snapshot["inquiry"].items()
                if field not in {"revision", "metal_manual_amount"}
            },
        }


class InquiryPart(Base):
    __tablename__ = "inquiry_parts"
    id: Mapped[UUID] = uuid_col()
    inquiry_id: Mapped[UUID] = mapped_column(ForeignKey("inquiries.id", ondelete="CASCADE"), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    profile: Mapped[str] = mapped_column(String(128), active_history=True)
    standard: Mapped[str] = mapped_column(String(128), active_history=True)
    steel: Mapped[str] = mapped_column(String(64), active_history=True)
    length_mm: Mapped[int] = mapped_column(Integer, active_history=True)
    quantity: Mapped[int] = mapped_column(Integer, active_history=True)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(10, 3), active_history=True)
    marks: Mapped[Any] = mapped_column(JSONB, default=list, active_history=True)
    __table_args__ = (
        UniqueConstraint("inquiry_id", "position"),
        CheckConstraint("length_mm > 0", name="length_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("weight_kg >= 0 AND weight_kg <> 'NaN'", name="weight_nonnegative"),
    )


class InquiryCuttingPlan(Base):
    __tablename__ = "inquiry_cutting_plans"
    inquiry_id: Mapped[UUID] = mapped_column(
        ForeignKey("inquiries.id", ondelete="CASCADE"), primary_key=True, active_history=True,
    )
    fingerprint: Mapped[str] = mapped_column(String(64), active_history=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), active_history=True)
    data: Mapped[Any] = mapped_column(JSONB, active_history=True)


class InquiryFile(Base):
    __tablename__ = "inquiry_files"
    id: Mapped[UUID] = uuid_col()
    inquiry_id: Mapped[UUID] = mapped_column(ForeignKey("inquiries.id", ondelete="CASCADE"), active_history=True)
    name: Mapped[str] = mapped_column(String(255), info={"journal": "omit"})
    size: Mapped[int] = mapped_column(Integer)
    pages: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, info={"journal": "omit"})
    uploaded_by: Mapped[str] = mapped_column(String(128))
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class InquiryIntake(Base):
    __tablename__ = "inquiry_intakes"
    id: Mapped[UUID] = uuid_col()
    inquiry_id: Mapped[UUID] = mapped_column(ForeignKey("inquiries.id", ondelete="CASCADE"), active_history=True)
    file_id: Mapped[UUID] = mapped_column(ForeignKey("inquiry_files.id", ondelete="CASCADE"), active_history=True)
    status: Mapped[str] = mapped_column(String(16), default="open", server_default="open", active_history=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", active_history=True)
    data: Mapped[dict[str, Any]] = mapped_column(JSONB, info={"journal": "omit"})
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    closed_by: Mapped[str | None] = mapped_column(String(128), active_history=True)
    __table_args__ = (
        CheckConstraint("status IN ('open', 'accepted', 'cancelled')", name="status_known"),
        Index("uq_inquiry_intakes_open", "inquiry_id", unique=True, postgresql_where=text("status = 'open'")),
    )


class IntakeHeader(Base):
    __tablename__ = "intake_headers"
    header: Mapped[str] = mapped_column(String(128), primary_key=True, active_history=True)
    kind: Mapped[str] = mapped_column(String(8), primary_key=True, server_default="spec")
    field: Mapped[str] = mapped_column(String(16), active_history=True)
    created_by: Mapped[str] = mapped_column(String(128))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (CheckConstraint("kind IN ('spec', 'elements')", name="kind_known"),)


class IntakeSeq(Base):
    __tablename__ = "intake_seq"
    inquiry_id: Mapped[UUID] = mapped_column(ForeignKey("inquiries.id", ondelete="CASCADE"), primary_key=True)
    last: Mapped[int] = mapped_column(Integer)
    __table_args__ = (CheckConstraint('"last" >= 0', name="last_nonnegative"),)


class Section(Base):
    __tablename__ = "sections"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(255), unique=True, active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    people: Mapped[int] = mapped_column(Integer, active_history=True)
    shift_hours: Mapped[Decimal] = mapped_column(Numeric(4, 2), active_history=True)
    workdays_mask: Mapped[int] = mapped_column(Integer, default=31, active_history=True)
    auto_approve: Mapped[bool] = mapped_column(Boolean, default=False, active_history=True)
    planned_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), active_history=True)
    __table_args__ = (CheckConstraint("people >= 0", name="section_people_nonnegative"),)


class PieceRate(Base):
    __tablename__ = "piece_rates"
    id: Mapped[UUID] = uuid_col()
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id"), active_history=True)
    valid_from: Mapped[date] = mapped_column(Date, active_history=True)
    unit: Mapped[str] = mapped_column(String(16), active_history=True)
    rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), active_history=True)
    __table_args__ = (UniqueConstraint("section_id", "valid_from"),)


class Worker(Base):
    __tablename__ = "workers"
    id: Mapped[UUID] = uuid_col()
    full_name: Mapped[str] = mapped_column(String(255), active_history=True)
    personnel_no: Mapped[str] = mapped_column(String(32), unique=True, active_history=True)
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id"), active_history=True)
    archived_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    credential: Mapped["WorkerCredential | None"] = relationship(back_populates="worker", cascade="all, delete-orphan", uselist=False)


class PayRate(Base):
    __tablename__ = "pay_rates"
    id: Mapped[UUID] = uuid_col()
    worker_id: Mapped[UUID] = mapped_column(ForeignKey("workers.id"), active_history=True)
    valid_from: Mapped[date] = mapped_column(Date, active_history=True)
    scheme: Mapped[PayScheme] = mapped_column(enum_type(PayScheme), active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(12, 2), active_history=True)
    __table_args__ = (UniqueConstraint("worker_id", "valid_from"),)


class OrderType(Base):
    __tablename__ = "order_types"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(255), unique=True, active_history=True)
    # Ключ уникальности: strip + casefold, считается в приложении (без collation базы: C.utf8 есть не везде).
    normalized_name: Mapped[str] = mapped_column(String(255), active_history=True, info={"journal": "omit"})
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    archived: Mapped[bool] = mapped_column(Boolean, server_default=text("false"), active_history=True)
    __table_args__ = (
        CheckConstraint("position >= 1", name="position_positive"),
        UniqueConstraint("normalized_name", name="uq_order_types_normalized_name"),
    )

    @validates("name")
    def _sync_normalized_name(self, _key: str, value: str) -> str:
        self.normalized_name = value.strip().casefold()
        return value


class Order(Base):
    __tablename__ = "orders"
    id: Mapped[UUID] = uuid_col()
    number: Mapped[str] = mapped_column(String(32), unique=True, active_history=True)
    legal_entity_id: Mapped[UUID] = mapped_column(ForeignKey("legal_entities.id"), active_history=True)
    counterparty_id: Mapped[UUID] = mapped_column(ForeignKey("counterparties.id"), active_history=True)
    title: Mapped[str] = mapped_column(String(255), active_history=True)
    mass_t: Mapped[Decimal | None] = mapped_column(Numeric(10, 3), nullable=True, active_history=True)
    price_net: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    vat_rate: Mapped[Decimal] = mapped_column(Numeric(5, 4), active_history=True)
    status: Mapped[OrderStatus] = mapped_column(enum_type(OrderStatus), default=OrderStatus.DRAFT, active_history=True)
    estimate_date: Mapped[date] = mapped_column(Date, active_history=True)
    ready_by: Mapped[date | None] = mapped_column(Date, active_history=True)
    responsible_user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), active_history=True)
    order_type_id: Mapped[UUID | None] = mapped_column(ForeignKey("order_types.id"), active_history=True)
    __table_args__ = (
        CheckConstraint("price_net >= 0", name="price_nonnegative"),
        CheckConstraint("vat_rate BETWEEN 0 AND 1", name="vat_rate_range"),
    )


class OrderSection(Base):
    __tablename__ = "order_sections"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), active_history=True)
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id"), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    norm_hours: Mapped[Decimal] = mapped_column(Numeric(10, 2), active_history=True)
    planned_rate: Mapped[Decimal] = mapped_column(Numeric(12, 2), active_history=True)
    planned_quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True, active_history=True)
    unit: Mapped[str | None] = mapped_column(String(16), nullable=True, active_history=True)
    planned_start: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    planned_end: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    __table_args__ = (UniqueConstraint("order_id", "section_id"),)


class OrderCostLine(Base):
    __tablename__ = "order_cost_lines"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), active_history=True)
    kind: Mapped[CostKind] = mapped_column(enum_type(CostKind), active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    source: Mapped[CostSource] = mapped_column(
        enum_type(CostSource),
        default=CostSource.MANUAL,
        server_default="manual",
        active_history=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("source IN ('manual', 'cutting')", name="source_known"),
        Index("uq_order_cost_lines_cutting", "order_id", unique=True, postgresql_where=text("source = 'cutting'")),
    )


class PaymentStage(Base):
    __tablename__ = "payment_stages"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    share: Mapped[Decimal] = mapped_column(Numeric(5, 4), active_history=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)


class BlockReason(Base):
    __tablename__ = "block_reasons"
    id: Mapped[UUID] = uuid_col()
    code: Mapped[str] = mapped_column(String(64), unique=True, active_history=True)
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, active_history=True)
    requires_note: Mapped[bool] = mapped_column(Boolean, default=False, active_history=True)


class WorkTask(Base):
    __tablename__ = "work_tasks"
    id: Mapped[UUID] = uuid_col()
    worker_id: Mapped[UUID] = mapped_column(ForeignKey("workers.id"), active_history=True)
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id"), active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), active_history=True)
    task_date: Mapped[date] = mapped_column(Date, active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    text: Mapped[str] = mapped_column(String(1000), active_history=True)
    norm_hours: Mapped[Decimal | None] = mapped_column(Numeric(6, 2), active_history=True)
    status: Mapped[TaskStatus] = mapped_column(enum_type(TaskStatus), active_history=True)
    issued_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), active_history=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    accepted_by: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), active_history=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    blocked_reason_id: Mapped[UUID | None] = mapped_column(ForeignKey("block_reasons.id"), active_history=True)
    blocked_note: Mapped[str | None] = mapped_column(String(1000), active_history=True)
    blocked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), active_history=True)
    return_note: Mapped[str | None] = mapped_column(String(1000), active_history=True)
    carried_from: Mapped[UUID | None] = mapped_column(ForeignKey("work_tasks.id"), active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        CheckConstraint("char_length(text) >= 1", name="text_nonempty"),
        CheckConstraint("norm_hours > 0", name="norm_hours_positive"),
        CheckConstraint(
            "status IN ('draft', 'issued', 'started', 'submitted', 'accepted', 'blocked', 'returned', 'cancelled')",
            name="status_known",
        ),
    )


class TimeEntry(Base):
    __tablename__ = "time_entries"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, active_history=True)
    worker_id: Mapped[UUID] = mapped_column(ForeignKey("workers.id"), active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), active_history=True)
    task_id: Mapped[UUID | None] = mapped_column(ForeignKey("work_tasks.id"), active_history=True)
    section_id: Mapped[UUID] = mapped_column(ForeignKey("sections.id"), active_history=True)
    work_date: Mapped[date] = mapped_column(Date, active_history=True)
    hours: Mapped[Decimal] = mapped_column(Numeric(6, 2), default=Decimal("0"), active_history=True)
    quantity: Mapped[Decimal | None] = mapped_column(Numeric(12, 3), nullable=True, active_history=True)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    ended_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    source: Mapped[EntrySource] = mapped_column(enum_type(EntrySource), active_history=True)
    status: Mapped[EntryStatus] = mapped_column(enum_type(EntryStatus), active_history=True)
    approved_by: Mapped[UUID | None] = mapped_column(ForeignKey("workers.id"), nullable=True, active_history=True)
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        CheckConstraint("order_id IS NOT NULL OR task_id IS NOT NULL", name="order_or_task"),
        CheckConstraint("hours > 0 OR quantity > 0", name="time_entry_positive_work"),
        CheckConstraint("(started_at IS NULL) = (ended_at IS NULL)", name="time_entry_start_end_pair"),
    )


class OrderCost(Base):
    __tablename__ = "order_costs"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), active_history=True)
    kind: Mapped[CostKind] = mapped_column(enum_type(CostKind), active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    day: Mapped[date] = mapped_column(Date, active_history=True)
    source: Mapped[CostSource] = mapped_column(enum_type(CostSource), default=CostSource.MANUAL, active_history=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    allocation_id: Mapped[UUID | None] = mapped_column(ForeignKey("money_allocations.id"), nullable=True, active_history=True)
    __table_args__ = (
        UniqueConstraint("allocation_id"),
        CheckConstraint("(source = 'bank') = (allocation_id IS NOT NULL)", name="bank_has_allocation"),
        CheckConstraint("source = 'bank' OR amount > 0", name="manual_positive"),
    )


class MoneyAccount(Base):
    __tablename__ = "money_accounts"
    id: Mapped[UUID] = uuid_col()
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    kind: Mapped[AccountKind] = mapped_column(enum_type(AccountKind), active_history=True)
    legal_entity_id: Mapped[UUID | None] = mapped_column(ForeignKey("legal_entities.id"), nullable=True, active_history=True)
    number: Mapped[str | None] = mapped_column(String(34), nullable=True, unique=True, active_history=True)
    bank_code: Mapped[str | None] = mapped_column(String(16), nullable=True, active_history=True)
    opened_on: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    closed_on: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("kind <> 'bank' OR (legal_entity_id IS NOT NULL AND number IS NOT NULL)", name="bank_requires_entity_and_number"),
        CheckConstraint("closed_on IS NULL OR opened_on IS NULL OR closed_on >= opened_on", name="account_dates"),
    )


class MoneyStatement(Base):
    __tablename__ = "money_statements"
    id: Mapped[UUID] = uuid_col()
    account_id: Mapped[UUID] = mapped_column(ForeignKey("money_accounts.id"), active_history=True)
    period_start: Mapped[date] = mapped_column(Date, active_history=True)
    period_end: Mapped[date] = mapped_column(Date, active_history=True)
    source_doc: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (CheckConstraint("period_end >= period_start", name="statement_period"),)


class MoneyOperation(Base):
    __tablename__ = "money_operations"
    id: Mapped[UUID] = uuid_col()
    account_id: Mapped[UUID] = mapped_column(ForeignKey("money_accounts.id"), active_history=True)
    statement_id: Mapped[UUID] = mapped_column(ForeignKey("money_statements.id"), active_history=True)
    line_no: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"), active_history=True)
    external_id: Mapped[str | None] = mapped_column(String(128), nullable=True, active_history=True)
    day: Mapped[date] = mapped_column(Date, active_history=True)
    direction: Mapped[MoneyDirection] = mapped_column(enum_type(MoneyDirection), active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    vat_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, active_history=True)
    counterparty_name: Mapped[str | None] = mapped_column(String(255), nullable=True, active_history=True)
    counterparty_tax_id: Mapped[str | None] = mapped_column(String(12), nullable=True, active_history=True)
    counterparty_account: Mapped[str | None] = mapped_column(String(34), nullable=True, active_history=True)
    purpose: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        UniqueConstraint("account_id", "external_id"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("vat_amount IS NULL OR (vat_amount >= 0 AND vat_amount <= amount)", name="vat_within_amount"),
    )


class MoneyAllocation(Base):
    __tablename__ = "money_allocations"
    id: Mapped[UUID] = uuid_col()
    operation_id: Mapped[UUID] = mapped_column(ForeignKey("money_operations.id"), active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    category: Mapped[MoneyCategory] = mapped_column(enum_type(MoneyCategory), active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), nullable=True, active_history=True)
    invoice_id: Mapped[UUID | None] = mapped_column(ForeignKey("invoices.id"), nullable=True, active_history=True)
    method: Mapped[AllocationMethod] = mapped_column(enum_type(AllocationMethod), active_history=True)
    rule: Mapped[str | None] = mapped_column(String(64), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("invoice_id IS NULL OR (order_id IS NOT NULL AND category = 'client_receipt')", name="invoice_requires_receipt"),
        CheckConstraint("order_id IS NULL OR category IN ('client_receipt','materials','purchased','subcontract','logistics')", name="order_category"),
        CheckConstraint("(method = 'rule') = (rule IS NOT NULL)", name="rule_with_rule_method"),
    )


class Invoice(Base):
    __tablename__ = "invoices"
    id: Mapped[UUID] = uuid_col()
    legal_entity_id: Mapped[UUID] = mapped_column(ForeignKey("legal_entities.id"), active_history=True)
    counterparty_id: Mapped[UUID] = mapped_column(ForeignKey("counterparties.id"), active_history=True)
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id"), active_history=True)
    payment_stage_id: Mapped[UUID | None] = mapped_column(ForeignKey("payment_stages.id"), nullable=True, active_history=True)
    number: Mapped[str] = mapped_column(String(32), active_history=True)
    issued_on: Mapped[date] = mapped_column(Date, active_history=True)
    due_date: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    vat_amount: Mapped[Decimal] = mapped_column(Numeric(14, 2), active_history=True)
    status: Mapped[InvoiceStatus] = mapped_column(enum_type(InvoiceStatus), default=InvoiceStatus.DRAFT, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        UniqueConstraint("legal_entity_id", "number"),
        CheckConstraint("amount > 0", name="amount_positive"),
        CheckConstraint("vat_amount >= 0 AND vat_amount <= amount", name="vat_within_amount"),
        Index("uq_invoices_active_stage", "payment_stage_id", unique=True, postgresql_where=text("payment_stage_id IS NOT NULL AND status <> 'cancelled'")),
    )


class AllocationRule(Base):
    __tablename__ = "allocation_rules"
    id: Mapped[UUID] = uuid_col()
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    name: Mapped[str] = mapped_column(String(255), active_history=True)
    direction: Mapped[MoneyDirection | None] = mapped_column(enum_type(MoneyDirection), nullable=True, active_history=True)
    counterparty_tax_id: Mapped[str | None] = mapped_column(String(12), nullable=True, active_history=True)
    purpose_contains: Mapped[str | None] = mapped_column(String(255), nullable=True, active_history=True)
    category: Mapped[MoneyCategory] = mapped_column(enum_type(MoneyCategory), active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), nullable=True, active_history=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, active_history=True)
    __table_args__ = (
        CheckConstraint("counterparty_tax_id IS NOT NULL OR purpose_contains IS NOT NULL", name="rule_has_condition"),
        CheckConstraint("order_id IS NULL OR category IN ('client_receipt','materials','purchased','subcontract','logistics')", name="order_category"),
        Index("uq_allocation_rules_active_position", "position", unique=True, postgresql_where=text("active")),
    )


class User(Base):
    __tablename__ = "users"
    id: Mapped[UUID] = uuid_col()
    login: Mapped[str] = mapped_column(String(64), unique=True, active_history=True)
    display_name: Mapped[str] = mapped_column(String(255), active_history=True)
    role: Mapped[UserRole] = mapped_column(enum_type(UserRole), active_history=True)
    section_id: Mapped[UUID | None] = mapped_column(ForeignKey("sections.id"), nullable=True, active_history=True)
    worker_id: Mapped[UUID | None] = mapped_column(ForeignKey("workers.id"), nullable=True, unique=True, active_history=True)
    password_hash: Mapped[str | None] = mapped_column(Text, nullable=True, info={"journal": "redact"}, active_history=True)
    active: Mapped[bool] = mapped_column(Boolean, default=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    # Замок входа (план 7, D3): пять неверных паролей подряд закрывают вход на PIN_LOCK.
    login_failures: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"), active_history=True)
    login_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("login ~ '^[a-z0-9][a-z0-9._-]{1,63}$'", name="login_format"),
        CheckConstraint("(role = 'master') = (section_id IS NOT NULL)", name="master_section"),
    )


class ApiToken(Base):
    __tablename__ = "api_tokens"
    id: Mapped[UUID] = uuid_col()
    token_hash: Mapped[str] = mapped_column(String(64), unique=True, info={"journal": "redact"}, active_history=True)
    kind: Mapped[TokenKind] = mapped_column(enum_type(TokenKind), active_history=True)
    user_id: Mapped[UUID | None] = mapped_column(ForeignKey("users.id"), nullable=True, active_history=True)
    agent_name: Mapped[str | None] = mapped_column(String(32), nullable=True, active_history=True)
    worker_id: Mapped[UUID | None] = mapped_column(ForeignKey("workers.id"), nullable=True, active_history=True)
    section_id: Mapped[UUID | None] = mapped_column(ForeignKey("sections.id"), nullable=True, active_history=True)
    label: Mapped[str | None] = mapped_column(String(64), nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint(
            "(kind = 'human' AND user_id IS NOT NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL)"
            " OR (kind = 'agent' AND user_id IS NULL AND agent_name IS NOT NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL)"
            " OR (kind = 'worker' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NOT NULL AND section_id IS NULL AND label IS NULL)"
            " OR (kind = 'tablet' AND user_id IS NULL AND agent_name IS NULL AND worker_id IS NULL AND section_id IS NOT NULL AND label IS NOT NULL)"
            # Токен лаборатории (план 42): только имя, без срока — отзывается командой `bulat lab revoke`.
            " OR (kind = 'lab' AND user_id IS NULL AND agent_name IS NOT NULL AND worker_id IS NULL AND section_id IS NULL AND label IS NULL AND expires_at IS NULL)",
            name="owner",
        ),
        CheckConstraint("kind IN ('agent', 'lab') OR expires_at IS NOT NULL", name="expires"),
        CheckConstraint("agent_name IS NULL OR agent_name ~ '^[a-z][a-z0-9-]{1,31}$'", name="agent_name_format"),
        CheckConstraint("label IS NULL OR length(label) BETWEEN 1 AND 64", name="label_length"),
    )


class ActionStage(Base):
    __tablename__ = "action_stages"
    action: Mapped[str] = mapped_column(String(64), primary_key=True, active_history=True)
    stage: Mapped[int] = mapped_column(SmallInteger, active_history=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (CheckConstraint("stage BETWEEN 0 AND 2", name="stage_range"),)


class Decision(Base):
    __tablename__ = "decisions"
    id: Mapped[UUID] = uuid_col()
    action: Mapped[str] = mapped_column(String(64), active_history=True)
    payload: Mapped[Any] = mapped_column(JSONB, active_history=True)
    status: Mapped[DecisionStatus] = mapped_column(enum_type(DecisionStatus), default=DecisionStatus.PENDING, active_history=True)
    proposed_by: Mapped[str] = mapped_column(String(255), active_history=True)
    reason: Mapped[str] = mapped_column(Text, active_history=True)
    source_doc: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), active_history=True)
    decided_by: Mapped[str | None] = mapped_column(String(255), nullable=True, active_history=True)
    decided_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    result: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True, active_history=True)
    error: Mapped[str | None] = mapped_column(String(64), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("(status = 'pending') = (decided_at IS NULL)", name="decided"),
        CheckConstraint("(status = 'failed') = (error IS NOT NULL)", name="failed_error"),
        Index("ix_decisions_status_created_at", "status", "created_at"),
    )


class Outbox(Base):
    # Очередь исходящих (D13): строка — поставленное сообщение; доставки нет, канал будет отдельным планом.
    __tablename__ = "outbox"
    id: Mapped[UUID] = uuid_col()
    kind: Mapped[str] = mapped_column(String(32), active_history=True)
    invoice_id: Mapped[UUID | None] = mapped_column(ForeignKey("invoices.id"), nullable=True, active_history=True)
    recipient: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    subject: Mapped[str] = mapped_column(String(255), active_history=True)
    body: Mapped[str] = mapped_column(Text, active_history=True)
    status: Mapped[str] = mapped_column(String(16), default="queued", server_default="queued", active_history=True)
    created_by: Mapped[str] = mapped_column(String(255), active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        CheckConstraint("kind IN ('payment_reminder')", name="kind_known"),
        CheckConstraint("length(body) <= 4000", name="body_length"),
        CheckConstraint("status IN ('queued')", name="status_known"),
        Index("ix_outbox_invoice_id", "invoice_id"),
    )


class AllocationRun(Base):
    __tablename__ = "allocation_runs"
    id: Mapped[UUID] = uuid_col()
    initiated_by: Mapped[str] = mapped_column(String(255), active_history=True)
    started_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    report: Mapped[Any] = mapped_column(JSONB, active_history=True)


class JournalEntry(Base):
    __tablename__ = "journal"
    id: Mapped[int] = mapped_column(BigInteger, Identity(), primary_key=True, active_history=True)
    at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    actor: Mapped[str] = mapped_column(String(255), active_history=True)
    action: Mapped[str] = mapped_column(String(255), active_history=True)
    entity: Mapped[str] = mapped_column(String(255), active_history=True)
    entity_id: Mapped[str] = mapped_column(String(255), active_history=True)
    before: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True, active_history=True)
    after: Mapped[Any] = mapped_column(JSONB(none_as_null=True), nullable=True, active_history=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    source_doc: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)

class WorkerCredential(Base):
    __tablename__ = "worker_credentials"
    worker_id: Mapped[UUID] = mapped_column(ForeignKey("workers.id"), primary_key=True)
    badge_hash: Mapped[str | None] = mapped_column(String(64), unique=True, nullable=True, info={"journal": "redact"})
    badge_issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pin_hash: Mapped[str | None] = mapped_column(String(255), nullable=True, info={"journal": "redact"})
    pin_set_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    pin_failures: Mapped[int] = mapped_column(SmallInteger, default=0, server_default=text("0"))
    pin_locked_until: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    worker: Mapped["Worker"] = relationship(back_populates="credential")

    __table_args__ = (
        CheckConstraint("(badge_hash IS NULL) = (badge_issued_at IS NULL)", name="badge_pair"),
        CheckConstraint("(pin_hash IS NULL) = (pin_set_at IS NULL)", name="pin_pair"),
        CheckConstraint("pin_failures >= 0", name="pin_failures_nonneg"),
    )


class ExternalLink(Base):
    __tablename__ = "external_links"
    id: Mapped[UUID] = uuid_col()
    system: Mapped[str] = mapped_column(String(32), default="elba", server_default="elba", active_history=True)
    kind: Mapped[str] = mapped_column(String(32), active_history=True)
    local_id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), active_history=True)
    external_id: Mapped[str] = mapped_column(String(128), active_history=True)
    organization_id: Mapped[str] = mapped_column(String(128), active_history=True)
    number: Mapped[str | None] = mapped_column(String(64), nullable=True, active_history=True)
    status: Mapped[str | None] = mapped_column(String(32), nullable=True, active_history=True)
    paid: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, active_history=True)
    data: Mapped[Any] = mapped_column(JSONB, default=dict, active_history=True)
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)

    __table_args__ = (
        UniqueConstraint("system", "kind", "local_id", "organization_id"),
        CheckConstraint("system IN ('elba', 'shop-crm')", name="system_known"),
        CheckConstraint(
            "kind IN ('organization', 'contractor', 'bill', 'act', 'upd', 'customer', 'deal', 'material_line')",
            name="kind_known",
        ),
        Index(
            "uq_external_links_shop_crm_external", "kind", "external_id", "organization_id",
            unique=True, postgresql_where=text("system = 'shop-crm'"),
        ),
    )


class OrderPart(Base):
    __tablename__ = "order_parts"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    profile: Mapped[str] = mapped_column(String(128), active_history=True)
    standard: Mapped[str] = mapped_column(String(128), active_history=True)
    steel: Mapped[str] = mapped_column(String(64), active_history=True)
    length_mm: Mapped[int] = mapped_column(Integer, active_history=True)
    quantity: Mapped[int] = mapped_column(Integer, active_history=True)
    weight_kg: Mapped[Decimal] = mapped_column(Numeric(10, 3), active_history=True)
    marks: Mapped[Any] = mapped_column(JSONB, default=list, active_history=True)
    __table_args__ = (
        UniqueConstraint("order_id", "position"),
        CheckConstraint("length_mm > 0", name="length_positive"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("weight_kg >= 0", name="weight_nonnegative"),
    )


class OrderCuttingPlan(Base):
    __tablename__ = "order_cutting_plans"
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), primary_key=True, active_history=True)
    fingerprint: Mapped[str] = mapped_column(String(64), active_history=True)
    computed_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), active_history=True)
    data: Mapped[Any] = mapped_column(JSONB, active_history=True)
    applied_variant: Mapped[str | None] = mapped_column(String(16), nullable=True, active_history=True)
    applied_fingerprint: Mapped[str | None] = mapped_column(String(64), nullable=True, active_history=True)
    applied_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    applied_amount: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint(
            "(applied_variant IS NULL AND applied_fingerprint IS NULL AND applied_at IS NULL AND applied_amount IS NULL)"
            " OR (applied_variant IS NOT NULL AND applied_fingerprint IS NOT NULL AND applied_at IS NOT NULL AND applied_amount IS NOT NULL)",
            name="applied_all_or_none",
        ),
        CheckConstraint(
            "applied_variant IS NULL OR applied_variant IN ('no_splice', 'splice')",
            name="applied_variant_known",
        ),
    )


class Offer(Base):
    __tablename__ = "offers"
    id: Mapped[UUID] = uuid_col()
    inquiry_id: Mapped[UUID] = mapped_column(ForeignKey("inquiries.id"), active_history=True)
    legal_entity_id: Mapped[UUID] = mapped_column(ForeignKey("legal_entities.id"), active_history=True)
    counterparty_id: Mapped[UUID | None] = mapped_column(ForeignKey("counterparties.id"), nullable=True, active_history=True)
    number: Mapped[str] = mapped_column(String(32), active_history=True)
    version: Mapped[int] = mapped_column(Integer, active_history=True)
    status: Mapped[OfferStatus] = mapped_column(
        enum_type(OfferStatus), default=OfferStatus.DRAFT, server_default=OfferStatus.DRAFT.value, active_history=True,
    )
    snapshot: Mapped[dict[str, Any]] = mapped_column(JSONB, active_history=True)
    fingerprint: Mapped[str] = mapped_column(String(64), active_history=True)
    price_net: Mapped[Decimal | None] = mapped_column(Numeric(14, 2), nullable=True, active_history=True)
    vat_rate: Mapped[Decimal | None] = mapped_column(Numeric(6, 4), nullable=True, active_history=True)
    valid_until: Mapped[date | None] = mapped_column(Date, nullable=True, active_history=True)
    lead_time: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    payment_terms: Mapped[list[dict[str, Any]]] = mapped_column(
        JSONB, default=list, server_default=text("'[]'::jsonb"), active_history=True,
    )
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    created_by: Mapped[str] = mapped_column(String(128), active_history=True)
    issued_by: Mapped[str | None] = mapped_column(String(128), nullable=True, active_history=True)
    issued_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    sent_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    sent_by: Mapped[str | None] = mapped_column(String(128), nullable=True, active_history=True)
    sent_note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    accepted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    accepted_by: Mapped[str | None] = mapped_column(String(128), nullable=True, active_history=True)
    declined_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    declined_by: Mapped[str | None] = mapped_column(String(128), nullable=True, active_history=True)
    decline_reason: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    order_id: Mapped[UUID | None] = mapped_column(ForeignKey("orders.id"), nullable=True, active_history=True)
    revision: Mapped[int] = mapped_column(Integer, default=1, server_default="1", active_history=True)
    __table_args__ = (
        UniqueConstraint("legal_entity_id", "number", "version"),
        UniqueConstraint("inquiry_id", "version"),
        UniqueConstraint("order_id", name="uq_offers_order"),
        Index("uq_offers_draft", "inquiry_id", unique=True, postgresql_where=text("status = 'draft'")),
        CheckConstraint("version >= 1", name="version_positive"),
        CheckConstraint("revision >= 1", name="revision_positive"),
        CheckConstraint(
            "status IN ('draft', 'issued', 'sent', 'accepted', 'declined', 'replaced')",
            name="status_known",
        ),
        CheckConstraint("price_net IS NULL OR (price_net >= 0 AND price_net <> 'NaN')", name="price_nonnegative"),
        CheckConstraint(
            "vat_rate IS NULL OR (vat_rate >= 0 AND vat_rate <= 1 AND vat_rate <> 'NaN')",
            name="vat_rate_range",
        ),
        CheckConstraint(
            "status = 'draft' OR (issued_by IS NOT NULL AND issued_at IS NOT NULL"
            " AND price_net IS NOT NULL AND vat_rate IS NOT NULL)",
            name="issued_fields_present",
        ),
        CheckConstraint(
            "status <> 'accepted' OR (accepted_at IS NOT NULL AND accepted_by IS NOT NULL AND order_id IS NOT NULL)",
            name="accepted_fields_present",
        ),
        CheckConstraint(
            "status <> 'declined' OR (declined_at IS NOT NULL AND declined_by IS NOT NULL"
            " AND decline_reason IS NOT NULL AND btrim(decline_reason) <> '')",
            name="declined_fields_present",
        ),
    )


class Feedback(Base):
    # Отзыв с экрана кабины или приложения рабочего (план 42): id приходит с клиента — повтор из очереди не дубль.
    __tablename__ = "feedback"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    kind: Mapped[FeedbackKind] = mapped_column(enum_type(FeedbackKind), active_history=True)
    text: Mapped[str] = mapped_column(Text, active_history=True)
    screen: Mapped[str] = mapped_column(String(255), active_history=True)
    app: Mapped[FeedbackApp] = mapped_column(enum_type(FeedbackApp), active_history=True)
    author_kind: Mapped[str] = mapped_column(String(16), active_history=True)
    author: Mapped[str] = mapped_column(String(255), active_history=True)
    role: Mapped[str | None] = mapped_column(String(16), nullable=True, active_history=True)
    version: Mapped[str] = mapped_column(String(64), active_history=True)
    status: Mapped[FeedbackStatus] = mapped_column(
        enum_type(FeedbackStatus), default=FeedbackStatus.NEW, server_default="new", active_history=True,
    )
    status_note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    lab_pulled_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True, active_history=True)
    __table_args__ = (
        CheckConstraint("kind IN ('bug', 'inconvenience', 'idea')", name="kind_known"),
        CheckConstraint("app IN ('office', 'worker', 'master')", name="app_known"),
        CheckConstraint("status IN ('new', 'in_progress', 'done')", name="status_known"),
        CheckConstraint("author_kind IN ('human', 'worker', 'tablet')", name="author_kind_known"),
        CheckConstraint("char_length(btrim(text)) BETWEEN 1 AND 4000", name="text_length"),
        CheckConstraint("status_note IS NULL OR char_length(status_note) <= 2000", name="status_note_length"),
        Index("ix_feedback_status_created_at", "status", "created_at"),
        Index("ix_feedback_created_at_id", "created_at", "id"),
    )


class FeedbackFile(Base):
    # Вложение к отзыву (план 44): id приходит с клиента — повтор из очереди не дубль. Имя и байты в журнал не идут.
    __tablename__ = "feedback_files"
    id: Mapped[UUID] = mapped_column(PGUUID(as_uuid=True), primary_key=True, active_history=True)
    feedback_id: Mapped[UUID] = mapped_column(ForeignKey("feedback.id", ondelete="CASCADE"), active_history=True)
    name: Mapped[str] = mapped_column(String(255), info={"journal": "omit"})
    mime: Mapped[str] = mapped_column(String(32))
    size: Mapped[int] = mapped_column(Integer)
    sha256: Mapped[str] = mapped_column(String(64))
    content: Mapped[bytes] = mapped_column(LargeBinary, deferred=True, info={"journal": "omit"})
    uploaded_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    __table_args__ = (
        CheckConstraint(
            "mime IN ('image/png', 'image/jpeg', 'image/webp', 'application/pdf')", name="mime_known",
        ),
        Index("ix_feedback_files_feedback_id_uploaded_at", "feedback_id", "uploaded_at"),
    )


class OrderMaterialLine(Base):
    __tablename__ = "order_material_lines"
    id: Mapped[UUID] = uuid_col()
    order_id: Mapped[UUID] = mapped_column(ForeignKey("orders.id", ondelete="CASCADE"), active_history=True)
    position: Mapped[int] = mapped_column(Integer, active_history=True)
    material_name: Mapped[str] = mapped_column(String(255), active_history=True)
    unit: Mapped[MaterialUnit] = mapped_column(enum_type(MaterialUnit), active_history=True)
    source: Mapped[MaterialSource] = mapped_column(enum_type(MaterialSource), active_history=True)
    need: Mapped[Decimal] = mapped_column(Numeric(14, 3), active_history=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    __table_args__ = (
        UniqueConstraint("order_id", "position"),
        CheckConstraint("need >= 0", name="need_nonnegative"),
        CheckConstraint("unit IN ('kg', 'm')", name="unit_known"),
        CheckConstraint("source IN ('client', 'stock')", name="source_known"),
    )


class OrderMaterialMovement(Base):
    __tablename__ = "order_material_movements"
    id: Mapped[UUID] = uuid_col()
    line_id: Mapped[UUID] = mapped_column(ForeignKey("order_material_lines.id"), active_history=True)
    kind: Mapped[MovementKind] = mapped_column(enum_type(MovementKind), active_history=True)
    qty: Mapped[Decimal] = mapped_column(Numeric(14, 3), active_history=True)
    moved_on: Mapped[date] = mapped_column(Date, active_history=True)
    note: Mapped[str | None] = mapped_column(Text, nullable=True, active_history=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now(), active_history=True)
    __table_args__ = (
        CheckConstraint("qty > 0", name="qty_positive"),
        CheckConstraint("kind IN ('issue', 'use', 'return')", name="kind_known"),
        Index("ix_order_material_movements_line_id_moved_on_created_at", "line_id", "moved_on", "created_at"),
    )
