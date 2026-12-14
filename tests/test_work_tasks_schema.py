from pathlib import Path
from uuid import uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, text
from sqlalchemy.exc import IntegrityError


REASONS = [
    ("no_parts", "Нет деталей или материала", True, False),
    ("drawing_error", "Ошибка в чертеже", True, False),
    ("wrong_task", "Неверное задание", True, False),
    ("equipment_busy", "Занято оборудование", True, False),
    ("other", "Другое", True, True),
]


def test_work_tasks_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig25;")
    url = pg_server.get_uri("bulat_mig25").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    ids = {key: uuid4() for key in ("entity", "client", "section", "worker", "order", "entry", "task")}
    try:
        command.upgrade(config, "0024")
        with engine.begin() as conn:
            for sql in (
                "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
                "VALUES (1, 'Демо', 'Europe/Moscow', 'RU', 'RUB', '[]')",
                "INSERT INTO legal_entities (id, name, vat_mode) VALUES (:entity, 'Демо', 'vat')",
                "INSERT INTO counterparties (id, name) VALUES (:client, 'Демо')",
                "INSERT INTO sections (id, name, position, people, shift_hours, workdays_mask, auto_approve, planned_rate) "
                "VALUES (:section, 'Демо', 1, 1, 8, 31, false, 100)",
                "INSERT INTO workers (id, full_name, personnel_no, section_id) VALUES (:worker, 'Демо', 'T-1', :section)",
                "INSERT INTO orders (id, number, counterparty_id, legal_entity_id, title, price_net, vat_rate, status, estimate_date) "
                "VALUES (:order, 'T-1', :client, :entity, 'Демо', 100, 0, 'active', '2026-11-01')",
                "INSERT INTO time_entries (id, worker_id, section_id, order_id, work_date, hours, source, status) "
                "VALUES (:entry, :worker, :section, :order, '2026-11-10', 1, 'phone', 'pending')",
            ):
                conn.execute(text(sql), ids)
        command.upgrade(config, "0025")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT id, order_id, task_id FROM time_entries")).one() == (
                ids["entry"], ids["order"], None,
            )
            assert conn.execute(text(
                "SELECT code, name, active, requires_note FROM block_reasons ORDER BY position"
            )).all() == REASONS
            assert conn.execute(text("SELECT shift_start FROM shop_settings")).scalar_one() is None
            conn.execute(text(
                "INSERT INTO work_tasks (id, worker_id, section_id, task_date, position, text, status) "
                "VALUES (:task, :worker, :section, '2026-11-10', 1, 'Уборка', 'issued')"
            ), ids)
            with pytest.raises(IntegrityError, match="ck_time_entries_order_or_task"), conn.begin_nested():
                conn.execute(text("UPDATE time_entries SET order_id = NULL WHERE id = :entry"), ids)
            conn.execute(text(
                "INSERT INTO time_entries (id, worker_id, section_id, task_id, work_date, hours, source, status) "
                "VALUES (:task, :worker, :section, :task, '2026-11-10', 2, 'phone', 'pending')"
            ), ids)
        command.downgrade(config, "0024")
        inspector = inspect(engine)
        assert not {"work_tasks", "block_reasons"} & set(inspector.get_table_names())
        columns = {col["name"]: col for col in inspector.get_columns("time_entries")}
        assert not columns["order_id"]["nullable"] and "task_id" not in columns
        assert "shift_start" not in {col["name"] for col in inspector.get_columns("shop_settings")}
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id, order_id FROM time_entries")).one() == (ids["entry"], ids["order"])
    finally:
        engine.dispose()
