"""Create a deterministic, entirely synthetic Bulat demonstration shop."""

from dataclasses import dataclass
from calendar import monthrange
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
import random
from uuid import UUID
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.country.ru import complete_inn
from bulat.demo.reset import demo_enabled, required_demo_credentials
from bulat.db.models import Order, OrderSection, PaymentStage, User
from bulat.domain import AccountKind, CostKind, CostLine, EntrySource, MoneyCategory, MoneyDirection, OrderStatus, PayScheme, UserRole
from bulat.errors import DemoRefused
from bulat.journal import Actor
from bulat.services.order_types import add_order_type
from bulat.services.orders import (
    OrderSectionInput,
    PaymentStageInput,
    add_order_cost,
    complete_order_section,
    create_order,
    replace_cost_lines,
    replace_order_sections,
    replace_payment_stages,
    set_order_meta,
    set_order_status,
)
from bulat.services.settings import (
    add_coefficients,
    add_holiday,
    add_pay_rate,
    add_piece_rate,
    create_counterparty,
    create_legal_entity,
    create_section,
    create_worker,
    get_shop,
    upsert_shop,
    set_started_on,
)
from bulat.services.time_entries import TimeEntryInput, approve_day, submit_time_entry
from bulat.services.users import add_user, scope_of
from bulat.services.worker_auth import set_pin
from bulat.services.accounts import OperationInput, create_account
from bulat.services.allocation import import_and_allocate, create_rule
from bulat.services.invoices import create_stage_invoice, issue_invoice
from bulat.money import q2


@dataclass(frozen=True)
class DemoSummary:
    sections: int
    workers: int
    orders: int
    time_entries: int
    operations: int
    invoices: int
    users: int


_ACTOR = Actor("system", "demo-seed")
_SECTION_DATA = (
    ("Заготовка", 3, Decimal("400"), True),
    ("Сборка", 4, Decimal("450"), True),
    ("Обварка", 3, Decimal("480"), True),
    ("Подготовка", 2, Decimal("380"), True),
    ("Покраска", 2, Decimal("420"), False),
    ("Склад", 1, Decimal("350"), True),
    ("Отгрузка", 2, Decimal("350"), True),
)
_WORKER_COUNTS = (2, 4, 3, 2, 1, 1, 1)
_NAMES = (
    "Демо-Алексеев И.И.", "Демо-Белов П.П.", "Демо-Волков С.С.", "Демо-Громов А.А.",
    "Демо-Данилов Н.Н.", "Демо-Егоров Е.Е.", "Демо-Жуков Ж.Ж.", "Демо-Зайцев З.З.",
    "Демо-Ильин И.И.", "Демо-Крылов К.К.", "Демо-Лебедев Л.Л.", "Демо-Морозов М.М.",
    "Демо-Никитин Н.Н.", "Демо-Орлов О.О.",
)


def _workdays(start: date, end: date, *, holidays: set[date] = frozenset()) -> list[date]:
    result = []
    current = start
    while current <= end:
        if current.weekday() < 5 and current not in holidays:
            result.append(current)
        current += timedelta(days=1)
    return result


def _uuid(rng: random.Random) -> UUID:
    return UUID(int=rng.getrandbits(128), version=4)


def _make_inn(rng: random.Random, digits: int) -> str:
    return complete_inn("00" + "".join(str(rng.randrange(10)) for _ in range(digits)))


def _month_start(day: date, offset: int) -> date:
    index = day.year * 12 + day.month - 1 + offset
    year, month = divmod(index, 12)
    return date(year, month + 1, 1)


def _month_end(day: date) -> date:
    return day.replace(day=monthrange(day.year, day.month)[1])


def _money_operation(account_code: str, day: date, number: int, **kwargs) -> OperationInput:
    return OperationInput(external_id=f"demo-{account_code}-{day:%Y%m%d}-{number}", day=day, **kwargs)


def _seed_money(s: Session, *, today: date, rng: random.Random, entity, ip, counterparties, orders) -> tuple[int, int]:
    # «Сейчас» посева — полдень демо-даты в зоне цеха, а не системные часы: --today может быть позже них.
    now = datetime.combine(today, time(12), ZoneInfo(get_shop(s).timezone))
    set_started_on(s, _ACTOR, today.replace(day=1), now=now)
    base_start = _month_start(today, -6)
    account_ooo = create_account(s, _ACTOR, name="Расчётный счёт ООО", kind=AccountKind.BANK,
                                 legal_entity_id=entity.id, number="00" + "".join(str(rng.randrange(10)) for _ in range(18)),
                                 bank_code="00" + "".join(str(rng.randrange(10)) for _ in range(7)), opened_on=base_start)
    account_ip = create_account(s, _ACTOR, name="Расчётный счёт ИП", kind=AccountKind.BANK,
                                legal_entity_id=ip.id, number="00" + "".join(str(rng.randrange(10)) for _ in range(18)),
                                bank_code="00" + "".join(str(rng.randrange(10)) for _ in range(7)), opened_on=base_start)
    account_cash = create_account(s, _ACTOR, name="Касса ООО", kind=AccountKind.CASH,
                                  legal_entity_id=entity.id, opened_on=base_start)
    accounts = {"ooo": account_ooo, "ip": account_ip, "cash": account_cash}

    money_ids = {name: _make_inn(rng, 8) for name in (
        "Казначейство Демо", "Арендодатель Демо", "Энергосбыт Демо", "Металлобаза Демо",
        "Станкоторг Демо", "Профиль-Сталь Демо", "Банк Демо", "Незнакомый Демо",
    )}
    rule_data = (
        ("Казначейство", "Казначейство Демо", MoneyCategory.PAYROLL_TAX),
        ("Аренда", "Арендодатель Демо", MoneyCategory.RENT),
        ("Коммунальные", "Энергосбыт Демо", MoneyCategory.UTILITIES),
        ("Материалы", "Металлобаза Демо", MoneyCategory.MATERIALS),
        ("Оборудование", "Станкоторг Демо", MoneyCategory.EQUIPMENT),
    )
    for position, (name, counterparty, category) in enumerate(rule_data, 1):
        create_rule(s, _ACTOR, name=name, category=category, counterparty_tax_id=money_ids[counterparty], position=position)
    for position, counterparty in enumerate(counterparties, 6):
        create_rule(s, _ACTOR, name=f"Клиент {position - 5}", category=MoneyCategory.CLIENT_RECEIPT,
                    counterparty_tax_id=counterparty.tax_id, position=position)
    create_rule(s, _ACTOR, name="Зарплата", category=MoneyCategory.SALARY,
                purpose_contains="заработн", position=10)
    create_rule(s, _ACTOR, name="Расходники", category=MoneyCategory.CONSUMABLES,
                purpose_contains="расходн", position=11)

    invoices = []
    advance_stage_ids = {}
    for order, start, end, closed, draft in orders:
        if draft:
            continue
        stages = list(s.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id)
                                  .order_by(PaymentStage.position, PaymentStage.id)).all())
        advance = stages[0]
        advance_stage_ids[order.id] = advance.id
        invoice = create_stage_invoice(s, _ACTOR, advance.id, issued_on=start)
        issue_invoice(s, _ACTOR, invoice.id)
        invoices.append((invoice, order, start + timedelta(days=2)))
        if closed:
            settlement = stages[-1]
            invoice = create_stage_invoice(s, _ACTOR, settlement.id, issued_on=end)
            issue_invoice(s, _ACTOR, invoice.id)
            invoices.append((invoice, order, end + timedelta(days=1)))

    def vat(account, amount: Decimal) -> Decimal:
        return q2(amount * Decimal("0.20") / Decimal("1.20")) if account.legal_entity_id == entity.id else Decimal("0")

    operations: dict[str, list[OperationInput]] = {key: [] for key in accounts}
    counterparty_by_id = {counterparty.id: counterparty for counterparty in counterparties}
    last_active_order = next((order for order, _, _, closed, draft in reversed(orders) if not closed and not draft), None)
    for invoice, order, paid_on in invoices:
        if order is last_active_order and invoice.payment_stage_id == advance_stage_ids[order.id]:
            continue
        if paid_on > today:
            continue
        account_key = "ooo" if order.legal_entity_id == entity.id else "ip"
        counterparty = counterparty_by_id[order.counterparty_id]
        operations[account_key].append(_money_operation(account_key, paid_on, len(operations[account_key]),
            direction=MoneyDirection.IN, amount=invoice.amount, vat_amount=vat(accounts[account_key], invoice.amount),
            counterparty_name=counterparty.name, counterparty_tax_id=counterparty.tax_id,
            purpose=f"Оплата по счету № {invoice.number} от {invoice.issued_on:%d.%m.%Y}"))

    for offset in range(-6, 1):
        month = _month_start(today, offset)
        last = min(_month_end(month), today)
        def add(key, day, direction, amount, *, name, tax_id, purpose, vat_amount=None, counterparty_account=None):
            if day <= last:
                operations[key].append(_money_operation(key, day, len(operations[key]), direction=direction, amount=amount,
                    vat_amount=vat_amount if vat_amount is not None else vat(accounts[key], amount),
                    counterparty_name=name, counterparty_tax_id=tax_id, counterparty_account=counterparty_account, purpose=purpose))
        for index, day in enumerate((5, 15, 25)):
            add("ooo", month.replace(day=day), MoneyDirection.IN, Decimal(1200000 + rng.randrange(300001)),
                name="Клиент Демо", tax_id=counterparties[index % 4].tax_id, purpose="Оплата по договору поставки металлоконструкций")
        add("ooo", month.replace(day=10), MoneyDirection.OUT, Decimal(900000 + rng.randrange(100001)), name="Банк Демо", tax_id=money_ids["Банк Демо"], purpose="Перечисление заработной платы", vat_amount=Decimal(0))
        add("ooo", month.replace(day=28), MoneyDirection.OUT, Decimal(270000 + rng.randrange(30001)), name="Казначейство Демо", tax_id=money_ids["Казначейство Демо"], purpose="Налоги на ФОТ", vat_amount=Decimal(0))
        add("ooo", month.replace(day=3), MoneyDirection.OUT, Decimal(240000), name="Арендодатель Демо", tax_id=money_ids["Арендодатель Демо"], purpose="Аренда помещения")
        add("ooo", month.replace(day=20), MoneyDirection.OUT, Decimal(90000 + rng.randrange(40001)), name="Энергосбыт Демо", tax_id=money_ids["Энергосбыт Демо"], purpose="Коммунальные услуги")
        add("ooo", month.replace(day=12), MoneyDirection.OUT, Decimal(1300000 + rng.randrange(300001)), name="Металлобаза Демо", tax_id=money_ids["Металлобаза Демо"], purpose="Материалы для производства")
        add("ooo", month.replace(day=14), MoneyDirection.OUT, Decimal(200000), name="ИП Демо", tax_id=ip.tax_id, counterparty_account=account_ip.number, purpose="Перевод между своими счетами", vat_amount=Decimal(0))
        add("ooo", month.replace(day=6), MoneyDirection.OUT, Decimal(60000), name="ООО «Демо-Металл»", tax_id=entity.tax_id, counterparty_account=account_cash.number, purpose="Снятие наличных", vat_amount=Decimal(0))
        add("ip", month.replace(day=18), MoneyDirection.IN, Decimal(600000 + rng.randrange(200001)), name="Клиент Демо", tax_id=counterparties[0].tax_id, purpose="Оплата по договору", vat_amount=Decimal(0))
        add("ip", month.replace(day=14), MoneyDirection.IN, Decimal(200000), name="ООО «Демо-Металл»", tax_id=entity.tax_id, counterparty_account=account_ooo.number, purpose="Перевод между своими счетами", vat_amount=Decimal(0))
        add("cash", month.replace(day=6), MoneyDirection.IN, Decimal(60000), name="ООО «Демо-Металл»", tax_id=entity.tax_id, counterparty_account=account_ooo.number, purpose="Снятие наличных", vat_amount=Decimal(0))
        add("cash", month.replace(day=7), MoneyDirection.OUT, Decimal(15000 + rng.randrange(15001)), name="Магазин Демо", tax_id=_make_inn(rng, 8), purpose="Покупка расходники")
        add("cash", month.replace(day=21), MoneyDirection.OUT, Decimal(15000 + rng.randrange(15001)), name="Магазин Демо", tax_id=_make_inn(rng, 8), purpose="Покупка расходники")
        if offset == -4:
            add("ooo", month.replace(day=12), MoneyDirection.OUT, Decimal(450000), name="Станкоторг Демо", tax_id=money_ids["Станкоторг Демо"], purpose="Оборудование")

    operations["ooo"].append(_money_operation("ooo", today - timedelta(days=1), len(operations["ooo"]), direction=MoneyDirection.OUT,
        amount=Decimal(70000), vat_amount=q2(Decimal(70000) * Decimal("0.20") / Decimal("1.20")), counterparty_name="Профиль-Сталь Демо",
        counterparty_tax_id=money_ids["Профиль-Сталь Демо"], purpose="Профильные изделия"))
    operations["ooo"].append(_money_operation("ooo", today, len(operations["ooo"]), direction=MoneyDirection.IN, amount=Decimal(800000),
        vat_amount=q2(Decimal(800000) * Decimal("0.20") / Decimal("1.20")), counterparty_name="Незнакомый Демо",
        counterparty_tax_id=money_ids["Незнакомый Демо"], purpose="Оплата по договору"))

    total = 0
    for offset in range(-6, 1):
        start = _month_start(today, offset)
        end = min(_month_end(start), today)
        for key, account in accounts.items():
            result, _ = import_and_allocate(s, _ACTOR, account.id, period_start=start, period_end=end,
                operations=[item for item in operations[key] if start <= item.day <= end], source_doc=f"demo-{key}-{start:%Y-%m}")
            total += len(result.created)
    return total, len(invoices)


def seed_demo(s: Session, *, today: date, seed: int = 7) -> DemoSummary:
    """Populate an empty database with the deterministic synthetic demo shop."""
    password, pin = required_demo_credentials() if demo_enabled() else (None, None)
    # Засев — только в базу без заказов и без логинов засева: занятый логин значит чужие данные (долг плана 3:
    # без этой проверки база с пользователем owner без заказов падала LoginTaken посреди засева).
    seed_logins = ["owner", "dispatcher", "technologist",
                   *(f"master-{position}" for position in range(1, len(_SECTION_DATA) + 1))]
    if (s.scalar(select(Order.id).limit(1)) is not None
            or s.scalar(select(User.id).where(User.login.in_(seed_logins)).limit(1)) is not None):
        raise DemoRefused()

    rng = random.Random(seed)
    holidays = {date(2026, 11, 4)}
    upsert_shop(s, _ACTOR, name="Демо-цех", timezone="Europe/Moscow", unpaid_breaks=[(time(12), time(13))])
    add_holiday(s, _ACTOR, day=date(2026, 11, 4), name="Демонстрационный праздник")
    add_coefficients(s, _ACTOR, valid_from=date(2026, 1, 1), payroll_charges=Decimal("0.30"), overhead=Decimal("0.45"))

    sections = {}
    workers = []
    for position, (name, people, rate, auto) in enumerate(_SECTION_DATA, 1):
        section = create_section(
            s, _ACTOR, name=name, position=position, people=people, shift_hours=Decimal("8"),
            workdays={0, 1, 2, 3, 4}, auto_approve=auto, planned_rate=rate,
        )
        sections[name] = section
    add_piece_rate(s, _ACTOR, section_id=sections["Сборка"].id, valid_from=date(2026, 1, 1), unit="т", rate=Decimal("2500"))
    add_piece_rate(s, _ACTOR, section_id=sections["Обварка"].id, valid_from=date(2026, 1, 1), unit="т", rate=Decimal("3000"))

    section_workers = []
    name_index = 0
    for section_name, (_, people, rate, _), worker_count in zip(sections, _SECTION_DATA, _WORKER_COUNTS):
        local = []
        for index in range(worker_count):
            worker = create_worker(s, _ACTOR, full_name=_NAMES[name_index], personnel_no=f"DEMO-{name_index + 1:02d}", section_id=sections[section_name].id)
            if section_name == "Заготовка" and index == 0 or section_name == "Сборка" and index == 0:
                scheme, amount = PayScheme.SALARY, Decimal("80000")
            elif section_name in {"Сборка", "Обварка"}:
                scheme, amount = PayScheme.PIECE, rate
            else:
                scheme, amount = PayScheme.HOURLY, rate
            add_pay_rate(s, _ACTOR, worker_id=worker.id, valid_from=date(2026, 1, 1), scheme=scheme, amount=amount)
            local.append(worker)
            workers.append(worker)
            name_index += 1
        section_workers.append(local)

    # Отображаемое имя — роль и участок.
    # Мастер участка N привязан к первому по табельному номеру работнику участка; создаются до отметок.
    owner = add_user(s, _ACTOR, login="owner", display_name="Владелец", role=UserRole.OWNER, password=password)
    users = [
        owner,
        add_user(s, _ACTOR, login="dispatcher", display_name="Диспетчер", role=UserRole.STAFF, password=password),
        add_user(s, _ACTOR, login="technologist", display_name="Технолог", role=UserRole.TECHNOLOGIST, password=password),
    ]
    office_users = tuple(users)
    for position, (section, local) in enumerate(zip(sections.values(), section_workers), 1):
        first = min(local, key=lambda worker: worker.personnel_no)
        users.append(add_user(s, _ACTOR, login=f"master-{position}", display_name=f"Мастер участка «{section.name}»",
                              role=UserRole.MASTER, section_id=section.id, worker_id=first.id, password=password))

    if pin is not None:
        now = datetime.now(timezone.utc)
        for worker in workers:
            set_pin(s, _ACTOR, scope=scope_of(owner), worker_id=worker.id, pin=pin, now=now)

    entity = create_legal_entity(s, _ACTOR, name='ООО «Демо-Металл»', tax_id=_make_inn(rng, 7), tax_branch_code="00" + "".join(str(rng.randrange(10)) for _ in range(2)) + "01001", vat_mode="vat")
    ip = create_legal_entity(s, _ACTOR, name="ИП Демо", tax_id=_make_inn(rng, 8), tax_branch_code=None, vat_mode="usn")
    counterparties = [create_counterparty(s, _ACTOR, name=f"Клиент Демо-{i}", tax_id=_make_inn(rng, 8)) for i in range(1, 5)]

    all_sections = list(sections.values())
    order_types = [add_order_type(s, _ACTOR, name=name) for name in
                   ("Рамы стендов", "Опоры навесов", "Секции лестниц", "Короба витрин")]
    orders = []
    for number in range(1, 9):
        closed = number <= 2
        draft = number >= 7
        if closed:
            start, end = today - timedelta(days=20), today - timedelta(days=6)
        elif draft:
            start, end = today + timedelta(days=3), today + timedelta(days=16)
        else:
            start, end = today - timedelta(days=5), today + timedelta(days=8)
        entity_for_order = entity if number % 2 else ip
        order = create_order(
            s, _ACTOR, number=f"Д-{number:03d}", legal_entity_id=entity_for_order.id,
            counterparty_id=counterparties[(number - 1) % 4].id, title=f"Демонстрационный заказ {number:03d}",
            price_net=Decimal("950000") + Decimal(number * 12500),
            vat_rate=Decimal("0") if entity_for_order is ip else Decimal("0.20"),
            estimate_date=start, mass_t=Decimal("12.0") + Decimal(number) / Decimal("10"),
        )
        set_order_meta(s, _ACTOR, order.id, ready_by=end + timedelta(days=number - 1),
                       responsible_user_id=office_users[(number - 1) % len(office_users)].id,
                       order_type_id=order_types[(number - 1) % len(order_types)].id)
        plans = []
        norms = {"Заготовка": Decimal("22"), "Сборка": Decimal("30"), "Обварка": Decimal("22"),
                 "Подготовка": Decimal("15"), "Покраска": Decimal("15"), "Склад": Decimal("8"), "Отгрузка": Decimal("12")}
        for position, section in enumerate(all_sections, 1):
            norm = Decimal("100") if number == 3 and section.name == "Сборка" else norms[section.name]
            order_days = _workdays(start, end, holidays=holidays)
            stage = order_days[position - 1:position + 4]
            plans.append(OrderSectionInput(
                section.id, position, norm, section.planned_rate,
                Decimal("24.0") if section.name in {"Сборка", "Обварка"} else None,
                "т" if section.name in {"Сборка", "Обварка"} else None, stage[0], stage[-1],
            ))
        replace_order_sections(s, _ACTOR, order.id, plans)
        replace_cost_lines(s, _ACTOR, order.id, [
            CostLine(CostKind.MATERIALS, Decimal("500000") + Decimal(number * 1000)),
            CostLine(CostKind.PURCHASED, Decimal("80000")),
            CostLine(CostKind.SUBCONTRACT, Decimal("60000")),
            CostLine(CostKind.LOGISTICS, Decimal("25000")),
        ])
        replace_payment_stages(s, _ACTOR, order.id, [
            PaymentStageInput("Аванс", Decimal("0.30"), start), PaymentStageInput("Расчёт", Decimal("0.70"), end),
        ])
        if not draft:
            set_order_status(s, _ACTOR, order.id, OrderStatus.ACTIVE)
        orders.append((order, start, end, closed, draft))

    entry_count = 0
    for section, local_workers in zip(all_sections, section_workers):
        for worker_index, worker in enumerate(local_workers):
            eligible_days = sorted({day for _, start, end, _, draft in orders if not draft
                                    for day in _workdays(start, min(end, today), holidays=holidays)
                                    if any(plan.section_id == section.id and plan.planned_start <= day <= plan.planned_end
                                           for plan in s.scalars(select(OrderSection).where(OrderSection.section_id == section.id)).all())})
            for day in eligible_days:
                candidates = [(order, start, end, closed, draft) for order, start, end, closed, draft in orders
                              if not draft and any(plan.order_id == order.id and plan.section_id == section.id
                                                   and plan.planned_start <= day <= plan.planned_end
                                                   for plan in s.scalars(select(OrderSection).where(OrderSection.order_id == order.id)).all())]
                if not candidates:
                    continue
                order, _, _, _, _ = candidates[(worker_index + day.toordinal()) % len(candidates)]
                quantity = Decimal(str(rng.randrange(2, 7))) / Decimal("10") if section.name in {"Сборка", "Обварка"} and worker in section_workers[1] + section_workers[2] and not (section.name == "Сборка" and worker is section_workers[1][0]) else None
                submit_time_entry(s, _ACTOR, TimeEntryInput(
                    _uuid(rng), worker.id, order.id, section.id, EntrySource.TABLET,
                    work_date=day, hours=Decimal(str(rng.randrange(6, 11))), quantity=quantity,
                ))
                entry_count += 1

    for section in all_sections:
        if section.name == "Покраска":
            pending_days = set(_workdays(today - timedelta(days=7), today, holidays=holidays)[-2:])
            for day in _workdays(today - timedelta(days=30), today, holidays=holidays):
                if day not in pending_days:
                    approve_day(s, _ACTOR, scope=scope_of(owner), section_id=section.id, work_date=day)
        else:
            for day in _workdays(today - timedelta(days=30), today, holidays=holidays):
                approve_day(s, _ACTOR, scope=scope_of(owner), section_id=section.id, work_date=day)
    for order, start, end, closed, draft in orders:
        if draft:
            continue
        if closed:
            for section in all_sections:
                complete_order_section(s, _ACTOR, order.id, section.id, completed_at=datetime.combine(end, time(17), timezone.utc))
            add_order_cost(s, _ACTOR, order.id, kind=CostKind.MATERIALS, amount=Decimal("510000"), day=end)
            set_order_status(s, _ACTOR, order.id, OrderStatus.CLOSED)
        else:
            add_order_cost(s, _ACTOR, order.id, kind=CostKind.MATERIALS, amount=Decimal("275000"), day=today)

    operations, invoices = _seed_money(s, today=today, rng=rng, entity=entity, ip=ip,
                                        counterparties=counterparties, orders=orders)
    s.flush()
    from .tasks import seed_tasks

    seed_tasks(s, _ACTOR, today=today)
    return DemoSummary(len(sections), len(workers), len(orders), entry_count, operations, invoices, len(users))
