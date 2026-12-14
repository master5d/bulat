"""Тесты HTTP-клиента Контур.Эльбы (D6)."""

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bulat.country.ru.elba import DEFAULT_ELBA_URL, ElbaClient, ElbaError, elba_from_env
from elba_stub import ElbaStub

ORG_ID = "972252c5-6551-4ec4-90ad-cb5b296490cb"


@contextmanager
def _http_stub(scenario):
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            seen.append(
                {
                    "method": self.command,
                    "path": self.path,
                    "headers": dict(self.headers.items()),
                    "body": raw,
                }
            )
            status, headers, body = scenario(self)
            try:
                self.send_response(status)
                for name, value in headers.items():
                    self.send_header(name, value)
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            except OSError:
                pass

        do_GET = _handle
        do_POST = _handle

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    server.daemon_threads = True
    thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}", seen
    finally:
        server.shutdown()
        server.server_close()


def test_client_sends_key_header_only():
    stub = ElbaStub(api_key="elba-secret-key-999")
    stub.add_organization(id=ORG_ID, inn="0066558004", kpp="006655001")
    client = ElbaClient("https://elba.example", "elba-secret-key-999", transport=stub)

    client.organizations()
    client.news(ORG_ID, offset=0, limit=50)

    assert stub.request_count == 2
    for req in stub.requests:
        assert req["url"].startswith("https://elba.example/v1/")
        assert "elba-secret-key-999" not in req["url"]
        headers_lower = {k.lower(): v for k, v in req["headers"].items()}
        assert headers_lower.get("x-kontur-apikey") == "elba-secret-key-999"
        assert "authorization" not in headers_lower
        if req["body"]:
            assert b"elba-secret-key-999" not in req["body"]


def test_client_errors_map_codes():
    secret = "elba-secret-key-42"

    def make_error_body(status: int, code: str = "InvalidData") -> bytes:
        return json.dumps(
            {
                "statusCode": status,
                "traceId": f"trace-{status}",
                "error": {
                    "code": code,
                    "message": f"Sensitive error message with key {secret}",
                },
            }
        ).encode("utf-8")

    cases = [
        (401, "elba_auth_failed"),
        (403, "elba_auth_failed"),
        (402, "elba_tariff"),
        (404, "elba_not_found"),
        (409, "elba_conflict"),
        (400, "elba_rejected"),
        (429, "elba_unavailable"),
        (500, "elba_unavailable"),
    ]

    for status, expected_code in cases:
        client = ElbaClient(
            "https://elba.example",
            secret,
            transport=lambda m, u, h, b, s=status: (s, make_error_body(s)),
        )
        with pytest.raises(ElbaError) as caught:
            client.organizations()
        err = caught.value
        assert err.code == expected_code
        assert "message" not in err.detail
        if status == 400:
            assert err.detail["traceId"] == "trace-400"
            assert err.detail["code"] == "InvalidData"
            assert "message" not in err.detail

    # Таймаут
    def timeout_transport(m, u, h, b):
        raise TimeoutError("timed out")

    client_timeout = ElbaClient("https://elba.example", secret, transport=timeout_transport)
    with pytest.raises(ElbaError) as caught_timeout:
        client_timeout.organizations()
    assert caught_timeout.value.code == "elba_unavailable"

    # Сетевая ошибка
    def network_transport(m, u, h, b):
        raise OSError(f"connection refused for {secret}")

    client_net = ElbaClient("https://elba.example", secret, transport=network_transport)
    with pytest.raises(ElbaError) as caught_net:
        client_net.organizations()
    assert caught_net.value.code == "elba_unavailable"


def test_client_key_never_in_errors():
    secret = "super-secret-kontur-key-777"

    def EchoBody(status: int) -> bytes:
        return json.dumps(
            {
                "statusCode": status,
                "traceId": f"tr-{secret}-id",
                "error": {
                    "code": f"code-{secret}",
                    "message": f"Key {secret} rejected",
                },
            }
        ).encode("utf-8")

    transports = [
        lambda m, u, h, b, s=status: (s, EchoBody(s))
        for status in (400, 401, 402, 403, 404, 409, 429, 500)
    ] + [
        lambda m, u, h, b: (_ for _ in ()).throw(TimeoutError(secret)),
        lambda m, u, h, b: (_ for _ in ()).throw(OSError(secret)),
    ]

    client_repr = ElbaClient("https://elba.example", secret, transport=transports[0])
    assert secret not in repr(client_repr)
    assert secret not in str(client_repr)

    for tr in transports:
        client = ElbaClient("https://elba.example", secret, transport=tr)
        with pytest.raises(ElbaError) as caught:
            client.organizations()
        err = caught.value
        assert secret not in str(err)
        assert secret not in repr(err)
        assert secret not in json.dumps(err.detail, ensure_ascii=False)


def test_search_contractors_polls_long_running_task():
    stub = ElbaStub(api_key="k-poll")
    stub.add_organization(id=ORG_ID, inn="0066558004", kpp="006655001")
    created = stub.add_contractor(
        ORG_ID,
        name='ООО "Завод МК"',
        inn="0012345678",
        kpp="001234001",
    )

    sleeps: list[float] = []
    stub.search_mode = "async"
    stub.search_poll_steps = 2  # дважды inProcess, на третий опрос completed

    client = ElbaClient("https://elba.example", "k-poll", transport=stub, sleep=sleeps.append)
    found = client.search_contractors(ORG_ID, "0012345678", "001234001")
    assert len(found) == 1
    assert found[0]["id"] == created["id"]
    assert sleeps == [1.0, 1.0, 1.0]

    # 10 раз inProcess → elba_unavailable
    stub_slow = ElbaStub(api_key="k-poll")
    stub_slow.add_organization(id=ORG_ID, inn="0066558004", kpp="006655001")
    stub_slow.search_mode = "async"
    stub_slow.search_poll_steps = 10
    sleeps_slow: list[float] = []

    client_slow = ElbaClient("https://elba.example", "k-poll", transport=stub_slow, sleep=sleeps_slow.append)
    with pytest.raises(ElbaError) as caught:
        client_slow.search_contractors(ORG_ID, "0012345678", "001234001")
    assert caught.value.code == "elba_unavailable"
    assert len(sleeps_slow) == 10


def test_client_no_proxy_no_redirect(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTPS_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("https_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("no_proxy", "")

    # 1. Прокси окружения игнорируется
    def ok_scenario(handler):
        body = json.dumps({"organizations": [{"id": ORG_ID, "inn": "0066558004", "kpp": "006655001"}]}).encode("utf-8")
        return 200, {"Content-Type": "application/json"}, body

    with _http_stub(ok_scenario) as (base, seen):
        client = ElbaClient(base, "k-direct")
        orgs = client.organizations()
    assert len(orgs) == 1
    assert len(seen) == 1
    assert seen[0]["path"] == "/v1/organizations"

    # 2. 302 редирект не выполняется
    def redirect_scenario(handler):
        if handler.path == "/v1/organizations":
            return 302, {"Location": "/other/organizations"}, b""
        return 200, {"Content-Type": "application/json"}, b'{"organizations": []}'

    with _http_stub(redirect_scenario) as (base, seen_redir):
        client_redir = ElbaClient(base, "k-direct")
        with pytest.raises(ElbaError) as caught:
            client_redir.organizations()
    assert caught.value.code == "elba_unavailable"
    assert [req["path"] for req in seen_redir] == ["/v1/organizations"]


def test_from_env_without_key_is_none(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("сетевой запрос при создании клиента")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", no_network)

    assert elba_from_env({}) is None
    assert elba_from_env({"BULAT_ELBA_KEY": ""}) is None
    assert elba_from_env({"BULAT_ELBA_KEY": "   "}) is None

    client = elba_from_env({"BULAT_ELBA_KEY": "k-env-1"})
    assert client is not None
    assert client.base_url == DEFAULT_ELBA_URL
    assert DEFAULT_ELBA_URL == "https://elba-api.kontur.ru"
    assert "k-env-1" not in repr(client)


def test_from_env_bad_settings_is_config_error():
    from bulat.country.ru.elba.client import ElbaConfigError
    from bulat.errors import BulatError

    cases = [({"BULAT_ELBA_URL": "ftp://x"}, "elba_url_invalid"),
             ({"BULAT_ELBA_TIMEOUT": "abc"}, "elba_timeout_invalid"),
             ({"BULAT_ELBA_TIMEOUT": "0"}, "elba_timeout_invalid"),
             ({"BULAT_ELBA_TIMEOUT": "nan"}, "elba_timeout_invalid"),
             ({"BULAT_ELBA_TIMEOUT": "inf"}, "elba_timeout_invalid")]
    for extra, reason in cases:
        with pytest.raises(ElbaConfigError) as caught:
            elba_from_env({"BULAT_ELBA_KEY": "k", **extra})
        assert isinstance(caught.value, ElbaError) and isinstance(caught.value, BulatError)
        assert caught.value.code == "elba_config_invalid"
        assert caught.value.http_status == 503
        assert caught.value.detail == {"reason": reason}
