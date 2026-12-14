from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.routers.materials import MAX_PARTS_BYTES
from bulat.api.schemas import InquiryMetalInput
from bulat.api.serialize import part_payload
from bulat.autonomy.executors import execute
from bulat.autonomy.registry import OFFICE
from bulat.errors import FileTooLarge
from bulat.journal import Actor
from bulat.services import inquiry_metal as service


router = APIRouter(prefix="/inquiries/{inquiry_id}")
S = Depends(get_session, scope="function")
OFFICE_READ = Depends(reader(True, roles=OFFICE))
HUMAN_READ = Depends(reader(False, roles=OFFICE))


@router.post("/parts-import")
def import_parts(
    inquiry_id: UUID,
    file: UploadFile = File(...),
    actor: Actor = Depends(human_action("inquiry.parts.replace")),
    session: Session = S,
):
    service.require_inquiry(session, inquiry_id, editable=True, for_update=True)
    data = file.file.read(MAX_PARTS_BYTES + 1)
    if len(data) > MAX_PARTS_BYTES:
        raise FileTooLarge(detail={"max_bytes": MAX_PARTS_BYTES})
    parts = service.parse_inquiry_parts(data, file.filename or "")
    return {"parts": service.replace_inquiry_parts(session, actor, inquiry_id, parts)}


@router.get("/parts", dependencies=[OFFICE_READ])
def get_parts(inquiry_id: UUID, session: Session = S):
    return [part_payload(part) for part in service.inquiry_parts(session, inquiry_id)]


@router.put("/metal", responses={409: {"description": "Заявка закрыта, подтверждена или изменилась"}})
def put_metal(
    inquiry_id: UUID,
    body: InquiryMetalInput,
    actor: Actor = Depends(human_action("inquiry.metal.set")),
    session: Session = S,
):
    return execute(session, actor, "inquiry.metal.set", {"inquiry_id": inquiry_id, **body.model_dump()})


@router.post("/cutting-plan")
def post_cutting_plan(
    inquiry_id: UUID, actor: Actor = Depends(human_action("inquiry.metal.compute")), session: Session = S,
):
    return execute(session, actor, "inquiry.metal.compute", {"inquiry_id": inquiry_id})


@router.get("/metal", dependencies=[OFFICE_READ])
def get_metal(inquiry_id: UUID, session: Session = S):
    return service.inquiry_metal_state(session, inquiry_id)


@router.get("/metal-need.xlsx", dependencies=[HUMAN_READ])
def get_metal_need(inquiry_id: UUID, session: Session = S):
    return Response(
        service.metal_need_xlsx(session, inquiry_id),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="metal-need.xlsx"'},
    )
