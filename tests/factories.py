from datetime import date, datetime, time, timezone
from decimal import Decimal as D
from uuid import uuid4

from bulat.domain import AccountKind, CostKind, CostLine, EntrySource, PayScheme, OrderStatus, TaskStatus, TokenKind, UserRole
from bulat.db.models import ApiToken, ShopSettings, User, WorkTask
from bulat.journal import Actor, acting
from bulat.security import new_token, token_hash
from bulat.services.users import HUMAN_TOKEN_TTL, add_user, issue_agent_token
from bulat.services.orders import create_order
from bulat.services.orders import add_order_cost, complete_order_section, replace_cost_lines, replace_order_sections, OrderSectionInput, set_order_status
from bulat.services.time_entries import TimeEntryInput, submit_time_entry
from bulat.services.accounts import create_account
from bulat.services.settings import (
    add_coefficients,
    add_pay_rate,
    create_counterparty,
    create_legal_entity,
    create_section,
    create_worker,
    upsert_shop,
)


SYS = Actor("system", "test")


def make_user(s, login, role, *, section_id=None, worker_id=None, password=None) -> User:
    # Демо-пользователь без имени человека: отображаемое имя — сам логин.
    return add_user(s, SYS, login=login, display_name=login, role=UserRole(role), section_id=section_id,
                    worker_id=worker_id, password=password)


def make_human_token(s, user) -> str:
    # Как вход (services.users.login), но без пароля: у пользователя фабрики пароля может не быть.
    raw = new_token(TokenKind.HUMAN)
    created = datetime.now(timezone.utc)
    token = ApiToken(token_hash=token_hash(raw), kind=TokenKind.HUMAN, user_id=user.id, created_at=created,
                     expires_at=created + HUMAN_TOKEN_TTL)
    with acting(s, Actor("human", user.login), action="auth.login"):
        s.add(token)
        s.flush()
    return raw


def make_agent_token(s, name) -> str:
    raw, _ = issue_agent_token(s, SYS, name)
    return raw


def make_bank_account(s, entity, number="00702810000000000001"):
    return create_account(s, SYS, name="Банк Демо", kind=AccountKind.BANK, legal_entity_id=entity.id, number=number)


def make_cash_account(s, entity=None):
    return create_account(s, SYS, name="Касса Демо", kind=AccountKind.CASH, legal_entity_id=entity.id if entity else None)


def make_shop(s):
    return upsert_shop(
        s,
        SYS,
        name="Тест-цех",
        timezone="Europe/Moscow",
        unpaid_breaks=[(time(12), time(13))],
    )


def _ensure_shop(s):
    if s.get(ShopSettings, 1) is None:
        make_shop(s)


def make_coefficients(s):
    return add_coefficients(
        s,
        SYS,
        valid_from=date(2026, 1, 1),
        payroll_charges=D("0.30"),
        overhead=D("0.50"),
    )


def make_legal_entity(s):
    _ensure_shop(s)
    return create_legal_entity(
        s,
        SYS,
        name="ООО Демо",
        tax_id="0012345673",
        tax_branch_code="001601001",
        vat_mode="vat",
    )


def make_counterparty(s):
    _ensure_shop(s)
    return create_counterparty(s, SYS, name="Клиент Демо", tax_id="0098765437")


def make_section(s, name="Сборка", **kw):
    defaults = dict(
        position=1,
        people=4,
        shift_hours=D("8"),
        workdays={0, 1, 2, 3, 4},
        auto_approve=False,
        planned_rate=D("450"),
    )
    defaults.update(kw)
    return create_section(s, SYS, name=name, **defaults)


def make_worker(s, section, scheme, amount, valid_from=date(2026, 1, 1)):
    worker = create_worker(
        s,
        SYS,
        full_name="Тестовый работник",
        personnel_no=f"T-{uuid4().hex[:12]}",
        section_id=section.id,
    )
    add_pay_rate(s, SYS, worker_id=worker.id, valid_from=valid_from, scheme=scheme, amount=amount)
    return worker


def make_order(s, number="T-1", price_net=D("1000000"), estimate_date=date(2026, 11, 1), *, active=False):
    entity = make_legal_entity(s)
    counterparty = make_counterparty(s)
    order = create_order(
        s,
        SYS,
        number=number,
        legal_entity_id=entity.id,
        counterparty_id=counterparty.id,
        title="Тестовый заказ",
        price_net=price_net,
        vat_rate=D("0.20"),
        estimate_date=estimate_date,
    )
    if active:
        set_order_status(s, SYS, order.id, OrderStatus.ACTIVE)
    return order


def make_task(session, worker, section, *, order=None, task_date, status=TaskStatus.ISSUED, **fields):
    values = dict(worker_id=worker.id, section_id=section.id, order_id=order.id if order else None,
                  task_date=task_date, status=status, position=1, text="Собрать раму")
    with acting(session, SYS):
        task = WorkTask(**(values | fields))
        session.add(task)
        session.flush()
    return task


def make_worked_example(s):
    # Синтетический демо-пример: ИНН начинаются с 00, данные не относятся к реальному цеху.
    make_coefficients(s)
    zag = make_section(s, "ZAG", auto_approve=True, planned_rate=D("400"))
    sb = make_section(s, "SB", position=2, auto_approve=True, planned_rate=D("450"))
    worker = make_worker(s, zag, PayScheme.HOURLY, D("400"))
    order = make_order(s, number="WORKED-1")
    replace_order_sections(s, SYS, order.id, [
        OrderSectionInput(zag.id, 1, D("100"), D("400"), None, None, date(2026, 11, 2), date(2026, 11, 13)),
        OrderSectionInput(sb.id, 2, D("200"), D("450"), D("10"), "т", date(2026, 11, 10), date(2026, 11, 29)),
    ])
    replace_cost_lines(s, SYS, order.id, [
        CostLine(CostKind.MATERIALS, D("300000")),
        CostLine(CostKind.PURCHASED, D("20000")),
        CostLine(CostKind.SUBCONTRACT, D("60000")),
        CostLine(CostKind.LOGISTICS, D("15000")),
    ])
    set_order_status(s, SYS, order.id, OrderStatus.ACTIVE)
    for day in range(11):
        submit_time_entry(s, SYS, TimeEntryInput(uuid4(), worker.id, order.id, zag.id, EntrySource.TABLET, work_date=date(2026, 11, 2 + day), hours=D("10")))
    for day in range(10):
        submit_time_entry(s, SYS, TimeEntryInput(uuid4(), worker.id, order.id, sb.id, EntrySource.TABLET, work_date=date(2026, 11, 10 + day), hours=D("10"), quantity=D("0.4")))
    complete_order_section(s, SYS, order.id, zag.id, completed_at=datetime.fromisoformat("2026-11-15T12:00:00+03:00"))
    add_order_cost(s, SYS, order.id, kind=CostKind.MATERIALS, amount=D("310000"), day=date(2026, 11, 12))
    return order

def make_worker_token(s, worker) -> str:
    from bulat.journal import acting, Actor
    from bulat.services.users import WORKER_TOKEN_TTL
    
    raw = new_token(TokenKind.WORKER)
    with acting(s, Actor("worker", str(worker.personnel_no)), action="worker.sign_in"):
        s.add(ApiToken(
            token_hash=token_hash(raw),
            kind=TokenKind.WORKER,
            worker_id=worker.id,
            expires_at=datetime.now(timezone.utc) + WORKER_TOKEN_TTL
        ))
        s.flush()
    return raw

def make_tablet_token(s, section, label="Планшет участка") -> str:
    from bulat.services.users import TABLET_TOKEN_TTL
    from bulat.journal import acting, Actor
    raw = new_token(TokenKind.TABLET)
    with acting(s, Actor("system", "test"), action="test"):
        s.add(ApiToken(
            token_hash=token_hash(raw),
            kind=TokenKind.TABLET,
            section_id=section.id,
            label=label,
            expires_at=datetime.now(timezone.utc) + TABLET_TOKEN_TTL
        ))
        s.flush()
    return raw
