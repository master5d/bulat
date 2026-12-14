from datetime import date, datetime
from uuid import UUID
from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.serialize import entity
from bulat.api.deps import Principal, current_principal, get_session, human_action, now, reader
from bulat.api.schemas import ApproveInput, RejectInput, TimeEntryInput
from bulat.autonomy.registry import FLOOR
from bulat.journal import Actor
from bulat.services import time_entries as service
from bulat.services.users import scope_of

router = APIRouter()
S = Depends(get_session, scope="function")


def _entry(row):
    return entity(row)


@router.get("/time-entries", dependencies=[Depends(reader(False, roles=FLOOR))])
def list_entries(
    section_id: UUID,
    work_date: date,
    principal: Principal = current_principal,
    session: Session = S,
):
    entries = service.list_day_entries(
        session, scope=scope_of(principal.user), section_id=section_id, work_date=work_date
    )
    return [_entry(e) for e in entries]


# human_action уже пропустил только человека с ролью из реестра: principal.user здесь всегда есть.
@router.post("/time-entries", status_code=201)
def post_entry(
    body: TimeEntryInput,
    actor: Actor = Depends(human_action("time_entry.submit")),
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    data = service.TimeEntryInput(**body.model_dump())
    row, created = service.submit_time_entry(session, actor, data, scope=scope_of(principal.user), now=at)
    response = _entry(row)
    if not created:
        from fastapi.responses import JSONResponse
        return JSONResponse(response, status_code=200)
    return response


@router.post("/time-entries/approve")
def approve(
    body: ApproveInput,
    actor: Actor = Depends(human_action("time_entry.approve")),
    principal: Principal = current_principal,
    session: Session = S,
):
    result = service.approve_day(session, actor, scope=scope_of(principal.user), **body.model_dump())
    return {"approved": result.approved, "skipped_own": result.skipped_own}


@router.post("/time-entries/{entry_id}/reject")
def reject(
    entry_id: UUID,
    body: RejectInput,
    actor: Actor = Depends(human_action("time_entry.reject")),
    principal: Principal = current_principal,
    session: Session = S,
):
    return _entry(service.reject_entry(session, actor, scope=scope_of(principal.user), entry_id=entry_id, **body.model_dump()))
