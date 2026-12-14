"""Бейдж, ПИН, планшеты участка и вход рабочего (W2, W3).

Бейдж хранится только как sha256, ПИН — только как scrypt; сами секреты в базу, журнал и логи не попадают.
Изменения — внутри acting; счётчик неудач ПИН пишет сервис, ответ отказа маршрут отдаёт без исключения.
"""

import hashlib
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import ApiToken, Section, Worker, WorkerCredential
from bulat.domain import TokenKind, UserRole
from bulat.errors import BadgeRejected, InvalidLabel, InvalidPin, NotFound, SectionForbidden
from bulat.journal import Actor, acting
from bulat.security import DUMMY_HASH, hash_password, new_badge_secret, new_token, token_hash, verify_password
from bulat.services.time_entries import StaffScope
from bulat.services.users import TABLET_TOKEN_TTL, WORKER_TOKEN_TTL, token_actor


PIN_MAX_FAILURES = 5
PIN_LOCK = timedelta(minutes=15)

# Только ASCII-цифры: \d пропустил бы цифры других письменностей.
_PIN_RE = re.compile(r"[0-9]{4,6}")
_LABEL_MAX = 64


@dataclass(frozen=True)
class PinCheck:
    # Успех — worker задан; блок — задан locked_until; оба пусты — отказ pin_rejected.
    worker: Worker | None
    locked_until: datetime | None


def _badge_hash(badge: str) -> str:
    return hashlib.sha256(badge.encode("utf-8")).hexdigest()


def _is_master(scope: StaffScope) -> bool:
    return scope.role == UserRole.MASTER


def _active_worker(s: Session, worker_id: UUID) -> Worker:
    worker = s.get(Worker, worker_id)
    if worker is None or worker.archived_at is not None:
        raise NotFound()
    return worker


def _own_worker(s: Session, scope: StaffScope, worker_id: UUID) -> Worker:
    # Мастер — только работнику своего участка; владелец — любому (W2).
    worker = _active_worker(s, worker_id)
    if _is_master(scope) and worker.section_id != scope.section_id:
        raise SectionForbidden()
    return worker


def _credential(s: Session, worker_id: UUID) -> WorkerCredential | None:
    return s.get(WorkerCredential, worker_id)


def issue_badge(s: Session, actor: Actor, *, scope: StaffScope, worker_id: UUID, now: datetime) -> tuple[str, WorkerCredential]:
    worker = _own_worker(s, scope, worker_id)
    secret = new_badge_secret()
    credential = _credential(s, worker.id)
    with acting(s, actor, action="worker.badge.issue"):
        if credential is None:
            credential = WorkerCredential(worker_id=worker.id, pin_failures=0)
            s.add(credential)
        credential.badge_hash = _badge_hash(secret)
        credential.badge_issued_at = now
        # Перевыпуск отзывает все живые токены рабочего: потерянный телефон больше не входит (W2).
        tokens = s.scalars(select(ApiToken).where(
            ApiToken.kind == TokenKind.WORKER,
            ApiToken.worker_id == worker.id,
            ApiToken.revoked_at.is_(None),
        )).all()
        for token in tokens:
            token.revoked_at = now
        s.flush()
    return secret, credential


def set_pin(s: Session, actor: Actor, *, scope: StaffScope, worker_id: UUID, pin: str, now: datetime) -> WorkerCredential:
    if not _PIN_RE.fullmatch(pin):
        raise InvalidPin()
    worker = _own_worker(s, scope, worker_id)
    credential = _credential(s, worker.id)
    with acting(s, actor, action="worker.pin.set"):
        if credential is None:
            credential = WorkerCredential(worker_id=worker.id)
            s.add(credential)
        credential.pin_hash = hash_password(pin)
        credential.pin_set_at = now
        # Новый ПИН снимает неудачи и блок.
        credential.pin_failures = 0
        credential.pin_locked_until = None
        s.flush()
    return credential


def sign_in_badge(s: Session, badge: str, *, now: datetime) -> tuple[str, ApiToken, Worker]:
    credential = s.scalars(
        select(WorkerCredential).where(WorkerCredential.badge_hash == _badge_hash(badge))
    ).one_or_none()
    worker = s.get(Worker, credential.worker_id) if credential is not None else None
    if worker is None or worker.archived_at is not None:
        raise BadgeRejected()
    raw = new_token(TokenKind.WORKER)
    token = ApiToken(
        token_hash=token_hash(raw),
        kind=TokenKind.WORKER,
        worker_id=worker.id,
        created_at=now,
        expires_at=now + WORKER_TOKEN_TTL,
    )
    with acting(s, Actor("worker", worker.personnel_no), action="worker.sign_in"):
        s.add(token)
        s.flush()
    return raw, token, worker


def check_pin(s: Session, tablet: ApiToken, *, personnel_no: str, pin: str, now: datetime) -> PinCheck:
    worker = s.scalars(select(Worker).where(Worker.personnel_no == personnel_no)).one_or_none()
    credential = None
    if worker is not None and worker.archived_at is None:
        # Строка под блокировкой до конца транзакции: параллельные неверные ПИН идут по очереди, каждый видит счётчик
        # предыдущего — иначе потерянное обновление обходит блок W2. populate_existing — значения берутся из базы
        # после ожидания, а не из сессии.
        credential = s.scalars(
            select(WorkerCredential).where(WorkerCredential.worker_id == worker.id)
            .with_for_update().execution_options(populate_existing=True)
        ).one_or_none()
    if credential is None or credential.pin_hash is None:
        # Неизвестный, архивный или без ПИН — та же одна сверка, что у неверного ПИН (W2).
        verify_password(pin, DUMMY_HASH)
        return PinCheck(None, None)
    if credential.pin_locked_until is not None and now < credential.pin_locked_until:
        # Под блоком — без сверки: состояние блока ответ 429 называет сам.
        return PinCheck(None, credential.pin_locked_until)
    matched = verify_password(pin, credential.pin_hash)
    with acting(s, token_actor(s, tablet), action="worker.pin_check"):
        if matched:
            credential.pin_failures = 0
            credential.pin_locked_until = None
            s.flush()
            return PinCheck(worker, None)
        failures = credential.pin_failures + 1
        if failures >= PIN_MAX_FAILURES:
            credential.pin_failures = 0
            credential.pin_locked_until = now + PIN_LOCK
            s.flush()
            return PinCheck(None, credential.pin_locked_until)
        credential.pin_failures = failures
        s.flush()
    return PinCheck(None, None)


def enroll_tablet(s: Session, actor: Actor, *, scope: StaffScope, section_id: UUID, label: str, now: datetime) -> tuple[str, ApiToken]:
    if s.get(Section, section_id) is None:
        raise NotFound()
    if _is_master(scope) and section_id != scope.section_id:
        raise SectionForbidden()
    label_ = label.strip()
    if not 1 <= len(label_) <= _LABEL_MAX:
        raise InvalidLabel()
    raw = new_token(TokenKind.TABLET)
    token = ApiToken(
        token_hash=token_hash(raw),
        kind=TokenKind.TABLET,
        section_id=section_id,
        label=label_,
        created_at=now,
        expires_at=now + TABLET_TOKEN_TTL,
    )
    with acting(s, actor, action="tablet.enroll"):
        s.add(token)
        s.flush()
    return raw, token


def revoke_tablet(s: Session, actor: Actor, *, scope: StaffScope, tablet_id: UUID, now: datetime) -> ApiToken:
    token = s.get(ApiToken, tablet_id)
    if token is None or token.kind != TokenKind.TABLET:
        raise NotFound()
    if _is_master(scope) and token.section_id != scope.section_id:
        raise SectionForbidden()
    if token.revoked_at is None:
        with acting(s, actor, action="tablet.revoke"):
            token.revoked_at = now
            s.flush()
    return token


def list_tablets(s: Session, *, scope: StaffScope) -> list[ApiToken]:
    query = select(ApiToken).where(ApiToken.kind == TokenKind.TABLET)
    if _is_master(scope):
        query = query.where(ApiToken.section_id == scope.section_id)
    return list(s.scalars(query.order_by(ApiToken.created_at, ApiToken.id)).all())


def credential_flags(s: Session, worker_ids) -> dict[UUID, tuple[bool, bool]]:
    ids = list(worker_ids)
    flags = {worker_id: (False, False) for worker_id in ids}
    if not ids:
        return flags
    rows = s.execute(select(WorkerCredential.worker_id, WorkerCredential.badge_hash, WorkerCredential.pin_hash)
                     .where(WorkerCredential.worker_id.in_(ids))).all()
    for worker_id, badge_hash, pin_hash in rows:
        flags[worker_id] = (badge_hash is not None, pin_hash is not None)
    return flags


__all__ = [
    "PIN_LOCK", "PIN_MAX_FAILURES", "PinCheck", "check_pin", "credential_flags", "enroll_tablet", "issue_badge",
    "list_tablets", "revoke_tablet", "set_pin", "sign_in_badge",
]
