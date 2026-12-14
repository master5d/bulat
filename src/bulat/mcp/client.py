"""HTTP-клиент MCP-сервера: urllib, токен агента в заголовке, сеть только к --api-url."""

import http.client
import json
import urllib.error
import urllib.parse
import urllib.request
from typing import Any, Protocol

API_PREFIX = "/api/v1"


class ApiUnreachable(Exception):
    """API не ответил: сеть, таймаут или обрыв. Текст — только класс ошибки, без адреса и заголовков."""


class Transport(Protocol):
    def request(self, method: str, path: str, *, params: dict | None = None,
                body: dict | None = None) -> tuple[int, Any]: ...


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    # Переадресация унесла бы заголовок Authorization на чужой адрес: 3xx возвращается как HTTP-ошибка.
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def _valid_base_url(base_url: str) -> bool:
    # Адрес проверяется целиком: userinfo, query и fragment уводят токен или ломают пути; префикс пути разрешён.
    if any(char.isspace() or not char.isprintable() for char in base_url):
        return False
    # Пустые query и fragment urlsplit не видит: сами знаки ищутся в строке.
    if "?" in base_url or "#" in base_url:
        return False
    parts = urllib.parse.urlsplit(base_url)
    if parts.scheme not in ("http", "https") or not parts.hostname or "@" in parts.netloc:
        return False
    try:
        parts.port
    except ValueError:
        return False
    return True


class ApiClient:
    def __init__(self, base_url: str, token: str, timeout: float = 10.0):
        if not _valid_base_url(base_url):
            raise ValueError("api_url_invalid")
        self._base = base_url.rstrip("/") + API_PREFIX
        self._token = token
        self._timeout = timeout
        # Без прокси из окружения: токен уходит только на --api-url.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def __repr__(self) -> str:
        return f"ApiClient({self._base!r})"

    def request(self, method: str, path: str, *, params: dict | None = None,
                body: dict | None = None) -> tuple[int, Any]:
        url = self._base + path
        if params:
            url += "?" + urllib.parse.urlencode(params)
        headers = {"Authorization": f"Bearer {self._token}", "Accept": "application/json"}
        data = None
        if body is not None:
            data = json.dumps(body, ensure_ascii=False).encode("utf-8")
            headers["Content-Type"] = "application/json"
        req = urllib.request.Request(url, data=data, headers=headers, method=method)
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                return response.status, _json(response.read())
        except urllib.error.HTTPError as error:
            with error:
                return error.code, _json(error.read())
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            raise ApiUnreachable(type(error).__name__) from None


def _json(raw: bytes) -> Any:
    if not raw:
        return None
    try:
        return json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        return {"error": "invalid_response"}


__all__ = ["API_PREFIX", "ApiClient", "ApiUnreachable", "Transport"]
