from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Any, Literal, Self
from uuid import UUID

from pydantic import (
    BaseModel, BeforeValidator, ConfigDict, Field, ModelWrapValidatorHandler, StrictBool, StrictInt, StringConstraints,
    ValidationError, field_validator, model_serializer, model_validator,
)
from pydantic_core import PydanticCustomError

from bulat.domain import (
    AccountKind,
    CostKind,
    EntrySource,
    FeedbackApp,
    FeedbackKind,
    FeedbackStatus,
    InquiryOutcome,
    MaterialSource,
    MaterialUnit,
    MetalMode,
    MoneyCategory,
    MoneyDirection,
    OrderStatus,
    PayScheme,
)
from bulat.errors import InquiryInvalid, RequisitesInvalid
from bulat.intake.flags import Flag
from bulat.quoting.model import OperationMode, inquiry_error
from bulat.services.material_ledger import check_qty


class APIModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class UserInput(APIModel):
    login: str
    display_name: str = Field(min_length=1, max_length=255)
    role: Literal["owner", "staff", "technologist"]
    password: str = Field(repr=False)


class UserPasswordInput(APIModel):
    password: str = Field(repr=False)


class ChangeOwnPasswordInput(APIModel):
    current_password: str = Field(repr=False)
    new_password: str = Field(repr=False)


class ShopInput(APIModel):
    name: str
    timezone: str
    unpaid_breaks: list[tuple[str, str]] = []
    shift_start: str | None = Field(default=None, pattern=r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")


class HolidayInput(APIModel):
    day: date
    name: str


class CoefficientsInput(APIModel):
    # Доли от ФОТ: 0.30 = 30 %. Потолок 5 (500 %) ловит ввод процентов вместо долей (пилот 2026-12-06: 30 → 3000 %).
    valid_from: date
    payroll_charges: Decimal = Field(ge=0, le=5, allow_inf_nan=False)
    overhead: Decimal = Field(ge=0, le=5, allow_inf_nan=False)


def _quote_decimal_input(value: object) -> object:
    if isinstance(value, (str, Decimal)) or type(value) is int:
        return value
    reason = "decimal_as_string_required" if isinstance(value, float) else "decimal_type"
    raise PydanticCustomError(reason, "Use a decimal string or an integer")


QuoteDecimal = Annotated[Decimal, BeforeValidator(_quote_decimal_input, json_schema_input_type=str | int)]


class TonnageTariffInput(APIModel):
    product_type: str = Field(min_length=1, max_length=128)
    class_name: str = Field(min_length=1, max_length=128)
    description: str | None = None
    valid_from: date
    price_per_t: QuoteDecimal = Field(ge=0, max_digits=14, decimal_places=2, allow_inf_nan=False)


class QuoteOperationInput(APIModel):
    name: str = Field(min_length=1, max_length=128)
    mode: OperationMode


class OperationRateInput(APIModel):
    valid_from: date
    hour_price: QuoteDecimal = Field(ge=0, max_digits=12, decimal_places=2, allow_inf_nan=False)
    default_minutes: QuoteDecimal = Field(default=Decimal(0), ge=0, max_digits=8, decimal_places=2, allow_inf_nan=False)


class LoadFactorInput(APIModel):
    load_factor: QuoteDecimal = Field(gt=0, max_digits=6, decimal_places=4, allow_inf_nan=False)


class MetalMarkupInput(APIModel):
    metal_markup: QuoteDecimal | None = None
    km_waste: QuoteDecimal | None = None

    @model_validator(mode="after")
    def require_setting(self) -> Self:
        if self.metal_markup is None and self.km_waste is None:
            raise ValueError("Требуется наценка или доля отхода КМ")
        return self


class InquiryMetalInput(APIModel):
    mode: MetalMode
    variant: Literal["no_splice", "splice"]
    revision: int = Field(ge=1, strict=True)
    manual_amount: QuoteDecimal | None


class InquiryCreateInput(APIModel):
    number: str
    inquiry_date: date
    client_name: str
    title: str
    counterparty_id: UUID | None = None
    legal_entity_id: UUID | None = None
    reply_due: date | None = None
    note: str | None = None

    # Ошибки типов и структуры входят в тот же формат ответа, что и ошибки ядра.
    @model_validator(mode="wrap")
    @classmethod
    def validate_inquiry_fields(cls, value: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(value)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            if not error["loc"] or error["loc"][0] == "inquiry_id":
                raise
            reason = {
                "missing": "required",
                "extra_forbidden": "unknown_field",
                "string_type": "invalid_type",
                "decimal_type": "invalid_type",
                "decimal_as_string_required": "decimal_as_string_required",
            }.get(error["type"], "invalid")
            raise inquiry_error(error["loc"][0], reason) from None


class InquiryUpdate(InquiryCreateInput):
    revision: int = Field(ge=1, strict=True)
    load_factor: QuoteDecimal
    urgency_factor: QuoteDecimal
    # Строки разбирает предметный парсер с номерами позиций и строк.
    positions: object
    other_lines: object


class InquiryConfirmInput(APIModel):
    fingerprint: str


class InquiryReturnInput(APIModel):
    note: str


class InquiryOrderInput(APIModel):
    number: str
    counterparty_id: UUID
    legal_entity_id: UUID
    vat_rate: QuoteDecimal = Field(max_digits=5, decimal_places=4)
    price_net: QuoteDecimal = Field(gt=0, max_digits=14, decimal_places=2)


class InquiryCloseInput(APIModel):
    outcome: InquiryOutcome
    reason: str


class ProjectUploadResult(APIModel):
    file_id: UUID
    intake_id: UUID


class ProjectFileInfo(APIModel):
    id: UUID
    name: str
    size: int
    pages: int


class IntakeSummary(APIModel):
    pages: int
    unread_pages: list[int]
    tables: int
    unknown_tables: int
    rows: int
    flagged_rows: int
    blocking: int
    waiting_model: int
    model_failed: int
    skipped_no_volume: int = 0
    step_unit: str | None = None
    step_extent_mm: float | None = None


class IntakeResultPosition(APIModel):
    position: int
    rows: list[str]
    pages: list[int]


class InquiryIntakeView(APIModel):
    id: UUID
    status: Literal["open", "accepted", "cancelled"]
    revision: int
    file: ProjectFileInfo
    summary: IntakeSummary
    vision: dict[str, str]
    tables: list[dict[str, Any]]
    flags: list[Flag]
    can_accept: bool
    result: list[IntakeResultPosition] | None


class InquiryIntakeAccept(APIModel):
    revision: StrictInt
    inquiry_revision: StrictInt


class InquiryIntakeCancel(APIModel):
    revision: StrictInt


class InquiryIntakeAcceptResult(APIModel):
    parts: int
    elements: int = 0


class IntakeRememberSkipped(APIModel):
    header: str = Field(max_length=128)
    reason: Literal["duplicate", "too_long"]


class IntakeRememberTruncated(APIModel):
    header: Literal["…"]
    reason: Literal["truncated"]
    count: int = Field(gt=0)


class InquiryIntakeEditView(InquiryIntakeView):
    reset_tables: list[str]
    remember_skipped: list[IntakeRememberSkipped | IntakeRememberTruncated]


class IntakeSetFields(APIModel):
    op: Literal["set_fields"]
    row: str
    fields: dict[str, str]


class _IntakeRowOrTable(APIModel):
    row: str | None = None
    table: str | None = None

    @model_validator(mode="after")
    def check_target(self) -> Self:
        if (self.row is None) == (self.table is None):
            raise ValueError("exactly one of row and table is required")
        return self


class IntakeConfirm(_IntakeRowOrTable):
    op: Literal["confirm"]


class IntakeExclude(_IntakeRowOrTable):
    op: Literal["exclude"]
    excluded: StrictBool


class IntakeMapColumns(APIModel):
    op: Literal["map_columns"]
    kind: Literal["spec", "elements"] = "spec"
    table: str
    mapping: dict[str, StrictInt]
    remember: StrictBool


class IntakeSetMark(APIModel):
    op: Literal["set_mark"]
    table: str
    mark: str | None
    mark_count: Annotated[int, Field(strict=True, ge=1, le=100_000)] | None
    no_mark: StrictBool = False

    @model_validator(mode="before")
    @classmethod
    def validate_no_mark(cls, value: object) -> object:
        if isinstance(value, dict) and value.get("no_mark") is True:
            if any(field not in value or value[field] is not None for field in ("mark", "mark_count")):
                raise PydanticCustomError("bad_mark", "Unmarked confirmation requires null mark and mark_count")
        return value


class IntakeFillEmpty(APIModel):
    op: Literal["fill_empty"]
    table: str
    field: Literal["standard", "steel", "profile"]
    value: str


IntakeEditOp = Annotated[
    IntakeSetFields | IntakeConfirm | IntakeExclude | IntakeMapColumns | IntakeSetMark | IntakeFillEmpty,
    Field(discriminator="op"),
]


class InquiryIntakeEdits(APIModel):
    revision: StrictInt
    ops: list[IntakeEditOp] = Field(min_length=1, max_length=200)

    @model_validator(mode="wrap")
    @classmethod
    def validate_operations(cls, value: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(value)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            location = error["loc"]
            if len(location) == 3 and error["type"] == "bad_mark":
                location = (*location, "mark")
            if len(location) >= 4 and location[0] == "ops" and isinstance(location[1], int):
                _, index, operation, field, *_ = location
                reason = {
                    ("map_columns", "mapping"): "bad_mapping",
                    ("set_mark", "mark"): "bad_mark",
                    ("set_mark", "mark_count"): "bad_mark_count",
                    ("set_mark", "no_mark"): "bad_mark",
                }.get((operation, field))
                if reason is not None:
                    raise InquiryInvalid(detail={"op": index + 1, "field": field, "reason": reason}) from None
            raise


class LegalEntityInput(APIModel):
    name: str
    tax_id: str | None = None
    tax_branch_code: str | None = None
    vat_mode: str


class CounterpartyInput(APIModel):
    name: str
    tax_id: str | None = None
    tax_branch_code: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    note: str | None = None


class TaxIdInput(APIModel):
    tax_id: str | None = None
    tax_branch_code: str | None = None


class _RequisitesInput(APIModel):
    @model_validator(mode="wrap")
    @classmethod
    def validate_requisites(cls, value: object, handler: ModelWrapValidatorHandler[Self]) -> Self:
        try:
            return handler(value)
        except ValidationError as exc:
            error = exc.errors(include_input=False, include_context=False, include_url=False)[0]
            field = str(error["loc"][0]) if error["loc"] else ""
            reason = "unknown_field" if error["type"] == "extra_forbidden" else "invalid"
            detail = {"field": field, "reason": reason} if field else {"reason": reason}
            raise RequisitesInvalid(detail=detail) from None


class LegalRequisitesInput(_RequisitesInput):
    address: str | None = None
    bank_name: str | None = None
    bank_account: str | None = None
    bik: str | None = None
    signer_name: str | None = None
    signer_title: str | None = None


class CounterpartyRequisitesInput(_RequisitesInput):
    address: str | None = None
    contact_name: str | None = None
    phone: str | None = None
    note: str | None = None


class SectionInput(APIModel):
    name: str
    position: int
    people: int
    shift_hours: Decimal
    workdays: list[int] = Field(default_factory=lambda: [0, 1, 2, 3, 4])
    auto_approve: bool = False
    planned_rate: Decimal

    @field_validator("workdays")
    @classmethod
    def strict_workdays(cls, value):
        if any(type(item) is not int or not 0 <= item <= 6 for item in value):
            raise ValueError("workdays")
        return value


class PieceRateInput(APIModel):
    valid_from: date
    unit: str
    rate: Decimal


class WorkerInput(APIModel):
    full_name: str
    personnel_no: str
    section_id: UUID


class PayRateInput(APIModel):
    valid_from: date
    scheme: PayScheme
    amount: Decimal = Field(gt=0)


class OrderInput(APIModel):
    number: str
    legal_entity_id: UUID
    counterparty_id: UUID
    title: str
    price_net: Decimal = Field(gt=0)
    vat_rate: Decimal = Field(ge=0, lt=1)
    estimate_date: date | None = None
    mass_t: Decimal | None = Field(default=None, gt=0)


class OrderMetaInput(APIModel):
    ready_by: date | None = None
    responsible_user_id: UUID | None = None
    order_type_id: UUID | None = None


OrderTypeName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]


class OrderTypeInput(APIModel):
    name: OrderTypeName


class OrderTypePatch(APIModel):
    name: OrderTypeName | None = None
    position: Annotated[StrictInt, Field(ge=1)] | None = None
    archived: StrictBool | None = None

    @model_validator(mode="after")
    def require_changes(self) -> Self:
        if not self.model_fields_set or any(getattr(self, field) is None for field in self.model_fields_set):
            raise ValueError("expected non-null order type fields")
        return self


class OrderStatusInput(APIModel):
    status: OrderStatus


class OrderSectionInput(APIModel):
    section_id: UUID
    position: int
    norm_hours: Decimal = Field(gt=0)
    planned_rate: Decimal | None = Field(default=None, gt=0)
    planned_quantity: Decimal | None = Field(default=None, gt=0)
    unit: str | None = None
    planned_start: date | None = None
    planned_end: date | None = None


class PaymentStageInput(APIModel):
    name: str
    share: Decimal = Field(gt=0, le=1)
    due_date: date | None = None


class CostLineInput(APIModel):
    kind: CostKind
    amount: Decimal = Field(gt=0)


class CostInput(APIModel):
    kind: CostKind
    amount: Decimal = Field(gt=0)
    day: date
    note: str | None = None


class CompletedInput(APIModel):
    completed_at: datetime


class TimeEntryInput(APIModel):
    id: UUID
    worker_id: UUID
    order_id: UUID | None
    section_id: UUID
    source: EntrySource
    task_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    work_date: date | None = None
    hours: Decimal | None = None
    quantity: Decimal | None = None


TaskText = Annotated[str, Field(min_length=1, max_length=1000)]
TaskNorm = Annotated[Decimal, Field(gt=0, max_digits=6, decimal_places=2)]
BlockReasonName = Annotated[str, Field(min_length=1, max_length=255)]
# Потолок ввода далеко от границы INTEGER: следующая позиция считается как max + 1.
TaskPosition = Annotated[int, Field(ge=1, le=100_000)]


class TaskInput(APIModel):
    id: UUID
    worker_id: UUID
    section_id: UUID
    order_id: UUID | None = None
    task_date: date
    text: TaskText
    norm_hours: TaskNorm | None = None


class PlanDayItem(APIModel):
    worker_id: UUID
    section_id: UUID
    order_id: UUID | None = None
    text: TaskText
    norm_hours: TaskNorm
    rationale: str = Field(max_length=300)
    text_source: Literal["model", "template"]


class PlanDayPayload(APIModel):
    date: date
    items: list[PlanDayItem] = Field(min_length=1, max_length=200)


class TaskPatch(APIModel):
    worker_id: UUID | None = None
    section_id: UUID | None = None
    order_id: UUID | None = None
    task_date: date | None = None
    text: TaskText | None = None
    norm_hours: TaskNorm | None = None
    position: TaskPosition | None = None

    @model_validator(mode="after")
    def non_nullable_fields(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set - {"order_id", "norm_hours"}):
            raise ValueError("only order_id and norm_hours can be null")
        return self


class TaskIssueInput(APIModel):
    ids: list[UUID] = Field(min_length=1)


class TaskEndInput(APIModel):
    ended_at: datetime | None = None
    entry_id: UUID | None = None


class TaskCarryInput(TaskEndInput):
    id: UUID
    task_date: date


class TaskStartInput(APIModel):
    worker_id: UUID | None = None
    at: datetime


class TaskSubmitInput(APIModel):
    worker_id: UUID | None = None
    entry_id: UUID
    ended_at: datetime
    quantity: Decimal | None = None


class TaskBlockInput(TaskStartInput):
    reason_id: UUID
    note: str | None = Field(default=None, max_length=1000)
    entry_id: UUID | None = None


class TaskReturnInput(APIModel):
    note: TaskText


class BlockReasonInput(APIModel):
    code: str = Field(min_length=1, max_length=64)
    name: BlockReasonName
    requires_note: bool = False


class BlockReasonPatch(APIModel):
    name: BlockReasonName | None = None
    position: TaskPosition | None = None
    active: bool | None = None
    requires_note: bool | None = None

    @model_validator(mode="after")
    def non_nullable_fields(self) -> Self:
        if any(getattr(self, key) is None for key in self.model_fields_set):
            raise ValueError("reason fields cannot be null")
        return self


class ApproveInput(APIModel):
    section_id: UUID
    work_date: date


class RejectInput(APIModel):
    reason: str


class AccountInput(APIModel):
    name: str
    kind: AccountKind
    legal_entity_id: UUID | None = None
    number: str | None = None
    bank_code: str | None = None
    opened_on: date | None = None
    closed_on: date | None = None


class OperationInput(APIModel):
    day: date
    direction: MoneyDirection
    amount: Decimal = Field(gt=0)
    external_id: str | None = None
    vat_amount: Decimal | None = Field(default=None, ge=0)
    counterparty_name: str | None = None
    counterparty_tax_id: str | None = None
    counterparty_account: str | None = None
    purpose: str | None = None


class StatementInput(APIModel):
    period_start: date
    period_end: date
    operations: list[OperationInput]
    source_doc: str | None = None


class AllocationInput(APIModel):
    amount: Decimal = Field(gt=0)
    category: MoneyCategory
    order_id: UUID | None = None
    invoice_id: UUID | None = None


class RuleInput(APIModel):
    name: str
    category: MoneyCategory
    counterparty_tax_id: str | None = None
    purpose_contains: str | None = None
    direction: MoneyDirection | None = None
    order_id: UUID | None = None
    position: int | None = None


class MoveRuleInput(APIModel):
    position: int = Field(ge=1)


class InvoiceInput(APIModel):
    payment_stage_id: UUID | None = None
    amount: Decimal | None = Field(default=None, gt=0)
    issued_on: date | None = None
    due_date: date | None = None
    number: str | None = None


class ReminderInput(APIModel):
    subject: str = Field(min_length=1, max_length=255)
    body: str = Field(min_length=1, max_length=4000)


class StartedOnInput(APIModel):
    started_on: date


# Вход рабочего и учётные данные (W2, W3). Формат ПИН и метки проверяет сервис: ответ — invalid_pin / invalid_label.
class SignInInput(APIModel):
    badge: str = Field(max_length=256)


class PinCheckInput(APIModel):
    personnel_no: str = Field(max_length=256)
    pin: str = Field(max_length=256)


class PinInput(APIModel):
    pin: str = Field(max_length=256)


class TabletInput(APIModel):
    section_id: UUID
    label: str = Field(max_length=256)


def _screen_path(value: Any) -> Any:
    # Экран — путь маршрута без query и якоря: в строке запроса бывают номера и фильтры, им в отзыве не место.
    if isinstance(value, str):
        return value.split("?", 1)[0].split("#", 1)[0].strip()
    return value


def _blank_to_none(value: Any) -> Any:
    if isinstance(value, str) and not value.strip():
        return None
    return value


FeedbackText = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=4000)]
FeedbackScreen = Annotated[str, BeforeValidator(_screen_path), StringConstraints(min_length=1, max_length=255)]
FeedbackNote = Annotated[
    str | None, BeforeValidator(_blank_to_none), StringConstraints(strip_whitespace=True, max_length=2000),
]


class FeedbackInput(APIModel):
    # Автор, роль и версия — с сервера (из токена и сборки), не с клиента: лишние поля — 422 (extra="forbid").
    id: UUID
    kind: FeedbackKind
    text: FeedbackText
    screen: FeedbackScreen
    app: FeedbackApp


class FeedbackStatusInput(APIModel):
    status: FeedbackStatus
    note: FeedbackNote = None


class WorkerTimeEntryInput(APIModel):
    id: UUID
    order_id: UUID
    section_id: UUID
    worker_id: UUID | None = None
    started_at: datetime | None = None
    ended_at: datetime | None = None
    work_date: date | None = None
    quantity: Decimal | None = None


CuttingVariant = Literal["no_splice", "splice"]


class CuttingApplyInput(APIModel):
    variant: CuttingVariant
    fingerprint: str = Field(min_length=1, max_length=128)


class OfferCreateInput(APIModel):
    vat_rate: QuoteDecimal | None = Field(default=None, max_digits=6, decimal_places=4, allow_inf_nan=False)


class OfferSendInput(APIModel):
    note: str | None = None


class OfferAcceptInput(APIModel):
    number: str


class OfferDeclineInput(APIModel):
    reason: str


class OfferUpdateInput(APIModel):
    revision: StrictInt = Field(ge=1)
    price_net: QuoteDecimal | None = Field(default=None, max_digits=14, decimal_places=2, allow_inf_nan=False)
    vat_rate: QuoteDecimal | None = Field(default=None, max_digits=6, decimal_places=4, allow_inf_nan=False)
    valid_until: date | None = None
    lead_time: str | None = Field(default=None, max_length=255)
    payment_terms: list[dict[str, Any]] | None = None
    note: str | None = Field(default=None, max_length=4000)
    counterparty_id: UUID | None = None

    @model_serializer(mode="wrap")
    def _serialize(self, handler, info):
        data = handler(self)
        if info.mode == "json":
            return {key: value for key, value in data.items() if key in self.model_fields_set}
        return data


def _normalize_material_note(value: Any) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ValueError("note must be a string")
    cleaned = value.strip()
    if not cleaned:
        return None
    if len(cleaned) > 4000:
        raise ValueError("note too long")
    return cleaned


MaterialLineName = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
MaterialNote = Annotated[str | None, BeforeValidator(_normalize_material_note)]


class MaterialLineInput(APIModel):
    material_name: MaterialLineName
    unit: MaterialUnit
    source: MaterialSource | None = None
    need: QuoteDecimal
    note: MaterialNote = None

    @field_validator("need")
    @classmethod
    def _check_need(cls, value: Decimal) -> Decimal:
        return check_qty(value, allow_zero=True)


class MaterialLinePatch(APIModel):
    material_name: MaterialLineName | None = None
    unit: MaterialUnit | None = None
    source: MaterialSource | None = None
    need: QuoteDecimal | None = None
    note: MaterialNote = None

    @field_validator("need")
    @classmethod
    def _check_need(cls, value: Decimal | None) -> Decimal | None:
        if value is None:
            return None
        return check_qty(value, allow_zero=True)

    @model_validator(mode="after")
    def _reject_explicit_nulls(self) -> Self:
        for field in ("material_name", "unit", "source", "need"):
            if field in self.model_fields_set and getattr(self, field) is None:
                raise ValueError(f"{field} cannot be null")
        return self


class MaterialMovementInput(APIModel):
    qty: QuoteDecimal
    moved_on: date
    note: MaterialNote = None

    @field_validator("qty")
    @classmethod
    def _check_qty(cls, value: Decimal) -> Decimal:
        return check_qty(value, allow_zero=False)

