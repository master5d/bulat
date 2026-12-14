from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.autonomy.registry import ACTIONS
from bulat.db.models import ActionStage
from bulat.errors import ActionNotForAgents, NeverAboveStage1, UnknownAction
from bulat.journal import Actor, acting
from bulat.services.settings import get_shop


# Ступень, с которой начинает действие, берётся из его спецификации (ActionSpec.default_stage); это значение по умолчанию.
DEFAULT_STAGE = 1


def _clamp(name: str, stage: int) -> int:
    # Действие «никогда» выше ступени 1 не поднимается на каждом пути чтения — даже если строку подделали в базе.
    spec = ACTIONS.get(name)
    if spec is not None and spec.never is not None:
        return min(stage, 1)
    return stage


def _default_stage(name: str) -> int:
    spec = ACTIONS.get(name)
    return DEFAULT_STAGE if spec is None else spec.default_stage


def effective_stage(s: Session, name: str) -> int:
    row = s.get(ActionStage, name)
    return _clamp(name, _default_stage(name) if row is None else row.stage)


def list_actions(s: Session) -> list[dict]:
    stored = {row.action: row.stage for row in s.scalars(select(ActionStage)).all()}
    result = []
    for name in sorted(ACTIONS):
        spec = ACTIONS[name]
        stage = _clamp(name, stored.get(name, spec.default_stage)) if spec.agent else None
        result.append({
            "name": spec.name, "title": spec.title, "risk": spec.risk, "never": spec.never,
            "roles": sorted(role.value for role in spec.roles), "agent": spec.agent, "stage": stage,
        })
    return result


def set_stage(s: Session, actor: Actor, name: str, stage: int) -> int:
    spec = ACTIONS.get(name)
    if spec is None:
        raise UnknownAction()
    if not spec.agent:
        raise ActionNotForAgents(http_status=422)
    if spec.never is not None and stage == 2:
        raise NeverAboveStage1()
    row = s.get(ActionStage, name)
    with acting(s, actor, action="action.set_stage"):
        at = datetime.now(timezone.utc)
        if row is None:
            row = ActionStage(action=name, stage=stage, updated_at=at)
            s.add(row)
        else:
            row.stage = stage
            row.updated_at = at
        s.flush()
    return row.stage


def set_decision_ttl(s: Session, actor: Actor, days: int) -> int:
    shop = get_shop(s)
    with acting(s, actor, action="shop.decision_ttl"):
        shop.decision_ttl_days = days
        s.flush()
    return shop.decision_ttl_days


__all__ = ["DEFAULT_STAGE", "effective_stage", "list_actions", "set_stage", "set_decision_ttl"]
