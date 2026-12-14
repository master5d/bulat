"""Сброс отдельной демо-базы и повторный засев в одной транзакции."""

import os
from datetime import date
from pathlib import Path

from sqlalchemy import inspect, select, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import Session

from bulat.backup import migrate_to_head
from bulat.db.models import JournalEntry, ShopSettings
from bulat.db.session import BulatSession
from bulat.errors import DemoRefused
from bulat.journal import Actor, acting


def demo_enabled() -> bool:
    return os.environ.get("BULAT_DEMO") == "1"


def required_demo_credentials() -> tuple[str, str]:
    if not demo_enabled():
        raise DemoRefused()
    password = os.environ.get("BULAT_DEMO_PASSWORD")
    pin = os.environ.get("BULAT_DEMO_PIN")
    if not password or not pin:
        raise DemoRefused()
    return password, pin


def _require_demo_or_empty(s: Session, tables: list[str]) -> None:
    from .bootstrap import DEMO_SHOP

    shop = s.scalar(select(ShopSettings.name))
    if shop == DEMO_SHOP:
        return
    if shop is not None:
        raise DemoRefused()
    connection = s.connection()
    if any(connection.exec_driver_sql(f"SELECT 1 FROM {table} LIMIT 1").first() for table in tables):
        raise DemoRefused()


def reset_in_session(s: Session, actor: Actor, *, today: date, migrate_empty: bool = False) -> None:
    from .bootstrap import bootstrap
    from .inquiries import seed_inquiries
    from .ledger import seed_ledger
    from .materials import seed_materials
    from .offers import seed_offers

    required_demo_credentials()
    # Два HTTP-запроса уже читают токены. Второй должен отпустить свою блокировку чтения,
    # прежде чем первый сможет взять исключительную блокировку для TRUNCATE.
    if not s.scalar(text("SELECT pg_try_advisory_xact_lock(hashtext('bulat.demo.reset'))")):
        raise DemoRefused()
    connection = s.connection()
    # Keep the reset lock while Alembic prepares a new CLI database on its own connection.
    if migrate_empty and not inspect(connection).get_table_names(schema="public"):
        ini = Path(__file__).resolve().parents[3] / "alembic.ini"
        if not ini.is_file():
            ini = Path.cwd() / "alembic.ini"
        migrate_to_head(connection.engine.url.render_as_string(hide_password=False), ini)
    quote = connection.dialect.identifier_preparer.quote_identifier
    # Справочник причин засеивает миграция, а не демо-данные. Сохраняем его при сбросе.
    tables = [quote(name) for name in inspect(connection).get_table_names()
              if name not in {"alembic_version", "block_reasons"}]
    _require_demo_or_empty(s, tables)
    names = ", ".join(tables)
    connection.exec_driver_sql(f"LOCK TABLE {names} IN ACCESS EXCLUSIVE MODE")
    _require_demo_or_empty(s, tables)

    with acting(s, actor, action="demo.reset"):
        # Только триггер TRUNCATE и только под исключительной блокировкой. PostgreSQL
        # откатывает ALTER TABLE вместе с данными при ошибке любого этапа.
        connection.exec_driver_sql("ALTER TABLE journal DISABLE TRIGGER journal_no_truncate")
        connection.exec_driver_sql(f"TRUNCATE TABLE {names} RESTART IDENTITY CASCADE")
        connection.exec_driver_sql("ALTER TABLE journal ENABLE TRIGGER journal_no_truncate")
        s.expunge_all()
        bootstrap(s, today=today)
        seed_inquiries(s)
        seed_offers(s)
        seed_materials(s)
        seed_ledger(s)
        # TRUNCATE обходит ORM, а этапы засева пишут от собственных акторов.
        s.add(JournalEntry(actor=actor.label(), action="demo.reset", entity=ShopSettings.__tablename__, entity_id="1"))
        s.flush()


def reset_demo(engine: Engine | Connection, *, today: date) -> None:
    with BulatSession(bind=engine, join_transaction_mode="create_savepoint") as s, s.begin():
        reset_in_session(s, Actor("system", "cli"), today=today, migrate_empty=True)
