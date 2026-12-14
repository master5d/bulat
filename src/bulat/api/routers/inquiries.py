from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import InquiryCreateInput, InquiryUpdate
from bulat.api.serialize import inquiry_payload
from bulat.autonomy.registry import OFFICE
from bulat.journal import Actor
from bulat.services import inquiries as service


router = APIRouter()
S = Depends(get_session, scope="function")
OFFICE_READ = Depends(reader(True, roles=OFFICE))


@router.post("/inquiries", status_code=201)
def post_inquiry(
    body: InquiryCreateInput,
    actor: Actor = Depends(human_action("inquiry.create")),
    session: Session = S,
):
    return inquiry_payload(service.create_inquiry(session, actor, **body.model_dump()))


@router.get("/inquiries", dependencies=[OFFICE_READ])
def get_inquiries(session: Session = S):
    return service.list_inquiries(session)


@router.get("/inquiries/{inquiry_id}", dependencies=[OFFICE_READ])
def get_inquiry(inquiry_id: UUID, session: Session = S):
    return service.inquiry_state(session, inquiry_id, include_marks=True)


@router.put("/inquiries/{inquiry_id}", responses={409: {"description": "Заявка закрыта, подтверждена или изменилась"}})
def put_inquiry(
    inquiry_id: UUID,
    body: InquiryUpdate,
    actor: Actor = Depends(human_action("inquiry.update")),
    session: Session = S,
):
    return inquiry_payload(service.update_inquiry(session, actor, inquiry_id, body))
