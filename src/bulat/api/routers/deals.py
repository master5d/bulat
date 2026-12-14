from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, reader
from bulat.autonomy.registry import OFFICE
from bulat.services.deals import list_deals

router = APIRouter()
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))

StageParam = Literal["new", "calc", "approval", "prep", "work", "done", "closed", "declined"]


@router.get("/deals", dependencies=[HUMAN_READ])
def get_deals(
    stage: StageParam | None = None,
    type_id: UUID | None = Query(None, alias="type"),
    responsible_id: UUID | None = Query(None, alias="responsible"),
    q: str | None = None,
    session: Session = S,
):
    return list_deals(session, stage=stage, type_id=type_id, responsible_id=responsible_id, q=q)
