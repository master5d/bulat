"""Пользователи, вход и токены (D1). Пароль — только scrypt, токен — только sha256; изменения — внутри acting."""

import re
from datetime import datetime, timedelta, timezone
from typing import TYPE_CHECKING
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from bulat.db.models import ApiToken, Section, User, Worker
from bulat.domain import TokenKind, UserRole
from bulat.errors import (
    HumansOnly,
    InvalidAgentName,
    InvalidCredentials,
    InvalidLogin,
    InvalidPassword,
    InvalidUser,
    LastOwner,
    LoginTaken,
    NotFound,
    SamePassword,
    SelfDeactivate,
    UserNotFound,
    WorkerTaken,
)
from bulat.journal import Actor, acting
from bulat.security import DUMMY_HASH, hash_password, new_token, token_hash, verify_password
from bulat.services.time_entries import StaffScope


if TYPE_CHECKING:
    from bulat.api.deps import Principal


HUMAN_TOKEN_TTL = timedelta(hours=12)
CLI = Actor("system", "cli")

_LOGIN_RE = re.compile(r"[a-z0-9][a-z0-9._-]{1,63}")
_AGENT_NAME_RE = re.compile(r"[a-z][a-z0-9-]{1,31}")
_PASSWORD_MIN, _PASSWORD_MAX = 12, 256


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def normalize_login(raw: str) -> str:
    login_ = raw.strip().casefold()
    if not _LOGIN_RE.fullmatch(login_):
        raise InvalidLogin()
    return login_


def check_password(raw: str) -> None:
    if not _PASSWORD_MIN <= len(raw) <= _PASSWORD_MAX:
        raise InvalidPassword(detail={"min": _PASSWORD_MIN, "max": _PASSWORD_MAX})


def _check_agent_name(agent_name: str) -> str:
    if not _AGENT_NAME_RE.fullmatch(agent_name):
        raise InvalidAgentName()
    return agent_name


def scope_of(user: User) -> StaffScope:
    return StaffScope(UserRole(user.role), user.section_id, user.worker_id)


def _user(s: Session, login_: str) -> User:
    user = s.scalars(select(User).where(User.login == normalize_login(login_))).one_or_none()
    if user is None:
        raise UserNotFound()
    return user


def _revoke_human_tokens(s: Session, user: User, now: datetime, *, keep_token_id: UUID | None = None) -> int:
    # Отзываются все неотозванные человеческие токены, истёкшие тоже: ответ не зависит от часов сервера.
    tokens = s.scalars(
        select(ApiToken).where(
            ApiToken.kind == TokenKind.HUMAN,
            ApiToken.user_id == user.id,
            ApiToken.revoked_at.is_(None),
        )
    ).all()
    tokens = [token for token in tokens if token.id != keep_token_id]
    for token in tokens:
        token.revoked_at = now
    return len(tokens)


def _worker_taken(s: Session, worker_id: UUID) -> bool:
    return s.scalars(select(User.id).where(User.worker_id == worker_id).limit(1)).first() is not None


def _constraint_name(error: IntegrityError) -> str | None:
    diag = getattr(error.orig, "diag", None)
    return getattr(diag, "constraint_name", None)


def add_user(
    s: Session,
    actor: Actor,
    *,
    login: str,
    display_name: str,
    role: UserRole,
    section_id: UUID | None = None,
    worker_id: UUID | None = None,
    password: str | None = None,
) -> User:
    login_ = normalize_login(login)
    role = UserRole(role)
    if (role == UserRole.MASTER) != (section_id is not None):
        raise InvalidUser(code="master_requires_section")
    if password is not None:
        check_password(password)
    if section_id is not None and s.get(Section, section_id) is None:
        raise NotFound()
    if worker_id is not None and s.get(Worker, worker_id) is None:
        raise NotFound()
    if worker_id is not None and _worker_taken(s, worker_id):
        raise WorkerTaken()
    if s.scalars(select(User.id).where(User.login == login_)).first() is not None:
        raise LoginTaken()
    user = User(
        login=login_,
        display_name=display_name,
        role=role,
        section_id=section_id,
        worker_id=worker_id,
        password_hash=hash_password(password) if password is not None else None,
        active=True,
    )
    try:
        # Проверки выше — для понятного ответа; гонку двух запросов ловит индекс, откатывается только точка сохранения.
        with s.begin_nested(), acting(s, actor, action="user.add"):
            s.add(user)
            s.flush()
    except IntegrityError as error:
        constraint = _constraint_name(error)
        if constraint == "uq_users_worker_id":
            raise WorkerTaken() from None
        if constraint == "uq_users_login":
            raise LoginTaken() from None
        raise
    return user


def set_password(
    s: Session, actor: Actor, login: str, password: str, *,
    keep_token_id: UUID | None = None, now: datetime | None = None,
) -> tuple[User, int]:
    check_password(password)
    user = _user(s, login)
    with acting(s, actor, action="auth.password" if keep_token_id is not None else "user.passwd"):
        user.password_hash = hash_password(password)
        if keep_token_id is not None:
            user.login_failures = 0
            user.login_locked_until = None
        revoked = _revoke_human_tokens(s, user, now if now is not None else _utcnow(), keep_token_id=keep_token_id)
        s.flush()
    return user, revoked


def change_own_password(
    s: Session, principal: "Principal", current_password: str, new_password: str, *, now: datetime,
) -> None:
    if principal.kind != TokenKind.HUMAN or principal.user is None:
        raise HumansOnly()
    # Тот же замок строки, что при входе: пароль и счётчик перечитываются после ожидания конкурента.
    user = s.scalars(
        select(User).where(User.id == principal.user.id).with_for_update().execution_options(populate_existing=True)
    ).one()
    s.refresh(principal.token)
    if not user.active or principal.token.revoked_at is not None:
        raise InvalidCredentials()
    locked = user.login_locked_until is not None and now < user.login_locked_until
    usable = user.password_hash is not None and not locked
    matched = verify_password(current_password, user.password_hash if usable else DUMMY_HASH)
    if user.password_hash is not None and not locked and not matched:
        _count_failure(s, user, now)
    if not usable or not matched:
        raise InvalidCredentials()
    check_password(new_password)
    if new_password == current_password:
        raise SamePassword()
    set_password(s, principal.actor(), user.login, new_password, keep_token_id=principal.token.id, now=now)


def deactivate_user(s: Session, actor: Actor, login: str) -> tuple[User, int]:
    # Владельцы блокируются в одном порядке до проверки: параллельные отключения
    # не должны оба увидеть второго активного владельца и оставить цех без входа.
    owners = s.scalars(
        select(User).where(User.role == UserRole.OWNER, User.active.is_(True))
        .order_by(User.id).with_for_update().execution_options(populate_existing=True)
    ).all()
    user = _user(s, login)
    if user.active and user.role == UserRole.OWNER and len(owners) <= 1:
        raise LastOwner()
    if actor.kind == "human" and actor.name == user.login:
        raise SelfDeactivate()
    with acting(s, actor, action="user.deactivate"):
        user.active = False
        revoked = _revoke_human_tokens(s, user, _utcnow())
        s.flush()
    return user, revoked


def _count_failure(s: Session, user: User, now: datetime) -> None:
    from bulat.services.worker_auth import PIN_LOCK, PIN_MAX_FAILURES

    failures = user.login_failures + 1
    if failures >= PIN_MAX_FAILURES:
        with acting(s, Actor("human", user.login), action="auth.login_locked"):
            user.login_failures = 0
            user.login_locked_until = now + PIN_LOCK
            s.flush()
        return
    with acting(s, Actor("human", user.login), action="auth.login_failed"):
        user.login_failures = failures
        s.flush()


def unlock_user(s: Session, actor: Actor, login: str) -> User:
    user = _user(s, login)
    with acting(s, actor, action="user.unlock"):
        user.login_failures = 0
        user.login_locked_until = None
        s.flush()
    return user


def login(s: Session, login: str, password: str, *, now: datetime) -> tuple[str, ApiToken, User]:
    try:
        login_ = normalize_login(login)
    except InvalidLogin:
        login_ = None
    # Строка под блокировкой до конца транзакции: параллельные неверные пароли идут по очереди и видят счётчик
    # предыдущего — иначе потерянное обновление обходит замок (как у ПИН, W2 плана 6).
    user = s.scalars(
        select(User).where(User.login == login_).with_for_update().execution_options(populate_existing=True)
    ).one_or_none() if login_ is not None else None
    # Любой отказ выглядит одинаково и стоит одну сверку scrypt: без пользователя или без пароля — с фиктивным хэшем.
    # Закрытый замком вход тоже сверяет пароль (с фиктивным хэшем): по времени ответа замок не отличить.
    locked = user is not None and user.login_locked_until is not None and now < user.login_locked_until
    usable = user is not None and user.password_hash is not None and not locked
    matched = verify_password(password, user.password_hash if usable else DUMMY_HASH)
    if user is not None and user.password_hash is not None and not locked and not matched:
        _count_failure(s, user, now)
    if not usable or not user.active or not matched:
        raise InvalidCredentials()
    if user.login_failures or user.login_locked_until is not None:
        with acting(s, Actor("human", user.login), action="auth.login"):
            user.login_failures = 0
            user.login_locked_until = None
            s.flush()
    raw = new_token(TokenKind.HUMAN)
    token = ApiToken(
        token_hash=token_hash(raw),
        kind=TokenKind.HUMAN,
        user_id=user.id,
        created_at=now,
        expires_at=now + HUMAN_TOKEN_TTL,
    )
    with acting(s, Actor("human", user.login), action="auth.login"):
        s.add(token)
        s.flush()
    return raw, token, user


WORKER_TOKEN_TTL = timedelta(days=180)
TABLET_TOKEN_TTL = timedelta(days=365)

def token_actor(s: Session, token: ApiToken) -> Actor:
    if token.kind == TokenKind.AGENT:
        return Actor("agent", str(token.agent_name))
    elif token.kind == TokenKind.WORKER:
        worker = s.get(Worker, token.worker_id)
        return Actor("worker", str(worker.personnel_no))
    elif token.kind == TokenKind.TABLET:
        return Actor("tablet", str(token.id))
    elif token.kind == TokenKind.LAB:
        return Actor("agent", lab_actor_name(str(token.agent_name)))
    return Actor("human", str(s.get(User, token.user_id).login))


def lab_actor_name(name: str) -> str:
    # Лаборатория пишет в журнал как агент с пометкой lab:, чтобы не спутать её с агентом-диспетчером того же имени.
    return f"lab:{name}"


def logout(s: Session, token: ApiToken, *, now: datetime) -> None:
    with acting(s, token_actor(s, token), action="auth.logout"):
        token.revoked_at = now
        s.flush()


def issue_agent_token(s: Session, actor: Actor, agent_name: str) -> tuple[str, ApiToken]:
    _check_agent_name(agent_name)
    raw = new_token(TokenKind.AGENT)
    token = ApiToken(
        token_hash=token_hash(raw),
        kind=TokenKind.AGENT,
        agent_name=agent_name,
        created_at=_utcnow(),
        expires_at=None,
    )
    with acting(s, actor, action="agent_token.issue"):
        s.add(token)
        s.flush()
    return raw, token


def revoke_agent_tokens(s: Session, actor: Actor, agent_name: str, *, now: datetime) -> int:
    _check_agent_name(agent_name)
    tokens = s.scalars(
        select(ApiToken).where(
            ApiToken.kind == TokenKind.AGENT,
            ApiToken.agent_name == agent_name,
            ApiToken.revoked_at.is_(None),
        )
    ).all()
    with acting(s, actor, action="agent_token.revoke"):
        for token in tokens:
            token.revoked_at = now
        s.flush()
    return len(tokens)


def issue_lab_token(s: Session, actor: Actor, name: str) -> tuple[str, ApiToken]:
    """Бессрочный токен лаборатории (план 42): им читается только GET /lab/feedback."""
    _check_agent_name(name)
    raw = new_token(TokenKind.LAB)
    token = ApiToken(
        token_hash=token_hash(raw),
        kind=TokenKind.LAB,
        agent_name=name,
        created_at=_utcnow(),
        expires_at=None,
    )
    with acting(s, actor, action="lab_token.issue"):
        s.add(token)
        s.flush()
    return raw, token


def revoke_lab_tokens(s: Session, actor: Actor, name: str, *, now: datetime) -> int:
    _check_agent_name(name)
    tokens = s.scalars(
        select(ApiToken).where(
            ApiToken.kind == TokenKind.LAB,
            ApiToken.agent_name == name,
            ApiToken.revoked_at.is_(None),
        )
    ).all()
    with acting(s, actor, action="lab_token.revoke"):
        for token in tokens:
            token.revoked_at = now
        s.flush()
    return len(tokens)


def resolve_token(s: Session, raw: str, *, now: datetime) -> ApiToken | None:
    token = s.scalars(select(ApiToken).where(ApiToken.token_hash == token_hash(raw))).one_or_none()
    if token is None or token.revoked_at is not None:
        return None
    if token.expires_at is not None and now >= token.expires_at:
        return None
    if token.kind == TokenKind.HUMAN:
        user = s.get(User, token.user_id)
        if user is None or not user.active:
            return None
    elif token.kind == TokenKind.WORKER:
        worker = s.get(Worker, token.worker_id)
        if worker is None or worker.archived_at is not None:
            return None
    return token
