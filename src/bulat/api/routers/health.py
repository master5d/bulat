"""Проверка здоровья для оркестратора: без токена, без данных цеха (план 7, задача 1)."""

from fastapi import APIRouter
from fastapi.responses import JSONResponse
from sqlalchemy import text
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.orm import Session

from bulat.api.deps import S
from bulat.demo.reset import demo_enabled
from bulat.version import build_version

router = APIRouter()


@router.get("/health")
def health(s: Session = S):
    try:
        s.execute(text("SELECT 1"))
    except SQLAlchemyError:
        return JSONResponse({"error": "db_unavailable"}, status_code=503)
    return {"status": "ok", "version": build_version(), "demo": demo_enabled()}
