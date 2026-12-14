import pytest
from fastapi.testclient import TestClient
from sqlalchemy.exc import OperationalError

from bulat.api import create_app


def test_health_ok_anonymous(anon_client, monkeypatch):
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    response = anon_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok", "version": response.json()["version"], "demo": False}
    assert response.json()["version"]
    assert response.headers["X-Content-Type-Options"] == "nosniff"
    assert "Content-Security-Policy" in response.headers


@pytest.mark.parametrize(("flag", "expected"), [(None, False), ("true", False), ("1", True)])
def test_health_demo_flag(anon_client, monkeypatch, flag, expected):
    if flag is None:
        monkeypatch.delenv("BULAT_DEMO", raising=False)
    else:
        monkeypatch.setenv("BULAT_DEMO", flag)
    response = anon_client.get("/api/v1/health")
    assert response.status_code == 200
    assert response.json()["demo"] is expected


class _DeadSession:
    def execute(self, *args, **kwargs):
        raise OperationalError("SELECT 1", {}, Exception("connection refused"))

    def commit(self):
        pass

    def rollback(self):
        pass


def test_health_db_down_503():
    with TestClient(create_app(lambda: _DeadSession())) as client:
        response = client.get("/api/v1/health")
    assert (response.status_code, response.json()) == (503, {"error": "db_unavailable"})
