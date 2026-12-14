import pytest
from pathlib import Path
from pgserver import get_server
from sqlalchemy import create_engine
from alembic import command
from alembic.config import Config
from sqlalchemy.orm import Session
from bulat.db.session import BulatSession


@pytest.fixture
def _clients(session):
    # Открывает клиентов приложения на общей сессии фикстуры и закрывает их после теста.
    from contextlib import ExitStack
    from fastapi.testclient import TestClient
    from bulat.api import create_app

    with ExitStack() as stack:
        def open_client(token=None):
            # Фиксируем пользователя и токен в точке сохранения: откат неудачного запроса (401, 422) не снимает вход.
            # Внешняя транзакция фикстуры session всё равно откатывается после теста.
            session.commit()
            test_client = stack.enter_context(TestClient(create_app(lambda: session)))
            if token is not None:
                test_client.headers["Authorization"] = f"Bearer {token}"
            return test_client

        yield open_client


@pytest.fixture
def client(session, _clients):
    # Владелец test: вход и заведение пишутся в журнал, токен идёт в заголовке по умолчанию.
    from bulat.domain import UserRole
    from factories import make_human_token, make_user

    return _clients(make_human_token(session, make_user(session, "test", UserRole.OWNER)))


@pytest.fixture
def client_as(session, _clients):
    from factories import make_human_token, make_user

    def factory(role, *, login, section=None, worker=None, password=None):
        user = make_user(session, login, role, section_id=getattr(section, "id", section),
                         worker_id=getattr(worker, "id", worker), password=password)
        return _clients(make_human_token(session, user))

    return factory


@pytest.fixture
def agent_client(session, _clients):
    from factories import make_agent_token

    def factory(name="tester"):
        return _clients(make_agent_token(session, name))

    return factory


@pytest.fixture
def anon_client(_clients):
    return _clients()


@pytest.fixture(scope="session")
def pg_server(tmp_path_factory):
    server = get_server(tmp_path_factory.mktemp("pgdata"), cleanup_mode="stop")
    yield server
    server.cleanup()


@pytest.fixture(scope="session")
def database_url(pg_server):
    pg_server.psql("CREATE DATABASE bulat_test;")
    return pg_server.get_uri("bulat_test").replace(
        "postgresql://", "postgresql+psycopg://", 1
    )


@pytest.fixture(scope="session")
def engine(database_url):
    db_engine = create_engine(database_url)
    yield db_engine
    db_engine.dispose()


@pytest.fixture(scope="session")
def migrated_url(database_url):
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


@pytest.fixture
def session(engine, migrated_url):
    connection = engine.connect()
    transaction = connection.begin()
    db_session = BulatSession(bind=connection, join_transaction_mode="create_savepoint")
    try:
        yield db_session
    finally:
        db_session.close()
        transaction.rollback()
        connection.close()
