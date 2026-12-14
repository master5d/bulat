import pytest

from bulat import cli


@pytest.fixture
def fake_uvicorn(monkeypatch):
    import uvicorn

    calls = []
    monkeypatch.setattr(uvicorn, "run", lambda app, **kw: calls.append(kw))
    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@localhost/bulat")
    monkeypatch.delenv("BULAT_WEB_DIST", raising=False)
    return calls


def test_serve_passes_host_and_port(fake_uvicorn):
    assert cli.main(["serve", "--host", "0.0.0.0", "--port", "8001"]) == 0
    assert cli.main(["serve"]) == 0
    assert fake_uvicorn == [{"host": "0.0.0.0", "port": 8001}, {"host": "127.0.0.1", "port": 8000}]


@pytest.mark.parametrize("port", ["0", "70000", "x"])
def test_serve_rejects_bad_port(fake_uvicorn, port, capsys):
    with pytest.raises(SystemExit) as exit_info:
        cli.main(["serve", "--port", port])
    assert exit_info.value.code == 2
    assert fake_uvicorn == []


def test_db_wait_ok(database_url, monkeypatch):
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert cli.main(["db", "wait", "--timeout", "5"]) == 0


def test_db_wait_times_out_rc2(monkeypatch, capsys):
    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat:s3cret-pw@127.0.0.1:1/bulat")
    assert cli.main(["db", "wait", "--timeout", "1"]) == 2
    err = capsys.readouterr().err
    assert "db_unavailable" in err
    assert "s3cret-pw" not in err
