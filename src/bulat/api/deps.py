import os
from collections.abc import Callable, Generator
from dataclasses import dataclass
from datetime import datetime, timezone
from functools import cache
from uuid import UUID

from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session

from bulat.autonomy.registry import ACTIONS
from bulat.db.models import ApiToken, User, Worker
from bulat.db.session import make_session_factory
from bulat.domain import TokenKind, UserRole
from bulat.errors import HumansOnly, RoleForbidden
from bulat.journal import Actor
from bulat.services.users import lab_actor_name, resolve_token


@cache
def _session_factory(url: str):
    return make_session_factory(url)


def get_session() -> Generator[Session, None, None]:
    session = _session_factory(os.environ["BULAT_DATABASE_URL"])()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


# Та же зависимость, что у маршрутов: FastAPI кэширует её в запросе, и вход читает ту же сессию, что и маршрут.
S = Depends(get_session, scope="function")


def now() -> datetime:
    return datetime.now(timezone.utc)


@dataclass(frozen=True)
class Principal:
    kind: TokenKind
    token: ApiToken
    user: User | None
    agent_name: str | None
    worker: Worker | None = None

    @property
    def worker_id(self) -> UUID | None:
        if self.worker is not None:
            return self.worker.id
        if self.token is not None and self.token.worker_id is not None:
            return self.token.worker_id
        return None

    def actor(self) -> Actor:
        if self.kind == TokenKind.AGENT:
            return Actor("agent", str(self.agent_name))
        elif self.kind == TokenKind.WORKER:
            return Actor("worker", str(self.worker.personnel_no))
        elif self.kind == TokenKind.TABLET:
            return Actor("tablet", str(self.token.id))
        elif self.kind == TokenKind.LAB:
            return Actor("agent", lab_actor_name(str(self.agent_name)))
        return Actor("human", str(self.user.login))


def _auth_required() -> HTTPException:
    return HTTPException(status_code=401, detail={"error": "auth_required"}, headers={"WWW-Authenticate": "Bearer"})


def resolve_principal(authorization: str | None = Header(None), session: Session = S,
                      at: datetime = Depends(now)) -> Principal:
    # Любой живой токен, включая лабораторию. Маршруты берут get_principal; этот — только reader с devices={LAB}.
    if not authorization:
        raise _auth_required()
    scheme, _, raw = authorization.partition(" ")
    raw = raw.strip()
    if scheme.casefold() != "bearer" or not raw:
        raise _auth_required()
    token = resolve_token(session, raw, now=at)
    if token is None:
        raise _auth_required()
    if token.kind == TokenKind.AGENT:
        return Principal(TokenKind.AGENT, token, None, token.agent_name)
    elif token.kind == TokenKind.WORKER:
        worker = session.get(Worker, token.worker_id)
        return Principal(TokenKind.WORKER, token, None, None, worker=worker)
    elif token.kind == TokenKind.TABLET:
        return Principal(TokenKind.TABLET, token, None, None)
    elif token.kind == TokenKind.LAB:
        return Principal(TokenKind.LAB, token, None, token.agent_name)
    return Principal(TokenKind.HUMAN, token, session.get(User, token.user_id), None)


def get_principal(principal: Principal = Depends(resolve_principal)) -> Principal:
    # Токен лаборатории закрыт на всех путях, кроме тех, где reader явно пустил его (GET /lab/feedback, план 42):
    # отказ здесь, а не в каждой проверке ролей, — новый маршрут не откроет лабораторию по забывчивости.
    if principal.kind == TokenKind.LAB:
        raise RoleForbidden()
    return principal


DEVICES = frozenset({TokenKind.WORKER, TokenKind.TABLET})


def human_action(name: str) -> Callable[..., Actor]:
    # Изменяющий маршрут объявляет своё действие: агенту закрыт, человеку — по ролям реестра (D3, D7).
    spec = ACTIONS[name]

    def dependency(principal: Principal = Depends(get_principal)) -> Actor:
        if principal.kind in {TokenKind.WORKER, TokenKind.TABLET}:
            raise RoleForbidden()
        if principal.kind != TokenKind.HUMAN:
            raise HumansOnly()
        if principal.user.role not in spec.roles:
            raise RoleForbidden()
        return principal.actor()

    dependency.__bulat_action__ = name
    return dependency


def device_action(name: str, kinds: frozenset[TokenKind]) -> Callable[..., Principal]:
    def dependency(principal: Principal = Depends(get_principal)) -> Principal:
        if principal.kind not in kinds:
            raise RoleForbidden()
        return principal

    dependency.__bulat_action__ = name
    return dependency


def reader(agent_ok: bool, *, roles: frozenset[UserRole], devices: frozenset[TokenKind] = frozenset()) -> Callable[..., Principal]:
    # Каждый GET объявляет, читает ли его агент; человек читает всё (D2, D7).
    # Лабораторию пускает только reader, назвавший её в devices; прочие идут через get_principal с отказом ей.
    base = resolve_principal if TokenKind.LAB in devices else get_principal

    def dependency(principal: Principal = Depends(base)) -> Principal:
        if principal.kind in devices:
            return principal
        if principal.kind in {TokenKind.WORKER, TokenKind.TABLET}:
            raise RoleForbidden()
        if principal.kind != TokenKind.HUMAN and not agent_ok:
            raise HumansOnly()
        if principal.kind == TokenKind.HUMAN and principal.user.role not in roles:
            raise RoleForbidden()
        return principal

    dependency.__bulat_reader__ = agent_ok
    dependency.__bulat_reader_roles__ = frozenset(roles)
    dependency.__bulat_reader_devices__ = frozenset(devices)
    return dependency


# Для маршрутов, которым нужен сам пользователь (отметки, решения), а не только актор журнала.
current_principal = Depends(get_principal)
