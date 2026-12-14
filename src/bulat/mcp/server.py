"""Stdio MCP-сервер (D9): JSON-RPC по строке на сообщение, инструменты act_* и get_* поверх HTTP API.

Сервер ничего не решает: ступень, роли и «никогда» проверяет API по токену агента (§5).
"""

import json
import re
import sys
import urllib.parse
from typing import Any, NamedTuple, TextIO

from bulat.autonomy.executors import EXECUTORS, Executor
from bulat.autonomy.registry import ACTIONS, MCP_HIDDEN, safe_payload
from bulat.mcp.client import ApiUnreachable, Transport

PROTOCOL_VERSIONS = ("2025-06-18", "2025-03-26", "2024-11-05")

PARSE_ERROR = -32700
INVALID_REQUEST = -32600
METHOD_NOT_FOUND = -32601
INVALID_PARAMS = -32602
INTERNAL_ERROR = -32603


class ReadTool(NamedTuple):
    method: str
    path: str
    args: tuple[str, ...]
    description: str


# Имена — решение составителя (D9), не выводятся из пути. Пути без префикса /api/v1, ровно как AGENT_READABLE;
# аргументы — наружные имена HTTP-контракта (у /operations alias from и to).
READ_TOOLS: dict[str, ReadTool] = {
    "get_accounts": ReadTool("GET", "/accounts", (), "Денежные счета цеха"),
    "get_statement_report": ReadTool("GET", "/statements/{statement_id}/report", ("statement_id",),
                                     "Отчёт об импорте выписки"),
    "get_operations": ReadTool("GET", "/operations", ("account_id", "from", "to", "status"),
                               "Операции по счетам; status: allocated | unallocated"),
    "get_allocation_rules": ReadTool("GET", "/allocation-rules", (), "Правила разнесения"),
    "get_invoices": ReadTool("GET", "/invoices", ("order_id",), "Счета клиентам"),
    "get_money_profit": ReadTool("GET", "/money/profit", ("as_of",), "Прибыль по деньгам"),
    "get_inquiries": ReadTool("GET", "/inquiries", (), "Заявки со статусами и итогами предрасчёта"),
    "get_inquiry": ReadTool("GET", "/inquiries/{inquiry_id}", ("inquiry_id",), "Заявка, проверка, предрасчёт и исход"),
    "get_inquiry_parts": ReadTool("GET", "/inquiries/{inquiry_id}/parts", ("inquiry_id",), "Ведомость деталей заявки"),
    "get_inquiry_metal": ReadTool("GET", "/inquiries/{inquiry_id}/metal", ("inquiry_id",), "Раскрой и потребность заявки"),
    "get_metal_markup": ReadTool("GET", "/settings/metal-markup", (), "Наценка на металл"),
    "get_tariffs": ReadTool("GET", "/settings/tariffs", (), "Тарифы за тонну по классам и датам"),
    "get_quote_operations": ReadTool("GET", "/settings/operations", (), "Операции предрасчёта и цены часа"),
    "get_load_factor": ReadTool("GET", "/settings/load-factor", (), "Коэффициент загрузки по умолчанию"),
    "get_offer_readiness": ReadTool(
        "GET", "/settings/offer-readiness", (), "Чего не хватает цеху для расчёта и выпуска КП",
    ),
    "get_orders": ReadTool("GET", "/orders", (), "Заказы"),
    "get_order": ReadTool("GET", "/orders/{order_id}", ("order_id",), "Заказ"),
    "get_payment_stages": ReadTool("GET", "/orders/{order_id}/payment-stages", ("order_id",),
                                   "Этапы оплаты заказа с суммами"),
    "get_cutting_plan": ReadTool("GET", "/orders/{order_id}/cutting-plan", ("order_id",),
                                 "Сохранённый план раскроя заказа и его состояние"),
    "get_cutting_plan_preview": ReadTool(
        "GET",
        "/orders/{order_id}/cutting-plan/preview",
        ("order_id",),
        "Свежий план раскроя заказа: сохранённый или посчитанный и сохранённый сейчас",
    ),
    "get_actions": ReadTool("GET", "/actions", (), "Реестр действий и ступени"),
    "get_decisions": ReadTool("GET", "/decisions", ("status",), "Очередь решений"),
    "get_decision": ReadTool("GET", "/decisions/{decision_id}", ("decision_id",), "Решение"),
    "get_morning_report": ReadTool("GET", "/reports/morning", ("on",), "Утренняя сводка цеха"),
    "get_me": ReadTool("GET", "/auth/me", (), "Кто я"),
}

_PATH_ARG = re.compile(r"\{(\w+)\}")


def act_tool_name(action: str) -> str:
    return "act_" + action.replace(".", "_")


# Скрытые действия (MCP_HIDDEN) инструментами не становятся: вызов их имени отвечает как вызов неизвестного инструмента.
ACT_TOOLS: dict[str, str] = {
    act_tool_name(action): action for action in EXECUTORS if ACTIONS[action].agent and action not in MCP_HIDDEN
}


def input_schema(executor: Executor) -> dict:
    payload = executor.payload.model_json_schema()
    # pydantic кладёт $defs в корень схемы payload; в инструменте корень — аргументы, туда их и поднимаем.
    defs = payload.pop("$defs", {})
    schema = {
        "type": "object",
        "properties": {
            "payload": payload,
            "reason": {"type": "string", "minLength": 1, "maxLength": 500},
            "source_doc": {"type": ["string", "null"], "maxLength": 500},
            "propose": {"type": "boolean", "default": False},
        },
        "required": ["payload", "reason"],
        "additionalProperties": False,
    }
    if defs:
        schema["$defs"] = defs
    return schema


def _read_schema(tool: ReadTool) -> dict:
    return {
        "type": "object",
        "properties": {arg: {"type": "string"} for arg in tool.args},
        "required": _PATH_ARG.findall(tool.path),
        "additionalProperties": False,
    }


def _tools() -> list[dict]:
    tools = []
    for name, action in ACT_TOOLS.items():
        spec = ACTIONS[action]
        tools.append({"name": name, "description": f"{spec.title} ({action}); ступень решает сервер",
                      "inputSchema": input_schema(EXECUTORS[action])})
    for name, tool in READ_TOOLS.items():
        tools.append({"name": name, "description": f"{tool.description} ({tool.method} {tool.path})",
                      "inputSchema": _read_schema(tool)})
    return tools


def _hide_decision_payloads(body: Any) -> Any:
    # Решения скрытых действий несут текст из PDF: инструменты MCP видят только указатели (HTTP API отдаёт целиком).
    if isinstance(body, list):
        return [_hide_decision_payloads(item) for item in body]
    if isinstance(body, dict) and isinstance(body.get("action"), str) and "payload" in body:
        return {**body, "payload": safe_payload(body["action"], body["payload"])}
    return body


class _InvalidParams(Exception):
    pass


class McpServer:
    def __init__(self, api: Transport, version: str):
        self.api = api
        self.version = version

    def handle(self, message: Any) -> dict | None:
        if not isinstance(message, dict) or not isinstance(message.get("method"), str):
            # Пакеты-массивы MCP 2025-06-18 не поддерживает (решение составителя D9): не объект — -32600.
            return _error(None, INVALID_REQUEST, "invalid_request")
        if "id" not in message:
            # Уведомление: ответа не бывает, даже на неизвестный метод.
            return None
        request_id = message["id"]
        method = message["method"]
        params = message.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _error(request_id, INVALID_PARAMS, "invalid_params")
        if method == "initialize":
            requested = params.get("protocolVersion")
            protocol = requested if requested in PROTOCOL_VERSIONS else PROTOCOL_VERSIONS[0]
            return _result(request_id, {
                "protocolVersion": protocol,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "bulat", "version": self.version},
            })
        if method == "ping":
            return _result(request_id, {})
        if method == "tools/list":
            return _result(request_id, {"tools": _tools()})
        if method == "tools/call":
            try:
                return _result(request_id, self._call(params))
            except _InvalidParams as error:
                return _error(request_id, INVALID_PARAMS, str(error))
        return _error(request_id, METHOD_NOT_FOUND, "method_not_found")

    def _call(self, params: dict) -> dict:
        name = params.get("name")
        arguments = params.get("arguments")
        if arguments is None:
            arguments = {}
        if not isinstance(name, str) or (name not in ACT_TOOLS and name not in READ_TOOLS):
            raise _InvalidParams("unknown_tool")
        if not isinstance(arguments, dict):
            raise _InvalidParams("arguments_not_object")
        try:
            if name in ACT_TOOLS:
                # Тело уходит как есть: разбор payload, ступень и роли — дело API.
                status, body = self.api.request("POST", f"/agent/actions/{ACT_TOOLS[name]}", body=arguments)
            else:
                method, path, query = self._read_request(READ_TOOLS[name], arguments)
                status, body = self.api.request(method, path, params=query or None)
        except ApiUnreachable:
            status, body = 0, {"error": "api_unreachable"}
        if name in ("get_decisions", "get_decision"):
            body = _hide_decision_payloads(body)
        result: dict[str, Any] = {"content": [{"type": "text", "text": json.dumps(body, ensure_ascii=False)}]}
        if isinstance(body, dict):
            result["structuredContent"] = body
        result["isError"] = status == 0 or status >= 400
        return result

    @staticmethod
    def _read_request(tool: ReadTool, arguments: dict) -> tuple[str, str, dict]:
        unknown = set(arguments) - set(tool.args)
        if unknown:
            raise _InvalidParams("unknown_argument")
        path_args = _PATH_ARG.findall(tool.path)
        path = tool.path
        for arg in path_args:
            value = arguments.get(arg)
            if not isinstance(value, str) or not value:
                raise _InvalidParams("missing_path_argument")
            # Значение пути экранируется целиком: «../» или «?» не уводят запрос на другой маршрут.
            path = path.replace("{" + arg + "}", urllib.parse.quote(value, safe=""))
        query = {}
        for arg in tool.args:
            if arg in path_args or arguments.get(arg) is None:
                continue
            value = arguments[arg]
            if isinstance(value, bool) or not isinstance(value, (str, int, float)):
                raise _InvalidParams("invalid_argument")
            query[arg] = value
        return tool.method, path, query

    def serve(self, stdin: TextIO, stdout: TextIO) -> int:
        for line in stdin:
            if not line.strip():
                continue
            try:
                message = json.loads(line)
            except json.JSONDecodeError:
                response = _error(None, PARSE_ERROR, "parse_error")
            else:
                try:
                    response = self.handle(message)
                except Exception as error:  # noqa: BLE001 — сервер не падает на одном сообщении
                    print(f"bulat mcp: internal error {type(error).__name__}", file=sys.stderr)
                    request_id = message.get("id") if isinstance(message, dict) else None
                    response = _error(request_id, INTERNAL_ERROR, "internal_error")
            if response is not None:
                stdout.write(json.dumps(response, ensure_ascii=False) + "\n")
                stdout.flush()
        return 0


def _result(request_id: Any, result: dict) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "result": result}


def _error(request_id: Any, code: int, message: str) -> dict:
    return {"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}}


__all__ = ["ACT_TOOLS", "PROTOCOL_VERSIONS", "READ_TOOLS", "McpServer", "ReadTool", "act_tool_name", "input_schema"]
