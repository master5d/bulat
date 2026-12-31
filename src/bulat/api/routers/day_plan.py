from datetime import date as Date

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, get_session, reader
from bulat.api.plan_priority import add_plan_hours
from bulat.autonomy.registry import OFFICE
from bulat.services import day_plan as service


router = APIRouter()
S = Depends(get_session, scope="function")
AGENT_READ = Depends(reader(True, roles=OFFICE))


@router.get("/day-plan/input")
def get_day_plan_input(date: Date | None = None, principal: Principal = AGENT_READ, session: Session = S) -> dict:
    target = date or service.next_working_date(session, service.shop_today(session))
    data = service.build_input(session, target)
    add_plan_hours(session, target, data["sections"])
    data["fingerprint"] = service.fingerprint(data)
    data["pending_fingerprint"] = service.pending_fingerprint(session, target)
    return data
