from typing import Literal
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import OfferAcceptInput, OfferCreateInput, OfferDeclineInput, OfferSendInput, OfferUpdateInput
from bulat.api.serialize import offer_payload
from bulat.autonomy.executors import execute
from bulat.autonomy.registry import OFFICE
from bulat.errors import OfferDocumentUnsupported
from bulat.journal import Actor
from bulat.offers.documents import client_pdf, document_name, internal_pdf, internal_xlsx
from bulat.services import offers as service


router = APIRouter()
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))


@router.post("/inquiries/{inquiry_id}/offers", status_code=201)
def post_offer(
    inquiry_id: UUID,
    body: OfferCreateInput,
    actor: Actor = Depends(human_action("offer.create")),
    session: Session = S,
):
    return execute(session, actor, "offer.create", {"inquiry_id": inquiry_id, **body.model_dump()})


@router.get("/inquiries/{inquiry_id}/offers", dependencies=[HUMAN_READ])
def get_inquiry_offers(inquiry_id: UUID, session: Session = S):
    return [offer_payload(session, offer) for offer in service.list_offers(session, inquiry_id)]


@router.get("/offers/{offer_id}", dependencies=[HUMAN_READ])
def get_offer(offer_id: UUID, session: Session = S):
    return offer_payload(session, service.get_offer(session, offer_id))


@router.put("/offers/{offer_id}")
def put_offer(
    offer_id: UUID,
    body: OfferUpdateInput,
    actor: Actor = Depends(human_action("offer.update")),
    session: Session = S,
):
    return execute(session, actor, "offer.update", {"offer_id": offer_id, **body.model_dump(exclude_unset=True)})


@router.post("/offers/{offer_id}/issue")
def post_issue(
    offer_id: UUID,
    actor: Actor = Depends(human_action("offer.issue")),
    session: Session = S,
):
    return offer_payload(session, service.issue_offer(session, actor, offer_id))


@router.post("/offers/{offer_id}/send")
def post_send(
    offer_id: UUID,
    body: OfferSendInput,
    actor: Actor = Depends(human_action("offer.send")),
    session: Session = S,
):
    return offer_payload(session, service.send_offer(session, actor, offer_id, note=body.note))


@router.post("/offers/{offer_id}/accept", status_code=201)
def post_accept(
    offer_id: UUID,
    body: OfferAcceptInput,
    response: Response,
    actor: Actor = Depends(human_action("offer.accept")),
    session: Session = S,
):
    offer, order, created = service.accept_offer_once(session, actor, offer_id, number=body.number)
    if not created:
        response.status_code = 200
    return {"offer": offer_payload(session, offer), "order_id": str(order.id)}


@router.post("/offers/{offer_id}/decline")
def post_decline(
    offer_id: UUID,
    body: OfferDeclineInput,
    actor: Actor = Depends(human_action("offer.decline")),
    session: Session = S,
):
    return offer_payload(session, service.decline_offer(session, actor, offer_id, reason=body.reason))


@router.get("/offers/{offer_id}/document", dependencies=[HUMAN_READ])
def get_offer_document(
    offer_id: UUID,
    kind: Literal["client", "internal"],
    format: Literal["pdf", "xlsx"],
    session: Session = S,
):
    if kind == "client" and format != "pdf":
        raise OfferDocumentUnsupported()
    data = service.document_data(session, offer_id)
    if kind == "client":
        content = client_pdf(data)
        media_type = "application/pdf"
    elif format == "pdf":
        content = internal_pdf(data)
        media_type = "application/pdf"
    else:
        content = internal_xlsx(data)
        media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
    filename = quote(document_name(data.offer.number, data.offer.version, kind, format), safe="")
    return Response(
        content,
        media_type=media_type,
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{filename}"},
    )
