import json
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from uuid import uuid4

import pytest
from alembic.autogenerate import compare_metadata
from alembic import command
from alembic.config import Config
from alembic.migration import MigrationContext
from alembic.script import ScriptDirectory
from sqlalchemy import CheckConstraint, create_engine, inspect, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from bulat.db.base import Base
from bulat.db.models import (ActionStage, AllocationRule, ApiToken, Decision, ExternalLink, Invoice, MoneyAccount, MoneyAllocation, MoneyOperation,
                             MoneyStatement, OrderCost, Outbox, PaymentStage, User)
from bulat.domain import (AccountKind, AllocationMethod, CostKind, CostSource, DecisionStatus, InvoiceStatus, MoneyCategory, MoneyDirection,
                          PayScheme, TokenKind, UserRole)
from bulat.journal import Actor, acting
from factories import make_counterparty, make_legal_entity, make_order, make_section, make_shop, make_worker
import bulat.db.models  # noqa: F401


REVIEW_TABLES = {"inquiry_parts", "inquiry_cutting_plans"}
INTAKE_TABLES = {"inquiry_files", "inquiry_intakes", "intake_headers", "intake_seq"}
REVISION_INQUIRY_COLUMNS = {"revision", "metal_manual_amount"}
REVIEW_INQUIRY_COLUMNS = {
    "metal_mode", "metal_variant", "last_edited_by", "submitted_by", "submitted_at", "review_note",
    "confirmed_by", "confirmed_at", "confirmed_fingerprint", "snapshot", "outcome", "outcome_reason",
    "outcome_at", "order_id",
}


def test_models_match_migrations(migrated_url):
    engine = create_engine(migrated_url)
    with engine.connect() as c:
        assert compare_metadata(MigrationContext.configure(c), Base.metadata) == []
    engine.dispose()


def test_km_elements_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig20;")
    url = pg_server.get_uri("bulat_mig20").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    try:
        command.upgrade(config, "0020")
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
                "VALUES (1, 'Демо', 'Europe/Moscow', 'RU', 'RUB', '[]')"
            ))
            conn.execute(text(
                "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
                "VALUES (:id, 'M20', '2026-12-06', 'Демо', 'Рама')"
            ), {"id": uuid4()})
            conn.execute(text(
                "INSERT INTO intake_headers (header, field, created_by) VALUES ('вес', 'weight', 'human:test')"
            ))
        command.upgrade(config, "0021")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT elements FROM inquiries")).scalar_one() == []
            assert conn.execute(text("SELECT km_waste FROM shop_settings")).scalar_one() == Decimal("0.0500")
            assert conn.execute(text("SELECT kind FROM intake_headers")).scalar_one() == "spec"
            conn.execute(text(
                "INSERT INTO intake_headers (header, kind, field, created_by) "
                "VALUES ('вес', 'elements', 'total', 'human:test')"
            ))
            assert inspect(conn).get_pk_constraint("intake_headers")["constrained_columns"] == ["header", "kind"]
        for outside in (Decimal("0.6"), Decimal("-0.0001")):
            with pytest.raises(IntegrityError, match="ck_shop_settings_km_waste_range"), engine.begin() as conn:
                conn.execute(text("UPDATE shop_settings SET km_waste = :value"), {"value": outside})
        with engine.begin() as conn:
            for boundary in (Decimal("0"), Decimal("0.5")):
                conn.execute(text("UPDATE shop_settings SET km_waste = :value"), {"value": boundary})
            conn.execute(text("""UPDATE inquiries SET elements = '[{"mark":"А7","total_kg":"17"}]'"""))
        with pytest.raises(RuntimeError, match="M20"):
            command.downgrade(config, "0020")
        with engine.begin() as conn:
            assert conn.scalar(text("SELECT version_num FROM alembic_version")) == "0021"
            assert conn.scalar(text("SELECT elements FROM inquiries")) == [{"mark": "А7", "total_kg": "17"}]
            conn.execute(text("UPDATE inquiries SET elements = '[]'"))
        command.downgrade(config, "0020")
        inspector = inspect(engine)
        assert "elements" not in {c["name"] for c in inspector.get_columns("inquiries")}
        assert "km_waste" not in {c["name"] for c in inspector.get_columns("shop_settings")}
        assert "kind" not in {c["name"] for c in inspector.get_columns("intake_headers")}
        assert inspector.get_pk_constraint("intake_headers")["constrained_columns"] == ["header"]
        with engine.connect() as conn:
            assert conn.execute(text("SELECT header, field FROM intake_headers")).one() == ("вес", "weight")
    finally:
        engine.dispose()


def include_0012_object(obj, name, kind, reflected, compare_to):
    if kind == "index" and name == "uq_external_links_shop_crm_external":
        return False
    if kind == "table":
        return name not in INTAKE_TABLES | {
            "offers", "feedback", "feedback_files", "order_types", "order_material_lines", "order_material_movements",
            "work_tasks", "block_reasons",
        }
    if kind == "column":
        if (obj.table.name, name) in {
            ("time_entries", "task_id"), ("time_entries", "order_id"), ("shop_settings", "shift_start"),
        }:
            return False  # В 0025 появились новые поля и nullable order_id.
        if (obj.table.name, name) in {("inquiries", "elements"), ("shop_settings", "km_waste")}:
            return False  # Колонки появились в 0021.
        if obj.table.name == "orders" and name in {"ready_by", "responsible_user_id", "order_type_id"}:
            return False  # Колонки появились в 0022.
        if obj.table.name == "inquiries" and name in REVISION_INQUIRY_COLUMNS:
            return False
        if obj.table.name in {"legal_entities", "counterparties"} and name == "requisites":
            return False
        if obj.table.name in {"legal_entities", "counterparties"} and name == "tax_id":
            return False  # до 0017 ИНН был NOT NULL (план 40)
    if kind == "foreign_key_constraint" and name in {
        "fk_orders_responsible_user_id_users", "fk_orders_order_type_id_order_types",
        "fk_time_entries_task_id_work_tasks",
    }:
        return False
    return True


def test_inquiries_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig11;")
    url = pg_server.get_uri("bulat_mig11").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    inquiry_tables = {"tonnage_tariffs", "operations", "operation_rates", "inquiries"}

    def include_0011_object(obj, name, kind, reflected, compare_to):
        # Compare the historical revision with the corresponding subset of today's ORM metadata.
        if not include_0012_object(obj, name, kind, reflected, compare_to):
            return False
        if kind == "table":
            return name not in REVIEW_TABLES
        if kind == "column":
            return not (
                (obj.table.name == "inquiries" and name in REVIEW_INQUIRY_COLUMNS)
                or (obj.table.name == "shop_settings" and name == "metal_markup")
            )
        return kind != "foreign_key_constraint" or name != "fk_inquiries_order_id_orders"

    def assert_0011_matches_models(conn):
        context = MigrationContext.configure(conn, opts={"include_object": include_0011_object})
        assert compare_metadata(context, Base.metadata) == []

    command.upgrade(config, "0010")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(text(
                "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
                "VALUES (1, 'Demo', 'Europe/Moscow', 'RU', 'RUB', '[]')"
            ))

        command.upgrade(config, "0011")
        with engine.connect() as conn:
            assert inquiry_tables <= set(inspect(conn).get_table_names())
            assert conn.execute(text("SELECT load_factor_default FROM shop_settings")).scalar_one() == Decimal("1")
            assert_0011_matches_models(conn)

        command.downgrade(config, "0010")
        with engine.connect() as conn:
            inspector = inspect(conn)
            assert not inquiry_tables & set(inspector.get_table_names())
            assert "load_factor_default" not in {column["name"] for column in inspector.get_columns("shop_settings")}
            assert conn.execute(text("SELECT name FROM shop_settings")).scalar_one() == "Demo"

        command.upgrade(config, "0011")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT load_factor_default FROM shop_settings")).scalar_one() == Decimal("1")
            assert_0011_matches_models(conn)
    finally:
        engine.dispose()


def test_inquiry_review_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig12;")
    url = pg_server.get_uri("bulat_mig12").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    staff_id, tech_id = uuid4(), uuid4()
    engine = create_engine(url)
    try:
        command.upgrade(config, "0011")
        with engine.begin() as conn:
            legacy_columns = {c["name"] for c in inspect(conn).get_columns("inquiries")}
            conn.execute(text(
                "INSERT INTO users (id, login, display_name, role, active) "
                "VALUES (:id, 'staff-demo', 'Demo staff', 'staff', true)"
            ), {"id": staff_id})
            conn.execute(text(
                "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
                "VALUES (:id, 'IR-M12', '2026-11-23', 'Demo', 'Frame')"
            ), {"id": uuid4()})
            conn.execute(text(
                "INSERT INTO shop_settings (id, name, timezone, country, currency, unpaid_breaks) "
                "VALUES (1, 'Demo', 'Europe/Moscow', 'RU', 'RUB', '[]')"
            ))

        command.upgrade(config, "0012")
        with engine.begin() as conn:
            inspector = inspect(conn)
            assert REVIEW_TABLES <= set(inspector.get_table_names())
            assert {c["name"] for c in inspector.get_columns("inquiries")} == legacy_columns | REVIEW_INQUIRY_COLUMNS
            assert {"ck_inquiries_confirmed_all_or_none", "ck_inquiries_snapshot_required_for_confirmation_or_outcome"} <= {
                check["name"] for check in inspector.get_check_constraints("inquiries")
            }
            staff = conn.execute(text("SELECT login, display_name, role, active FROM users WHERE id = :id"),
                                 {"id": staff_id}).one()
            assert staff == ("staff-demo", "Demo staff", "staff", True)
            assert conn.execute(text("SELECT metal_mode, metal_variant, outcome FROM inquiries")).one() == (
                "shop", "no_splice", None,
            )
            assert conn.execute(text("SELECT metal_markup FROM shop_settings")).scalar_one() == Decimal("0")
            conn.execute(text(
                "INSERT INTO users (id, login, display_name, role, active) "
                "VALUES (:id, 'tech-demo', 'Demo technologist', 'technologist', true)"
            ), {"id": tech_id})

        command.downgrade(config, "0011")
        with engine.connect() as conn:
            inspector = inspect(conn)
            assert not REVIEW_TABLES & set(inspector.get_table_names())
            assert {c["name"] for c in inspector.get_columns("inquiries")} == legacy_columns
            assert "metal_markup" not in {c["name"] for c in inspector.get_columns("shop_settings")}
            assert conn.execute(text("SELECT number FROM inquiries")).scalar_one() == "IR-M12"
            assert conn.execute(text("SELECT name FROM shop_settings")).scalar_one() == "Demo"
            assert conn.execute(text("SELECT role FROM users ORDER BY login")).scalars().all() == ["staff", "staff"]

        command.upgrade(config, "0012")
        with engine.connect() as conn:
            context = MigrationContext.configure(conn, opts={"include_object": include_0012_object})
            assert compare_metadata(context, Base.metadata) == []
            assert conn.execute(text("SELECT count(*) FROM users")).scalar_one() == 2
    finally:
        engine.dispose()


def test_inquiry_revision_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig13;")
    url = pg_server.get_uri("bulat_mig13").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    try:
        command.upgrade(config, "0012")
        with engine.begin() as conn:
            legacy_columns = {col["name"] for col in inspect(conn).get_columns("inquiries")}
            conn.execute(text(
                "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
                "VALUES (:id, 'IR-M13', '2026-11-24', 'Demo', 'Frame')"
            ), {"id": uuid4()})
        command.upgrade(config, "0013")
        with engine.connect() as conn:
            columns = {col["name"] for col in inspect(conn).get_columns("inquiries")}
            assert columns == legacy_columns | REVISION_INQUIRY_COLUMNS
            assert conn.execute(text("SELECT revision, metal_manual_amount FROM inquiries")).one() == (1, None)
        command.downgrade(config, "0012")
        with engine.connect() as conn:
            assert {col["name"] for col in inspect(conn).get_columns("inquiries")} == legacy_columns
            assert conn.execute(text("SELECT number FROM inquiries")).scalar_one() == "IR-M13"
    finally:
        engine.dispose()


def test_inquiry_intake_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig14;")
    url = pg_server.get_uri("bulat_mig14").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    inquiry_id, file_id, deleted_inquiry_id = uuid4(), uuid4(), uuid4()

    def add_intake(conn, id_, status):
        conn.execute(text(
            "INSERT INTO inquiry_intakes (id, inquiry_id, file_id, status, data) "
            "VALUES (:id, :inquiry, :file, :status, '{}')"
        ), {"id": id_, "inquiry": inquiry_id, "file": file_id, "status": status})

    try:
        command.upgrade(config, "0013")
        with engine.begin() as conn:
            assert not INTAKE_TABLES & set(inspect(conn).get_table_names())
            conn.execute(text(
                "INSERT INTO inquiries (id, number, inquiry_date, client_name, title) "
                "VALUES (:id, 'IR-M14', '2026-11-24', 'Demo', 'Frame'), "
                "(:deleted_id, 'IR-M14-2', '2026-11-24', 'Demo', 'Frame')"
            ), {"id": inquiry_id, "deleted_id": deleted_inquiry_id})

        command.upgrade(config, "0014")
        with engine.begin() as conn:
            inspector = inspect(conn)
            assert INTAKE_TABLES <= set(inspector.get_table_names())
            unique, = [index for index in inspector.get_indexes("inquiry_intakes") if index["unique"]]
            assert unique["column_names"] == ["inquiry_id"]
            assert "open" in unique["dialect_options"]["postgresql_where"]
            conn.execute(text(
                "INSERT INTO intake_headers (header, field, created_by) VALUES ('сортамент', 'profile', 'human:test')"
            ))
            assert conn.execute(text("SELECT header, field FROM intake_headers")).one() == ("сортамент", "profile")
            conn.execute(text(
                "INSERT INTO inquiry_files (id, inquiry_id, name, size, pages, sha256, content, uploaded_by) "
                "VALUES (:id, :inquiry, 'demo.pdf', 1, 1, :sha, :content, 'human:test')"
            ), {"id": file_id, "inquiry": inquiry_id, "sha": "a" * 64, "content": b"x"})
            add_intake(conn, uuid4(), "open")
            with pytest.raises(IntegrityError), conn.begin_nested():
                add_intake(conn, uuid4(), "open")
            add_intake(conn, uuid4(), "cancelled")
            accepted_id = uuid4()
            add_intake(conn, accepted_id, "accepted")
            provenance = [{"position": 1, "rows": ["t1r1"], "pages": [1]}]
            conn.execute(text(
                "UPDATE inquiry_intakes SET data = jsonb_build_object('result', CAST(:result AS jsonb)), "
                "closed_by = 'human:test', closed_at = now() WHERE id = :id"
            ), {"id": accepted_id, "result": json.dumps(provenance)})
            assert conn.execute(text(
                "SELECT data->'result', closed_by, closed_at IS NOT NULL FROM inquiry_intakes WHERE id = :id"
            ), {"id": accepted_id}).one() == (provenance, "human:test", True)
            with pytest.raises(IntegrityError), conn.begin_nested():
                add_intake(conn, uuid4(), "invalid")
            assert conn.execute(text("SELECT DISTINCT revision FROM inquiry_intakes")).scalar_one() == 1
            add_seq = text('INSERT INTO intake_seq (inquiry_id, "last") VALUES (:id, :last)')
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(add_seq, {"id": deleted_inquiry_id, "last": -1})
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(add_seq, {"id": uuid4(), "last": 0})
            conn.execute(add_seq, {"id": inquiry_id, "last": 0})
            conn.execute(add_seq, {"id": deleted_inquiry_id, "last": 5})
            with pytest.raises(IntegrityError), conn.begin_nested():
                conn.execute(add_seq, {"id": inquiry_id, "last": 1})
            conn.execute(text("DELETE FROM inquiries WHERE id = :id"), {"id": deleted_inquiry_id})
            assert conn.execute(text('SELECT inquiry_id, "last" FROM intake_seq')).one() == (inquiry_id, 0)

        command.downgrade(config, "0013")
        with engine.connect() as conn:
            assert not INTAKE_TABLES & set(inspect(conn).get_table_names())
            assert conn.execute(text("SELECT number FROM inquiries")).scalar_one() == "IR-M14"
    finally:
        engine.dispose()


def test_offers_requisites_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig15;")
    url = pg_server.get_uri("bulat_mig15").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    entity_id, cp_id = uuid4(), uuid4()
    try:
        command.upgrade(config, "0014")
        with engine.begin() as conn:
            inspector = inspect(conn)
            assert "offers" not in set(inspector.get_table_names())
            assert "requisites" not in {c["name"] for c in inspector.get_columns("legal_entities")}
            assert "requisites" not in {c["name"] for c in inspector.get_columns("counterparties")}
            conn.execute(
                text("INSERT INTO legal_entities (id, name, tax_id, vat_mode) VALUES (:id, 'ООО Демо', '0012345673', 'vat')"),
                {"id": entity_id},
            )
            conn.execute(
                text("INSERT INTO counterparties (id, name, tax_id) VALUES (:id, 'Клиент Демо', '0098765437')"),
                {"id": cp_id},
            )

        command.upgrade(config, "0015")
        with engine.connect() as conn:
            inspector = inspect(conn)
            assert "offers" in set(inspector.get_table_names())
            assert {"uq_offers_draft"} <= {idx["name"] for idx in inspector.get_indexes("offers")}
            assert "ck_offers_issued_fields_present" in {
                ck["name"] for ck in inspector.get_check_constraints("offers")
            }
            le_cols = {c["name"]: c for c in inspector.get_columns("legal_entities")}
            cp_cols = {c["name"]: c for c in inspector.get_columns("counterparties")}
            assert "requisites" in le_cols and le_cols["requisites"]["nullable"] is False
            assert "requisites" in cp_cols and cp_cols["requisites"]["nullable"] is False
            assert conn.execute(text("SELECT requisites FROM legal_entities WHERE id = :id"), {"id": entity_id}).scalar_one() == {}
            assert conn.execute(text("SELECT requisites FROM counterparties WHERE id = :id"), {"id": cp_id}).scalar_one() == {}

        command.downgrade(config, "0014")
        with engine.connect() as conn:
            inspector = inspect(conn)
            assert "offers" not in set(inspector.get_table_names())
            assert "requisites" not in {c["name"] for c in inspector.get_columns("legal_entities")}
            assert "requisites" not in {c["name"] for c in inspector.get_columns("counterparties")}
            assert conn.execute(text("SELECT name FROM legal_entities WHERE id = :id"), {"id": entity_id}).scalar_one() == "ООО Демо"
            assert conn.execute(text("SELECT name FROM counterparties WHERE id = :id"), {"id": cp_id}).scalar_one() == "Клиент Демо"
    finally:
        engine.dispose()


def test_offer_acceptance_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig16;")
    url = pg_server.get_uri("bulat_mig16").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)
    new_columns = {"sent_at", "sent_by", "sent_note", "accepted_at", "accepted_by",
                   "declined_at", "declined_by", "decline_reason", "order_id"}
    checks = {"ck_offers_accepted_fields_present", "ck_offers_declined_fields_present"}
    try:
        command.upgrade(config, "0015")
        with engine.begin() as conn:
            old_columns = {c["name"] for c in inspect(conn).get_columns("offers")}
            entity_id, inquiry_id, offer_id = uuid4(), uuid4(), uuid4()
            conn.execute(text("INSERT INTO legal_entities (id, name, tax_id, vat_mode) VALUES (:id, 'Демо', '0012345673', 'vat')"), {"id": entity_id})
            conn.execute(text("INSERT INTO inquiries (id, number, inquiry_date, client_name, title) VALUES (:id, 'M16', '2026-11-29', 'Демо', 'Балка')"), {"id": inquiry_id})
            conn.execute(text("INSERT INTO offers (id, inquiry_id, legal_entity_id, number, version, snapshot, fingerprint, created_by) VALUES (:id, :inq, :le, 'КП-2026-1', 1, '{}', :fp, 'human:office')"),
                         {"id": offer_id, "inq": inquiry_id, "le": entity_id, "fp": "1" * 64})
        for _ in range(2):
            command.upgrade(config, "0016")
            with engine.connect() as conn:
                inspector = inspect(conn)
                columns = {c["name"]: c for c in inspector.get_columns("offers")}
                assert set(columns) == old_columns | new_columns
                assert all(columns[name]["nullable"] for name in new_columns)
                assert checks <= {c["name"] for c in inspector.get_check_constraints("offers")}
                assert "uq_offers_order" in {c["name"] for c in inspector.get_unique_constraints("offers")}
                fk = next(c for c in inspector.get_foreign_keys("offers") if c["constrained_columns"] == ["order_id"])
                assert (fk["name"], fk["referred_table"], fk["referred_columns"]) == ("fk_offers_order_id_orders", "orders", ["id"])
                assert conn.execute(text("SELECT status, order_id FROM offers WHERE id = :id"), {"id": offer_id}).one() == ("draft", None)
            command.downgrade(config, "0015")
            with engine.connect() as conn:
                inspector = inspect(conn)
                assert {c["name"] for c in inspector.get_columns("offers")} == old_columns
                assert not checks & {c["name"] for c in inspector.get_check_constraints("offers")}
                assert "uq_offers_order" not in {c["name"] for c in inspector.get_unique_constraints("offers")}
                assert conn.execute(text("SELECT status FROM offers WHERE id = :id"), {"id": offer_id}).scalar_one() == "draft"
    finally:
        engine.dispose()


def test_primary_key_names_follow_convention(migrated_url):
    # compare_metadata не сверяет имена первичных ключей: перепутанное имя в миграции проходит мимо теста выше.
    engine = create_engine(migrated_url)
    try:
        inspector = inspect(engine)
        actual = {table.name: inspector.get_pk_constraint(table.name)["name"] for table in Base.metadata.sorted_tables}
    finally:
        engine.dispose()
    assert actual == {table.name: f"pk_{table.name}" for table in Base.metadata.sorted_tables}


def test_check_constraint_names_match_models(migrated_url):
    # compare_metadata не сверяет CHECK. Имя CHECK в модели короткое, соглашение имён (db/base.py) превращает его
    # в ck_<таблица>_<имя> уже при привязке к таблице, поэтому constraint.name — полное имя.
    engine = create_engine(migrated_url)
    try:
        inspector = inspect(engine)
        actual = {
            table.name: {item["name"] for item in inspector.get_check_constraints(table.name)}
            for table in Base.metadata.sorted_tables
        }
    finally:
        engine.dispose()
    expected = {
        table.name: {str(constraint.name) for constraint in table.constraints if isinstance(constraint, CheckConstraint)}
        for table in Base.metadata.sorted_tables
    }
    assert actual == expected
    assert all(name.startswith(f"ck_{table}_") and not name.startswith(f"ck_{table}_ck_")
               for table, names in actual.items() for name in names)


def test_money_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig;")
    url = pg_server.get_uri("bulat_mig").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    money_tables = {"money_accounts", "money_statements", "invoices", "money_operations", "money_allocations", "allocation_rules"}
    command.upgrade(config, "head")
    command.downgrade(config, "0001")
    engine = create_engine(url)
    try:
        inspector = inspect(engine)
        assert not money_tables & set(inspector.get_table_names())
        assert "allocation_id" not in {column["name"] for column in inspector.get_columns("order_costs")}
        assert "started_on" not in {column["name"] for column in inspector.get_columns("shop_settings")}
    finally:
        engine.dispose()
    command.upgrade(config, "head")
    engine = create_engine(url)
    try:
        assert money_tables <= set(inspect(engine).get_table_names())
    finally:
        engine.dispose()


def test_decisions_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig3;")
    url = pg_server.get_uri("bulat_mig3").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    new_tables = {"users", "api_tokens", "action_stages", "decisions", "allocation_runs"}

    def state():
        engine = create_engine(url)
        try:
            inspector = inspect(engine)
            tables = set(inspector.get_table_names())
            ttl = "decision_ttl_days" in {column["name"] for column in inspector.get_columns("shop_settings")}
            index = "uq_allocation_rules_active_position" in {item["name"] for item in inspector.get_indexes("allocation_rules")}
        finally:
            engine.dispose()
        return tables, ttl, index

    command.upgrade(config, "head")
    command.downgrade(config, "0002")
    tables, ttl, index = state()
    assert not new_tables & tables
    assert not ttl and not index
    command.upgrade(config, "head")
    tables, ttl, index = state()
    assert new_tables <= tables
    assert ttl and index


def test_outbox_downgrade_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig4;")
    url = pg_server.get_uri("bulat_mig4").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    def tables():
        engine = create_engine(url)
        try:
            return set(inspect(engine).get_table_names())
        finally:
            engine.dispose()

    command.upgrade(config, "head")
    command.downgrade(config, "0003")
    assert "outbox" not in tables()
    assert "decisions" in tables()
    command.upgrade(config, "head")
    assert "outbox" in tables()


def test_outbox_constraints(session):
    actor = Actor("system", "test")

    def outbox(**values):
        fields = {"kind": "payment_reminder", "subject": "Напоминание", "body": "Текст", "created_by": "human:test"}
        return Outbox(**(fields | values))

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(outbox(kind="email"))
    rejected(outbox(status="sent"))
    rejected(outbox(body="x" * 4001))
    with acting(session, actor):
        row = outbox()
        session.add(row)
        session.flush()
    session.refresh(row)
    assert row.status == "queued"


def test_user_and_token_constraints(session):
    actor = Actor("system", "test")
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    with acting(session, actor):
        user = User(login="owner", display_name="Владелец", role=UserRole.OWNER, worker_id=worker.id)
        session.add(user)
        session.flush()
    expires = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(User(login="master-x", display_name="Мастер", role=UserRole.MASTER))
    rejected(User(login="staff-x", display_name="Диспетчер", role=UserRole.STAFF, section_id=section.id))
    rejected(User(login="Bad Login", display_name="Плохой", role=UserRole.STAFF))
    rejected(ApiToken(token_hash="01" * 32, kind=TokenKind.HUMAN, user_id=user.id, agent_name="x1", expires_at=expires))
    rejected(ApiToken(token_hash="02" * 32, kind=TokenKind.AGENT, user_id=user.id, agent_name="bot-1"))
    rejected(ApiToken(token_hash="03" * 32, kind=TokenKind.AGENT, agent_name="1bad"))
    rejected(User(login="other", display_name="Другой", role=UserRole.STAFF, worker_id=worker.id))
    with acting(session, actor):
        session.add_all([
            User(login="master-1", display_name="Мастер участка", role=UserRole.MASTER, section_id=section.id),
            ApiToken(token_hash="05" * 32, kind=TokenKind.HUMAN, user_id=user.id, expires_at=expires),
            ApiToken(token_hash="06" * 32, kind=TokenKind.AGENT, agent_name="bot-1"),
        ])
        session.flush()


def test_stage_and_ttl_ranges(session):
    actor = Actor("system", "test")

    def rejected(apply):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                apply()
                session.flush()

    rejected(lambda: session.add(ActionStage(action="invoice.issue", stage=3)))
    rejected(lambda: session.add(ActionStage(action="invoice.issue", stage=-1)))
    with acting(session, actor):
        session.add(ActionStage(action="invoice.issue", stage=2))
        session.flush()
    shop = make_shop(session)
    session.refresh(shop)
    assert shop.decision_ttl_days == 30
    for days in (0, 366):
        rejected(lambda: setattr(shop, "decision_ttl_days", days))
        session.refresh(shop)
    for days in (1, 365):
        with acting(session, actor):
            shop.decision_ttl_days = days
            session.flush()
        session.refresh(shop)
        assert shop.decision_ttl_days == days


def test_decision_status_constraints(session):
    actor = Actor("system", "test")
    now = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)

    def decision(**values):
        fields = {"action": "invoice.issue", "payload": {"invoice_id": "x"}, "status": DecisionStatus.PENDING,
                  "proposed_by": "agent:bot-1", "reason": "тест", "expires_at": now + timedelta(days=30)}
        return Decision(**(fields | values))

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(decision(decided_at=now))
    rejected(decision(status=DecisionStatus.FAILED, decided_by="human:owner", decided_at=now))
    with acting(session, actor):
        session.add(decision(status=DecisionStatus.APPROVED, decided_by="human:owner", decided_at=now, result={"ok": True}))
        session.flush()


def test_rule_position_unique_among_active(session):
    actor = Actor("system", "test")

    def rule(name, active):
        return AllocationRule(position=5, name=name, purpose_contains=name, category=MoneyCategory.RENT, active=active)

    with acting(session, actor):
        session.add_all([rule("неактивное", False), rule("активное", True)])
        session.flush()
    with pytest.raises(IntegrityError):
        with session.begin_nested(), acting(session, actor):
            session.add(rule("второе активное", True))
            session.flush()


def test_money_constraints(session):
    actor = Actor("system", "test")
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)
    order = make_order(session, number=f"M-{uuid4().hex[:8]}")
    stage = PaymentStage(order_id=order.id, position=1, name="Аванс", share=Decimal("0.5"))
    other_stage = PaymentStage(order_id=order.id, position=2, name="Расчёт", share=Decimal("0.5"))
    with acting(session, actor):
        session.add_all([stage, other_stage])
        session.flush()
        account = MoneyAccount(name="Демо банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=f"00{uuid4().hex[:30]}")
        session.add(account)
        session.flush()
        statement = MoneyStatement(account_id=account.id, period_start=date(2026, 1, 1), period_end=date(2026, 1, 31))
        session.add(statement)
        session.flush()

    def operation(**values):
        fields = {"account_id": account.id, "statement_id": statement.id, "day": date(2026, 1, 2),
                  "direction": MoneyDirection.OUT, "amount": Decimal("10")}
        return MoneyOperation(**(fields | values))

    def invoice(number, status, stage_id):
        return Invoice(legal_entity_id=entity.id, counterparty_id=counterparty.id, order_id=order.id, payment_stage_id=stage_id,
                       number=number, issued_on=date(2026, 1, 5), amount=Decimal("10"), vat_amount=Decimal("1"), status=status)

    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(operation(amount=Decimal("0")))
    rejected(operation(vat_amount=Decimal("11")))
    with acting(session, actor):
        first = operation(external_id="same")
        # Две операции без external_id на одном счёте — не дубль: уникальна только пара (счёт, external_id).
        session.add_all([first, operation(), operation()])
        session.flush()
    rejected(operation(external_id="same"))
    rejected(OrderCost(order_id=order.id, kind=CostKind.MATERIALS, amount=Decimal("10"), day=date(2026, 1, 5), source=CostSource.BANK))
    rejected(OrderCost(order_id=order.id, kind=CostKind.MATERIALS, amount=Decimal("-1"), day=date(2026, 1, 5)))
    with acting(session, actor):
        issued = invoice("M-1", InvoiceStatus.ISSUED, stage.id)
        session.add(issued)
        session.flush()
    rejected(invoice("M-2", InvoiceStatus.ISSUED, stage.id))
    rejected(MoneyAllocation(operation_id=first.id, amount=Decimal("1"), category=MoneyCategory.RENT, order_id=order.id,
                             invoice_id=issued.id, method=AllocationMethod.MANUAL))
    rejected(MoneyAccount(name="Банк без номера", kind=AccountKind.BANK, legal_entity_id=entity.id))
    # Отменённый и черновой счёт на один этап проходят: частичный индекс считает только неотменённые.
    with acting(session, actor):
        session.add_all([invoice("M-3", InvoiceStatus.CANCELLED, other_stage.id), invoice("M-4", InvoiceStatus.DRAFT, other_stage.id)])
        session.flush()

def test_worker_auth_downgrade_roundtrip(engine, monkeypatch, database_url):
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    from alembic import command
    from alembic.config import Config
    import os

    alembic_cfg = Config(os.path.join(os.path.dirname(__file__), "..", "alembic.ini"))
    alembic_cfg.set_main_option("script_location", os.path.join(os.path.dirname(__file__), "..", "migrations"))
    alembic_cfg.attributes["connection"] = engine
    
    with engine.begin() as conn:
        alembic_cfg.attributes["connection"] = conn
        command.upgrade(alembic_cfg, "head")
        
        # downgrade
        command.downgrade(alembic_cfg, "0004")
        
        from sqlalchemy import inspect
        insp = inspect(conn)
        assert "worker_credentials" not in insp.get_table_names()
        columns = [c["name"] for c in insp.get_columns("api_tokens")]
        assert "worker_id" not in columns
        
        # upgrade again
        command.upgrade(alembic_cfg, "head")
        insp = inspect(conn)
        assert "worker_credentials" in insp.get_table_names()

        api_tokens_checks = {c["name"] for c in insp.get_check_constraints("api_tokens")}
        assert "ck_api_tokens_owner" in api_tokens_checks
        assert "ck_api_tokens_expires" in api_tokens_checks
        assert "ck_api_tokens_label_length" in api_tokens_checks
        assert "ck_api_tokens_human_expires" not in api_tokens_checks

        wc_checks = {c["name"] for c in insp.get_check_constraints("worker_credentials")}
        assert wc_checks == {"ck_worker_credentials_badge_pair", "ck_worker_credentials_pin_pair", "ck_worker_credentials_pin_failures_nonneg"}

        from sqlalchemy import text
        def get_col_type(col_name):
            return conn.execute(text(f"SELECT data_type FROM information_schema.columns WHERE table_name='worker_credentials' AND column_name='{col_name}'")).scalar()

        def get_char_max_len(col_name):
            return conn.execute(text(f"SELECT character_maximum_length FROM information_schema.columns WHERE table_name='worker_credentials' AND column_name='{col_name}'")).scalar()

        assert get_col_type("pin_locked_until") == "timestamp with time zone"
        assert get_col_type("pin_hash") == "character varying"
        assert get_char_max_len("pin_hash") == 255
        assert get_col_type("pin_failures") == "smallint"

        command.downgrade(alembic_cfg, "0004")
        insp = inspect(conn)
        api_tokens_checks_downgraded = {c["name"] for c in insp.get_check_constraints("api_tokens")}
        assert "ck_api_tokens_human_expires" in api_tokens_checks_downgraded
        assert "ck_api_tokens_expires" not in api_tokens_checks_downgraded
        assert "ck_api_tokens_label_length" not in api_tokens_checks_downgraded
        command.upgrade(alembic_cfg, "head")

def test_device_token_constraints(session):
    from datetime import datetime, timezone
    from decimal import Decimal
    from sqlalchemy.exc import IntegrityError
    from bulat.domain import PayScheme, TokenKind
    from bulat.journal import acting, Actor
    from bulat.db.models import ApiToken
    from factories import make_section, make_worker, make_user
    
    actor = Actor("system", "test")
    section = make_section(session)
    worker = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    user = make_user(session, "test_dev", "staff")
    
    expires = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
    
    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    def accepted(row):
        with session.begin_nested(), acting(session, actor):
            session.add(row)
            session.flush()
            
    rejected(ApiToken(token_hash="11" * 32, kind=TokenKind.WORKER, expires_at=expires))
    rejected(ApiToken(token_hash="12" * 32, kind=TokenKind.WORKER, worker_id=worker.id, user_id=user.id, expires_at=expires))
    rejected(ApiToken(token_hash="13" * 32, kind=TokenKind.WORKER, worker_id=worker.id))
    rejected(ApiToken(token_hash="14" * 32, kind=TokenKind.TABLET, section_id=section.id, expires_at=expires))
    rejected(ApiToken(token_hash="15" * 32, kind=TokenKind.TABLET, label="x", expires_at=expires))
    rejected(ApiToken(token_hash="16" * 32, kind=TokenKind.TABLET, section_id=section.id, label="", expires_at=expires))
    rejected(ApiToken(token_hash="17" * 32, kind=TokenKind.AGENT, agent_name="a", section_id=section.id))
    rejected(ApiToken(token_hash="18" * 32, kind=TokenKind.HUMAN, user_id=user.id))

    def rejected_dbapi(row):
        from sqlalchemy.exc import DBAPIError
        with pytest.raises(DBAPIError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected_dbapi(ApiToken(token_hash="19" * 32, kind=TokenKind.TABLET, section_id=section.id, label="x" * 65, expires_at=expires))

    accepted(ApiToken(token_hash="21" * 32, kind=TokenKind.WORKER, worker_id=worker.id, expires_at=expires))
    accepted(ApiToken(token_hash="22" * 32, kind=TokenKind.TABLET, section_id=section.id, label="tablet-1", expires_at=expires))
    accepted(ApiToken(token_hash="23" * 32, kind=TokenKind.AGENT, agent_name="bot-2"))


def test_worker_credential_constraints(session):
    from datetime import datetime, timezone
    from decimal import Decimal
    from sqlalchemy.exc import IntegrityError
    from bulat.domain import PayScheme
    from bulat.journal import acting, Actor
    from bulat.db.models import WorkerCredential
    from factories import make_section, make_worker
    
    actor = Actor("system", "test")
    section = make_section(session)
    worker1 = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    worker2 = make_worker(session, section, PayScheme.HOURLY, Decimal("400"))
    
    dt = datetime(2026, 11, 2, 12, tzinfo=timezone.utc)
    
    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, actor):
                session.add(row)
                session.flush()

    rejected(WorkerCredential(worker_id=worker1.id, badge_hash="hash1"))
    rejected(WorkerCredential(worker_id=worker1.id, pin_hash="pin1"))
    rejected(WorkerCredential(worker_id=worker1.id, pin_failures=-1))
    
    with session.begin_nested(), acting(session, actor):
        session.add(WorkerCredential(worker_id=worker1.id, badge_hash="hash2", badge_issued_at=dt))
        session.flush()
        
    rejected(WorkerCredential(worker_id=worker2.id, badge_hash="hash2", badge_issued_at=dt))



def test_migration_0006_round_trip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig6;")
    url = pg_server.get_uri("bulat_mig6").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    def user_columns():
        engine = create_engine(url)
        try:
            return {column["name"] for column in inspect(engine).get_columns("users")}
        finally:
            engine.dispose()

    command.upgrade(config, "head")
    assert {"login_failures", "login_locked_until"} <= user_columns()
    command.downgrade(config, "0005")
    assert not {"login_failures", "login_locked_until"} & user_columns()
    command.upgrade(config, "head")
    assert {"login_failures", "login_locked_until"} <= user_columns()


def test_migration_0007_round_trip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig7;")
    url = pg_server.get_uri("bulat_mig7").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    def schema():
        engine = create_engine(url)
        try:
            inspector = inspect(engine)
            columns = {column["name"] for column in inspector.get_columns("money_operations")}
            checks = {constraint["name"] for constraint in inspector.get_check_constraints("orders")}
            return columns, checks
        finally:
            engine.dispose()

    command.upgrade(config, "head")
    columns, checks = schema()
    assert "line_no" in columns
    assert {"ck_orders_price_nonnegative", "ck_orders_vat_rate_range"} <= checks
    command.downgrade(config, "0006")
    columns, checks = schema()
    assert "line_no" not in columns
    assert not {"ck_orders_price_nonnegative", "ck_orders_vat_rate_range"} & checks
    command.upgrade(config, "head")
    columns, checks = schema()
    assert "line_no" in columns
    assert {"ck_orders_price_nonnegative", "ck_orders_vat_rate_range"} <= checks


def test_migration_0008_round_trip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig8;")
    url = pg_server.get_uri("bulat_mig8").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    def state():
        engine = create_engine(url)
        try:
            inspector = inspect(engine)
            tables = set(inspector.get_table_names())
            checks = (
                {c["name"] for c in inspector.get_check_constraints("external_links")}
                if "external_links" in tables
                else set()
            )
            uniques = (
                {u["name"] for u in inspector.get_unique_constraints("external_links")}
                if "external_links" in tables
                else set()
            )
            return tables, checks, uniques
        finally:
            engine.dispose()

    command.upgrade(config, "head")
    tables, checks, uniques = state()
    assert "external_links" in tables
    assert {"ck_external_links_system_known", "ck_external_links_kind_known"} <= checks
    assert "uq_external_links_system" in uniques

    command.downgrade(config, "0007")
    tables, _, _ = state()
    assert "external_links" not in tables

    command.upgrade(config, "head")
    tables, checks, uniques = state()
    assert "external_links" in tables
    assert {"ck_external_links_system_known", "ck_external_links_kind_known"} <= checks
    assert "uq_external_links_system" in uniques


def test_crm_external_links_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig24;")
    url = pg_server.get_uri("bulat_mig24").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1
    engine = create_engine(url)

    def insert_link(system, kind, organization_id="shop-crm"):
        with Session(engine) as session, session.begin():
            session.add(ExternalLink(
                system=system, kind=kind, local_id=uuid4(), external_id="demo-external-1",
                organization_id=organization_id,
            ))

    def links():
        with engine.connect() as conn:
            return conn.execute(text(
                "SELECT system, kind, organization_id FROM external_links ORDER BY system, kind, organization_id"
            )).all()

    try:
        command.upgrade(config, "0023")
        insert_link("elba", "bill")
        command.upgrade(config, "head")
        assert links() == [("elba", "bill", "shop-crm")]
        insert_link("shop-crm", "deal")
        insert_link("shop-crm", "deal", "demo-other-org")
        insert_link("shop-crm", "customer")
        insert_link("shop-crm", "material_line")
        insert_link("elba", "bill")

        with pytest.raises(IntegrityError, match="ck_external_links_system_known"):
            insert_link("other", "bill")
        with pytest.raises(IntegrityError, match="ck_external_links_kind_known"):
            insert_link("shop-crm", "other")
        with pytest.raises(IntegrityError, match="uq_external_links_shop_crm_external"):
            insert_link("shop-crm", "deal")

        command.downgrade(config, "0023")
        assert links() == [("elba", "bill", "shop-crm")] * 2
        indexes = {index["name"] for index in inspect(engine).get_indexes("external_links")}
        assert "uq_external_links_shop_crm_external" not in indexes
        with pytest.raises(IntegrityError, match="ck_external_links_system_known"):
            insert_link("shop-crm", "bill")
        with pytest.raises(IntegrityError, match="ck_external_links_kind_known"):
            insert_link("elba", "deal")
    finally:
        engine.dispose()


def test_external_links_org_not_null_arrives_in_0009(pg_server):
    # 0008 уже стоит на установленном демо-цехе: ограничение приходит своей ревизией, а не правкой 0008.
    pg_server.psql("CREATE DATABASE bulat_mig9;")
    url = pg_server.get_uri("bulat_mig9").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    def org_nullable():
        engine = create_engine(url)
        try:
            columns = {item["name"]: item for item in inspect(engine).get_columns("external_links")}
            return columns["organization_id"]["nullable"]
        finally:
            engine.dispose()

    command.upgrade(config, "0008")
    assert org_nullable() is True
    command.upgrade(config, "head")
    assert org_nullable() is False
    command.downgrade(config, "0008")
    assert org_nullable() is True


def test_migration_0010_round_trip(pg_server):
    from sqlalchemy import text

    pg_server.psql("CREATE DATABASE bulat_mig10;")
    url = pg_server.get_uri("bulat_mig10").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))

    command.upgrade(config, "0009")
    entity_id = str(uuid4())
    cp_id = str(uuid4())
    order_id = str(uuid4())
    cost_line_id = str(uuid4())
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(
                text(
                    "INSERT INTO legal_entities (id, name, tax_id, vat_mode) "
                    "VALUES (:id, 'ООО Демо', '0012345673', 'vat')"
                ),
                {"id": entity_id},
            )
            conn.execute(
                text("INSERT INTO counterparties (id, name, tax_id) VALUES (:id, 'Клиент Демо', '0098765437')"),
                {"id": cp_id},
            )
            conn.execute(
                text(
                    "INSERT INTO orders (id, number, legal_entity_id, counterparty_id, title, price_net, vat_rate, status, estimate_date) "
                    "VALUES (:id, 'M10-1', :le, :cp, 'Демо', 1000.00, 0.20, 'draft', '2026-11-01')"
                ),
                {"id": order_id, "le": entity_id, "cp": cp_id},
            )
            conn.execute(
                text(
                    "INSERT INTO order_cost_lines (id, order_id, kind, amount) "
                    "VALUES (:id, :order_id, 'materials', 500.00)"
                ),
                {"id": cost_line_id, "order_id": order_id},
            )
    finally:
        engine.dispose()

    def state():
        eng = create_engine(url)
        try:
            inspector = inspect(eng)
            tables = set(inspector.get_table_names())
            cost_line_cols = {c["name"]: c for c in inspector.get_columns("order_cost_lines")}
            shop_cols = {c["name"]: c for c in inspector.get_columns("shop_settings")}
            part_checks = (
                {c["name"] for c in inspector.get_check_constraints("order_parts")}
                if "order_parts" in tables
                else set()
            )
            part_uniques = (
                {u["name"] for u in inspector.get_unique_constraints("order_parts")}
                if "order_parts" in tables
                else set()
            )
            plan_checks = (
                {c["name"] for c in inspector.get_check_constraints("order_cutting_plans")}
                if "order_cutting_plans" in tables
                else set()
            )
            cost_line_indexes = {i["name"] for i in inspector.get_indexes("order_cost_lines")}
            return tables, cost_line_cols, shop_cols, part_checks, part_uniques, plan_checks, cost_line_indexes
        finally:
            eng.dispose()

    command.upgrade(config, "head")
    tables, cost_line_cols, shop_cols, part_checks, part_uniques, plan_checks, cost_line_indexes = state()
    assert {"order_parts", "order_cutting_plans"} <= tables
    assert "source" in cost_line_cols and cost_line_cols["source"]["nullable"] is False
    assert "material_rules" in shop_cols and shop_cols["material_rules"]["nullable"] is False
    assert {
        "ck_order_parts_length_positive",
        "ck_order_parts_quantity_positive",
        "ck_order_parts_weight_nonnegative",
    } <= part_checks
    assert "uq_order_parts_order_id" in part_uniques
    assert {
        "ck_order_cutting_plans_applied_all_or_none",
        "ck_order_cutting_plans_applied_variant_known",
    } <= plan_checks
    assert "uq_order_cost_lines_cutting" in cost_line_indexes

    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            src = conn.execute(
                text("SELECT source FROM order_cost_lines WHERE id = :id"),
                {"id": cost_line_id},
            ).scalar_one()
            assert src == "manual"
    finally:
        eng.dispose()

    command.downgrade(config, "0009")
    tables, cost_line_cols, shop_cols, _, _, _, cost_line_indexes = state()
    assert not {"order_parts", "order_cutting_plans"} & tables
    assert "source" not in cost_line_cols
    assert "material_rules" not in shop_cols
    assert "uq_order_cost_lines_cutting" not in cost_line_indexes

    command.upgrade(config, "head")
    tables, cost_line_cols, shop_cols, _, _, _, cost_line_indexes = state()
    assert {"order_parts", "order_cutting_plans"} <= tables
    assert "source" in cost_line_cols
    assert "material_rules" in shop_cols
    assert "uq_order_cost_lines_cutting" in cost_line_indexes
    eng = create_engine(url)
    try:
        with eng.connect() as conn:
            src = conn.execute(
                text("SELECT source FROM order_cost_lines WHERE id = :id"),
                {"id": cost_line_id},
            ).scalar_one()
            assert src == "manual"
    finally:
        eng.dispose()


def test_order_meta_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig21;")
    url = pg_server.get_uri("bulat_mig21").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    assert len(ScriptDirectory.from_config(config).get_heads()) == 1  # цепочка линейна; номер головы тест не закрепляет
    command.upgrade(config, "0021")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            old_columns = {c["name"] for c in inspect(conn).get_columns("orders")}
            le, cp, order = uuid4(), uuid4(), uuid4()
            conn.execute(text("INSERT INTO legal_entities (id,name,vat_mode) VALUES (:id,'Демо','vat')"), {"id": le})
            conn.execute(text("INSERT INTO counterparties (id,name) VALUES (:id,'Клиент Демо')"), {"id": cp})
            conn.execute(text(
                "INSERT INTO orders (id, number, legal_entity_id, counterparty_id, title, price_net, vat_rate, "
                "status, estimate_date) VALUES (:id, 'M21-1', :le, :cp, 'Демо', 10, 0, 'draft', '2026-11-01')"
            ), {"id": order, "le": le, "cp": cp})
        command.upgrade(config, "head")
        with engine.connect() as conn:
            assert conn.execute(text("SELECT id, ready_by, responsible_user_id, order_type_id FROM orders")).one() == (
                order, None, None, None)
            assert conn.scalar(text("SELECT count(*) FROM order_types")) == 0
            model_checks = {c.name for c in Base.metadata.tables["order_types"].constraints
                            if isinstance(c, CheckConstraint)}
            assert {c["name"] for c in inspect(conn).get_check_constraints("order_types")} == model_checks
        command.downgrade(config, "0021")
        with engine.connect() as conn:
            assert "order_types" not in inspect(conn).get_table_names()
            assert {c["name"] for c in inspect(conn).get_columns("orders")} == old_columns
            assert conn.scalar(text("SELECT id FROM orders")) == order
    finally:
        engine.dispose()
