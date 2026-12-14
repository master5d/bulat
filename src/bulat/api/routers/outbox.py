from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, reader
from bulat.autonomy.registry import OFFICE
from bulat.api.serialize import outbox_payload
from bulat.services import outbox as outbox_service

router = APIRouter()
S = Depends(get_session, scope="function")


# Очередь исходящих читают только люди (D7): агент получает отказ humans_only.
@router.get("/outbox", dependencies=[Depends(reader(False, roles=OFFICE))])
def get_outbox(session: Session = S):
    return [outbox_payload(row) for row in outbox_service.list_outbox(session)]
