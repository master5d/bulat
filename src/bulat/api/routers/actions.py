from fastapi import APIRouter, Depends
from pydantic import Field
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import APIModel
from bulat.autonomy.executors import execute
from bulat.autonomy.registry import OFFICE
from bulat.journal import Actor
from bulat.services import autonomy as service

router = APIRouter()
S = Depends(get_session, scope="function")


class StageInput(APIModel):
    stage: int = Field(ge=0, le=2)


class DecisionTtlInput(APIModel):
    days: int = Field(ge=1, le=365)


@router.get("/actions", dependencies=[Depends(reader(True, roles=OFFICE))])
def get_actions(session: Session = S):
    return service.list_actions(session)


@router.put("/actions/{name}/stage")
def put_stage(name: str, body: StageInput, actor: Actor = Depends(human_action("action.set_stage")), session: Session = S):
    return execute(session, actor, "action.set_stage", {"action": name, "stage": body.stage})


@router.put("/shop/decision-ttl")
def put_decision_ttl(body: DecisionTtlInput, actor: Actor = Depends(human_action("shop.decision_ttl")), session: Session = S):
    return {"days": service.set_decision_ttl(session, actor, body.days)}
