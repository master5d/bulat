"""HTTP-клиент Контур.Эльбы v1 (D6): urllib, ключ в X-Kontur-ApiKey, без прокси и переадресаций."""

import http.client
import json
import math
import os
import time
import urllib.error
import urllib.parse
import urllib.request
from collections.abc import Callable, Mapping
from typing import Any

from bulat.errors import BulatError
from bulat.mcp.client import _NoRedirect, _valid_base_url

DEFAULT_ELBA_URL = "https://elba-api.kontur.ru"

TransportCallable = Callable[[str, str, dict[str, str], bytes | None], tuple[int, bytes]]

_STATUS_MAP: dict[int, tuple[str, int]] = {
    400: ("elba_rejected", 422),
    401: ("elba_auth_failed", 502),
    403: ("elba_auth_failed", 502),
    402: ("elba_tariff", 422),
    404: ("elba_not_found", 404),
    409: ("elba_conflict", 409),
}


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, TimeoutError):
        return True
    return isinstance(error, urllib.error.URLError) and isinstance(error.reason, TimeoutError)


def _scrub(value: Any, secret: str) -> Any:
    if not secret:
        return value
    if isinstance(value, str):
        return value.replace(secret, "[REDACTED]")
    if isinstance(value, dict):
        return {k: _scrub(v, secret) for k, v in value.items()}
    if isinstance(value, list):
        return [_scrub(v, secret) for v in value]
    return value


class ElbaError(Exception):
    def __init__(self, code: str, detail: dict[str, Any] | None = None, *, http_status: int | None = None):
        self.code = code
        self.detail = dict(detail) if detail is not None else {}
        if http_status is not None:
            self.http_status = http_status
        else:
            self.http_status = dict(_STATUS_MAP.values()).get(code, 502)
        super().__init__(code, self.detail)

    def __str__(self) -> str:
        return self.code

    def __repr__(self) -> str:
        return f"ElbaError({self.code!r}, {self.detail!r})"


class ElbaConfigError(ElbaError, BulatError):
    """Неверные BULAT_ELBA_URL / BULAT_ELBA_TIMEOUT: API отвечает 503, а не 500; ключ в ответ не попадает."""

    def __init__(self, reason: str):
        self.code = "elba_config_invalid"
        self.detail = {"reason": reason}
        self.http_status = 503
        Exception.__init__(self, self.code, self.detail)


class ElbaClient:
    def __init__(
        self,
        base_url: str,
        key: str,
        *,
        transport: TransportCallable | None = None,
        timeout: float = 30.0,
        sleep: Callable[[float], None] = time.sleep,
    ):
        if not _valid_base_url(base_url):
            raise ValueError("elba_url_invalid")
        if not key or not key.strip():
            raise ValueError("elba_key_empty")
        self.base_url = base_url.rstrip("/")
        self._key = key
        self._transport = transport
        self._timeout = timeout
        self._sleep = sleep
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def __repr__(self) -> str:
        return f"ElbaClient({self.base_url!r})"

    def _urllib_transport(
        self, method: str, url: str, headers: dict[str, str], body: bytes | None
    ) -> tuple[int, bytes]:
        req = urllib.request.Request(url, data=body, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                return response.status, response.read()
        except urllib.error.HTTPError as error:
            with error:
                try:
                    raw = error.read()
                except Exception:
                    raw = b""
                return error.code, raw

    def _request(
        self,
        method: str,
        path: str,
        *,
        params: dict[str, Any] | None = None,
        body: dict[str, Any] | None = None,
    ) -> tuple[int, Any]:
        url = self.base_url + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers: dict[str, str] = {
            "X-Kontur-ApiKey": self._key,
            "Accept": "application/json",
        }
        raw_body: bytes | None = None
        if body is not None:
            raw_body = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"

        call = self._transport or self._urllib_transport
        try:
            status, raw = call(method, url, headers, raw_body)
        except ElbaError:
            raise
        except (urllib.error.URLError, OSError, http.client.HTTPException, TimeoutError) as error:
            reason = "timeout" if _is_timeout(error) else "network"
            raise ElbaError("elba_unavailable", {"reason": reason}) from None
        except Exception:
            raise ElbaError("elba_unavailable", {"reason": "network"}) from None

        if 200 <= status < 300:
            if status == 204 or not raw:
                return status, None
            try:
                return status, json.loads(raw.decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                raise ElbaError("elba_unavailable", {"reason": "invalid_json"}) from None

        self._raise_for_status(status, raw)
        raise AssertionError

    def _raise_for_status(self, status: int, raw: bytes) -> None:
        parsed: dict[str, Any] = {}
        if raw:
            try:
                loaded = json.loads(raw.decode("utf-8"))
                if isinstance(loaded, dict):
                    parsed = loaded
            except (UnicodeDecodeError, json.JSONDecodeError):
                parsed = {}

        if status == 400:
            detail: dict[str, Any] = {}
            trace_id = parsed.get("traceId")
            if isinstance(trace_id, str):
                detail["traceId"] = _scrub(trace_id, self._key)
            err_obj = parsed.get("error")
            if isinstance(err_obj, dict):
                err_code = err_obj.get("code")
                if isinstance(err_code, str):
                    detail["code"] = _scrub(err_code, self._key)
            raise ElbaError("elba_rejected", detail, http_status=422)

        if status in _STATUS_MAP:
            code, http_st = _STATUS_MAP[status]
            detail = {}
            trace_id = parsed.get("traceId")
            if isinstance(trace_id, str):
                detail["traceId"] = _scrub(trace_id, self._key)
            raise ElbaError(code, detail, http_status=http_st)

        raise ElbaError("elba_unavailable", {"status": status}, http_status=502)

    def organizations(self) -> list[dict[str, Any]]:
        _status, data = self._request("GET", "/v1/organizations")
        if not isinstance(data, dict) or not isinstance(data.get("organizations"), list):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data["organizations"]

    def bank_accounts(self, org: str) -> list[dict[str, Any]]:
        _status, data = self._request("GET", f"/v1/organizations/{org}/bank-accounts")
        if not isinstance(data, dict) or not isinstance(data.get("bankAccounts"), list):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data["bankAccounts"]

    def search_contractors(
        self, org: str, inn: str | None = None, kpp: str | None = None, name: str | None = None,
    ) -> list[dict[str, Any]]:
        flt: dict[str, Any] = {}
        if name is not None:
            flt["name"] = name
        if inn is not None:
            flt["inn"] = inn
        if kpp is not None:
            flt["kpp"] = kpp
        req_body: dict[str, Any] = {"filter": flt} if flt else {}
        status, data = self._request("POST", f"/v1/organizations/{org}/contractors/search", body=req_body)
        if status == 200:
            if not isinstance(data, dict) or not isinstance(data.get("contractors"), list):
                raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
            return data["contractors"]
        if status == 202:
            if not isinstance(data, dict) or not isinstance(data.get("id"), str):
                raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
            return self._poll_search_task(data["id"])
        raise ElbaError("elba_unavailable", {"status": status})

    def _poll_search_task(self, task_id: str) -> list[dict[str, Any]]:
        for _ in range(10):
            self._sleep(1.0)
            _status, state = self._request("GET", f"/v1/long-running-tasks/{task_id}")
            if not isinstance(state, dict):
                raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
            task_status = state.get("status")
            if task_status == "completed":
                result = state.get("result")
                if not isinstance(result, dict) or not isinstance(result.get("contractors"), list):
                    raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
                return result["contractors"]
            if task_status == "failed":
                err_desc = state.get("errorDescription")
                detail: dict[str, Any] = {}
                if isinstance(err_desc, dict) and isinstance(err_desc.get("traceId"), str):
                    detail["traceId"] = _scrub(err_desc["traceId"], self._key)
                raise ElbaError("elba_unavailable", detail)
            if task_status != "inProcess":
                raise ElbaError("elba_unavailable", {"reason": "invalid_task_status"})
        raise ElbaError("elba_unavailable", {"reason": "poll_timeout"})

    def create_contractor(self, org: str, body: dict[str, Any]) -> dict[str, Any]:
        _status, data = self._request("POST", f"/v1/organizations/{org}/contractors", body=body)
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data

    def create_bill(self, org: str, body: dict[str, Any]) -> dict[str, Any]:
        _status, data = self._request("POST", f"/v1/organizations/{org}/bills", body=body)
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data

    def get_bill(self, org: str, id: str) -> dict[str, Any]:
        _status, data = self._request("GET", f"/v1/organizations/{org}/bills/{id}")
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data

    def create_act(self, org: str, body: dict[str, Any]) -> dict[str, Any]:
        _status, data = self._request("POST", f"/v1/organizations/{org}/acts", body=body)
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data

    def create_upd(self, org: str, body: dict[str, Any]) -> dict[str, Any]:
        _status, data = self._request(
            "POST", f"/v1/organizations/{org}/universal-transfer-documents", body=body
        )
        if not isinstance(data, dict) or not isinstance(data.get("id"), str):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data

    def subscribe_news(self, org: str) -> None:
        self._request("POST", f"/v1/organizations/{org}/document-news/subscription")

    def news(self, org: str, offset: int, limit: int = 100) -> list[dict[str, Any]]:
        _status, data = self._request(
            "GET",
            f"/v1/organizations/{org}/document-news",
            params={"offset": offset, "limit": limit},
        )
        if not isinstance(data, dict) or not isinstance(data.get("news"), list):
            raise ElbaError("elba_unavailable", {"reason": "invalid_schema"})
        return data["news"]


def elba_from_env(
    env: Mapping[str, str] = os.environ,
    *,
    transport: TransportCallable | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> ElbaClient | None:
    key = (env.get("BULAT_ELBA_KEY") or "").strip()
    if not key:
        return None
    base_url = (env.get("BULAT_ELBA_URL") or "").strip() or DEFAULT_ELBA_URL
    timeout_raw = (env.get("BULAT_ELBA_TIMEOUT") or "").strip()
    timeout = 30.0
    if timeout_raw:
        try:
            timeout = float(timeout_raw)
        except ValueError:
            raise ElbaConfigError("elba_timeout_invalid") from None
        # nan ломает сокет, inf — запрос без таймаута: оба — ошибка настройки.
        if not math.isfinite(timeout) or timeout <= 0:
            raise ElbaConfigError("elba_timeout_invalid")
    try:
        return ElbaClient(base_url, key, transport=transport, timeout=timeout, sleep=sleep)
    except ValueError as error:
        # Ключ уже проверен выше; остаётся адрес.
        raise ElbaConfigError(str(error)) from None


__all__ = [
    "DEFAULT_ELBA_URL",
    "ElbaClient",
    "ElbaConfigError",
    "ElbaError",
    "elba_from_env",
]
