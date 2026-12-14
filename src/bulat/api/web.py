"""Раздача собранной кабины ядром и заголовки безопасности (D4)."""

from pathlib import Path

from fastapi import FastAPI
from starlette.datastructures import MutableHeaders
from starlette.requests import Request
from starlette.responses import FileResponse, JSONResponse, Response
from starlette.routing import Match, Route
from starlette.types import ASGIApp, Message, Receive, Scope, Send

# blob: в img-src — миниатюры вложений отзыва и превью в окне «Сообщить» (байты читает fetch с токеном, прямой ссылкой их не отдать).
# 'unsafe-inline' в style-src нужен атрибутам style (ширины полос графика); inline-скриптов нет.
CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data: blob:; "
    "font-src 'self'; connect-src 'self'; object-src 'none'; frame-ancestors 'none'; base-uri 'self'; "
    "form-action 'self'"
)
ASSET_CACHE = "public, max-age=31536000, immutable"
INDEX_CACHE = "no-cache"

ROOT_FILES = {
    "sw.js": "text/javascript; charset=utf-8",
    "manifest.webmanifest": "application/manifest+json",
    "icon.svg": "image/svg+xml",
    "icon-192.png": "image/png",
    "icon-512.png": "image/png",
}

SECURITY_HEADERS = {
    "Content-Security-Policy": CSP,
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(self), microphone=(), geolocation=()",
}


class SecurityHeadersMiddleware:
    """Ставит заголовки безопасности на каждый HTTP-ответ: API, ошибки, сборку — и без сборки тоже."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                headers = MutableHeaders(scope=message)
                for name, value in SECURITY_HEADERS.items():
                    headers[name] = value
            await send(message)

        await self.app(scope, receive, send_with_headers)


class SecuredFastAPI(FastAPI):
    """FastAPI, у которого слой заголовков безопасности обёрнут вокруг всего стека middleware."""

    def build_middleware_stack(self) -> ASGIApp:
        # Снаружи ServerErrorMiddleware: ответ 500 на необработанное исключение тот отправляет мимо внутренних слоёв,
        # и слой из add_middleware заголовков на нём не ставит.
        return SecurityHeadersMiddleware(super().build_middleware_stack())


def _is_api_path(path: str) -> bool:
    return path == "api" or path.startswith("api/")


class WebRoute(Route):
    """Catch-all сборки, который не сопоставляется с /api и /api/…: API отвечает одинаково со сборкой и без неё."""

    def matches(self, scope: Scope) -> tuple[Match, Scope]:
        match, child_scope = super().matches(scope)
        if match is not Match.NONE and _is_api_path(child_scope["path_params"]["path"]):
            return Match.NONE, {}
        return match, child_scope


def _not_found() -> JSONResponse:
    return JSONResponse({"error": "not_found"}, status_code=404)


def _asset_file(assets: Path, rel: str) -> Path | None:
    # Обратный слэш и NUL в пути ассета не бывают у сборки: отказ сразу, без разбора на разных ОС по-разному.
    if not rel or "\\" in rel or "\x00" in rel:
        return None
    root = assets.resolve()
    try:
        candidate = (assets / rel).resolve()
    except (OSError, ValueError):
        return None
    if not candidate.is_relative_to(root) or not candidate.is_file():
        return None
    return candidate


def mount_web(app: FastAPI, web_dist: Path) -> None:
    """Подключает раздачу сборки последним маршрутом: Starlette Route, не APIRoute — реестр маршрутов его не видит."""
    assets = web_dist / "assets"
    index = web_dist / "index.html"

    async def serve(request: Request) -> Response:
        path = request.path_params["path"]
        if path.startswith("assets/"):
            found = _asset_file(assets, path[len("assets/"):])
            if found is None:
                return _not_found()
            return FileResponse(found, headers={"Cache-Control": ASSET_CACHE})
        if path in ROOT_FILES:
            target = web_dist / path
            if target.is_file():
                return FileResponse(
                    target,
                    media_type=ROOT_FILES[path],
                    headers={"Cache-Control": INDEX_CACHE},
                )
        return FileResponse(index, headers={"Cache-Control": INDEX_CACHE})

    app.router.routes.append(WebRoute("/{path:path}", serve, methods=["GET", "HEAD"]))


def check_web_dist(path: Path) -> str | None:
    if (path / "index.html").is_file():
        return None
    return f"BULAT_WEB_DIST: no index.html in {path}"


__all__ = [
    "CSP",
    "ROOT_FILES",
    "SecuredFastAPI",
    "SecurityHeadersMiddleware",
    "WebRoute",
    "check_web_dist",
    "mount_web",
]
