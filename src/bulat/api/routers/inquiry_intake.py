from os import getenv
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Request, UploadFile
from fastapi.responses import Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import (
    InquiryIntakeAccept, InquiryIntakeAcceptResult, InquiryIntakeCancel, InquiryIntakeEdits, InquiryIntakeEditView,
    InquiryIntakeView, ProjectUploadResult,
)
from bulat.autonomy.registry import OFFICE
from bulat.errors import FileTooLarge
from bulat.journal import Actor
from bulat.services import inquiry_intake as service
from bulat.services.inquiry_intake import MAX_PROJECT_BYTES, MAX_STEP_BYTES


router = APIRouter(prefix="/inquiries/{inquiry_id}")
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))
# Очередь работы и картинка скана читают офис и агент: из них шаг диспетчера берёт задания для модели.
AGENT_READ = Depends(reader(True, roles=OFFICE))
# Очередь не лежит под /inquiries/{inquiry_id}: она общая для всех заявок.
work_router = APIRouter()
MULTIPART_OVERHEAD_BYTES = 64 * 1024


class ProjectUploadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def check_length(request: Request) -> Response:
            max_bytes = int(getenv("BULAT_PROJECT_MAX_BYTES", str(MAX_PROJECT_BYTES)))
            if max_bytes <= 0:
                raise RuntimeError("BULAT_PROJECT_MAX_BYTES must be positive")
            step_max_bytes = int(getenv("BULAT_STEP_MAX_BYTES", str(MAX_STEP_BYTES)))
            if step_max_bytes <= 0:
                raise RuntimeError("BULAT_STEP_MAX_BYTES must be positive")
            ceiling = max(max_bytes, step_max_bytes)

            lengths = request.headers.getlist("content-length")
            try:
                length = int(lengths[0]) if len(lengths) == 1 and lengths[0].isdecimal() else None
            except ValueError:
                length = None
            if length is None or length > ceiling + MULTIPART_OVERHEAD_BYTES:
                raise FileTooLarge(detail={"max_bytes": ceiling})
            request.state.project_max_bytes = max_bytes
            request.state.step_max_bytes = step_max_bytes
            return await handle(request)

        return check_length


upload_router = APIRouter(route_class=ProjectUploadRoute)


@upload_router.post("/project-files", status_code=201, response_model=ProjectUploadResult)
def post_project_file(
    inquiry_id: UUID,
    request: Request,
    file: UploadFile = File(...),
    replace: bool = Form(False),
    revision: int | None = Form(None),
    actor: Actor = Depends(human_action("inquiry.intake.upload")),
    session: Session = S,
):
    return service.upload_project(
        session, actor, inquiry_id, file.file, file.filename or "",
        max_bytes=request.state.project_max_bytes,
        step_max_bytes=request.state.step_max_bytes,
        replace=replace, revision=revision,
    )


router.include_router(upload_router)


@router.get("/project-files/{file_id}", dependencies=[HUMAN_READ])
def get_project_file(inquiry_id: UUID, file_id: UUID, session: Session = S):
    file = service.project_file(session, inquiry_id, file_id)
    name = quote(file.name, safe="")
    media_type = "application/octet-stream" if file.name.lower().endswith((".stp", ".step")) else "application/pdf"
    return Response(
        file.content,
        media_type=media_type,
        headers={"Content-Disposition": f"inline; filename*=UTF-8''{name}"},
    )


@router.delete("/project-files/{file_id}", status_code=204)
def delete_project_file(
    inquiry_id: UUID, file_id: UUID,
    actor: Actor = Depends(human_action("inquiry.intake.file_delete")), session: Session = S,
) -> None:
    service.delete_project_file(session, actor, inquiry_id, file_id)


@router.get("/intake", dependencies=[HUMAN_READ], response_model=InquiryIntakeView)
def get_intake(inquiry_id: UUID, session: Session = S):
    return service.intake_state(session, inquiry_id)


@router.get("/intake/pages/{page}/image", dependencies=[AGENT_READ])
def get_intake_page_image(inquiry_id: UUID, page: int, session: Session = S):
    return service.page_image(session, inquiry_id, page)


@work_router.get("/intake-work", dependencies=[AGENT_READ])
def get_intake_work(session: Session = S):
    return service.intake_work(session)


@router.post("/intake/edits", response_model=InquiryIntakeEditView)
def edit_intake(
    inquiry_id: UUID, body: InquiryIntakeEdits,
    actor: Actor = Depends(human_action("inquiry.intake.edit")), session: Session = S,
):
    return service.edit_intake(session, actor, inquiry_id, body.revision, body.ops)


@router.post("/intake/accept", response_model=InquiryIntakeAcceptResult)
def accept_intake(
    inquiry_id: UUID, body: InquiryIntakeAccept,
    actor: Actor = Depends(human_action("inquiry.intake.accept")), session: Session = S,
):
    return service.accept_intake(session, actor, inquiry_id, body.revision, body.inquiry_revision)


@router.post("/intake/cancel", response_model=InquiryIntakeView)
def cancel_intake(
    inquiry_id: UUID, body: InquiryIntakeCancel,
    actor: Actor = Depends(human_action("inquiry.intake.cancel")), session: Session = S,
):
    return service.cancel_intake(session, actor, inquiry_id, body.revision)
