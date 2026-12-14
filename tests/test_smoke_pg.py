from sqlalchemy import text


def test_postgres_is_16(engine):
    with engine.connect() as c:
        assert c.execute(text("select version()")).scalar_one().startswith("PostgreSQL 16")
