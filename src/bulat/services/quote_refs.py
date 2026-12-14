from collections import defaultdict
from datetime import date
from decimal import Context, Decimal, InvalidOperation
from uuid import UUID

from psycopg.errors import UniqueViolation
from sqlalchemy import and_, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.costing import effective
from bulat.db.models import Operation, OperationRate, ShopSettings, TonnageTariff
from bulat.errors import BulatError, DuplicateReference, NotFound
from bulat.journal import Actor, acting
from bulat.quoting.calc import OperationRef, References
from bulat.quoting.model import OperationMode
from bulat.services.settings import get_shop


def _reference_name(value: str) -> str:
    value = value.strip()
    if not value or len(value) > 128:
        raise BulatError(code="invalid_request")
    return value


def _reference_decimal(
    value: Decimal, *, quantum: Decimal, maximum: Decimal, positive: bool = False,
) -> Decimal:
    if not value.is_finite() or value < 0 or (positive and value.is_zero()):
        raise BulatError(code="invalid_request")
    # The widest reference column is Numeric(14, 2). Use its precision independently of the caller's context.
    try:
        stored = value.quantize(quantum, context=Context(prec=14, traps=[InvalidOperation]))
    except InvalidOperation:
        raise BulatError(code="invalid_request") from None
    if stored != value or stored > maximum:
        raise BulatError(code="invalid_request")
    return stored.copy_abs()


def _check_duplicate(error: IntegrityError, constraint: str) -> None:
    if isinstance(error.orig, UniqueViolation) and error.orig.diag.constraint_name == constraint:
        raise DuplicateReference() from None


def add_tariff(
    s: Session, actor: Actor, *, product_type: str, class_name: str, description: str | None,
    valid_from: date, price_per_t: Decimal,
) -> TonnageTariff:
    price_per_t = _reference_decimal(price_per_t, quantum=Decimal("0.01"), maximum=Decimal("999999999999.99"))
    tariff = TonnageTariff(
        product_type=_reference_name(product_type), class_name=_reference_name(class_name),
        description=description, valid_from=valid_from, price_per_t=price_per_t,
    )
    try:
        with s.begin_nested(), acting(s, actor, action="tariff.add"):
            s.add(tariff)
            s.flush()
    except IntegrityError as error:
        _check_duplicate(error, "uq_tonnage_tariffs_product_type")
        raise
    return tariff


def list_tariffs(s: Session) -> list[TonnageTariff]:
    return list(s.scalars(select(TonnageTariff).order_by(
        TonnageTariff.product_type, TonnageTariff.class_name, TonnageTariff.valid_from,
    )))


def create_operation(s: Session, actor: Actor, *, name: str, mode: OperationMode) -> Operation:
    name = _reference_name(name)
    position = s.scalar(select(func.coalesce(func.max(Operation.position), 0))) + 1
    operation = Operation(name=name, mode=mode, position=position)
    try:
        with s.begin_nested(), acting(s, actor, action="operation.create"):
            s.add(operation)
            s.flush()
    except IntegrityError as error:
        _check_duplicate(error, "uq_operations_name")
        raise
    return operation


def add_operation_rate(
    s: Session, actor: Actor, *, operation_id: UUID, valid_from: date, hour_price: Decimal, default_minutes: Decimal,
) -> OperationRate:
    hour_price = _reference_decimal(hour_price, quantum=Decimal("0.01"), maximum=Decimal("9999999999.99"))
    default_minutes = _reference_decimal(default_minutes, quantum=Decimal("0.01"), maximum=Decimal("999999.99"))
    if s.get(Operation, operation_id) is None:
        raise NotFound()
    rate = OperationRate(operation_id=operation_id, valid_from=valid_from, hour_price=hour_price,
                         default_minutes=default_minutes)
    try:
        with s.begin_nested(), acting(s, actor, action="operation_rate.add"):
            s.add(rate)
            s.flush()
    except IntegrityError as error:
        _check_duplicate(error, "uq_operation_rates_operation_id")
        raise
    return rate


def list_operations(s: Session) -> list[dict]:
    operations = s.scalars(select(Operation).order_by(Operation.position, Operation.id)).all()
    rates: dict[UUID, list[OperationRate]] = defaultdict(list)
    for rate in s.scalars(select(OperationRate).order_by(OperationRate.operation_id, OperationRate.valid_from)):
        rates[rate.operation_id].append(rate)
    return [{"operation": operation, "rates": rates[operation.id]} for operation in operations]


def set_load_factor_default(s: Session, actor: Actor, value: Decimal) -> ShopSettings:
    value = _reference_decimal(value, quantum=Decimal("0.0001"), maximum=Decimal("99.9999"), positive=True)
    shop = get_shop(s)
    with acting(s, actor, action="shop.load_factor"):
        shop.load_factor_default = value
        s.flush()
    return shop


def metal_markup_value(value: Decimal) -> Decimal:
    return _reference_decimal(value, quantum=Decimal("0.0001"), maximum=Decimal("99.9999"))


def km_waste_value(value: Decimal) -> Decimal:
    return _reference_decimal(value, quantum=Decimal("0.0001"), maximum=Decimal("0.5"))


def references_on(s: Session, on: date) -> References:
    tariffs: dict[tuple[str, str], list[TonnageTariff]] = defaultdict(list)
    for tariff in s.scalars(select(TonnageTariff).where(TonnageTariff.valid_from <= on)):
        tariffs[tariff.product_type, tariff.class_name].append(tariff)

    operation_rates: dict[Operation, list[OperationRate]] = defaultdict(list)
    rows = s.execute(select(Operation, OperationRate).outerjoin(OperationRate, and_(
        OperationRate.operation_id == Operation.id, OperationRate.valid_from <= on,
    )))
    for operation, rate in rows:
        eligible_rates = operation_rates[operation]
        if rate is not None:
            eligible_rates.append(rate)

    operations = {}
    for operation, eligible_rates in operation_rates.items():
        rate = effective(eligible_rates, on) if eligible_rates else None
        operations[operation.id] = OperationRef(
            name=operation.name,
            mode=operation.mode,
            hour_price=rate.hour_price if rate else None,
            default_minutes=rate.default_minutes if rate else Decimal(0),
        )
    return References(
        tariffs={key: effective(values, on).price_per_t for key, values in tariffs.items()},
        operations=operations,
    )
