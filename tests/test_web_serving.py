import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from fastapi.testclient import TestClient
from starlette.routing import Route

from bulat.api import create_app
from bulat.api.web import CSP

EXPECTED_CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
    "form-action 'self'"
)
ASSET_CACHE = "public, max-age=31536000, immutable"


def _make_dist(root):
    dist = root / "dist"
    (dist / "assets").mkdir(parents=True)
    (dist / "index.html").write_text('<!doctype html><div id="root"></div>', encoding="utf-8")
    (dist / "assets" / "app-1a2b.js").write_text("console.log(1);\n", encoding="utf-8")
    return dist


@pytest.fixture
def web_client(tmp_path, session):
    dist = _make_dist(tmp_path)
    with TestClient(create_app(lambda: session, web_dist=dist)) as test_client:
        yield test_client


def _spa_routes(app):
    return [route for route in app.routes if isinstance(route, Route) and "{path:path}" in route.path]


def _api_paths(app):
    return sorted(
        (context.path, tuple(sorted(context.methods or ())))
        for context in iter_route_contexts(app.routes)
        if isinstance(context.original_route, APIRoute)
    )


def test_api_only_without_dist(client):
    r = client.get("/orders/1")
    assert r.status_code == 404
    assert r.json() == {"error": "not_found"}
    assert _spa_routes(client.app) == []


def test_index_fallback_no_cache(web_client):
    r = web_client.get("/orders/123")
    assert r.status_code == 200
    assert "id=\"root\"" in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_assets_immutable(web_client):
    r = web_client.get("/assets/app-1a2b.js")
    assert r.status_code == 200
    assert r.headers["cache-control"] == ASSET_CACHE


def test_unknown_api_json_404(web_client):
    r = web_client.get("/api/v1/nope")
    assert (r.status_code, r.json()) == (404, {"error": "not_found"})
    assert r.headers["content-type"].startswith("application/json")


def test_assets_path_traversal_404(web_client):
    # TestClient передаёт эти пути серверу без нормализации; голое /assets/../index.html клиент схлопывает сам.
    for path in ("/assets/..%2Findex.html", "/assets/%2e%2e/%2e%2e/pyproject.toml", "/assets/..%5cindex.html"):
        r = web_client.get(path)
        assert r.status_code == 404, path
        assert r.json() == {"error": "not_found"}, path


def test_csp_exact(web_client):
    assert CSP == EXPECTED_CSP
    r = web_client.get("/")
    assert r.headers["content-security-policy"] == CSP


EXPECTED_PERMISSIONS_POLICY = "camera=(self), microphone=(), geolocation=()"


def test_security_headers_on_api_and_index(web_client):
    me = web_client.get("/api/v1/auth/me")
    assert me.status_code == 401
    for r in (me, web_client.get("/"), web_client.get("/assets/app-1a2b.js")):
        assert r.headers["content-security-policy"] == CSP
        assert r.headers["x-content-type-options"] == "nosniff"
        assert r.headers["referrer-policy"] == "no-referrer"
        assert r.headers["permissions-policy"] == EXPECTED_PERMISSIONS_POLICY


def test_security_headers_on_unhandled_500(session):
    app = create_app(lambda: session)

    async def boom():
        raise RuntimeError("boom")

    app.add_api_route("/api/v1/test-boom", boom, methods=["GET"])
    with TestClient(app, raise_server_exceptions=False) as test_client:
        r = test_client.get("/api/v1/test-boom")
    assert r.status_code == 500
    assert r.headers["content-security-policy"] == CSP
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert r.headers["permissions-policy"] == EXPECTED_PERMISSIONS_POLICY



def test_api_method_mismatch_405_with_web_dist(web_client):
    r = web_client.get("/api/v1/auth/login")
    assert (r.status_code, r.json()) == (405, {"error": "method_not_allowed"})


def test_route_completeness_with_web_dist(web_client, client):
    assert _api_paths(web_client.app) == _api_paths(client.app)
    assert len(_spa_routes(web_client.app)) == 1


def test_serve_bad_web_dist_exit_2(monkeypatch, capsys, tmp_path):
    import uvicorn

    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@127.0.0.1:1/bulat_absent")
    monkeypatch.setenv("BULAT_WEB_DIST", str(tmp_path))
    monkeypatch.setattr(uvicorn, "run", lambda *args, **kwargs: pytest.fail("server started"))
    assert main(["serve"]) == 2
    assert "BULAT_WEB_DIST" in capsys.readouterr().err


def test_serve_web_dist_passes_to_app(monkeypatch, tmp_path):
    import uvicorn

    from bulat.cli import main

    dist = _make_dist(tmp_path)
    started = []
    monkeypatch.setenv("BULAT_DATABASE_URL", "postgresql+psycopg://bulat@127.0.0.1:1/bulat_absent")
    monkeypatch.setenv("BULAT_WEB_DIST", str(dist))
    monkeypatch.setattr(uvicorn, "run", lambda app, **kwargs: started.append((app, kwargs)))
    assert main(["serve"]) == 0
    assert len(started) == 1
    app, kwargs = started[0]
    assert kwargs == {"host": "127.0.0.1", "port": 8000}
    assert len(_spa_routes(app)) == 1


def test_root_pwa_files_served(tmp_path, session):
    from bulat.api.web import ROOT_FILES

    dist = _make_dist(tmp_path)
    for name in ROOT_FILES:
        (dist / name).write_text("dummy", encoding="utf-8")
    with TestClient(create_app(lambda: session, web_dist=dist)) as test_client:
        for name, media_type in ROOT_FILES.items():
            r = test_client.get(f"/{name}")
            assert r.status_code == 200, name
            assert r.headers["cache-control"] == "no-cache", name
            assert r.headers["content-type"] == media_type, name


def test_root_unknown_file_gets_index(web_client):
    r = web_client.get("/robots.txt")
    assert r.status_code == 200
    assert 'id="root"' in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_w_route_gets_index(web_client):
    r = web_client.get("/w/o/3fa85f64-5717-4562-b3fc-2c963f66afa6")
    assert r.status_code == 200
    assert 'id="root"' in r.text
    assert r.headers["cache-control"] == "no-cache"


def test_permissions_policy_header(web_client, session):
    expected = "camera=(self), microphone=(), geolocation=()"
    r_api = web_client.get("/api/v1/auth/me")
    assert r_api.headers["permissions-policy"] == expected
    r_index = web_client.get("/")
    assert r_index.headers["permissions-policy"] == expected

    app = create_app(lambda: session)

    async def boom():
        raise RuntimeError("boom")

    app.add_api_route("/api/v1/test-boom", boom, methods=["GET"])
    with TestClient(app, raise_server_exceptions=False) as test_client:
        r_500 = test_client.get("/api/v1/test-boom")
    assert r_500.status_code == 500
    assert r_500.headers["permissions-policy"] == expected

