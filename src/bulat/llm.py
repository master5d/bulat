"""Клиент шлюза LLM (D2): OpenAI-совместимый POST {base}/chat/completions, без прокси, редиректов и повторов."""

import base64
import http.client
import json
import os
import re
import urllib.error
import urllib.request
from collections.abc import Mapping

from bulat.mcp.client import _NoRedirect, _valid_base_url

DEFAULT_LLM_URL = "http://localhost:4000/v1"
# Пулы с рассуждением тратят бюджет до видимого ответа: при 300 JSON обрывался (замер 2026-11-08).
DEFAULT_MAX_TOKENS = 1024
# Пул зрения читает картинки и отдаёт крупный JSON: бюджет и время шире, чем у текстового пула.
DEFAULT_VISION_MAX_TOKENS = 4096
DEFAULT_VISION_TIMEOUT = 120.0

_FENCE = re.compile(r"```[A-Za-z0-9_-]*")


class ModelUnavailable(Exception):
    """Шлюз не ответил по существу: таймаут, сеть, не 2xx. Текст — только класс причины."""


class ModelAnswerInvalid(Exception):
    """Ответ модели не годится: not_json, no_content или truncated (обрыв по лимиту). Текст — только класс причины."""


def _is_timeout(error: BaseException) -> bool:
    if isinstance(error, TimeoutError):
        return True
    return isinstance(error, urllib.error.URLError) and isinstance(error.reason, TimeoutError)


def _extract_json(content: str) -> dict:
    text = _FENCE.sub("", content)
    start = text.find("{")
    if start < 0:
        raise ModelAnswerInvalid("not_json")
    try:
        value, _end = json.JSONDecoder().raw_decode(text, start)
    except json.JSONDecodeError:
        raise ModelAnswerInvalid("not_json") from None
    if not isinstance(value, dict):
        raise ModelAnswerInvalid("not_json")
    return value


class GatewayClient:
    def __init__(self, base_url: str, pool: str, *, key: str | None = None, timeout: float = 30.0,
                 max_tokens: int = DEFAULT_MAX_TOKENS, reject_truncated: bool = False):
        if not _valid_base_url(base_url):
            raise ValueError("llm_url_invalid")
        self.base_url = base_url
        self.pool = pool
        self._key = key
        self._timeout = timeout
        self.max_tokens = max_tokens
        # Обрыв по лимиту отбрасывает ответ, даже если JSON разобрался: хвост мог потеряться.
        self.reject_truncated = reject_truncated
        # Без прокси из окружения и без переадресаций: ключ уходит только на base_url.
        self._opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), _NoRedirect())

    def __repr__(self) -> str:
        return f"GatewayClient({self.base_url!r}, pool={self.pool!r})"

    def complete_json(self, messages: list[dict]) -> dict:
        url = self.base_url.rstrip("/") + "/chat/completions"
        body = {"model": self.pool, "messages": messages, "temperature": 0, "max_tokens": self.max_tokens}
        headers = {"Content-Type": "application/json", "Accept": "application/json"}
        if self._key:
            headers["Authorization"] = f"Bearer {self._key}"
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers=headers, method="POST")
        try:
            with self._opener.open(req, timeout=self._timeout) as response:
                raw = response.read()
        except urllib.error.HTTPError as error:
            # Тело ответа ошибки не читается и в текст не попадает.
            with error:
                raise ModelUnavailable(f"http_{error.code}") from None
        except (urllib.error.URLError, OSError, http.client.HTTPException) as error:
            raise ModelUnavailable("timeout" if _is_timeout(error) else "network") from None
        content, finish_reason = _content(raw)
        if self.reject_truncated and finish_reason == "length":
            raise ModelAnswerInvalid("truncated")
        try:
            return _extract_json(content)
        except ModelAnswerInvalid:
            # Обрыв по лимиту — отдельный класс: лечится бюджетом ответа, а не правкой промпта.
            if finish_reason == "length":
                raise ModelAnswerInvalid("truncated") from None
            raise


def image_part(png: bytes) -> dict:
    """Часть content-списка сообщения: PNG как data-URL."""
    encoded = base64.b64encode(png).decode("ascii")
    return {"type": "image_url", "image_url": {"url": f"data:image/png;base64,{encoded}"}}


def _content(raw: bytes) -> tuple[str, str | None]:
    try:
        envelope = json.loads(raw.decode("utf-8"))
    except (UnicodeDecodeError, json.JSONDecodeError):
        raise ModelAnswerInvalid("not_json") from None
    try:
        choice = envelope["choices"][0]
        content = choice["message"]["content"]
    except (KeyError, IndexError, TypeError):
        raise ModelAnswerInvalid("no_content") from None
    finish_reason = choice.get("finish_reason") if isinstance(choice, dict) else None
    if content is None:
        # Пул с рассуждением, потративший весь бюджет, отдаёт content null — это обрыв, а не пустой ответ.
        raise ModelAnswerInvalid("truncated" if finish_reason == "length" else "no_content")
    if not isinstance(content, str):
        raise ModelAnswerInvalid("not_json")
    return content, finish_reason if isinstance(finish_reason, str) else None


def gateway_from_env(env: Mapping[str, str] = os.environ) -> GatewayClient | None:
    pool = (env.get("BULAT_LLM_POOL") or "").strip()
    if not pool:
        return None
    base_url = env.get("BULAT_LLM_URL") or DEFAULT_LLM_URL
    raw = (env.get("BULAT_LLM_MAX_TOKENS") or "").strip()
    max_tokens = DEFAULT_MAX_TOKENS
    if raw:
        try:
            max_tokens = int(raw)
        except ValueError:
            raise ValueError("llm_max_tokens_invalid") from None
        if max_tokens <= 0:
            raise ValueError("llm_max_tokens_invalid")
    return GatewayClient(base_url, pool, key=env.get("BULAT_LLM_KEY") or None, max_tokens=max_tokens)


def vision_from_env(env: Mapping[str, str] = os.environ) -> GatewayClient | None:
    pool = (env.get("BULAT_VISION_POOL") or "").strip()
    if not pool:
        return None
    base_url = env.get("BULAT_LLM_URL") or DEFAULT_LLM_URL
    raw = (env.get("BULAT_VISION_MAX_TOKENS") or "").strip()
    max_tokens = DEFAULT_VISION_MAX_TOKENS
    if raw:
        try:
            max_tokens = int(raw)
        except ValueError:
            raise ValueError("vision_max_tokens_invalid") from None
        if max_tokens <= 0:
            raise ValueError("vision_max_tokens_invalid")
    raw = (env.get("BULAT_VISION_TIMEOUT") or "").strip()
    timeout = DEFAULT_VISION_TIMEOUT
    if raw:
        try:
            timeout = float(raw)
        except ValueError:
            raise ValueError("vision_timeout_invalid") from None
        if not 1 <= timeout <= 600:
            raise ValueError("vision_timeout_invalid")
    return GatewayClient(base_url, pool, key=env.get("BULAT_LLM_KEY") or None, timeout=timeout,
                         max_tokens=max_tokens, reject_truncated=True)


__all__ = [
    "DEFAULT_LLM_URL",
    "DEFAULT_MAX_TOKENS",
    "DEFAULT_VISION_MAX_TOKENS",
    "DEFAULT_VISION_TIMEOUT",
    "GatewayClient",
    "ModelAnswerInvalid",
    "ModelUnavailable",
    "gateway_from_env",
    "image_part",
    "vision_from_env",
]
