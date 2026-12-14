from datetime import datetime

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, now, reader
from bulat.api.schemas import UserInput, UserPasswordInput
from bulat.api.serialize import json_value
from bulat.autonomy.registry import OFFICE, OWNER
from bulat.db.models import User
from bulat.domain import UserRole
from bulat.errors import NotFound, UserNotFound
from bulat.journal import Actor
from bulat.services import users as service


router = APIRouter()
S = Depends(get_session, scope="function")


def _user(user: User, at: datetime) -> dict:
    return {
        "id": json_value(user.id),
        "login": user.login,
        "display_name": user.display_name,
        "role": json_value(user.role),
        "active": user.active,
        "locked": user.login_locked_until is not None and user.login_locked_until > at,
        "created_at": json_value(user.created_at),
    }


@router.get("/users/assignable", dependencies=[Depends(reader(False, roles=OFFICE))])
def assignable_users(session: Session = S):
    query = (select(User.id, User.display_name).where(User.active.is_(True), User.role.in_(OFFICE))
             .order_by(User.display_name, User.id))
    return session.execute(query).mappings().all()


@router.get("/users", dependencies=[Depends(reader(False, roles=OWNER))])
def get_users(session: Session = S, at: datetime = Depends(now)):
    return [_user(user, at) for user in session.scalars(select(User).order_by(User.login)).all()]


@router.post("/users", status_code=201)
def post_user(
    body: UserInput,
    actor: Actor = Depends(human_action("user.add")),
    session: Session = S,
    at: datetime = Depends(now),
):
    user = service.add_user(
        session, actor, login=body.login, display_name=body.display_name,
        role=UserRole(body.role), password=body.password,
    )
    return _user(user, at)


@router.put("/users/{login}/password")
def put_password(
    login: str,
    body: UserPasswordInput,
    actor: Actor = Depends(human_action("user.passwd")),
    session: Session = S,
):
    try:
        user, revoked = service.set_password(session, actor, login, body.password)
    except UserNotFound:
        raise NotFound() from None
    return {"login": user.login, "revoked": revoked}


@router.post("/users/{login}/deactivate")
def post_deactivate(
    login: str,
    actor: Actor = Depends(human_action("user.deactivate")),
    session: Session = S,
    at: datetime = Depends(now),
):
    try:
        user, revoked = service.deactivate_user(session, actor, login)
    except UserNotFound:
        raise NotFound() from None
    return {**_user(user, at), "revoked": revoked}


@router.post("/users/{login}/unlock")
def post_unlock(
    login: str,
    actor: Actor = Depends(human_action("user.unlock")),
    session: Session = S,
    at: datetime = Depends(now),
):
    try:
        user = service.unlock_user(session, actor, login)
    except UserNotFound:
        raise NotFound() from None
    return _user(user, at)
