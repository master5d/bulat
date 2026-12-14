from datetime import datetime
from uuid import UUID

from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, current_principal, get_session, human_action, now, reader
from bulat.api.schemas import APIModel
from bulat.api.serialize import decision_payload
from bulat.autonomy.registry import OFFICE
from bulat.domain import DecisionStatus
from bulat.journal import Actor
from bulat.services import decisions as service

router = APIRouter()
S = Depends(get_session, scope="function")
AGENT_READ = Depends(reader(True, roles=OFFICE))


class ApproveDecisionInput(APIModel):
    note: str | None = Field(default=None, max_length=500)


class RejectDecisionInput(APIModel):
    note: str = Field(min_length=1, max_length=500)


@router.get("/decisions")
def get_decisions(status: DecisionStatus | None = None, principal: Principal = AGENT_READ, session: Session = S,
                  at: datetime = Depends(now)):
    # Список начинается с истечения просроченных (D5): pending в ответе — действительно живые.
    service.expire_overdue(session, at)
    return [decision_payload(row) for row in service.list_decisions(session, principal, status=status)]


@router.get("/decisions/{decision_id}")
def get_decision(decision_id: UUID, principal: Principal = AGENT_READ, session: Session = S):
    return decision_payload(service.get_decision(session, principal, decision_id))


@router.post("/decisions/{decision_id}/approve")
def approve_decision(decision_id: UUID, body: ApproveDecisionInput,
                     _: Actor = Depends(human_action("decision.approve")), principal: Principal = current_principal,
                     session: Session = S, at: datetime = Depends(now)):
    return decision_payload(service.approve(session, principal, decision_id, note=body.note, now=at))


@router.post("/decisions/{decision_id}/reject")
def reject_decision(decision_id: UUID, body: RejectDecisionInput,
                    _: Actor = Depends(human_action("decision.reject")), principal: Principal = current_principal,
                    session: Session = S, at: datetime = Depends(now)):
    return decision_payload(service.reject(session, principal, decision_id, note=body.note, now=at))
