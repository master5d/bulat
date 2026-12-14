from pathlib import Path

from fastapi import Depends, FastAPI, Request
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError, IntegrityError
from starlette.exceptions import HTTPException

from bulat.errors import BulatError


def create_app(session_factory=None, web_dist: Path | None = None) -> FastAPI:
    from .web import SecuredFastAPI, mount_web

    # Заголовки безопасности — на каждом ответе, включая API и ошибки, и без сборки кабины тоже (D4).
    # Слой стоит снаружи ServerErrorMiddleware (см. SecuredFastAPI), иначе необработанный 500 уходит без них.
    app = SecuredFastAPI(docs_url=None, redoc_url=None, openapi_url="/api/v1/openapi.json")

    @app.exception_handler(BulatError)
    async def bulat_error(_: Request, exc: BulatError):
        body = {"error": exc.code}
        if exc.detail is not None:
            body["detail"] = exc.detail
        return JSONResponse(body, status_code=exc.http_status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(_: Request, exc: RequestValidationError):
        # Только место, вид и текст ошибки: присланные значения (input, ctx) в ответ не возвращаются — там бывает пароль.
        detail = [{"loc": list(error["loc"]), "type": error["type"], "msg": error["msg"]} for error in exc.errors()]
        return JSONResponse({"error": "invalid_request", "detail": jsonable_encoder(detail)}, status_code=422)

    @app.exception_handler(HTTPException)
    async def http_error(_: Request, exc: HTTPException):
        if isinstance(exc.detail, dict) and "error" in exc.detail:
            body = exc.detail
        else:
            code = {404: "not_found", 405: "method_not_allowed"}.get(exc.status_code, "invalid_request")
            body = {"error": code}
        return JSONResponse(body, status_code=exc.status_code, headers=exc.headers)

    @app.exception_handler(IntegrityError)
    async def integrity_error(_: Request, exc: IntegrityError):
        orig = getattr(exc, "orig", None)
        code = getattr(orig, "sqlstate", None)
        if code == "23505" or getattr(orig.__class__, "__name__", None) == "UniqueViolation":
            return JSONResponse({"error": "conflict"}, status_code=409)
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    @app.exception_handler(DataError)
    async def data_error(_: Request, __: DataError):
        return JSONResponse({"error": "invalid_request"}, status_code=422)

    if session_factory is not None:
        from .deps import get_session

        # Тестовая фабрика отдаёт одну общую сессию; её закрывает фикстура, а не запрос.
        def override():
            session = session_factory()
            try:
                yield session
                session.commit()
            except Exception:
                session.rollback()
                raise

        app.dependency_overrides[get_session] = override
    from .deps import get_principal
    from .routers import (
        actions, agent, auth, deals, decisions, demo, feedback, health, inquiries, inquiry_intake, inquiry_metal, inquiry_review,
        material_ledger, materials, money, offers, order_types, orders, outbox, reports, settings, time_entries, users, worker,
        work_tasks, day_plan,
    )

    # Без токена открыты только вход, шаблон сметы, схема OpenAPI (D1) и проверка здоровья (план 7);
    # остальное требует Bearer, иначе 401.
    authed = [Depends(get_principal)]
    app.include_router(auth.router, prefix="/api/v1")
    app.include_router(health.router, prefix="/api/v1")
    app.include_router(orders.templates_router, prefix="/api/v1")
    app.include_router(materials.templates_router, prefix="/api/v1")
    app.include_router(worker.public_router, prefix="/api/v1")
    app.include_router(worker.router, prefix="/api/v1", dependencies=authed)
    app.include_router(settings.router, prefix="/api/v1", dependencies=authed)
    app.include_router(demo.router, prefix="/api/v1", dependencies=authed)
    app.include_router(users.router, prefix="/api/v1", dependencies=authed)
    app.include_router(order_types.router, prefix="/api/v1", dependencies=authed)
    app.include_router(orders.router, prefix="/api/v1", dependencies=authed)
    app.include_router(inquiries.router, prefix="/api/v1", dependencies=authed)
    app.include_router(inquiry_intake.router, prefix="/api/v1", dependencies=authed)
    app.include_router(inquiry_intake.work_router, prefix="/api/v1", dependencies=authed)
    app.include_router(inquiry_metal.router, prefix="/api/v1", dependencies=authed)
    app.include_router(inquiry_review.router, prefix="/api/v1", dependencies=authed)
    app.include_router(offers.router, prefix="/api/v1", dependencies=authed)
    app.include_router(materials.router, prefix="/api/v1", dependencies=authed)
    app.include_router(material_ledger.router, prefix="/api/v1", dependencies=authed)
    app.include_router(time_entries.router, prefix="/api/v1", dependencies=authed)
    app.include_router(work_tasks.router, prefix="/api/v1", dependencies=authed)
    app.include_router(reports.router, prefix="/api/v1", dependencies=authed)
    app.include_router(deals.router, prefix="/api/v1", dependencies=authed)
    app.include_router(money.router, prefix="/api/v1", dependencies=authed)
    app.include_router(outbox.router, prefix="/api/v1", dependencies=authed)
    app.include_router(actions.router, prefix="/api/v1", dependencies=authed)
    app.include_router(agent.router, prefix="/api/v1", dependencies=authed)
    app.include_router(decisions.router, prefix="/api/v1", dependencies=authed)
    app.include_router(day_plan.router, prefix="/api/v1", dependencies=authed)
    app.include_router(feedback.router, prefix="/api/v1", dependencies=authed)
    # Забор лабораторией: свой reader с devices={LAB} требует токен; общий authed токену lab отказывает (план 42).
    app.include_router(feedback.lab_router, prefix="/api/v1")
    # Раздача сборки — после всех роутеров API: ловит только то, что API не взял.
    if web_dist is not None:
        mount_web(app, web_dist)
    return app


__all__ = ["create_app"]
