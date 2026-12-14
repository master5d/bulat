import io
import json
from importlib.metadata import version

import pytest

from bulat.api import create_app
from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import AGENT_READABLE, MCP_HIDDEN
from bulat.cli import main
from bulat.mcp.client import ApiClient
from bulat.mcp.server import READ_TOOLS, McpServer, act_tool_name, input_schema
from agent_helpers import ApiTransport
from factories import make_agent_token, make_order, make_shop


@pytest.fixture
def mcp(session, _clients):
    token = make_agent_token(session, "tester")
    server = McpServer(ApiTransport(_clients(token)), version("bulat"))
    server.test_token = token
    return server


def _call(server, name, arguments, request_id=1):
    return server.handle({"jsonrpc": "2.0", "id": request_id, "method": "tools/call",
                          "params": {"name": name, "arguments": arguments}})


def _initialize(server, protocol):
    return server.handle({"jsonrpc": "2.0", "id": 1, "method": "initialize",
                          "params": {"protocolVersion": protocol, "capabilities": {},
                                     "clientInfo": {"name": "test", "version": "0"}}})


def test_initialize_echoes_known_version(mcp):
    result = _initialize(mcp, "2025-03-26")["result"]
    assert result["protocolVersion"] == "2025-03-26"
    assert result["serverInfo"]["name"] == "bulat"
    assert result["capabilities"] == {"tools": {"listChanged": False}}


def test_initialize_unknown_version(mcp):
    assert _initialize(mcp, "1999-01-01")["result"]["protocolVersion"] == "2025-06-18"


def test_notifications_initialized_no_response(mcp):
    assert mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}) is None


def test_ping(mcp):
    assert mcp.handle({"jsonrpc": "2.0", "id": 7, "method": "ping"}) == {"jsonrpc": "2.0", "id": 7, "result": {}}


def test_unknown_method(mcp):
    assert mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "resources/list"})["error"]["code"] == -32601


def test_parse_error_and_invalid_request(mcp):
    stdout = io.StringIO()
    assert mcp.serve(io.StringIO("{oops\n[1]\n"), stdout) == 0
    lines = stdout.getvalue().splitlines()
    assert len(lines) == 2
    first, second = (json.loads(line) for line in lines)
    assert (first["id"], first["error"]["code"]) == (None, -32700)
    assert (second["id"], second["error"]["code"]) == (None, -32600)


def test_tools_list_names(mcp):
    tools = mcp.handle({"jsonrpc": "2.0", "id": 3, "method": "tools/list"})["result"]["tools"]
    names = {tool["name"] for tool in tools}
    acts = {name for name in names if name.startswith("act_")}
    gets = {name for name in names if name.startswith("get_")}
    assert len(acts) == 27 and len(gets) == 25 and names == acts | gets
    assert acts == {act_tool_name(action) for action in EXECUTORS if action not in MCP_HIDDEN}
    assert {"act_order_create", "act_action_set_stage", "act_inquiry_create", "act_inquiry_update"} <= acts
    assert {"act_inquiry_metal_set", "act_inquiry_metal_compute", "act_inquiry_submit"} <= acts
    assert {"act_offer_create", "act_offer_update"} <= acts
    assert {"get_inquiries", "get_inquiry", "get_tariffs", "get_quote_operations", "get_load_factor"} <= gets
    assert {"get_inquiry_parts", "get_inquiry_metal", "get_metal_markup"} <= gets
    assert "get_offer_readiness" in gets
    assert not {"act_worker_create", "act_section_create"} & names
    assert not {"act_inquiry_confirm", "act_inquiry_return", "act_inquiry_reopen"} & names
    assert not {"act_inquiry_create_order", "act_inquiry_close", "act_offer_issue",
                "act_offer_send", "act_offer_accept", "act_offer_decline"} & names
    assert gets == set(READ_TOOLS)
    assert {tool.path for tool in READ_TOOLS.values()} == AGENT_READABLE - MCP_HIDDEN
    openapi = create_app().openapi()
    for name, tool in READ_TOOLS.items():
        # У маршрутов есть ещё заголовок authorization (get_principal): сравниваем только путь и строку запроса.
        parameters = openapi["paths"]["/api/v1" + tool.path][tool.method.lower()].get("parameters", [])
        assert set(tool.args) == {p["name"] for p in parameters if p["in"] in {"path", "query"}}, name
    assert set(READ_TOOLS["get_operations"].args) == {"account_id", "from", "to", "status"}


def test_get_offer_readiness_contract_and_call(mcp, client, session):
    tool = READ_TOOLS["get_offer_readiness"]
    assert tuple(tool) == (
        "GET", "/settings/offer-readiness", (), "Чего не хватает цеху для расчёта и выпуска КП",
    )
    make_shop(session)
    expected = client.get("/api/v1/settings/offer-readiness")
    assert expected.status_code == 200, expected.text
    result = _call(mcp, "get_offer_readiness", {})["result"]
    assert result["isError"] is False
    assert result["structuredContent"] == expected.json()
    assert json.loads(result["content"][0]["text"]) == expected.json()
    assert [item["code"] for item in result["structuredContent"]["items"]] == [
        "tariffs_empty", "operations_empty", "material_rules_empty", "legal_entity_none",
    ]
    assert _call(mcp, "get_offer_readiness", {"unexpected": True})["error"]["code"] == -32602


def _refs(node):
    if isinstance(node, dict):
        for key, value in node.items():
            if key == "$ref":
                yield value
            else:
                yield from _refs(value)
    elif isinstance(node, list):
        for item in node:
            yield from _refs(item)


def test_input_schema_refs_resolve(mcp):
    tools = mcp.handle({"jsonrpc": "2.0", "id": 4, "method": "tools/list"})["result"]["tools"]
    schemas = {tool["name"]: tool["inputSchema"] for tool in tools if tool["name"].startswith("act_")}
    assert schemas == {
        act_tool_name(action): input_schema(executor) for action, executor in EXECUTORS.items()
        if action not in MCP_HIDDEN
    }
    assert any("$ref" in json.dumps(schema) for schema in schemas.values())
    for name, schema in schemas.items():
        assert schema["required"] == ["payload", "reason"] and schema["additionalProperties"] is False, name
        assert "$defs" not in schema["properties"]["payload"], name
        defs = schema.get("$defs", {})
        for ref in _refs(schema):
            assert ref.startswith("#/$defs/"), (name, ref)
            assert ref.removeprefix("#/$defs/") in defs, (name, ref)


def test_tools_call_act_proposes(mcp, session):
    order = make_order(session)
    result = _call(mcp, "act_invoice_create", {
        "payload": {"order_id": str(order.id), "amount": "1000.00", "issued_on": "2026-11-02"},
        "reason": "счёт по договору", "source_doc": "contract:1",
    })["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["decision"]["status"] == "pending"
    assert json.loads(result["content"][0]["text"]) == result["structuredContent"]


def test_tools_read_inquiry(mcp, client, session):
    from test_inquiries import TONNAGE, create, update
    from test_inquiry_metal import expect, put_metal

    make_shop(session)
    path = create(client)
    expect(update(client, path, positions=[TONNAGE]))
    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="1000.00"))
    inquiry_id = path.rsplit("/", 1)[1]
    listing = _call(mcp, "get_inquiries", {})["result"]
    assert listing["isError"] is False
    assert [row["id"] for row in json.loads(listing["content"][0]["text"])] == [inquiry_id]
    detail = _call(mcp, "get_inquiry", {"inquiry_id": inquiry_id})["result"]
    assert detail["isError"] is False
    assert detail["structuredContent"] == client.get(path).json()
    assert detail["structuredContent"]["metal"]["manual_amount"] == "1000.00"
    for tool, tail in (("get_inquiry_parts", "parts"), ("get_inquiry_metal", "metal")):
        result = _call(mcp, tool, {"inquiry_id": inquiry_id})["result"]
        assert result["isError"] is False
        assert json.loads(result["content"][0]["text"]) == client.get(f"{path}/{tail}").json()


def test_tools_read_quote_references(mcp, client, session):
    from test_inquiries import tariff
    from test_quote_refs import OPERATION, RATE, SETTINGS

    make_shop(session)
    tariff(client, "2026-03-01", "320.00")
    operation = client.post(f"{SETTINGS}/operations", json=OPERATION)
    assert operation.status_code == 201, operation.text
    rate = client.post(f"{SETTINGS}/operations/{operation.json()['id']}/rates", json=RATE)
    assert rate.status_code == 201, rate.text
    factor = client.put(f"{SETTINGS}/load-factor", json={"load_factor": "1.0375"})
    assert factor.status_code == 200, factor.text

    for name, path in {
        "get_tariffs": "tariffs", "get_quote_operations": "operations", "get_load_factor": "load-factor",
        "get_metal_markup": "metal-markup",
    }.items():
        expected = client.get(f"{SETTINGS}/{path}")
        assert expected.status_code == 200, expected.text
        result = _call(mcp, name, {})["result"]
        assert result["isError"] is False
        assert json.loads(result["content"][0]["text"]) == expected.json()


def test_tool_update_inquiry_proposes(mcp, client, session):
    from test_inquiries import TONNAGE, UPDATE, create, state

    make_shop(session)
    path = create(client)
    before = state(client, path)
    result = _call(mcp, "act_inquiry_update", {
        "payload": {**UPDATE, "inquiry_id": path.rsplit("/", 1)[1], "positions": [TONNAGE],
                    "revision": before["inquiry"]["revision"]},
        "reason": "Уточнить расчёт опоры",
    })["result"]
    assert result["isError"] is False
    decision = result["structuredContent"]["decision"]
    assert (decision["action"], decision["status"], decision["proposed_by"]) == (
        "inquiry.update", "pending", "agent:tester",
    )
    assert decision["payload"]["revision"] == before["inquiry"]["revision"]
    assert state(client, path) == before


def test_tools_call_unknown_tool(mcp):
    assert _call(mcp, "act_nope", {"payload": {}, "reason": "x"})["error"]["code"] == -32602


@pytest.mark.parametrize("name", ["act_inquiry_intake_model_columns", "act_inquiry_intake_model_page"])
def test_tools_call_hidden_action_is_unknown_tool(mcp, name):
    # Скрытое действие MCP не исполняет и не отличает от несуществующего инструмента.
    assert _call(mcp, name, {"payload": {}, "reason": "x"}) == _call(mcp, "act_nope", {"payload": {}, "reason": "x"})


def test_tools_call_bad_arguments(mcp):
    assert _call(mcp, "get_orders", "order_id")["error"]["code"] == -32602
    assert _call(mcp, "get_order", {})["error"]["code"] == -32602


def test_tools_call_error_is_error(mcp):
    assert _call(mcp, "act_section_create", {"payload": {}, "reason": "x"})["error"]["code"] == -32602
    result = _call(mcp, "act_order_create", {"payload": {}, "reason": "заказ"})["result"]
    assert result["isError"] is True
    assert result["structuredContent"]["error"] == "invalid_request"


def test_tools_call_never_leaks_token(mcp, session):
    order = make_order(session)
    responses = [
        _initialize(mcp, "2025-06-18"),
        mcp.handle({"jsonrpc": "2.0", "id": 2, "method": "tools/list"}),
        _call(mcp, "get_me", {}),
        _call(mcp, "get_order", {"order_id": str(order.id)}),
        _call(mcp, "act_order_create", {"payload": {}, "reason": "заказ"}),
    ]
    assert all("error" not in response for response in responses)
    dumped = json.dumps(responses, ensure_ascii=False)
    assert mcp.test_token not in dumped
    assert mcp.test_token[-24:] not in dumped


def test_api_unreachable_and_cli(monkeypatch, capsys):
    server = McpServer(ApiClient("http://127.0.0.1:9", "t", timeout=0.5), version("bulat"))
    result = _call(server, "get_me", {})["result"]
    assert result["structuredContent"] == {"error": "api_unreachable"}
    assert result["isError"] is True
    monkeypatch.delenv("BULAT_AGENT_TOKEN_FILE", raising=False)
    capsys.readouterr()
    assert main(["mcp"]) == 2
    captured = capsys.readouterr()
    assert "token_file_required" in captured.err
    assert captured.out == ""


@pytest.mark.parametrize("url", [
    "http://", "http:///api", "ftp://127.0.0.1:8000",
    "http://user@127.0.0.1:8000", "http://user:pw@127.0.0.1:8000", "http://@127.0.0.1:8000",
    "http://127.0.0.1:8000?x=1", "http://127.0.0.1:8000/?", "http://127.0.0.1:8000#f", "http://127.0.0.1:8000#",
    "http://127.0.0.1:99999", "http://127.0.0.1:port", "http://127.0.0.1:8000/ x",
])
def test_api_url_rejected(url):
    with pytest.raises(ValueError, match="api_url_invalid"):
        ApiClient(url, "t")


@pytest.mark.parametrize("url", [
    "http://127.0.0.1:8000", "http://127.0.0.1:8000/", "http://[::1]:8000", "https://bulat.example:8443/prefix",
])
def test_api_url_accepted(url):
    ApiClient(url, "t")


def test_cli_api_url_invalid(tmp_path, capsys):
    token_file = tmp_path / "agent.token"
    token_file.write_text("t", encoding="utf-8")
    capsys.readouterr()
    assert main(["mcp", "--api-url", "http://user@127.0.0.1:8000", "--token-file", str(token_file)]) == 2
    captured = capsys.readouterr()
    assert "api_url_invalid" in captured.err
    assert captured.out == ""
