from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action
from bulat.api.schemas import InquiryCloseInput, InquiryConfirmInput, InquiryOrderInput, InquiryReturnInput
from bulat.api.serialize import inquiry_payload, order_payload
from bulat.autonomy.executors import execute
from bulat.journal import Actor
from bulat.services import inquiry_review as service


router = APIRouter(prefix="/inquiries/{inquiry_id}")
S = Depends(get_session, scope="function")


@router.post("/submit")
def post_submit(
    inquiry_id: UUID, actor: Actor = Depends(human_action("inquiry.submit")), session: Session = S,
):
    return execute(session, actor, "inquiry.submit", {"inquiry_id": inquiry_id})


@router.post("/confirm")
def post_confirm(
    inquiry_id: UUID, body: InquiryConfirmInput,
    actor: Actor = Depends(human_action("inquiry.confirm")), session: Session = S,
):
    return inquiry_payload(service.confirm_inquiry(session, actor, inquiry_id, fingerprint=body.fingerprint))


@router.post("/return")
def post_return(
    inquiry_id: UUID, body: InquiryReturnInput,
    actor: Actor = Depends(human_action("inquiry.return")), session: Session = S,
):
    return inquiry_payload(service.return_inquiry(session, actor, inquiry_id, note=body.note))


@router.post("/reopen")
def post_reopen(
    inquiry_id: UUID, actor: Actor = Depends(human_action("inquiry.reopen")), session: Session = S,
):
    return inquiry_payload(service.reopen_inquiry(session, actor, inquiry_id))


@router.post("/order", status_code=201)
def post_order(
    inquiry_id: UUID, body: InquiryOrderInput,
    actor: Actor = Depends(human_action("inquiry.create_order")), session: Session = S,
):
    return order_payload(service.create_order_from_inquiry(session, actor, inquiry_id, **body.model_dump()))


@router.post("/close")
def post_close(
    inquiry_id: UUID, body: InquiryCloseInput,
    actor: Actor = Depends(human_action("inquiry.close")), session: Session = S,
):
    return inquiry_payload(service.close_inquiry(session, actor, inquiry_id, **body.model_dump()))
