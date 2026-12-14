from datetime import datetime, timezone
from urllib.parse import quote
from uuid import UUID

from fastapi import APIRouter, Depends, File, Form, Query, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from bulat.api.deps import DEVICES, Principal, current_principal, device_action, get_session, human_action, reader
from bulat.api.schemas import FeedbackInput, FeedbackStatusInput
from bulat.api.serialize import entity, json_value
from bulat.autonomy.registry import OWNER
from bulat.db.models import Feedback, FeedbackFile
from bulat.domain import FeedbackStatus, TokenKind
from bulat.errors import FileTooLarge, InvalidLabCursor
from bulat.journal import Actor
from bulat.services import feedback as service

router = APIRouter()
S = Depends(get_session, scope="function")


def submit(session: Session, principal: Principal, body: FeedbackInput, *, role: str | None):
    # Общий путь людей и устройств: автор — из принципала, повтор id — та же запись с кодом 200.
    actor = principal.actor()
    row, created = service.create_feedback(
        session, actor, id=body.id, kind=body.kind, text=body.text, screen=body.screen, app=body.app,
        author_kind=actor.kind, author=actor.name, role=role, version=service.build_version(),
    )
    payload = author_payload(row)
    return payload if created else JSONResponse(payload, status_code=200)


# Заметка владельца и отметка выгрузки в лабораторию — служебные; автору отзыва их не отдаём.
AUTHOR_HIDDEN = ("status_note", "lab_pulled_at")


def author_payload(row: Feedback) -> dict:
    return entity(row, exclude=AUTHOR_HIDDEN)


def feedback_payload(row: Feedback, files: list[FeedbackFile]) -> dict:
    # Владельцу — список вложений без sha256 и байтов: содержимое берётся отдельным GET.
    return {**entity(row), "files": [{"id": str(file.id), "name": file.name, "mime": file.mime, "size": file.size}
                                     for file in files]}


def file_payload(file: FeedbackFile) -> dict:
    return {field: json_value(getattr(file, field))
            for field in ("id", "feedback_id", "name", "mime", "size", "sha256", "uploaded_at")}


@router.post("/feedback", status_code=201)
def create_feedback(body: FeedbackInput, _: Actor = Depends(human_action("feedback.create")),
                    principal: Principal = current_principal, session: Session = S):
    return submit(session, principal, body, role=principal.user.role.value)


@router.get("/feedback", dependencies=[Depends(reader(False, roles=OWNER))])
def get_feedback(status: FeedbackStatus | None = None, limit: int = Query(200, ge=1, le=500),
                 session: Session = S):
    rows = service.list_feedback(session, status=status, limit=limit)
    files = service.files_of(session, [row.id for row in rows])
    return [feedback_payload(row, files.get(row.id, [])) for row in rows]


@router.put("/feedback/{feedback_id}/status")
def put_feedback_status(feedback_id: UUID, body: FeedbackStatusInput,
                        actor: Actor = Depends(human_action("feedback.status")), session: Session = S):
    row = service.set_feedback_status(session, actor, feedback_id, status=body.status, note=body.note)
    return feedback_payload(row, service.files_of(session, [row.id]).get(row.id, []))


# Вложения (план 44): тело больше суммы лимита и запаса на multipart отклоняется по content-length до чтения.
MULTIPART_OVERHEAD_BYTES = 64 * 1024


class FeedbackUploadRoute(APIRoute):
    def get_route_handler(self):
        handle = super().get_route_handler()

        async def check_length(request: Request) -> Response:
            lengths = request.headers.getlist("content-length")
            length = int(lengths[0]) if len(lengths) == 1 and lengths[0].isdecimal() else None
            if length is None or length > service.MAX_FEEDBACK_BYTES + MULTIPART_OVERHEAD_BYTES:
                raise FileTooLarge(detail={"max_bytes": service.MAX_FEEDBACK_BYTES})
            return await handle(request)

        return check_length


upload_router = APIRouter(route_class=FeedbackUploadRoute)


def attach(session: Session, principal: Principal, feedback_id: UUID, file_id: UUID, file: UploadFile):
    # Общий путь людей и устройств: автор — из принципала, повтор id файла — та же запись с кодом 200.
    content = file.file.read(service.MAX_FEEDBACK_BYTES + 1)
    if len(content) > service.MAX_FEEDBACK_BYTES:
        raise FileTooLarge(detail={"max_bytes": service.MAX_FEEDBACK_BYTES})
    actor = principal.actor()
    row, created = service.attach_file(session, actor, feedback_id, id=file_id, name=file.filename or "",
                                       content=content, author_kind=actor.kind, author=actor.name)
    payload = file_payload(row)
    return payload if created else JSONResponse(payload, status_code=200)


@upload_router.post("/feedback/{feedback_id}/files", status_code=201)
def post_feedback_file(feedback_id: UUID, id: UUID = Form(...), file: UploadFile = File(...),
                       _: Actor = Depends(human_action("feedback.file_add")),
                       principal: Principal = current_principal, session: Session = S):
    return attach(session, principal, feedback_id, id, file)


@upload_router.post("/worker/feedback/{feedback_id}/files", status_code=201)
def post_worker_feedback_file(feedback_id: UUID, id: UUID = Form(...), file: UploadFile = File(...),
                              principal: Principal = Depends(device_action("feedback.file_submit", DEVICES)),
                              session: Session = S):
    return attach(session, principal, feedback_id, id, file)


router.include_router(upload_router)


@router.get("/feedback/{feedback_id}/files/{file_id}", dependencies=[Depends(reader(False, roles=OWNER))])
def get_feedback_file(feedback_id: UUID, file_id: UUID, session: Session = S):
    file = service.feedback_file(session, feedback_id, file_id)
    # nosniff ставит общий слой заголовков безопасности; тип — сохранённый по сигнатуре, не из имени.
    return Response(file.content, media_type=file.mime, headers={
        "Content-Disposition": f"inline; filename*=UTF-8''{quote(file.name, safe='')}",
        "Cache-Control": "no-store",
    })


# Забор лабораторией подключается без общего get_principal роутеров: тот отказывает токену lab на всех путях.
lab_router = APIRouter()

# Что уходит в лабораторию: без автора (логин и имя человека), статуса, заметки владельца и отметки выгрузки.
LAB_FIELDS = ("id", "created_at", "kind", "text", "screen", "app", "author_kind", "role", "version")


def lab_payload(row: Feedback, files: list[FeedbackFile]) -> dict:
    # Вложения — с sha256 для сверки сборщиком; содержимое — отдельным GET тем же токеном.
    return {**{field: json_value(getattr(row, field)) for field in LAB_FIELDS},
            "files": [{"id": str(file.id), "name": file.name, "mime": file.mime, "size": file.size,
                       "sha256": file.sha256} for file in files]}


LAB_READER = reader(False, roles=frozenset(), devices=frozenset({TokenKind.LAB}))


def lab_cursor(pulled_at: datetime, feedback_id: UUID) -> str:
    # UTC с «Z»: «+» в query без кодирования читается как пробел.
    stamp = pulled_at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z")
    return f"{stamp}|{feedback_id}"


def parse_lab_cursor(raw: str) -> tuple[datetime, UUID]:
    # Принимаем и «Z», и «+00:00»; время без зоны — отказ.
    at, sep, last_id = raw.rpartition("|")
    try:
        if not sep:
            raise ValueError(raw)
        parsed = datetime.fromisoformat(at)
        if parsed.tzinfo is None:
            raise ValueError(raw)
        return parsed, UUID(last_id)
    except ValueError:
        raise InvalidLabCursor() from None


@lab_router.get("/lab/feedback")
def get_lab_feedback(principal: Principal = Depends(LAB_READER),
                     after: str | None = None, limit: int = Query(500, ge=1, le=500), session: Session = S):
    cursor = parse_lab_cursor(after) if after is not None else None
    rows = service.pull_for_lab(session, principal.actor(), after=cursor, limit=limit)
    # next — ключ (lab_pulled_at, id) последней выданной записи; назад от after не уходит. Пустая страница без
    # after — next пуст.
    last = (rows[-1].lab_pulled_at, rows[-1].id) if rows else None
    if cursor is not None and (last is None or last < cursor):
        last = cursor
    following = lab_cursor(*last) if last is not None else None
    files = service.files_of(session, [row.id for row in rows])
    return {"items": [lab_payload(row, files.get(row.id, [])) for row in rows], "next": following}


@lab_router.get("/lab/feedback/{feedback_id}/files/{file_id}", dependencies=[Depends(LAB_READER)])
def get_lab_feedback_file(feedback_id: UUID, file_id: UUID, session: Session = S):
    # Журнал не пишем: выдачу отзыва со списком файлов журналит забор (feedback.lab_pull).
    file = service.feedback_file(session, feedback_id, file_id)
    return Response(file.content, media_type=file.mime, headers={"Cache-Control": "no-store"})


__all__ = [
    "AUTHOR_HIDDEN", "LAB_FIELDS", "FeedbackUploadRoute", "attach", "author_payload", "feedback_payload", "file_payload",
    "lab_payload", "lab_router", "router", "submit", "upload_router",
]
