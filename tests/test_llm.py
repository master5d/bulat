"""Клиент шлюза LLM против заглушки http.server на 127.0.0.1:0 (D2, D12)."""

import json
import threading
import time
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from bulat.llm import GatewayClient, ModelAnswerInvalid, ModelUnavailable, gateway_from_env, image_part, vision_from_env


def _answer(content) -> dict:
    return {"choices": [{"message": {"content": content}}]}


@contextmanager
def _stub(scenario):
    """Заглушка шлюза: пишет путь, заголовки и тело каждого запроса; отвечает по scenario(handler)."""
    seen: list[dict] = []

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _handle(self):
            length = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(length) if length else b""
            seen.append({"method": self.command, "path": self.path,
                         "headers": dict(self.headers.items()), "body": raw})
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


def _json_reply(payload, status=200):
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    return lambda handler: (status, {"Content-Type": "application/json"}, body)


MESSAGES = [{"role": "user", "content": "привет"}]


def test_complete_json_posts_pool_and_messages():
    with _stub(_json_reply(_answer('{"choice": "I1"}'))) as (base, seen):
        client = GatewayClient(base + "/v1", "test-pool")
        assert client.complete_json(MESSAGES) == {"choice": "I1"}
    assert len(seen) == 1
    assert seen[0]["method"] == "POST"
    assert seen[0]["path"] == "/v1/chat/completions"
    body = json.loads(seen[0]["body"])
    assert body["model"] == "test-pool"
    assert body["messages"] == MESSAGES
    assert body["temperature"] == 0
    assert body["max_tokens"] == 1024
    assert "response_format" not in body


def test_max_tokens_from_constructor():
    with _stub(_json_reply(_answer('{"a": 1}'))) as (base, seen):
        GatewayClient(base + "/v1", "test-pool", max_tokens=2048).complete_json(MESSAGES)
    assert json.loads(seen[0]["body"])["max_tokens"] == 2048


def _finished(content, finish_reason):
    return {"choices": [{"finish_reason": finish_reason, "message": {"content": content}}]}


def test_truncated_answer_is_its_own_class():
    content = '{"choice": null, "category": "materials", "reason": "Назнач'
    with _stub(_json_reply(_finished(content, "length"))) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid) as caught:
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
    assert str(caught.value) == "truncated"


def test_truncated_empty_content_is_truncated():
    with _stub(_json_reply(_finished("", "length"))) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid) as caught:
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
    assert str(caught.value) == "truncated"


def test_truncated_null_content_is_truncated():
    with _stub(_json_reply(_finished(None, "length"))) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid) as caught:
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
    assert str(caught.value) == "truncated"


def test_length_with_complete_json_is_accepted():
    with _stub(_json_reply(_finished('{"a": 1}', "length"))) as (base, _seen):
        assert GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES) == {"a": 1}


def test_not_json_without_length_stays_not_json():
    with _stub(_json_reply(_finished("привет", "stop"))) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid) as caught:
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
    assert str(caught.value) == "not_json"


def test_gateway_from_env_max_tokens():
    base = {"BULAT_LLM_URL": "http://127.0.0.1:9/v1", "BULAT_LLM_POOL": "p"}
    assert gateway_from_env(base).max_tokens == 1024
    assert gateway_from_env({**base, "BULAT_LLM_MAX_TOKENS": ""}).max_tokens == 1024
    assert gateway_from_env({**base, "BULAT_LLM_MAX_TOKENS": "2048"}).max_tokens == 2048
    for bad in ("0", "-5", "abc"):
        with pytest.raises(ValueError, match="^llm_max_tokens_invalid$"):
            gateway_from_env({**base, "BULAT_LLM_MAX_TOKENS": bad})


def test_key_in_header_only():
    with _stub(_json_reply(_answer('{"ok": true}'))) as (base, seen):
        client = GatewayClient(base + "/v1", "test-pool", key="k-test-123")
        client.complete_json(MESSAGES)
    headers = {name.lower(): value for name, value in seen[0]["headers"].items()}
    assert headers["authorization"] == "Bearer k-test-123"
    assert "k-test-123" not in seen[0]["path"]
    assert b"k-test-123" not in seen[0]["body"]
    assert "k-test-123" not in repr(client)


def test_strips_code_fence_and_takes_first_object():
    content = "Вот ответ:\n```json\n{\"a\": 1}\n```\n{\"b\": 2}"
    with _stub(_json_reply(_answer(content))) as (base, _seen):
        assert GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES) == {"a": 1}


def test_content_none_is_invalid():
    with _stub(_json_reply(_answer(None))) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid):
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)


def test_not_json_is_invalid():
    for content in ("не знаю", "[1, 2]"):
        with _stub(_json_reply(_answer(content))) as (base, _seen):
            with pytest.raises(ModelAnswerInvalid) as caught:
                GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
        assert str(caught.value) == "not_json"


def test_5xx_is_unavailable():
    def scenario(handler):
        return 503, {"Content-Type": "text/plain"}, b"secret-body"

    with _stub(scenario) as (base, _seen):
        with pytest.raises(ModelUnavailable) as caught:
            GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES)
    assert "secret-body" not in str(caught.value)
    assert str(caught.value) == "http_503"


def test_redirect_not_followed():
    def scenario(handler):
        if handler.path == "/v1/chat/completions":
            return 302, {"Location": "/other/chat/completions"}, b""
        return 200, {"Content-Type": "application/json"}, json.dumps(_answer('{"x": 1}')).encode()

    with _stub(scenario) as (base, seen):
        with pytest.raises(ModelUnavailable) as caught:
            GatewayClient(base + "/v1", "test-pool", key="k-test-123").complete_json(MESSAGES)
    assert str(caught.value) == "http_302"
    assert [request["path"] for request in seen] == ["/v1/chat/completions"]


def test_proxy_env_ignored(monkeypatch):
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("NO_PROXY", "")
    monkeypatch.setenv("no_proxy", "")
    with _stub(_json_reply(_answer('{"via": "direct"}'))) as (base, seen):
        assert GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES) == {"via": "direct"}
    assert len(seen) == 1


def test_timeout_is_unavailable():
    def scenario(handler):
        time.sleep(1)
        return 200, {"Content-Type": "application/json"}, json.dumps(_answer('{"late": 1}')).encode()

    with _stub(scenario) as (base, _seen):
        with pytest.raises(ModelUnavailable) as caught:
            GatewayClient(base + "/v1", "test-pool", timeout=0.2).complete_json(MESSAGES)
    assert str(caught.value) == "timeout"


def test_from_env_without_pool_is_none():
    assert gateway_from_env({"BULAT_LLM_URL": "http://127.0.0.1:9/v1"}) is None
    assert gateway_from_env({"BULAT_LLM_URL": "http://127.0.0.1:9/v1", "BULAT_LLM_POOL": ""}) is None


def test_from_env_default_url_is_local(monkeypatch):
    def no_network(*args, **kwargs):
        raise AssertionError("запрос при создании клиента")

    monkeypatch.setattr("urllib.request.OpenerDirector.open", no_network)
    client = gateway_from_env({"BULAT_LLM_POOL": "p"})
    assert client is not None
    assert client.base_url == "http://localhost:4000/v1"
    assert client.pool == "p"


def test_llm_url_invalid():
    with pytest.raises(ValueError, match="^llm_url_invalid$"):
        gateway_from_env({"BULAT_LLM_URL": "http://user@127.0.0.1:4000", "BULAT_LLM_POOL": "p"})


def test_reject_truncated_discards_parsed_json():
    reply = _json_reply(_finished('{"tables": []}', "length"))
    with _stub(reply) as (base, _seen):
        with pytest.raises(ModelAnswerInvalid) as caught:
            GatewayClient(base + "/v1", "test-pool", reject_truncated=True).complete_json(MESSAGES)
        assert str(caught.value) == "truncated"
        assert GatewayClient(base + "/v1", "test-pool").complete_json(MESSAGES) == {"tables": []}


def test_reject_truncated_keeps_normal_answer():
    with _stub(_json_reply(_finished('{"tables": []}', "stop"))) as (base, _seen):
        client = GatewayClient(base + "/v1", "test-pool", reject_truncated=True)
        assert client.complete_json(MESSAGES) == {"tables": []}


def test_image_part_is_data_url():
    assert image_part(b"\x89PNG")["image_url"]["url"] == "data:image/png;base64,iVBORw=="
    assert image_part(b"\x89PNG")["type"] == "image_url"


def test_message_with_image_is_sent_as_is():
    messages = [{"role": "user", "content": [{"type": "text", "text": "прочти"}, image_part(b"\x89PNG")]}]
    with _stub(_json_reply(_answer('{"ok": true}'))) as (base, seen):
        GatewayClient(base + "/v1", "test-pool").complete_json(messages)
    assert json.loads(seen[0]["body"])["messages"] == messages


def test_pool_name_is_stripped_and_blank_pool_is_none():
    url = {"BULAT_LLM_URL": "http://127.0.0.1:9/v1"}
    assert gateway_from_env({**url, "BULAT_LLM_POOL": "  \t "}) is None
    assert vision_from_env({**url, "BULAT_VISION_POOL": "   "}) is None
    assert gateway_from_env({**url, "BULAT_LLM_POOL": " text-pool \n"}).pool == "text-pool"
    assert vision_from_env({**url, "BULAT_VISION_POOL": " vision-pool "}).pool == "vision-pool"


def test_vision_from_env():
    base = {"BULAT_LLM_URL": "http://127.0.0.1:9/v1", "BULAT_LLM_POOL": "text-pool"}
    assert vision_from_env(base) is None
    assert vision_from_env({**base, "BULAT_VISION_POOL": ""}) is None
    client = vision_from_env({**base, "BULAT_VISION_POOL": "vision-pool", "BULAT_LLM_KEY": "k-test-123"})
    assert client is not None
    assert client.pool == "vision-pool"
    assert client.base_url == "http://127.0.0.1:9/v1"
    assert client.max_tokens == 4096
    assert client._timeout == 120.0
    assert client.reject_truncated is True
    assert "k-test-123" not in repr(client)
    tuned = vision_from_env({**base, "BULAT_VISION_POOL": "v", "BULAT_VISION_MAX_TOKENS": "8192",
                             "BULAT_VISION_TIMEOUT": "300"})
    assert tuned.max_tokens == 8192
    assert tuned._timeout == 300.0
    for bad in ("0", "-1", "abc"):
        with pytest.raises(ValueError, match="^vision_max_tokens_invalid$"):
            vision_from_env({**base, "BULAT_VISION_POOL": "v", "BULAT_VISION_MAX_TOKENS": bad})
    for bad in ("0", "601", "x"):
        with pytest.raises(ValueError, match="^vision_timeout_invalid$"):
            vision_from_env({**base, "BULAT_VISION_POOL": "v", "BULAT_VISION_TIMEOUT": bad})
