from collections import Counter
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import func, select, text

from bulat.api.routers.money import profit_payload
from bulat.country.ru import RU
from bulat.db.models import (
    Counterparty, JournalEntry, LegalEntity, MoneyAccount, MoneyOperation, MoneyStatement, Order, OrderSection, OrderType, PayRate,
    Section, ShopSettings, TimeEntry, User, Worker,
)
from bulat.demo import seed_demo
from bulat.domain import AccountKind, EntryStatus, MoneyCategory, OrderStatus, PayScheme, UserRole
from bulat.errors import DemoRefused
from bulat.journal import Actor
from bulat.profit import Period
from bulat.services.allocation import statement_report
from bulat.services.invoices import invoice_paid, list_invoices, payment_state
from bulat.services.orders import complete_order_section
from bulat.services.profit import profit_report
from bulat.services.reports import order_economics_on, sections_load


TODAY = date(2026, 11, 20)


def _forecasts(session):
    return {order.number: order_economics_on(session, order.id, TODAY).forecast_total
            for order in session.scalars(select(Order))}


def test_seed_refuses_when_orders_exist(session):
    seed_demo(session, today=TODAY)
    with pytest.raises(DemoRefused):
        seed_demo(session, today=TODAY)
    # Отказ — первое действие засева: второй вызов ничего не добавил.
    assert session.scalar(select(func.count()).select_from(Order)) == 8


def test_seed_is_deterministic(session):
    nested = session.begin_nested()
    seed_demo(session, today=TODAY, seed=11)
    first = _forecasts(session)
    first_profit = profit_payload(profit_report(session, TODAY))
    first_users = _users(session)
    nested.rollback()
    seed_demo(session, today=TODAY, seed=11)
    # Те же данные — те же числа до последнего знака (порядок строк в отчёте не влияет на сумму).
    assert _forecasts(session) == first
    assert profit_payload(profit_report(session, TODAY)) == first_profit
    # И те же пользователи: логин, имя, роль, участок и работник (через табельный номер — id работников новые).
    assert _users(session) == first_users


def _users(session):
    personnel = {worker.id: worker.personnel_no for worker in session.scalars(select(Worker))}
    sections = {section.id: section.name for section in session.scalars(select(Section))}
    return sorted((user.login, user.display_name, user.role, sections.get(user.section_id), personnel.get(user.worker_id),
                   user.password_hash)
                  for user in session.scalars(select(User)))


def test_seed_creates_demo_users(session, monkeypatch):
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    monkeypatch.setenv("BULAT_DEMO_PASSWORD", "ignored-without-flag")
    monkeypatch.setenv("BULAT_DEMO_PIN", "543210")
    summary = seed_demo(session, today=TODAY)
    users = session.scalars(select(User)).all()
    assert summary.users == len(users) == 10
    assert Counter(user.role for user in users) == {
        UserRole.OWNER: 1, UserRole.STAFF: 1, UserRole.TECHNOLOGIST: 1, UserRole.MASTER: 7,
    }
    assert next(user.login for user in users if user.role is UserRole.TECHNOLOGIST) == "technologist"
    # Без паролей: пароль задаёт владелец демо сам (`bulat users passwd`).
    assert all(user.password_hash is None for user in users)
    assert all(worker.credential is None for worker in session.scalars(select(Worker)))
    workers = {worker.id: worker for worker in session.scalars(select(Worker))}
    masters = [user for user in users if user.role is UserRole.MASTER]
    assert {user.login for user in masters} == {f"master-{n}" for n in range(1, 8)}
    assert len({user.section_id for user in masters}) == 7
    for user in masters:
        assert workers[user.worker_id].section_id == user.section_id
    # D13: master-N — участок с позицией N, имя — ровно «Мастер участка «<имя участка>»».
    by_login = {user.login: user for user in masters}
    for position, section in enumerate(session.scalars(select(Section).order_by(Section.position)), 1):
        master = by_login[f"master-{position}"]
        assert master.section_id == section.id
        assert master.display_name == f"Мастер участка «{section.name}»"
    # Правовая граница: людей в демо нет — имя пользователя не повторяет ФИО работника.
    assert not any(worker.full_name in user.display_name for user in users for worker in workers.values())


def test_seed_demo_credentials_for_every_account(session, monkeypatch):
    from bulat.security import verify_password

    password, pin = "synthetic-seed-password", "593671"
    monkeypatch.setenv("BULAT_DEMO", "1")
    monkeypatch.setenv("BULAT_DEMO_PASSWORD", password)
    monkeypatch.setenv("BULAT_DEMO_PIN", pin)
    summary = seed_demo(session, today=TODAY)
    users = session.scalars(select(User)).all()
    workers = session.scalars(select(Worker)).all()
    assert len(users) == summary.users > 0
    assert len(workers) == summary.workers > 0
    assert all(user.password_hash and verify_password(password, user.password_hash) for user in users)
    assert all(worker.credential and verify_password(pin, worker.credential.pin_hash) for worker in workers)
    leaked = session.scalar(text(
        "SELECT EXISTS (SELECT FROM journal j WHERE strpos(to_jsonb(j)::text, :password) > 0 "
        "OR strpos(to_jsonb(j)::text, :quoted_pin) > 0)"
    ), {"password": password, "quoted_pin": f'"{pin}"'})
    assert not leaked


def test_demo_approvals_by_owner_rights(session):
    seed_demo(session, today=TODAY)
    approved = session.scalars(select(TimeEntry).where(TimeEntry.status == EntryStatus.APPROVED)).all()
    assert approved
    # Владелец не работник: у утверждённых его правами отметок утвердивший работник не указан.
    assert all(entry.approved_by is None for entry in approved)
    actors = set(session.scalars(select(JournalEntry.actor).where(JournalEntry.action == "time_entry.approve")))
    assert actors == {"system:demo-seed"}


def test_readme_has_no_actor_header():
    root = Path(__file__).parents[1]
    readme = (root / "README.md").read_text(encoding="utf-8")
    assert "X-Bulat-Actor" not in readme
    assert all("X-Bulat-Actor" not in path.read_text(encoding="utf-8") for path in (root / "src" / "bulat").rglob("*.py"))
    assert "bulat agents token" in readme
    assert "bulat mcp" in readme


def test_seed_money_is_sane(session):
    summary = seed_demo(session, today=TODAY)
    report = profit_report(session, TODAY)
    # Счета и старт: два расчётных и касса, реквизиты синтетические — с «00»; старт — 1-е число месяца засева.
    accounts = session.scalars(select(MoneyAccount).order_by(MoneyAccount.name)).all()
    assert len(accounts) == 3
    assert all(account.number.startswith("00") and account.bank_code.startswith("00")
               for account in accounts if account.kind is AccountKind.BANK)
    assert session.get(ShopSettings, 1).started_on == date(2026, 11, 1)
    # База: шесть месяцев до старта покрыты выписками банка и кассы; текущий месяц — по сегодня.
    assert report.base is not None
    assert len(report.base.months) == 6
    assert report.base.missing == []
    assert report.base.without_cash is False
    assert report.base.per_month > 0
    assert report.month.period == Period(date(2026, 11, 1), TODAY)
    # Переводы между своими счетами в сумме по базе — ноль: обе ноги перевода в выписках. Оборудование — один раз.
    assert sum(figure.excluded[MoneyCategory.TRANSFER] for figure in report.base.figures) == 0
    assert sum(figure.equipment > 0 for figure in report.base.figures) == 1
    assert report.month.vat_unknown == 0
    assert all(figure.vat_unknown == 0 for figure in report.base.figures)
    # Последняя выписка ООО: часть разнесена правилами, незнакомые операции текущего месяца ждут в очереди.
    ooo = next(account for account in accounts if account.name == "Расчётный счёт ООО")
    latest = session.scalar(select(MoneyStatement).where(MoneyStatement.account_id == ooo.id)
                            .order_by(MoneyStatement.period_start.desc()).limit(1))
    allocation = statement_report(session, latest.id)
    assert allocation.by_rules >= 1
    assert allocation.queue >= 1
    assert allocation.by_agent == allocation.manual == 0
    # Счета клиентам: аванс — у каждого заказа не в черновике, расчёт — только у закрытых. Закрытые оплачены целиком,
    # у активных оплачены три аванса из четырёх. Каждый счёт проверяется отдельно, а не один на заказ.
    invoices = list_invoices(session)
    paid = invoice_paid(session, [invoice.id for invoice in invoices])
    closed = set(session.scalars(select(Order.id).where(Order.status == OrderStatus.CLOSED)))
    active = set(session.scalars(select(Order.id).where(Order.status == OrderStatus.ACTIVE)))
    assert summary.invoices == len(invoices) == 2 * len(closed) + len(active)
    closed_states = [payment_state(invoice.amount, paid[invoice.id]) for invoice in invoices if invoice.order_id in closed]
    active_states = [payment_state(invoice.amount, paid[invoice.id]) for invoice in invoices if invoice.order_id in active]
    assert len(closed_states) == 2 * len(closed)
    assert all(state == "paid" for state in closed_states)
    assert sorted(active_states) == ["paid", "paid", "paid", "unpaid"]
    # Операции: ни одной в будущем, все ИНН контрагентов синтетические.
    operations = session.scalars(select(MoneyOperation)).all()
    assert summary.operations == len(operations)
    assert all(operation.day <= TODAY for operation in operations)
    assert all(not operation.counterparty_tax_id or operation.counterparty_tax_id.startswith("00")
               for operation in operations)


def test_seed_is_sane(session):
    summary = seed_demo(session, today=TODAY)
    assert (summary.sections, summary.workers, summary.orders) == (7, 14, 8)
    orders = session.scalars(select(Order).order_by(Order.number)).all()
    assert Counter(order.status for order in orders) == {OrderStatus.CLOSED: 2, OrderStatus.ACTIVE: 4, OrderStatus.DRAFT: 2}
    types = session.scalars(select(OrderType).order_by(OrderType.position)).all()
    assert len(types) == 4
    assert [o.order_type_id for o in orders] == [t.id for t in types] * 2
    for order in orders:
        person = session.get(User, order.responsible_user_id)
        assert person.active and person.role in {UserRole.STAFF, UserRole.OWNER, UserRole.TECHNOLOGIST}
        assert order.ready_by is not None
        economics = order_economics_on(session, order.id, TODAY)
        if order.status is OrderStatus.ACTIVE:
            assert economics.fact_total is not None
            assert economics.forecast_total > 0
        if order.status is OrderStatus.CLOSED:
            assert economics.margin_fact is not None
    # Правовая граница: реквизиты только синтетические — ИНН и КПП начинаются с «00».
    tax_ids = [*session.scalars(select(LegalEntity.tax_id)), *session.scalars(select(Counterparty.tax_id))]
    assert all(value.startswith("00") and RU.validate_tax_id(value) for value in tax_ids)
    assert all(code is None or code.startswith("00") for code in session.scalars(select(LegalEntity.tax_branch_code)))
    # НДС в заказе по режиму юрлица: у «ИП Демо» на упрощёнке ставка 0.
    rates = session.execute(select(LegalEntity.vat_mode, Order.vat_rate).join(Order, Order.legal_entity_id == LegalEntity.id)).all()
    assert all((rate == 0) == (mode == "usn") for mode, rate in rates)
    assert session.scalar(select(JournalEntry).where(JournalEntry.actor == "system:demo-seed")) is not None

    entries = session.scalars(select(TimeEntry).where(TimeEntry.task_id.is_(None))).all()  # отметки демо-заданий считаются отдельно
    assert summary.time_entries == len(entries)
    # Живой цех: у работника не больше одной отметки в день, 6–10 ч, по рабочим дням до сегодня.
    assert max(Counter((entry.worker_id, entry.work_date) for entry in entries).values()) == 1
    assert all(6 <= entry.hours <= 10 for entry in entries)
    assert all(entry.work_date <= TODAY and entry.work_date.weekday() < 5 and entry.work_date != date(2026, 11, 4)
               for entry in entries)
    # Отметки — в окнах участков своих заказов.
    windows = {(plan.order_id, plan.section_id): (plan.planned_start, plan.planned_end)
               for plan in session.scalars(select(OrderSection))}
    assert all(windows[(entry.order_id, entry.section_id)][0] <= entry.work_date <= windows[(entry.order_id, entry.section_id)][1]
               for entry in entries)
    # Тонны отмечают только сдельщики.
    piece = {rate.worker_id for rate in session.scalars(select(PayRate)) if rate.scheme is PayScheme.PIECE}
    assert all((entry.quantity is not None) == (entry.worker_id in piece) for entry in entries)
    # Покраска: два последних рабочих дня (сегодня включительно) ждут мастера; всё остальное утверждено.
    paint = session.scalar(select(Section).where(Section.name == "Покраска"))
    pending = {(entry.section_id, entry.work_date) for entry in entries if entry.status is EntryStatus.PENDING}
    assert pending
    assert pending <= {(paint.id, date(2026, 11, 19)), (paint.id, TODAY)}


def test_seed_has_overload_in_two_weeks(session):
    seed_demo(session, today=TODAY)
    names = {section.id: section.name for section in session.scalars(select(Section))}
    load = sections_load(session, TODAY, TODAY + timedelta(days=13))
    # Перегрузку даёт один активный заказ и только Сборке; остальные участки в пределах ёмкости.
    assert {names[section_id] for section_id, days in load.items() if any(day.overloaded for day in days)} == {"Сборка"}
    # Один заказ перевешивает ёмкость, а не громоздятся все: пик Сборки — выше 100 %, но меньше 150 %.
    assembly = next(section_id for section_id, name in names.items() if name == "Сборка")
    assert 1 < max(day.load for day in load[assembly] if day.load is not None) < Decimal("1.5")


def test_seed_future_today(session, monkeypatch):
    from bulat.services import settings as settings_service

    # Демо-дата позже часов сервиса: посев берёт «сейчас» из today, а не из системных часов.
    monkeypatch.setattr(settings_service, "_utcnow", lambda: datetime(2026, 11, 3, 9, 0, tzinfo=timezone.utc))
    seed_demo(session, today=date(2026, 12, 15))
    assert session.scalar(select(ShopSettings)).started_on == date(2026, 12, 1)


def test_closing_a_section_keeps_chain_order(session):
    seed_demo(session, today=TODAY)
    # В боевой базе со статистикой маленькие таблицы читаются последовательным сканом, и порядок строк — физический:
    # UPDATE закрытого участка переносит его строку в конец. Отчёт обязан держать порядок цепочки сам (ORDER BY).
    for setting in ("enable_indexscan", "enable_bitmapscan", "enable_indexonlyscan"):
        session.execute(text(f"SET LOCAL {setting} = off"))
    order = session.scalar(select(Order).where(Order.number == "Д-003"))
    plans = session.scalars(select(OrderSection).where(OrderSection.order_id == order.id).order_by(OrderSection.position)).all()
    complete_order_section(session, Actor("human", "test"), order.id, plans[0].section_id,
                           completed_at=datetime.combine(TODAY, time(12), timezone.utc))
    sections = order_economics_on(session, order.id, TODAY).sections
    assert [section.section_id for section in sections] == [plan.section_id for plan in plans]


def test_cli_seed(pg_server, monkeypatch, capsys):
    pg_server.psql("CREATE DATABASE bulat_cli;")
    database_url = pg_server.get_uri("bulat_cli").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")

    from bulat.cli import main

    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)
    assert main(["demo", "seed", "--today", "2026-11-20"]) == 2
    assert "BULAT_DATABASE_URL is not set" in capsys.readouterr().err
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "seed", "--today", "2026-11-20"]) == 0
    out = capsys.readouterr().out
    assert "sections=7 workers=14 orders=8 time_entries=" in out
    assert " operations=" in out and " invoices=" in out
    assert out.strip().endswith(" users=10")
    assert main(["demo", "seed", "--today", "2026-11-20"]) == 2
    assert "demo_refused" in capsys.readouterr().err
