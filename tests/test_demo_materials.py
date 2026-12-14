from datetime import date
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, select

from bulat.cutting import input_fingerprint
from bulat.cutting.model import rules_to_json
from bulat.db.models import (
    Counterparty,
    JournalEntry,
    LegalEntity,
    MoneyAccount,
    Order,
    OrderCostLine,
    OrderCuttingPlan,
    ShopSettings,
)
from bulat.db.session import make_session_factory
from bulat.demo import seed_demo
from bulat.demo.kmd_package import ORDER, demo_rules
from bulat.demo.materials import seed_materials
from bulat.domain import OrderStatus
from bulat.errors import DemoRefused
from bulat.journal import Actor, acting
from bulat.services.materials import material_rules, order_parts
from factories import make_order, make_shop

TODAY = date(2026, 11, 20)


def _cli_database(pg_server, name: str) -> str:
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def test_demo_materials_cli_and_repeat(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_cli_demo_materials")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    capsys.readouterr()

    assert main(["demo", "materials", "--budget", "1"]) == 0
    assert capsys.readouterr().out.strip() == "order=ДЕМО-001-КМД parts=17 plan=computed"

    session = make_session_factory(database_url)()
    try:
        assert material_rules(session) == demo_rules()
        order = session.scalars(select(Order).where(Order.number == ORDER)).one()
        assert order.status is OrderStatus.DRAFT
        parts = order_parts(session, order.id)
        assert len(parts) == 17
        plan = session.get(OrderCuttingPlan, order.id)
        assert plan is not None
        assert plan.fingerprint == input_fingerprint(parts, demo_rules())
        assert plan.applied_variant is None
        assert session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order.id)).all() == []
        actions = set(session.scalars(select(JournalEntry.action)).all())
        assert {"shop.material_rules", "order.create", "order.parts.replace", "order.cutting.compute"} <= actions
        assert "order.cutting.apply" not in actions
        total_orders = session.scalar(select(func.count()).select_from(Order))
    finally:
        session.close()
        session.get_bind().dispose()

    # Повторный запуск обновляет тот же заказ и не плодит дубликатов.
    assert main(["demo", "materials", "--budget", "1"]) == 0
    assert capsys.readouterr().out.strip() == "order=ДЕМО-001-КМД parts=17 plan=computed"

    session = make_session_factory(database_url)()
    try:
        assert session.scalar(select(func.count()).select_from(Order).where(Order.number == ORDER)) == 1
        assert session.scalar(select(func.count()).select_from(Order)) == total_orders
        order = session.scalars(select(Order).where(Order.number == ORDER)).one()
        plan = session.get(OrderCuttingPlan, order.id)
        assert plan is not None
        assert plan.applied_variant is None
    finally:
        session.close()
        session.get_bind().dispose()


def test_demo_materials_repeat_in_session_is_idempotent(session):
    seed_demo(session, today=TODAY)
    first = seed_materials(session, budget_seconds=0)
    second = seed_materials(session, budget_seconds=0)

    assert first["order"] == ORDER
    assert first["parts"] == 17
    assert first["plan"] == "computed"
    assert second["order_id"] == first["order_id"]
    assert second["parts"] == 17
    assert second["plan"] == "computed"
    assert session.scalar(select(func.count()).select_from(Order).where(Order.number == ORDER)) == 1
    assert session.scalar(select(func.count()).select_from(Order)) == 9


def test_demo_materials_cli_refused_without_env_or_empty_db_or_bad_budget(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_cli_mat_refused")
    from bulat.cli import main

    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)
    assert main(["demo", "materials"]) == 2
    assert "BULAT_DATABASE_URL is not set" in capsys.readouterr().err

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "materials"]) == 2
    assert "demo_refused" in capsys.readouterr().err

    for bad_budget in ("abc", "-1", "nan", "inf"):
        assert main(["demo", "materials", "--budget", bad_budget]) == 2
        assert "cutting_budget_invalid" in capsys.readouterr().err


def _rename_shop(session):
    session.get(ShopSettings, 1).name = "Цех"


def _real_looking_account(session):
    session.scalars(select(MoneyAccount).where(MoneyAccount.name == "Расчётный счёт ООО")).one().number = "1" * 20


def _real_looking_legal_entity(session):
    for item in session.scalars(select(LegalEntity)).all():
        item.tax_id = "1" * 10


def _real_looking_counterparty(session):
    for item in session.scalars(select(Counterparty)).all():
        item.tax_id = "1" * 10


@pytest.mark.parametrize(
    "change",
    [_rename_shop, _real_looking_account, _real_looking_legal_entity, _real_looking_counterparty],
    ids=["shop_name", "account_number", "legal_entity_tax_id", "counterparty_tax_id"],
)
def test_demo_materials_refused_on_tampered_or_foreign_shop(session, change):
    with pytest.raises(DemoRefused):
        seed_materials(session, budget_seconds=0)

    seed_demo(session, today=TODAY)
    with acting(session, Actor("system", "test")):
        change(session)
        session.flush()

    with pytest.raises(DemoRefused):
        seed_materials(session, budget_seconds=0)
    assert session.get(ShopSettings, 1).material_rules == {}
    assert session.scalars(select(Order).where(Order.number == ORDER)).all() == []


def test_demo_materials_refused_on_test_shop(session):
    make_shop(session)
    make_order(session)
    with pytest.raises(DemoRefused):
        seed_materials(session, budget_seconds=0)
    assert session.get(ShopSettings, 1).material_rules == {}
    assert session.scalars(select(Order).where(Order.number == ORDER)).all() == []
