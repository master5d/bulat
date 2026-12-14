"""Очередь решений и путь агента (D3, D5): агент действует только через сервер, человек одобряет или отклоняет."""

import json
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import UUID

from pydantic import Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.schemas import APIModel
from bulat.api.serialize import decision_payload
from bulat.autonomy.executors import EXECUTORS
from bulat.autonomy.registry import ACTIONS
from bulat.db.models import Decision
from bulat.domain import DecisionStatus, TokenKind, UserRole
from bulat.errors import (
    ActionDisabled, ActionNotForAgents, AgentOnly, BulatError, DecisionExpired, DecisionNotPending, NotFound,
    RoleForbidden, UnknownAction,
)
from bulat.journal import Actor, acting, frame
from bulat.services.autonomy import effective_stage
from bulat.services.settings import get_shop

if TYPE_CHECKING:
    from bulat.api.deps import Principal


DECISIONS = Actor("system", "decisions")


class AgentActionInput(APIModel):
    payload: dict
    reason: str = Field(min_length=1, max_length=500)
    source_doc: str | None = Field(default=None, max_length=500)
    propose: bool = False


def run_agent_action(s: Session, principal: "Principal", name: str, body: AgentActionInput, *,
                     now: datetime) -> tuple[int, dict]:
    # Порядок проверок D3; pydantic.ValidationError разбора payload маршрут превращает в 422 invalid_request.
    if principal.kind != TokenKind.AGENT:
        raise AgentOnly()
    spec = ACTIONS.get(name)
    if spec is None:
        raise UnknownAction()
    if not spec.agent:
        raise ActionNotForAgents()
    executor = EXECUTORS[name]
    payload = executor.payload.model_validate(body.payload)
    stage = effective_stage(s, name)
    if stage == 0:
        if executor.precheck is not None:
            executor.precheck(s, payload)
        raise ActionDisabled()
    actor = principal.actor()
    if stage == 2 and not body.propose:
        with frame(s, reason=body.reason, source_doc=body.source_doc):
            result = executor.run(s, actor, payload)
        return 200, {"result": result}
    decision = propose(s, actor, name, payload, reason=body.reason, source_doc=body.source_doc, now=now)
    return 201, {"decision": decision_payload(decision)}


def propose(s: Session, agent: Actor, name: str, payload: APIModel, *, reason: str, source_doc: str | None,
            now: datetime) -> Decision:
    executor = EXECUTORS.get(name)
    if executor is not None and executor.precheck is not None:
        payload = executor.precheck(s, payload)
    try:
        data = payload.model_dump(mode="json")
        # PostgreSQL JSONB требует корректный UTF-8, конечные числа и запрещает NUL.
        serialized = json.dumps(data, ensure_ascii=False, allow_nan=False)
        serialized.encode("utf-8")
        if r"\u0000" in serialized.replace(r"\\", ""):
            raise ValueError("NUL is not supported in a decision payload")
    except ValueError:
        raise BulatError(code="invalid_request") from None
    ttl = get_shop(s).decision_ttl_days
    if name == "task.plan_day":
        _expire_same_date(s, name, data["date"], now)
    # created_at ставится явно тем же now, что и срок (R16): server_default дал бы время начала транзакции базы.
    decision = Decision(
        action=name, payload=data, status=DecisionStatus.PENDING,
        proposed_by=agent.label(), reason=reason, source_doc=source_doc, created_at=now,
        expires_at=now + timedelta(days=ttl),
    )
    with acting(s, agent, action="decision.propose"):
        s.add(decision)
        s.flush()
    return decision


def _expire_same_date(s: Session, name: str, day: str, now: datetime) -> None:
    # Новое предложение плана на ту же дату заменяет ожидающее прежнее.
    rows = [d for d in s.scalars(select(Decision).where(
        Decision.action == name, Decision.status == DecisionStatus.PENDING,
    ).order_by(Decision.created_at, Decision.id)).all() if (d.payload or {}).get("date") == day]
    if not rows:
        return
    with acting(s, DECISIONS, action="decision.expire"):
        for old in rows:
            old.status = DecisionStatus.EXPIRED
            old.decided_by = DECISIONS.label()
            old.decided_at = now
        s.flush()


def expire_overdue(s: Session, now: datetime) -> int:
    rows = s.scalars(select(Decision).where(
        Decision.status == DecisionStatus.PENDING, Decision.expires_at <= now,
    ).order_by(Decision.created_at, Decision.id)).all()
    if not rows:
        return 0
    with acting(s, DECISIONS, action="decision.expire"):
        for decision in rows:
            decision.status = DecisionStatus.EXPIRED
            decision.decided_by = DECISIONS.label()
            decision.decided_at = now
        s.flush()
    return len(rows)


def _decidable(s: Session, principal: "Principal", decision_id: UUID, now: datetime) -> Decision:
    # Истечение — своя единица работы (R17): отказ 409 откатит сессию запроса, но перевод в expired уже зафиксирован.
    expire_overdue(s, now)
    s.commit()
    decision = s.scalars(
        select(Decision).where(Decision.id == decision_id).with_for_update()
        .execution_options(populate_existing=True)
    ).one_or_none()
    if decision is None:
        raise NotFound()
    if decision.status == DecisionStatus.EXPIRED:
        raise DecisionExpired()
    if decision.status != DecisionStatus.PENDING:
        raise DecisionNotPending()
    # Действие не из реестра бывает только при подделке базы (колонка action — строка без ограничения): решает владелец.
    spec = ACTIONS.get(decision.action)
    roles = spec.roles if spec is not None else (UserRole.OWNER,)
    if principal.user.role not in roles:
        raise RoleForbidden()
    return decision


def _decide(s: Session, decision: Decision, actor: Actor, status: DecisionStatus, *, action: str, note: str | None,
            now: datetime, result: Any = None, error: str | None = None) -> Decision:
    with acting(s, actor, action=action, reason=note):
        decision.status = status
        decision.decided_by = actor.label()
        decision.decided_at = now
        decision.note = note
        decision.result = result
        decision.error = error
        s.flush()
    return decision


def approve(s: Session, principal: "Principal", decision_id: UUID, *, note: str | None, now: datetime) -> Decision:
    decision = _decidable(s, principal, decision_id, now)
    actor = principal.actor()
    executor = EXECUTORS.get(decision.action)
    if executor is None:
        return _decide(s, decision, actor, DecisionStatus.FAILED, action="decision.fail", note=note, now=now,
                       error="unknown_action")
    try:
        payload = executor.payload.model_validate(decision.payload)
        # Точка сохранения: отказ сервиса откатывает исполненную часть вместе с её журналом (Review Focus 2).
        s.info["bulat.decision_id"] = decision.id
        try:
            with s.begin_nested(), frame(s, reason=f"decision:{decision.id}", source_doc=decision.source_doc):
                result = executor.run(s, actor, payload)
        finally:
            s.info.pop("bulat.decision_id", None)
    except (BulatError, ValidationError) as exc:
        return _decide(s, decision, actor, DecisionStatus.FAILED, action="decision.fail", note=note, now=now,
                       error=exc.code if isinstance(exc, BulatError) else "invalid_request")
    return _decide(s, decision, actor, DecisionStatus.APPROVED, action="decision.approve", note=note, now=now,
                   result=result)


def reject(s: Session, principal: "Principal", decision_id: UUID, *, note: str, now: datetime) -> Decision:
    decision = _decidable(s, principal, decision_id, now)
    return _decide(s, decision, principal.actor(), DecisionStatus.REJECTED, action="decision.reject", note=note,
                   now=now)


def list_decisions(s: Session, principal: "Principal", *, status: DecisionStatus | None) -> list[Decision]:
    query = select(Decision)
    # Агент видит только свои предложения, человек — все (D5).
    if principal.kind == TokenKind.AGENT:
        query = query.where(Decision.proposed_by == principal.actor().label())
    if status is not None:
        query = query.where(Decision.status == status)
    return list(s.scalars(query.order_by(Decision.created_at.desc(), Decision.id)).all())


def get_decision(s: Session, principal: "Principal", decision_id: UUID) -> Decision:
    decision = s.get(Decision, decision_id)
    if decision is None:
        raise NotFound()
    # Чужое решение агенту — 404, а не 403: сам факт его существования агенту не раскрывается.
    if principal.kind == TokenKind.AGENT and decision.proposed_by != principal.actor().label():
        raise NotFound()
    return decision


__all__ = [
    "DECISIONS", "AgentActionInput", "approve", "expire_overdue", "get_decision", "list_decisions", "propose",
    "reject", "run_agent_action",
]
