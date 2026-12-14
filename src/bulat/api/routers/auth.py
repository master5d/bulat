from datetime import datetime

from fastapi import APIRouter, Depends
from fastapi.responses import JSONResponse, Response
from pydantic import Field
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, get_principal, get_session, human_action, now, reader
from bulat.api.schemas import APIModel, ChangeOwnPasswordInput
from bulat.api.serialize import json_value
from bulat.autonomy.registry import ANY_HUMAN
from bulat.domain import TokenKind
from bulat.errors import HumansOnly, InvalidCredentials
from bulat.services import users as service

router = APIRouter()
S = Depends(get_session, scope="function")
P = Depends(get_principal)


class LoginInput(APIModel):
    login: str = Field(max_length=64)
    password: str = Field(max_length=256)


def _user(user) -> dict:
    return {
        "id": json_value(user.id),
        "login": user.login,
        "display_name": user.display_name,
        "role": json_value(user.role),
        "section_id": json_value(user.section_id),
        "worker_id": json_value(user.worker_id),
    }


@router.post("/auth/login")
def post_login(body: LoginInput, session: Session = S, at: datetime = Depends(now)):
    try:
        raw, token, user = service.login(session, body.login, body.password, now=at)
    except InvalidCredentials:
        # Ответ, а не исключение: иначе зависимость сессии откатит счётчик неверных паролей (D3 плана 7).
        return JSONResponse({"error": "invalid_credentials"}, status_code=401)
    return {"token": raw, "expires_at": json_value(token.expires_at), "user": _user(user)}


@router.put("/auth/password", status_code=204, dependencies=[Depends(human_action("auth.password"))])
def put_password(
    body: ChangeOwnPasswordInput,
    principal: Principal = Depends(reader(True, roles=ANY_HUMAN)),
    session: Session = S,
    at: datetime = Depends(now),
):
    try:
        service.change_own_password(session, principal, body.current_password, body.new_password, now=at)
    except InvalidCredentials:
        # Как при входе: ответ сохраняет счётчик неверных попыток в транзакции запроса.
        return JSONResponse({"error": "invalid_credentials"}, status_code=401)
    return Response(status_code=204)


@router.post("/auth/logout", status_code=204)
def post_logout(principal: Principal = P, session: Session = S, at: datetime = Depends(now)):
    if principal.kind == TokenKind.AGENT:
        raise HumansOnly()
    service.logout(session, principal.token, now=at)
    return Response(status_code=204)


@router.get("/auth/me")
def get_me(principal: Principal = Depends(reader(True, roles=ANY_HUMAN))):
    user = principal.user
    return {
        "kind": principal.kind.value,
        "login": user.login if user is not None else None,
        "agent_name": principal.agent_name,
        "role": json_value(user.role) if user is not None else None,
        "section_id": json_value(user.section_id) if user is not None else None,
        "worker_id": json_value(user.worker_id) if user is not None else None,
    }
