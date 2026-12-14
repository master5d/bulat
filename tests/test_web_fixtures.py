import json
import os
import re
from collections.abc import Callable
from datetime import date, datetime, time, timezone
from decimal import Decimal as D
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from bulat.api.schemas import InquiryIntakeView
from bulat.autonomy.executors import EXECUTORS
from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import Inquiry, Operation, Section
from bulat.demo import seed_demo
from bulat.demo.kmd_package import demo_rules
from bulat.journal import Actor, acting
from bulat.services import decisions as decisions_service
from bulat.services import worker_app
from bulat.services.materials import compute_cutting_plan, replace_order_parts, set_material_rules
from bulat.services.material_ledger import add_line, record_movement
from bulat.services.worker_auth import StaffScope, issue_badge, set_pin
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from bulat.services.accounts import (
    AllocationInput,
    OperationInput,
    allocate_operation,
    create_account,
    import_statement,
)
from bulat.services.allocation import create_rule, deactivate_rule
from bulat.services.invoices import create_invoice, create_stage_invoice, issue_invoice
from bulat.services.outbox import queue_reminder
from bulat.services.order_types import add_order_type
from bulat.services.orders import (
    set_order_meta,
    OrderSectionInput,
    PaymentStageInput,
    replace_cost_lines,
    replace_order_sections,
    replace_payment_stages,
)
from bulat.services.autonomy import set_stage
from bulat.services.settings import (
    add_coefficients,
    add_holiday,
    add_pay_rate,
    add_piece_rate,
    create_worker,
    set_legal_requisites,
    set_started_on,
)
from bulat.workcal import workdays_to_mask
from bulat.domain import (
    AccountKind, CostKind, CostLine, EntrySource, InquiryOutcome, MaterialSource, MaterialUnit, MetalMode, MoneyCategory,
    MoneyDirection, MovementKind, PayScheme, UserRole,
)
from bulat.quoting.model import OperationMode
from bulat.services.inquiry_metal import compute_inquiry_cutting, replace_inquiry_parts, set_inquiry_metal
from bulat.services.quote_refs import add_operation_rate, add_tariff
from factories import (
    SYS,
    make_coefficients,
    make_counterparty,
    make_legal_entity,
    make_order,
    make_section,
    make_shop,
    make_tablet_token,
    make_user,
    make_worked_example,
    make_worker,
    make_worker_token,
)
from test_inquiries import PATH as INQUIRIES_PATH, TONNAGE, create as create_inquiry, update as update_inquiry
from test_inquiry_intake import upload_project
from test_inquiry_metal import expect
from test_inquiry_review import confirm, submit
from test_offer_requisites import FULL_LEGAL_REQUISITES
from test_offers import _create_priced_inquiry

FIXTURES = Path(__file__).resolve().parent.parent / "web" / "src" / "test" / "fixtures"
CATEGORIES_TS = Path(__file__).resolve().parent.parent / "web" / "src" / "money" / "categories.ts"

LOGIN = "owner1"
PASSWORD = "demo-password-1"


def _auth_me(session: Session, client: TestClient) -> str:
    # Владелец test из фикстуры client: без участка, section_id и worker_id — null, как в фикстуре кабины.
    return "/api/v1/auth/me"


def _login(session: Session, client: TestClient) -> str:
    make_user(session, LOGIN, UserRole.OWNER, password=PASSWORD)
    session.commit()
    return "POST /api/v1/auth/login"


# Дата цеха фикстур кабины: понедельник, неделя тепловой карты — 2026-11-23…2026-11-29.
ON = date(2026, 11, 23)
DISPATCHER = Actor("agent", "dispatcher")
# Участки фикстур sections.json и sections-load.json: ключи /sections/load — их id, поэтому id заданы явно.
SECTION_IDS = (UUID("00000000-0000-4000-8000-000000000001"), UUID("00000000-0000-4000-8000-000000000002"))


def _propose(session: Session, order, reason: str) -> None:
    payload = EXECUTORS["invoice.create"].payload.model_validate(
        {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"})
    # Срок считается от настоящего now: маршрут отбирает живые решения по часам запроса.
    decisions_service.propose(session, DISPATCHER, "invoice.create", payload, reason=reason, source_doc=None,
                              now=datetime.now(timezone.utc))


def _morning(session: Session, client: TestClient) -> str:
    seed_demo(session, today=ON)
    order = make_order(session, "F-1", active=True)
    invoice = create_invoice(session, SYS, order.id, amount=D("1200.00"), issued_on=date(2026, 11, 1),
                             due_date=date(2026, 11, 10))
    issue_invoice(session, SYS, invoice.id)
    _propose(session, order, "fixture")
    session.commit()
    return f"/api/v1/reports/morning?on={ON.isoformat()}"


def _money_profit(session: Session, client: TestClient) -> str:
    seed_demo(session, today=ON)
    # Старт цеха на месяц раньше засева: первый месяц базы без выписки, списки base.months и base.missing непусты.
    set_started_on(session, SYS, date(2026, 10, 1))
    session.commit()
    return f"/api/v1/money/profit?as_of={ON.isoformat()}"


def _decisions(session: Session, client: TestClient) -> str:
    make_shop(session)
    _propose(session, make_order(session, "F-2"), "fixture")
    session.commit()
    return "/api/v1/decisions"


def _fixed_sections(session: Session) -> None:
    for position, section_id in enumerate(SECTION_IDS, 1):
        with acting(session, SYS, action="section.create"):
            session.add(Section(id=section_id, name=f"S-{position}", position=position, people=4, shift_hours=D("8"),
                                workdays_mask=workdays_to_mask({0, 1, 2, 3, 4}), auto_approve=False,
                                planned_rate=D("450")))
            session.flush()


def _sections(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    session.commit()
    return "/api/v1/sections"


def _sections_load(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    session.commit()
    return "/api/v1/sections/load?from=2026-11-23&to=2026-11-29"


def _fixture_types(session):
    first = add_order_type(session, SYS, name="Опоры навесов")
    add_order_type(session, SYS, name="Рамы стендов")
    return first


def _order_types(session: Session, client: TestClient) -> str:
    _fixture_types(session)
    session.commit()
    return "/api/v1/order-types"


def _assignable_users(session: Session, client: TestClient) -> str:
    make_user(session, "demo-dispatcher", UserRole.STAFF)
    session.commit()
    return "/api/v1/users/assignable"


def _fixture_order_meta(session, order):
    person = make_user(session, "demo-dispatcher", UserRole.STAFF)
    kind = _fixture_types(session)
    set_order_meta(session, SYS, order.id, ready_by=ON, responsible_user_id=person.id, order_type_id=kind.id)


def _reports_orders(session: Session, client: TestClient) -> str:
    # Первая строка (по ней сверяется форма) — заказ в работе со всей экономикой, economics_error — null.
    make_shop(session)
    _fixture_order_meta(session, make_worked_example(session))
    make_order(session, "F-3")
    session.commit()
    return f"/api/v1/reports/orders?on={ON.isoformat()}"


def _deals(session: Session, client: TestClient) -> str:
    # Первая карточка (по ней сверяется форма) — заказ в работе с заполненными сроком, ответственным, типом и paid_share;
    # вторая — отклонённая заявка (stage "declined", идёт после заказа).
    make_shop(session)
    order = make_worked_example(session)
    _fixture_order_meta(session, order)
    account = _bank_account(session, order.legal_entity_id)
    stmt = import_statement(
        session,
        SYS,
        account.id,
        period_start=date(2026, 11, 1),
        period_end=date(2026, 11, 30),
        operations=[NOVEMBER[1]],
        source_doc="00-vypiska-deals",
    )
    allocate_operation(
        session,
        SYS,
        stmt.created[0].id,
        [AllocationInput(D("450000.00"), MoneyCategory.CLIENT_RECEIPT, order.id)],
    )
    session.commit()
    path = create_inquiry(client, number="ДЕМО-15-9", inquiry_date=ON.isoformat(), title="Навес входной группы")
    inquiry_id = UUID(path.rsplit("/", 1)[1])
    inquiry = session.get(Inquiry, inquiry_id)
    with acting(session, SYS, action="inquiry.outcome"):
        inquiry.outcome = InquiryOutcome.CLIENT_DECLINED
        inquiry.outcome_at = datetime(2026, 11, 23, 12, 0, tzinfo=timezone.utc)
        inquiry.snapshot = {"inquiry": {"number": inquiry.number}}
        session.flush()
    session.commit()
    return "/api/v1/deals"


def _order(session: Session, client: TestClient) -> str:
    make_shop(session)
    order = make_order(session, "F-4", active=True)
    _fixture_order_meta(session, order)
    session.commit()
    return f"/api/v1/orders/{order.id}"


def _order_material(session: Session, client: TestClient) -> str:
    # Первая строка с движением каждого вида (issue, use, return) и заметкой; вторая — в метрах, давальческая.
    make_shop(session)
    order = make_order(session, "F-12", active=True)
    first = add_line(
        session, SYS, order.id,
        material_name="Труба 140x140x5 С355", unit=MaterialUnit.KG, need=D("500.000"),
        source=MaterialSource.STOCK, note="Основной прокат на стойки",
    )
    record_movement(
        session, SYS, first.id,
        kind=MovementKind.ISSUE, qty=D("400.000"), moved_on=date(2026, 11, 20), note="Выдача со склада №1",
    )
    record_movement(
        session, SYS, first.id,
        kind=MovementKind.USE, qty=D("150.000"), moved_on=date(2026, 11, 21), note="Раскрой первой партии",
    )
    record_movement(
        session, SYS, first.id,
        kind=MovementKind.RETURN, qty=D("50.000"), moved_on=date(2026, 11, 22), note="Возврат остатка на склад",
    )
    second = add_line(
        session, SYS, order.id,
        material_name="Швеллер 20П С255", unit=MaterialUnit.M, need=D("24.500"),
        source=MaterialSource.CLIENT,
    )
    record_movement(
        session, SYS, second.id,
        kind=MovementKind.ISSUE, qty=D("24.500"), moved_on=date(2026, 11, 20),
    )
    record_movement(
        session, SYS, second.id,
        kind=MovementKind.USE, qty=D("12.000"), moved_on=date(2026, 11, 21),
    )
    session.commit()
    return f"/api/v1/orders/{order.id}/material"


def _economics(session: Session, client: TestClient) -> str:
    # Первый участок примера завершён и с фактом: форма факта и прогноза — объекты, не null.
    make_shop(session)
    order = make_worked_example(session)
    session.commit()
    return f"/api/v1/orders/{order.id}/economics?on={ON.isoformat()}"


def _feed(session: Session, client: TestClient) -> str:
    # Первым в ленте идёт ожидающее решение: entity и entity_id у него null, status и decision_id — строки.
    make_shop(session)
    order = make_worked_example(session)
    _propose(session, order, "fixture")
    session.commit()
    return f"/api/v1/orders/{order.id}/feed"


def _order_sections(session: Session, client: TestClient) -> str:
    # Первая строка (по ней сверяется форма) — участок в работе: объём, единица и сроки заданы, completed_at — null.
    # Порядок участков в заказе не совпадает с порядком цеха: S-2 стоит в заказе первым.
    make_shop(session)
    _fixed_sections(session)
    order = make_order(session, "F-5")
    replace_order_sections(session, SYS, order.id, [
        OrderSectionInput(SECTION_IDS[1], 1, D("200"), D("450"), D("10"), "т", date(2026, 11, 10), date(2026, 11, 29)),
        OrderSectionInput(SECTION_IDS[0], 2, D("100"), D("400"), None, None, date(2026, 11, 2), date(2026, 11, 13)),
    ])
    session.commit()
    return f"/api/v1/orders/{order.id}/sections"


def _legal_entities(session: Session, client: TestClient) -> str:
    # Первая строка (по ней сверяется форма) — юрлицо цеха с КПП и не в архиве: tax_branch_code — строка, archived_at — null.
    make_legal_entity(session)
    session.commit()
    return "/api/v1/legal-entities"


def _setup(session: Session, client: TestClient) -> str:
    # Цех и участок есть, остальное не заведено: у сделанных шагов missing пуст, у несделанных — коды.
    make_shop(session)
    make_section(session)
    session.commit()
    return "/api/v1/setup"


def _counterparties(session: Session, client: TestClient) -> str:
    # Первая строка — контрагент без КПП, как ИП в начале фикстуры: tax_branch_code — null.
    make_counterparty(session)
    session.commit()
    return "/api/v1/counterparties"


def _cost_lines(session: Session, client: TestClient) -> str:
    # Строка затрат приходит без заметки: PUT заметку не принимает, у первой строки note — null.
    make_shop(session)
    order = make_order(session, "F-6")
    replace_cost_lines(session, SYS, order.id, [
        CostLine(CostKind.LOGISTICS, D("15000")),
        CostLine(CostKind.MATERIALS, D("300000")),
    ])
    session.commit()
    return f"/api/v1/orders/{order.id}/cost-lines"


def _payment_stages(session: Session, client: TestClient) -> str:
    # Первый этап — со сроком оплаты: due_date — строка; amount — сумма этапа с НДС, её считает сервер.
    make_shop(session)
    order = make_order(session, "F-7")
    replace_payment_stages(session, SYS, order.id, [
        PaymentStageInput("Аванс", D("0.3"), date(2026, 11, 10)),
        PaymentStageInput("Окончательный расчёт", D("0.7"), date(2026, 12, 15)),
    ])
    session.commit()
    return f"/api/v1/orders/{order.id}/payment-stages"


def _bank_account(session: Session, legal_entity_id: UUID):
    # Банковский счёт со всеми полями, кроме даты закрытия; номер и БИК — с 00.
    return create_account(session, SYS, name="Банк Демо", kind=AccountKind.BANK, legal_entity_id=legal_entity_id,
                          number="00702810000000000501", bank_code="000000501", opened_on=date(2026, 5, 1))


# Ноябрьская выписка: расход на материалы, поступление от клиента и расход на доставку — по дню в этом порядке.
NOVEMBER = [
    OperationInput(date(2026, 11, 2), MoneyDirection.OUT, D("312000.00"), external_id="00-0001",
                   vat_amount=D("52000.00"), counterparty_name="ООО «Демо-Металлобаза»",
                   counterparty_tax_id="0011223344", counterparty_account="00702810000000000777",
                   purpose="Оплата металлопроката"),
    OperationInput(date(2026, 11, 5), MoneyDirection.IN, D("450000.00"), external_id="00-0002",
                   vat_amount=D("75000.00"), counterparty_name="Клиент Демо", counterparty_tax_id="0098765437",
                   purpose="Аванс по счёту 1"),
    OperationInput(date(2026, 11, 6), MoneyDirection.OUT, D("15000.00"), external_id="00-0003",
                   purpose="Доставка металла"),
]


def _money_book(session: Session):
    # Счёт с ноябрьской выпиской; первая по дню операция разнесена вручную одной строкой на материалы заказа.
    order = make_order(session, "F-8")
    account = _bank_account(session, order.legal_entity_id)
    result = import_statement(session, SYS, account.id, period_start=date(2026, 11, 1),
                              period_end=date(2026, 11, 30), operations=NOVEMBER, source_doc="00-vypiska-2026-11")
    allocate_operation(session, SYS, result.created[0].id,
                       [AllocationInput(D("312000.00"), MoneyCategory.MATERIALS, order.id)])
    return account, result.statement


def _accounts(session: Session, client: TestClient) -> str:
    # Первая строка (по ней сверяется форма) — банковский счёт: номер, БИК и дата открытия — строки, closed_on — null.
    # Список упорядочен по имени: «Банк Демо» стоит раньше «Касса Демо».
    entity = make_legal_entity(session)
    _bank_account(session, entity.id)
    create_account(session, SYS, name="Касса Демо", kind=AccountKind.CASH, legal_entity_id=entity.id)
    session.commit()
    return "/api/v1/accounts"


def _statements(session: Session, client: TestClient) -> str:
    # Свежая выписка идёт первой: у ноябрьской документ-источник — строка; октябрьская пуста и без документа.
    account, _ = _money_book(session)
    import_statement(session, SYS, account.id, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31),
                     operations=[])
    session.commit()
    return f"/api/v1/accounts/{account.id}/statements"


def _statement_report(session: Session, client: TestClient) -> str:
    # Отчёт ноябрьской выписки: шесть счётчиков и total — целые, доли — строки с четырьмя знаками.
    _, statement = _money_book(session)
    session.commit()
    return f"/api/v1/statements/{statement.id}/report"


def _operations(session: Session, client: TestClient) -> str:
    # Первая по дню операция разнесена: allocations непуст, у строки разноски order_id — строка, invoice_id и rule —
    # null; у самой операции заданы все поля контрагента.
    _money_book(session)
    session.commit()
    return "/api/v1/operations"


def _invoices(session: Session, client: TestClient) -> str:
    # Первым идёт счёт по этапу, выставленный и с напоминанием: payment_stage_id, due_date и last_reminder_on — строки.
    make_shop(session)
    order = make_order(session, "F-9")
    stages = replace_payment_stages(session, SYS, order.id, [
        PaymentStageInput("Аванс", D("0.3"), date(2026, 11, 10)),
        PaymentStageInput("Окончательный расчёт", D("0.7"), date(2026, 12, 15)),
    ])
    invoice = create_stage_invoice(session, SYS, stages[0].id, issued_on=date(2026, 11, 2))
    issue_invoice(session, SYS, invoice.id)
    queue_reminder(session, SYS, invoice.id, subject="Напоминание об оплате", body="Просим оплатить счёт.")
    create_invoice(session, SYS, order.id, amount=D("1000.00"), issued_on=date(2026, 11, 20))
    session.commit()
    return "/api/v1/invoices"


def _allocation_rules(session: Session, client: TestClient) -> str:
    # Первое правило задаёт все условия и заказ: direction, counterparty_tax_id, purpose_contains и order_id — строки.
    # Отключённое правило список отдаёт тоже.
    make_shop(session)
    order = make_order(session, "F-10")
    create_rule(session, SYS, name="Металл по заказу", category=MoneyCategory.MATERIALS,
                counterparty_tax_id="0011223344", purpose_contains="металл", direction=MoneyDirection.OUT,
                order_id=order.id, position=1)
    rent = create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id="0055667788",
                       position=2)
    deactivate_rule(session, SYS, rent.id)
    session.commit()
    return "/api/v1/allocation-rules"


def _shop(session: Session, client: TestClient) -> str:
    # Цех с перерывом и датой старта: started_on — строка, unpaid_breaks — список пар «ЧЧ:ММ».
    make_shop(session)
    set_started_on(session, SYS, date(2026, 10, 1))
    session.commit()
    return "/api/v1/shop"


def _holidays(session: Session, client: TestClient) -> str:
    # Праздники по возрастанию дня; у строки только day и name, поля id нет.
    add_holiday(session, SYS, day=date(2026, 11, 4), name="Демонстрационный праздник")
    add_holiday(session, SYS, day=date(2027, 1, 1), name="Новый год")
    session.commit()
    return "/api/v1/holidays"


def _coefficients(session: Session, client: TestClient) -> str:
    # История по возрастанию valid_from; доли — строки с четырьмя знаками, вторая запись — не целый процент.
    add_coefficients(session, SYS, valid_from=date(2026, 1, 1), payroll_charges=D("0.30"), overhead=D("0.45"))
    add_coefficients(session, SYS, valid_from=date(2026, 7, 1), payroll_charges=D("0.302"), overhead=D("0.50"))
    session.commit()
    return "/api/v1/coefficients"


def _workers(session: Session, client: TestClient) -> str:
    # Работники по табельному номеру на участках фикстуры sections.json; первый не в архиве: archived_at — null.
    _fixed_sections(session)
    create_worker(session, SYS, full_name="Демо-Алексеев И.И.", personnel_no="00-001", section_id=SECTION_IDS[0])
    create_worker(session, SYS, full_name="Демо-Белов П.П.", personnel_no="00-002", section_id=SECTION_IDS[1])
    session.commit()
    return "/api/v1/workers"


def _piece_rates(session: Session, client: TestClient) -> str:
    # Расценки участка свежими сверху: сервер сортирует по valid_from убыванием, вставка — в обратном порядке.
    section = make_section(session)
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 10, 1), unit="т", rate=D("5000"))
    add_piece_rate(session, SYS, section_id=section.id, valid_from=date(2026, 11, 1), unit="т", rate=D("5500"))
    session.commit()
    return f"/api/v1/sections/{section.id}/piece-rates"


def _pay_rates(session: Session, client: TestClient) -> str:
    # Ставки работника свежими сверху: с ноября почасовая вместо оклада; scheme — строка, amount — сумма строкой.
    worker = make_worker(session, make_section(session), PayScheme.SALARY, D("80000"), valid_from=date(2026, 1, 1))
    add_pay_rate(session, SYS, worker_id=worker.id, valid_from=date(2026, 11, 1), scheme=PayScheme.HOURLY,
                 amount=D("420"))
    session.commit()
    return f"/api/v1/workers/{worker.id}/pay-rates"


def _actions(session: Session, client: TestClient) -> str:
    # Действия по имени; первым идёт account.create — не для агентов: never и stage — null. Фикстура — выборка
    # реестра в том же порядке, ступени 0 и 2 у неё те же, что здесь.
    set_stage(session, SYS, "allocation.run", 0)
    set_stage(session, SYS, "reminder.send", 2)
    session.commit()
    return "/api/v1/actions"


def _worker_me(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    worker = make_worker(session, session.get(Section, SECTION_IDS[0]), PayScheme.HOURLY, D("400"))
    token = make_worker_token(session, worker)
    client.headers["Authorization"] = f"Bearer {token}"
    session.commit()
    return "/api/v1/worker/me"


def _worker_sign_in(session: Session, client: TestClient) -> tuple[str, dict]:
    make_shop(session)
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    scope = StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None)
    badge, _ = issue_badge(session, SYS, scope=scope, worker_id=worker.id, now=datetime.now(timezone.utc))
    session.commit()
    return "POST /api/v1/worker/sign-in", {"badge": badge}


def _tablet_roster(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    worker = make_worker(session, sec, PayScheme.HOURLY, D("400"))
    scope = StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None)
    issue_badge(session, SYS, scope=scope, worker_id=worker.id, now=datetime.now(timezone.utc))
    set_pin(session, SYS, scope=scope, worker_id=worker.id, pin="1234", now=datetime.now(timezone.utc))
    raw_tablet = make_tablet_token(session, sec, label="Планшет-1")
    client.headers["Authorization"] = f"Bearer {raw_tablet}"
    session.commit()
    return "/api/v1/worker/tablet/roster"


def _tablet_pin(session: Session, client: TestClient) -> tuple[str, dict]:
    make_shop(session)
    make_coefficients(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    worker = make_worker(session, sec, PayScheme.HOURLY, D("400"))
    scope = StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None)
    set_pin(session, SYS, scope=scope, worker_id=worker.id, pin="1234", now=datetime.now(timezone.utc))
    order = make_order(session, "F-1", active=True)
    today = worker_app.shop_today(session, datetime.now(timezone.utc))
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            sec.id,
            EntrySource.PHONE,
            started_at=datetime.combine(today, time(8, 0), tzinfo=timezone.utc),
            ended_at=datetime.combine(today, time(16, 0), tzinfo=timezone.utc),
        ),
    )
    raw_tablet = make_tablet_token(session, sec, label="Планшет-1")
    client.headers["Authorization"] = f"Bearer {raw_tablet}"
    session.commit()
    return "POST /api/v1/worker/tablet/pin", {"personnel_no": worker.personnel_no, "pin": "1234"}


def _worker_orders(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    order = make_order(session, "F-1", active=True)
    with acting(session, SYS):
        order.mass_t = D("12.500")
        session.flush()
    replace_order_sections(session, SYS, order.id, [
        OrderSectionInput(SECTION_IDS[0], 1, D("100"), D("400"), D("10.500"), "т", date(2026, 11, 2), date(2026, 11, 13)),
    ])
    worker = make_worker(session, session.get(Section, SECTION_IDS[0]), PayScheme.HOURLY, D("400"))
    token = make_worker_token(session, worker)
    client.headers["Authorization"] = f"Bearer {token}"
    session.commit()
    return "/api/v1/worker/orders"


def _worker_order(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    order = make_order(session, "F-1", active=True)
    with acting(session, SYS):
        order.mass_t = D("12.500")
        session.flush()
    replace_order_sections(session, SYS, order.id, [
        OrderSectionInput(SECTION_IDS[0], 1, D("100"), D("400"), D("10.500"), "т", date(2026, 11, 2), date(2026, 11, 13)),
    ])
    worker = make_worker(session, session.get(Section, SECTION_IDS[0]), PayScheme.HOURLY, D("400"))
    token = make_worker_token(session, worker)
    client.headers["Authorization"] = f"Bearer {token}"
    session.commit()
    return f"/api/v1/worker/orders/{order.id}"


def _worker_summary(session: Session, client: TestClient) -> str:
    make_shop(session)
    make_coefficients(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    worker = make_worker(session, sec, PayScheme.PIECE, D("0"), valid_from=date(2026, 1, 1))
    add_piece_rate(session, SYS, section_id=sec.id, valid_from=date(2026, 1, 1), unit="т", rate=D("450"))
    order = make_order(session, "F-1", active=True)
    with acting(session, SYS):
        sec.auto_approve = True
        session.flush()
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            sec.id,
            EntrySource.PHONE,
            started_at=datetime.combine(ON, time(8, 0), tzinfo=timezone.utc),
            ended_at=datetime.combine(ON, time(12, 0), tzinfo=timezone.utc),
        ),
        now=datetime.combine(ON, time(12, 0), tzinfo=timezone.utc),
    )
    with acting(session, SYS):
        sec.auto_approve = False
        session.flush()
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            sec.id,
            EntrySource.PHONE,
            started_at=datetime.combine(ON, time(13, 0), tzinfo=timezone.utc),
            ended_at=datetime.combine(ON, time(15, 0), tzinfo=timezone.utc),
        ),
        now=datetime.combine(ON, time(15, 0), tzinfo=timezone.utc),
    )
    with acting(session, SYS):
        sec.auto_approve = True
        session.flush()
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            sec.id,
            EntrySource.PHONE,
            work_date=ON,
            quantity=D("4.000"),
        ),
        now=datetime.combine(ON, time(15, 0), tzinfo=timezone.utc),
    )
    token = make_worker_token(session, worker)
    client.headers["Authorization"] = f"Bearer {token}"
    session.commit()
    return f"/api/v1/worker/summary?on={ON.isoformat()}"


def _time_entries(session: Session, client: TestClient) -> str:
    make_shop(session)
    make_coefficients(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    worker = make_worker(session, sec, PayScheme.HOURLY, D("400"))
    order = make_order(session, "F-1", active=True)
    submit_time_entry(
        session,
        SYS,
        TimeEntryInput(
            uuid4(),
            worker.id,
            order.id,
            sec.id,
            EntrySource.MASTER,
            started_at=datetime.combine(ON, time(8, 0), tzinfo=timezone.utc),
            ended_at=datetime.combine(ON, time(16, 0), tzinfo=timezone.utc),
        ),
    )
    session.commit()
    return f"/api/v1/time-entries?section_id={sec.id}&work_date={ON.isoformat()}"


def _tablets(session: Session, client: TestClient) -> str:
    make_shop(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    scope = StaffScope(role=UserRole.OWNER, section_id=None, worker_id=None)
    from bulat.services.worker_auth import enroll_tablet
    enroll_tablet(session, SYS, scope=scope, section_id=sec.id, label="Планшет-1", now=datetime.now(timezone.utc))
    session.commit()
    return "/api/v1/tablets"


def _badge(session: Session, client: TestClient) -> tuple[str, dict]:
    make_shop(session)
    _fixed_sections(session)
    sec = session.get(Section, SECTION_IDS[0])
    worker = make_worker(session, sec, PayScheme.HOURLY, D("400"))
    session.commit()
    return f"POST /api/v1/workers/{worker.id}/badge", {}


def _cutting_plan(session: Session, client: TestClient) -> str:
    # Черновик с актуальным планом без применения: две группы проката (12 300 мм со стыком и две позиции, дающие
    # два одинаковых хлыста) и одна листовая; правила — demo_rules(), бюджет — 2 с через BULAT_CUTTING_BUDGET_SECONDS.
    make_shop(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    order = make_order(session, "F-11")
    replace_order_parts(session, SYS, order.id, [
        PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12_300, 1, D("254.49"), (("ФС1", 1),)),
        PartLine(2, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 8_400, 1, D("173.80"), (("ФС1", 1),)),
        PartLine(3, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 7_450, 2, D("154.14"), (("ФС1", 2),)),
        PartLine(4, "Швеллер 20П", "ГОСТ 8240-97", "С255", 6_020, 2, D("110.77"), (("П2", 2),)),
        PartLine(5, "Швеллер 20П", "ГОСТ 8240-97", "С255", 5_950, 2, D("109.48"), (("П1", 2),)),
        PartLine(6, "-20x400", "ГОСТ 19903-2015", "С355", 400, 4, D("25.12"), (("К1", 4),)),
    ])
    old_budget = os.environ.get("BULAT_CUTTING_BUDGET_SECONDS")
    os.environ["BULAT_CUTTING_BUDGET_SECONDS"] = "2"
    try:
        compute_cutting_plan(session, SYS, order.id)
    finally:
        if old_budget is None:
            os.environ.pop("BULAT_CUTTING_BUDGET_SECONDS", None)
        else:
            os.environ["BULAT_CUTTING_BUDGET_SECONDS"] = old_budget
    session.commit()
    return f"/api/v1/orders/{order.id}/cutting-plan"


def _material_rules(session: Session, client: TestClient) -> str:
    make_shop(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    session.commit()
    return "/api/v1/settings/material-rules"


def _seed_tariffs(session: Session) -> None:
    for class_name, price, description in (
        ("Класс А", "42000.00", "Типовые узлы"),
        ("Класс Б", "54500.00", "Усложнённые узлы"),
    ):
        add_tariff(
            session, SYS, product_type=TONNAGE["product_type"], class_name=class_name,
            description=description, valid_from=date(2026, 11, 1), price_per_t=D(price),
        )


def _seed_quote_operations(session: Session) -> tuple[str, str]:
    # UUID операций служат ключами references.operations в карточке заявки.
    cutting = Operation(
        id=UUID("75a92937-dff1-4bb8-81fe-ffecd043920e"),
        name="Раскрой листа", mode=OperationMode.PER_LOAD, position=1,
    )
    bending = Operation(
        id=UUID("b5509815-d209-41af-a269-df51c1ad1673"),
        name="Гибка пластин", mode=OperationMode.PER_PIECE, position=2,
    )
    with acting(session, SYS, action="operation.create"):
        session.add_all([cutting, bending])
        session.flush()
    for operation, hour_price, default_minutes in [(cutting, "3600.00", "4.00"), (bending, "2400.00", "1.25")]:
        add_operation_rate(
            session, SYS, operation_id=operation.id, valid_from=date(2026, 11, 1),
            hour_price=D(hour_price), default_minutes=D(default_minutes),
        )
    return str(cutting.id), str(bending.id)


def _inquiry_tonnage(session: Session, client: TestClient) -> str:
    make_shop(session)
    _seed_tariffs(session)
    set_material_rules(session, SYS, rules_to_json(demo_rules()))
    session.commit()
    header = {
        "number": "ДЕМО-15-1", "inquiry_date": ON.isoformat(), "title": "Опоры навеса",
        "reply_due": "2026-11-26", "note": "Демо-заявка по ведомости",
    }
    path = create_inquiry(client, **header)
    inquiry_id = UUID(path.rsplit("/", 1)[1])
    replace_inquiry_parts(session, SYS, inquiry_id, [
        PartLine(1, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 12_300, 1, D("254.49"), (("ОП1", 1),)),
        PartLine(2, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 8_400, 2, D("173.80"), (("ОП1", 1), ("ОП2", 1))),
        PartLine(3, "Труба 140x140x5", "ГОСТ 30245-2003", "С355", 5_950, 2, D("123.11"), (("СВ1", 2),)),
    ])
    revision = session.get(Inquiry, inquiry_id).revision
    set_inquiry_metal(
        session, SYS, inquiry_id, mode=MetalMode.CUSTOMER, variant="splice", revision=revision, manual_amount=None,
    )
    with pytest.MonkeyPatch.context() as patch:
        patch.setenv("BULAT_CUTTING_BUDGET_SECONDS", "2")
        plan = compute_inquiry_cutting(session, SYS, inquiry_id)
    splice = next(variant for variant in plan.data["variants"] if variant["key"] == "splice")
    assert splice["splices"] > 0
    session.commit()

    by_parts = {**TONNAGE, "mass_source": "parts", "mass_t": None}
    expect(update_inquiry(client, path, **header, positions=[
        {**by_parts, "title": "Стойки", "alt_class_name": "Класс Б", "marks": ["ОП1", "ОП2"]},
        {**by_parts, "title": "Связи", "marks": ["СВ1"]},
    ], other_lines=[
        {"kind": "logistics", "note": "Перевозка опор", "amount": "3500.00"},
        {"kind": "purchased", "note": "Комплект крепежа", "amount": "1800.00"},
    ]))
    assert expect(client.post(f"{path}/submit"))["status"] == "review"
    return path


def _inquiry_operations(session: Session, client: TestClient) -> str:
    make_shop(session)
    cutting_id, bending_id = _seed_quote_operations(session)
    session.commit()
    header = {
        "number": "ДЕМО-15-2", "inquiry_date": "2026-11-22", "title": "Партия монтажных пластин",
        "reply_due": "2026-11-27",
    }
    path = create_inquiry(client, **header)
    expect(update_inquiry(client, path, **header, positions=[{
        "method": "operations", "title": "Пластины", "quantity": 24,
        "lines": [
            {"operation_id": cutting_id, "loads": 2, "program_minutes": "28.00", "program_origin": "program"},
            {"operation_id": bending_id, "program_minutes": "3.50", "program_origin": "expert",
             "setup_minutes": "15.00", "setup_origin": "expert"},
        ],
        "fixture_amount": "2100.00", "material_mode": "shop", "material_amount": "8400.00",
        "compare_quantities": [48, 96],
    }], other_lines=[{"kind": "logistics", "note": "Упаковка и перевозка", "amount": "1600.00"}]))
    return path


def _inquiries(session: Session, client: TestClient) -> str:
    _inquiry_tonnage(session, client)
    _inquiry_operations(session, client)
    return INQUIRIES_PATH


def _offers(session: Session, client: TestClient) -> str:
    make_shop(session)
    legal = make_legal_entity(session)
    set_legal_requisites(session, SYS, legal.id, FULL_LEGAL_REQUISITES)
    _seed_tariffs(session)
    session.commit()
    path = _create_priced_inquiry(client, inquiry_date=ON.isoformat(), legal_entity_id=legal.id)
    submit(client, path)
    confirm(client, path, expect(client.get(path)))
    response = client.post(f"{path}/offers", json={})
    assert response.status_code == 201, response.text
    return f"{path}/offers"


def _inquiry_intake(session: Session, client: TestClient) -> str:
    make_shop(session)
    path = create_inquiry(client)
    response = upload_project(client, path)
    assert response.status_code == 201, response.text
    return f"{path}/intake"


def _tariffs(session: Session, client: TestClient) -> str:
    _seed_tariffs(session)
    session.commit()
    return "/api/v1/settings/tariffs"


def _quote_operations(session: Session, client: TestClient) -> str:
    _seed_quote_operations(session)
    session.commit()
    return "/api/v1/settings/operations"


def _load_factor(session: Session, client: TestClient) -> str:
    make_shop(session)
    session.commit()
    return "/api/v1/settings/load-factor"


def _metal_markup(session: Session, client: TestClient) -> str:
    make_shop(session)
    session.commit()
    return "/api/v1/settings/metal-markup"


# Имя файла фикстуры кабины → подготовка данных; возвращает путь GET или "POST <путь>" для входа.
FIXTURE_ROUTES: dict[str, Callable[[Session, TestClient], str | tuple[str, dict]]] = {
    "accounts.json": _accounts,
    "actions.json": _actions,
    "allocation-rules.json": _allocation_rules,
    "auth-me.json": _auth_me,
    "badge.json": _badge,
    "coefficients.json": _coefficients,
    "cost-lines.json": _cost_lines,
    "counterparties.json": _counterparties,
    "cutting-plan.json": _cutting_plan,
    "deals.json": _deals,
    "decisions.json": _decisions,
    "economics.json": _economics,
    "feed.json": _feed,
    "holidays.json": _holidays,
    "inquiries.json": _inquiries,
    "inquiry-operations.json": _inquiry_operations,
    "inquiry-intake.json": _inquiry_intake,
    "inquiry-tonnage.json": _inquiry_tonnage,
    "invoices.json": _invoices,
    "legal-entities.json": _legal_entities,
    "load-factor.json": _load_factor,
    "login.json": _login,
    "material-rules.json": _material_rules,
    "metal-markup.json": _metal_markup,
    "money-profit.json": _money_profit,
    "morning.json": _morning,
    "offers.json": _offers,
    "operations.json": _operations,
    "order.json": _order,
    "order-types.json": _order_types,
    "assignable-users.json": _assignable_users,
    "order-material.json": _order_material,
    "order-sections.json": _order_sections,
    "pay-rates.json": _pay_rates,
    "payment-stages.json": _payment_stages,
    "piece-rates.json": _piece_rates,
    "quote-operations.json": _quote_operations,
    "reports-orders.json": _reports_orders,
    "sections.json": _sections,
    "setup.json": _setup,
    "sections-load.json": _sections_load,
    "shop.json": _shop,
    "statement-report.json": _statement_report,
    "statements.json": _statements,
    "tablet-pin.json": _tablet_pin,
    "tablet-roster.json": _tablet_roster,
    "tablets.json": _tablets,
    "tariffs.json": _tariffs,
    "time-entries.json": _time_entries,
    "worker-me.json": _worker_me,
    "worker-order.json": _worker_order,
    "worker-orders.json": _worker_orders,
    "worker-sign-in.json": _worker_sign_in,
    "worker-summary.json": _worker_summary,
    "workers.json": _workers,
}


def shape(value, path="$"):
    if isinstance(value, dict):
        return {key: shape(item, f"{path}.{key}") for key, item in value.items()}
    if isinstance(value, list):
        if not value:
            return []
        # Форма списка — форма первого элемента; каждый следующий элемент сверяется с ней.
        first = shape(value[0], f"{path}[0]")
        for index, item in enumerate(value[1:], start=1):
            _same_shape(first, shape(item, f"{path}[{index}]"), f"{path}[{index}]")
        return [first]
    if value is None:
        return None
    if isinstance(value, bool):
        return bool
    if isinstance(value, int):
        return int
    if isinstance(value, float):
        return float
    if isinstance(value, str):
        return str
    raise TypeError(f"unexpected json value: {type(value).__name__}")


def _same_shape(first, other, path: str) -> None:
    # null совместим с любым типом, пустой список — с любым списком: формы значения у них нет.
    if first is None or other is None:
        return
    if isinstance(first, dict) and isinstance(other, dict):
        odd = sorted(first.keys() ^ other.keys())
        if odd:
            pytest.fail(f"{path}.{odd[0]}: поле есть не у всех элементов списка")
        for key in first:
            _same_shape(first[key], other[key], f"{path}.{key}")
    elif isinstance(first, list) and isinstance(other, list):
        if first and other:
            _same_shape(first[0], other[0], f"{path}[0]")
    elif first != other:
        pytest.fail(f"{path}: {other!r} вместо {first!r} первого элемента списка")


_OPTIONAL_LISTS = frozenset({
    "uncuttable",  # В применимом плане нет нераскраиваемых позиций.
    "comparisons",  # Для тоннажа нет сравнения тиражей.
    "marks",  # У заявки без ведомости список марок пуст.
    "unassigned_marks",  # Все марки могут быть распределены по позициям.
    "work",  # В расчёте может не быть строк работ.
    "missing",  # У сделанного шага чеклиста недостающих кодов нет.
    "need",  # Без ведомости и актуального плана нет потребности по раскрою.
    "elements",  # У заявки с ведомостью деталей нет элементов КМ.
})


def _empty_lists(tree, path="$") -> list[str]:
    if isinstance(tree, dict):
        return [
            hit
            for key, item in tree.items()
            if key not in _OPTIONAL_LISTS
            for hit in _empty_lists(item, f"{path}.{key}")
        ]
    if isinstance(tree, list):
        return [path] if not tree else _empty_lists(tree[0], f"{path}[0]")
    return []


@pytest.mark.parametrize("name", sorted(FIXTURE_ROUTES))
def test_web_fixture_shape(name, session, client):
    fixture = json.loads((FIXTURES / name).read_text(encoding="utf-8"))
    res = FIXTURE_ROUTES[name](session, client)
    if isinstance(res, tuple):
        route, body = res
        response = client.post(route.removeprefix("POST "), json=body)
    elif res.startswith("POST "):
        route = res
        response = client.post(res.removeprefix("POST "), json={"login": LOGIN, "password": PASSWORD})
    else:
        route = res
        response = client.get(res)
    assert response.status_code == 200 or response.status_code == 201, response.text
    body = response.json()
    if name == "offers.json":
        # The UI groups example rows by scenario. GET returns the rows as a list.
        assert set(fixture) == {"versions", "samples"}
        draft, = body
        for rows in fixture.values():
            assert rows
            for row in rows:
                _same_shape(shape(draft), shape(row), f"{name}.{row['id']}")
        sample = next(row for row in fixture["samples"] if row["status"] == "draft")
        assert sample["missing"] == draft["missing"]
        assert sample["warnings"] == draft["warnings"]
        return
    if name == "inquiry-intake.json":
        # PDF recognition produces heterogeneous tables and page-indexed vision data.
        # Validate the whole wire model, including fields with defaults, and the raw
        # table/row fields which the route intentionally exposes as dictionaries.
        view = InquiryIntakeView.model_validate_json(json.dumps(fixture), strict=True)
        assert view.model_dump(mode="json") == fixture
        assert fixture.keys() == body.keys()
        reference = body["tables"][0]
        assert view.tables and reference["rows"]
        for table in view.tables:
            # A recognizer attaches total_cells only when the source has a totals row.
            header = {k: v for k, v in table.items() if k not in {"total_cells", "rows"}}
            reference_header = {k: v for k, v in reference.items() if k not in {"total_cells", "rows"}}
            _same_shape(shape(reference_header), shape(header), f"{name}.{table['id']}")
            if "total_cells" in table:
                assert all(isinstance(cell, str) for cell in table["total_cells"])
            assert table["rows"]
            for row in table["rows"]:
                _same_shape(shape(reference["rows"][0]), shape(row), f"{name}.{row['id']}")
        return
    if name == "inquiries.json":
        assert {row["number"]: row["revision"] for row in fixture} == {
            row["number"]: row["revision"] for row in body
        }
    if name in {"inquiry-tonnage.json", "inquiry-operations.json"}:
        assert fixture["inquiry"]["revision"] == body["inquiry"]["revision"]
        for card in (fixture, body):
            assert card["metal"]["manual_amount"] is None
            assert card["inquiry"]["metal_manual_amount"] is None
            assert "metal_manual" not in {line["label"] for line in card["quote"]["metal"]}
        assert fixture["metal"]["need_total_t"] == body["metal"]["need_total_t"]
        assert fixture["marks"] == body["marks"]
    if name == "deals.json":
        assert fixture["stages"] == body["stages"]
        stable_fields = (
            "kind",
            "number",
            "title",
            "counterparty_name",
            "amount",
            "stage",
            "ready_by",
            "responsible_name",
            "order_type_name",
            "paid_share",
        )
        assert [{k: row[k] for k in stable_fields} for row in fixture["deals"]] == [
            {k: row[k] for k in stable_fields} for row in body["deals"]
        ]
        other_fixtures = {
            p.name: p.read_text(encoding="utf-8")
            for p in FIXTURES.glob("*.json")
            if p.name != name
        }
        for row in fixture["deals"]:
            hits = [other for other, text in other_fixtures.items() if row["id"] in text]
            assert not hits, f"deals.json id {row['id']} collides with {hits}"
    expected, actual = shape(fixture, f"{name}: $"), shape(body, f"{route}: $")
    # Пустой список не показывает форму элемента: фикстура и подготовка обязаны быть непустыми.
    assert _empty_lists(expected) == [], name
    assert _empty_lists(actual) == [], name
    assert expected == actual


def test_every_fixture_has_route():
    # Сверка параметризована по FIXTURE_ROUTES: JSON фикстуры без маршрута не сверялся бы вовсе.
    assert {p.name for p in FIXTURES.glob("*.json")} == set(FIXTURE_ROUTES)


def test_web_categories_match_enum():
    # Категории разноски кабины идут по порядку MoneyCategory сервера: значения вынимаются из литерала MONEY_CATEGORIES.
    literal = re.search(r"MONEY_CATEGORIES\s*=\s*\[(.*?)\]", CATEGORIES_TS.read_text(encoding="utf-8"), re.S)
    assert literal is not None, CATEGORIES_TS
    assert re.findall(r'"([a-z_]+)"', literal.group(1)) == [c.value for c in MoneyCategory]
