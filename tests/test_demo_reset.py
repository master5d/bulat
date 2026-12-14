from datetime import date

import pytest
from sqlalchemy import event, func, inspect, select, text

from bulat.cli import main
from bulat.db.models import (
    ApiToken,
    Inquiry,
    Offer,
    Order,
    OrderMaterialLine,
    OrderMaterialMovement,
    OrderType,
    Section,
    ShopSettings,
    User,
    Worker,
)
from bulat.demo.bootstrap import DEMO_SHOP
from bulat.demo.kmd_package import ORDER as KMD_ORDER
from bulat.demo.offers import _ORDER as OFFER_ORDER
from bulat.demo.reset import reset_demo
from bulat.domain import MaterialSource, MaterialUnit
from bulat.errors import DemoRefused
from bulat.services.settings import upsert_shop
from factories import SYS, make_order, make_section, make_shop, make_tablet_token, make_user

TODAY = date(2026, 11, 20)
PASSWORD = "synthetic-reset-password"
PIN = "593671"
RESET = "/api/v1/demo/reset"


@pytest.fixture
def demo_env(monkeypatch):
    monkeypatch.setenv("BULAT_DEMO", "1")
    monkeypatch.setenv("BULAT_DEMO_PASSWORD", PASSWORD)
    monkeypatch.setenv("BULAT_DEMO_PIN", PIN)


def _demo_shop(session):
    upsert_shop(session, SYS, name=DEMO_SHOP, timezone="Europe/Moscow", unpaid_breaks=[])


def _counts(session):
    return tuple(
        session.scalar(select(func.count()).select_from(model))
        for model in (Order, User, Inquiry, OrderMaterialLine, OrderMaterialMovement)
    )


def _ledger_sources(session):
    return [
        (number, unit, source)
        for number, unit, source in session.execute(
            select(Order.number, OrderMaterialLine.unit, OrderMaterialLine.source)
            .join(Order, Order.id == OrderMaterialLine.order_id)
            .order_by(Order.number, OrderMaterialLine.position)
        ).all()
    ]


def test_reset_refuses_without_flag(session, monkeypatch):
    _demo_shop(session)
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    with pytest.raises(DemoRefused):
        reset_demo(session.get_bind(), today=TODAY)


def test_reset_refuses_foreign_shop(session, client, demo_env, monkeypatch):
    make_shop(session)
    make_order(session)
    before = _counts(session)
    assert min(before[:2]) > 0
    session.commit()
    connection = session.get_bind()
    exclusive_statements = []
    def forbid_migration(*args, **kwargs):
        pytest.fail("migration attempted on an existing shop")

    monkeypatch.setattr("alembic.command.upgrade", forbid_migration)

    def capture_exclusive(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith(("LOCK TABLE", "TRUNCATE", "ALTER ", "CREATE ", "DROP ")):
            exclusive_statements.append(statement)

    event.listen(connection, "before_cursor_execute", capture_exclusive)
    try:
        with pytest.raises(DemoRefused):
            reset_demo(connection, today=TODAY)
        response = client.post(RESET)
    finally:
        event.remove(connection, "before_cursor_execute", capture_exclusive)
    assert (response.status_code, response.json()) == (409, {"error": "demo_refused"})
    assert _counts(session) == before
    assert exclusive_statements == []


@pytest.mark.parametrize("missing", ["BULAT_DEMO_PASSWORD", "BULAT_DEMO_PIN"])
def test_reset_requires_credentials(session, client, demo_env, monkeypatch, missing):
    _demo_shop(session)
    make_order(session)
    before = _counts(session)
    session.commit()
    monkeypatch.delenv(missing)
    response = client.post(RESET)
    assert (response.status_code, response.json()) == (409, {"error": "demo_refused"})
    assert _counts(session) == before


def test_reset_twice_same_seed(session, demo_env):
    revision = session.scalar(text("SELECT version_num FROM alembic_version"))
    reset_demo(session.get_bind(), today=TODAY)
    def metadata():
        return session.execute(select(Order.number, Order.ready_by, User.login, OrderType.name)
                               .join(User, User.id == Order.responsible_user_id)
                               .join(OrderType, OrderType.id == Order.order_type_id).order_by(Order.number)).all()

    baseline = _counts(session)
    before_meta = metadata()
    assert len(before_meta) == 8
    assert session.scalar(select(func.count()).select_from(OrderType)) == 4
    assert min(baseline) > 0
    assert session.scalar(select(func.count()).select_from(Offer)) > 0
    ledger_sources = _ledger_sources(session)
    assert ledger_sources == [
        (KMD_ORDER, MaterialUnit.KG, MaterialSource.CLIENT),
        (KMD_ORDER, MaterialUnit.M, MaterialSource.STOCK),
        (OFFER_ORDER, MaterialUnit.M, MaterialSource.STOCK),
        (OFFER_ORDER, MaterialUnit.KG, MaterialSource.CLIENT),
    ]
    make_user(session, "extra-user", "staff")
    session.commit()
    reset_demo(session.get_bind(), today=TODAY)
    assert _counts(session) == baseline
    assert metadata() == before_meta
    assert session.scalar(select(func.count()).select_from(OrderType)) == 4
    assert session.scalars(text("SELECT code FROM block_reasons ORDER BY position")).all() == [
        "no_parts", "drawing_error", "wrong_task", "equipment_busy", "other",
    ]
    assert _ledger_sources(session) == ledger_sources
    assert session.scalar(select(User.id).where(User.login == "extra-user")) is None
    assert session.scalar(select(func.count()).select_from(ApiToken)) == 0
    assert session.scalar(text("SELECT version_num FROM alembic_version")) == revision
    assert session.scalar(text(
        "SELECT tgenabled = 'O' FROM pg_trigger WHERE tgrelid = 'journal'::regclass AND tgname = 'journal_no_truncate'"
    ))


def test_reset_rolls_back_on_seed_failure(session, client, demo_env, monkeypatch):
    _demo_shop(session)
    make_order(session)
    before = _counts(session)
    session.commit()

    def fail_after_bootstrap(s, **kwargs):
        assert s.scalar(select(User.id).where(User.login == "owner")) is not None
        raise RuntimeError("synthetic seed failure")

    monkeypatch.setattr("bulat.demo.inquiries.seed_inquiries", fail_after_bootstrap)
    with pytest.raises(RuntimeError, match="synthetic seed failure"):
        reset_demo(session.get_bind(), today=TODAY)
    assert _counts(session) == before
    assert client.get("/api/v1/auth/me").status_code == 200
    assert session.scalar(text(
        "SELECT tgenabled = 'O' FROM pg_trigger WHERE tgrelid = 'journal'::regclass AND tgname = 'journal_no_truncate'"
    ))


def test_old_token_401_after_reset(session, client, demo_env):
    _demo_shop(session)
    assert client.get("/api/v1/auth/me").status_code == 200
    assert client.post(RESET).status_code == 202
    assert client.get("/api/v1/auth/me").status_code == 401


def test_demo_password_logs_in(session, anon_client, _clients, demo_env):
    reset_demo(session.get_bind(), today=TODAY)
    login = anon_client.post("/api/v1/auth/login", json={"login": "owner", "password": PASSWORD})
    assert login.status_code == 200
    assert login.json()["user"]["login"] == "owner"
    worker = session.scalars(select(Worker).order_by(Worker.personnel_no)).first()
    tablet = _clients(make_tablet_token(session, session.get(Section, worker.section_id)))
    signed_in = tablet.post("/api/v1/worker/tablet/pin", json={"personnel_no": worker.personnel_no, "pin": PIN})
    assert signed_in.status_code == 200
    assert signed_in.json()["worker"]["id"] == str(worker.id)


def test_reset_route_owner_only(session, client_as, agent_client, client, anon_client, demo_env):
    _demo_shop(session)
    session.commit()  # Откат анонимного запроса не должен снять подготовку демо-цеха.
    assert anon_client.post(RESET).status_code == 401
    staff = client_as("staff", login="reset-staff")
    master = client_as("master", login="reset-master", section=make_section(session))
    for denied in (staff, master, agent_client()):
        assert denied.post(RESET).status_code == 403
    assert client.post(RESET).status_code == 202


def test_reset_route_without_flag(session, client, monkeypatch):
    _demo_shop(session)
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    response = client.post(RESET)
    assert (response.status_code, response.json()) == (409, {"error": "demo_refused"})


def test_reset_cli(pg_server, demo_env, monkeypatch, capsys):
    from test_users import _cli_database, _session

    url = _cli_database(pg_server, "bulat_demo_reset")
    monkeypatch.setenv("BULAT_DATABASE_URL", url)
    monkeypatch.delenv("BULAT_DEMO")
    capsys.readouterr()
    assert main(["demo", "reset"]) == 2
    assert capsys.readouterr().err.strip() == "demo_refused"
    monkeypatch.setenv("BULAT_DEMO", "1")
    assert main(["demo", "reset", "--today", TODAY.isoformat()]) == 0
    output = capsys.readouterr()
    assert all(secret not in output.out + output.err for secret in (PASSWORD, PIN))
    with _session(url) as s:
        assert min(_counts(s)) > 0
        assert s.get(ShopSettings, 1).started_on == TODAY.replace(day=1)


def test_cli_reset_migrates_new_database(pg_server, demo_env, monkeypatch, migrated_url, tmp_path):
    from test_users import _session

    pg_server.psql("CREATE DATABASE bulat_demo_new;")
    url = pg_server.get_uri("bulat_demo_new").replace("postgresql://", "postgresql+psycopg://", 1)
    monkeypatch.setenv("BULAT_DATABASE_URL", url)
    monkeypatch.chdir(tmp_path)
    for missing in ("BULAT_DEMO", "BULAT_DEMO_PASSWORD", "BULAT_DEMO_PIN"):
        with monkeypatch.context() as env:
            env.delenv(missing)
            assert main(["demo", "reset"]) == 2
        with _session(url) as s:
            assert inspect(s.connection()).get_table_names(schema="public") == []

    assert main(["demo", "reset", "--today", TODAY.isoformat()]) == 0
    with _session(migrated_url) as migrated, _session(url) as seeded:
        revision = text("SELECT version_num FROM alembic_version")
        assert seeded.scalar(revision) == migrated.scalar(revision)
        assert seeded.scalar(select(ShopSettings.name)) == DEMO_SHOP
        assert min(_counts(seeded)) > 0
        assert seeded.scalar(select(func.count()).select_from(Offer)) > 0


def test_cli_reset_reports_missing_migrations(pg_server, demo_env, monkeypatch, tmp_path, capsys):
    from test_users import _session

    pg_server.psql("CREATE DATABASE bulat_demo_no_config;")
    url = pg_server.get_uri("bulat_demo_no_config").replace("postgresql://", "postgresql+psycopg://", 1)
    monkeypatch.setenv("BULAT_DATABASE_URL", url)
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("bulat.demo.reset.__file__", str(tmp_path / "src/bulat/demo/reset.py"))
    capsys.readouterr()
    assert main(["demo", "reset"]) == 1
    assert capsys.readouterr().err.strip() == "migrations_not_found"
    with _session(url) as s:
        assert inspect(s.connection()).get_table_names(schema="public") == []
