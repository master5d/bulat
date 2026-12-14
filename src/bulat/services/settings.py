from datetime import date, datetime, time, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.country import get_package
from bulat.db.models import (
    CostCoefficients,
    Counterparty,
    Holiday,
    LegalEntity,
    PayRate,
    PieceRate,
    Section,
    ShopSettings,
    Worker,
)
from bulat.domain import PayScheme
from bulat.errors import (
    InvalidSettings,
    InvalidTaxBranchCode,
    InvalidTaxId,
    InvalidVatMode,
    NotFound,
    StartedOnInFuture,
)
from bulat.journal import Actor, acting
from bulat.offers.requisites import COUNTERPARTY_ALL_FIELDS, LEGAL_FIELDS, clean_requisites
from bulat.workcal import WorkCalendar, mask_to_workdays, workdays_to_mask


def _required(s: Session, model, key):
    value = s.get(model, key)
    if value is None:
        raise NotFound()
    return value


def get_shop(s: Session) -> ShopSettings:
    shop = s.get(ShopSettings, 1)
    if shop is None:
        raise NotFound()
    return shop


_KEEP_SHIFT_START = object()


def upsert_shop(
    s: Session,
    actor: Actor,
    *,
    name: str,
    timezone: str,
    unpaid_breaks: list[tuple[time, time]],
    shift_start: time | None | object = _KEEP_SHIFT_START,
) -> ShopSettings:
    try:
        ZoneInfo(timezone)
    except (ZoneInfoNotFoundError, ValueError):
        raise InvalidSettings() from None
    shop = s.get(ShopSettings, 1)
    with acting(s, actor, action="shop.update"):
        if shop is None:
            shop = ShopSettings(id=1, name=name, timezone=timezone)
            s.add(shop)
        else:
            shop.name = name
            shop.timezone = timezone
        if shift_start is None or isinstance(shift_start, time):
            shop.shift_start = shift_start
        shop.unpaid_breaks = [[start.strftime("%H:%M"), end.strftime("%H:%M")] for start, end in unpaid_breaks]
        s.flush()
    return shop


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def set_started_on(s: Session, actor: Actor, started_on: date, *, now: datetime | None = None) -> ShopSettings:
    shop = get_shop(s)
    # Дата цеха — now в часовом поясе цеха; проверка до acting: на отказе журнал не пишется.
    # _local_date из services/reports.py не берём: reports импортирует этот модуль (цикл импорта).
    today = (_utcnow() if now is None else now).astimezone(ZoneInfo(shop.timezone)).date()
    if started_on > today:
        raise StartedOnInFuture(detail={"today": today.isoformat()})
    with acting(s, actor, action="shop.started_on"):
        shop.started_on = started_on
        s.flush()
    return shop


def add_holiday(s: Session, actor: Actor, *, day: date, name: str) -> Holiday:
    holiday = Holiday(day=day, name=name)
    with acting(s, actor, action="holiday.add"):
        s.add(holiday)
        s.flush()
    return holiday


def add_coefficients(
    s: Session,
    actor: Actor,
    *,
    valid_from: date,
    payroll_charges: Decimal,
    overhead: Decimal,
) -> CostCoefficients:
    coefficients = CostCoefficients(
        valid_from=valid_from,
        payroll_charges=payroll_charges,
        overhead=overhead,
    )
    with acting(s, actor, action="coefficients.add"):
        s.add(coefficients)
        s.flush()
    return coefficients


def _tax_package(s: Session):
    return get_package(get_shop(s).country)


def _blank_to_none(value: str | None) -> str | None:
    """Пустое значение (None, пустая строка, пробелы) хранится как NULL; непустое — без краевых пробелов."""
    if value is None:
        return None
    trimmed = value.strip()
    return trimmed or None


def _clean_tax_id(package, tax_id: str | None) -> str | None:
    """ИНН необязателен (план 40): пустой — NULL, непустой проверяется пакетом страны."""
    cleaned = _blank_to_none(tax_id)
    if cleaned is not None and not package.validate_tax_id(cleaned):
        raise InvalidTaxId()
    return cleaned


def _legal_tax_pair(package, tax_id: str | None, tax_branch_code: str | None) -> tuple[str | None, str | None]:
    """ИНН и КПП юрлица: КПП обязателен у организации (10 цифр), запрещён у ИП; без ИНН — необязателен, но проверяется."""
    tax_id = _clean_tax_id(package, tax_id)
    tax_branch_code = _blank_to_none(tax_branch_code)
    if tax_id is None:
        if tax_branch_code is not None and not package.validate_tax_branch_code(tax_branch_code):
            raise InvalidTaxBranchCode()
    elif package.requires_tax_branch_code(tax_id):
        if tax_branch_code is None or not package.validate_tax_branch_code(tax_branch_code):
            raise InvalidTaxBranchCode()
    elif tax_branch_code is not None:
        raise InvalidTaxBranchCode()
    return tax_id, tax_branch_code


def _counterparty_tax_pair(package, tax_id: str | None, tax_branch_code: str | None) -> tuple[str | None, str | None]:
    """ИНН и КПП контрагента: оба необязательны, непустые проверяются."""
    tax_id = _clean_tax_id(package, tax_id)
    tax_branch_code = _blank_to_none(tax_branch_code)
    if tax_branch_code is not None and not package.validate_tax_branch_code(tax_branch_code):
        raise InvalidTaxBranchCode()
    return tax_id, tax_branch_code


def create_legal_entity(
    s: Session,
    actor: Actor,
    *,
    name: str,
    tax_id: str | None = None,
    tax_branch_code: str | None = None,
    vat_mode: str,
) -> LegalEntity:
    package = _tax_package(s)
    tax_id, tax_branch_code = _legal_tax_pair(package, tax_id, tax_branch_code)
    if not package.validate_vat_mode(vat_mode):
        raise InvalidVatMode()
    entity = LegalEntity(name=name, tax_id=tax_id, tax_branch_code=tax_branch_code, vat_mode=vat_mode)
    with acting(s, actor, action="legal_entity.create"):
        s.add(entity)
        s.flush()
    return entity


def create_counterparty(
    s: Session,
    actor: Actor,
    *,
    name: str,
    tax_id: str | None = None,
    tax_branch_code: str | None = None,
    contact_name: str | None = None,
    phone: str | None = None,
    note: str | None = None,
) -> Counterparty:
    """Заводит контрагента; ИНН, КПП и контакты (контактное лицо, телефон, примечание) необязательны."""
    package = _tax_package(s)
    tax_id, tax_branch_code = _counterparty_tax_pair(package, tax_id, tax_branch_code)
    requisites = clean_requisites(
        {"contact_name": contact_name, "phone": phone, "note": note}, COUNTERPARTY_ALL_FIELDS,
    )
    counterparty = Counterparty(name=name, tax_id=tax_id, tax_branch_code=tax_branch_code, requisites=requisites)
    with acting(s, actor, action="counterparty.create"):
        s.add(counterparty)
        s.flush()
    return counterparty


def set_legal_entity_tax_id(
    s: Session,
    actor: Actor,
    entity_id: UUID,
    *,
    tax_id: str | None,
    tax_branch_code: str | None = None,
) -> LegalEntity:
    """Правит ИНН и КПП юрлица с теми же проверками, что при создании; пустое — NULL."""
    entity = _required(s, LegalEntity, entity_id)
    tax_id, tax_branch_code = _legal_tax_pair(_tax_package(s), tax_id, tax_branch_code)
    with acting(s, actor, action="legal_entity.tax_id"):
        entity.tax_id = tax_id
        entity.tax_branch_code = tax_branch_code
        s.flush()
    return entity


def set_counterparty_tax_id(
    s: Session,
    actor: Actor,
    counterparty_id: UUID,
    *,
    tax_id: str | None,
    tax_branch_code: str | None = None,
) -> Counterparty:
    """Правит ИНН и КПП контрагента с теми же проверками, что при создании; пустое — NULL.

    Связь с Эльбой (ExternalLink) хранится по id контрагента, а не по ИНН: следующий синк идёт по ней, дубля нет.
    """
    counterparty = _required(s, Counterparty, counterparty_id)
    tax_id, tax_branch_code = _counterparty_tax_pair(_tax_package(s), tax_id, tax_branch_code)
    with acting(s, actor, action="counterparty.tax_id"):
        counterparty.tax_id = tax_id
        counterparty.tax_branch_code = tax_branch_code
        s.flush()
    return counterparty


def _set_requisites(
    s: Session,
    actor: Actor,
    model,
    record_id: UUID,
    values: dict[str, Any],
    *,
    fields: tuple[str, ...],
    action: str,
    merge: bool = False,
):
    record = _required(s, model, record_id)
    if merge:
        # Слияние: поле, не названное в запросе, остаётся; пустая строка стирает (clean_requisites его отбросит).
        # Сам запрос проверяется до слияния, чтобы отказ называл поле запроса.
        clean_requisites(values, fields)
        values = {**dict(record.requisites or {}), **values}
    cleaned = clean_requisites(values, fields)
    with acting(s, actor, action=action):
        record.requisites = cleaned
        s.flush()
    return record


def set_legal_requisites(
    s: Session,
    actor: Actor,
    entity_id: UUID,
    values: dict[str, Any],
) -> LegalEntity:
    """Проверяет и сохраняет реквизиты юрлица цеха."""
    return _set_requisites(
        s,
        actor,
        LegalEntity,
        entity_id,
        values,
        fields=LEGAL_FIELDS,
        action="legal_entity.requisites",
    )


def set_counterparty_requisites(
    s: Session,
    actor: Actor,
    counterparty_id: UUID,
    values: dict[str, Any],
) -> Counterparty:
    """Проверяет и сохраняет реквизиты и контакты контрагента слиянием: неназванное поле остаётся, пустое стирается."""
    return _set_requisites(
        s,
        actor,
        Counterparty,
        counterparty_id,
        values,
        fields=COUNTERPARTY_ALL_FIELDS,
        action="counterparty.requisites",
        merge=True,
    )


def create_section(
    s: Session,
    actor: Actor,
    *,
    name: str,
    position: int,
    people: int,
    shift_hours: Decimal,
    workdays: set[int],
    auto_approve: bool,
    planned_rate: Decimal,
) -> Section:
    section = Section(
        name=name,
        position=position,
        people=people,
        shift_hours=shift_hours,
        workdays_mask=workdays_to_mask(workdays),
        auto_approve=auto_approve,
        planned_rate=planned_rate,
    )
    with acting(s, actor, action="section.create"):
        s.add(section)
        s.flush()
    return section


def update_section(
    s: Session,
    actor: Actor,
    section_id: UUID,
    *,
    name: str,
    position: int,
    people: int,
    shift_hours: Decimal,
    workdays: set[int],
    auto_approve: bool,
    planned_rate: Decimal,
) -> Section:
    """Полная замена полей участка. Ставка заказов не трогается: order_sections хранит свою копию на момент плана."""
    section = _required(s, Section, section_id)
    with s.begin_nested(), acting(s, actor, action="section.update"):
        section.name = name
        section.position = position
        section.people = people
        section.shift_hours = shift_hours
        section.workdays_mask = workdays_to_mask(workdays)
        section.auto_approve = auto_approve
        section.planned_rate = planned_rate
        s.flush()
    return section


def add_piece_rate(s: Session, actor: Actor, *, section_id: UUID, valid_from: date, unit: str, rate: Decimal) -> PieceRate:
    _required(s, Section, section_id)
    piece_rate = PieceRate(section_id=section_id, valid_from=valid_from, unit=unit, rate=rate)
    with acting(s, actor, action="piece_rate.add"):
        s.add(piece_rate)
        s.flush()
    return piece_rate


def create_worker(s: Session, actor: Actor, *, full_name: str, personnel_no: str, section_id: UUID) -> Worker:
    _required(s, Section, section_id)
    worker = Worker(full_name=full_name, personnel_no=personnel_no, section_id=section_id)
    with acting(s, actor, action="worker.create"):
        s.add(worker)
        s.flush()
    return worker


def add_pay_rate(s: Session, actor: Actor, *, worker_id: UUID, valid_from: date, scheme: PayScheme, amount: Decimal) -> PayRate:
    _required(s, Worker, worker_id)
    pay_rate = PayRate(worker_id=worker_id, valid_from=valid_from, scheme=scheme, amount=amount)
    with acting(s, actor, action="pay_rate.add"):
        s.add(pay_rate)
        s.flush()
    return pay_rate


def shop_calendar(s: Session, section: Section) -> WorkCalendar:
    holidays = s.scalars(select(Holiday.day)).all()
    return WorkCalendar(workdays=mask_to_workdays(section.workdays_mask), holidays=frozenset(holidays))
