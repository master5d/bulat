"""API-маршруты ведомости деталей заказа, плана раскроя и шаблона таблицы."""

from uuid import UUID

from fastapi import APIRouter, Depends, File, UploadFile
from fastapi.responses import Response
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, get_session, human_action, reader
from bulat.api.schemas import CuttingApplyInput
from bulat.api.serialize import part_payload
from bulat.autonomy.registry import OFFICE
from bulat.errors import FileTooLarge
from bulat.imports.parts_table import parse_parts_table
from bulat.journal import Actor
from bulat.services import materials as service

router = APIRouter()
# Открытый маршрут без токена: шаблон ведомости деталей не содержит данных цеха (D1).
templates_router = APIRouter()
S = Depends(get_session, scope="function")
AGENT_READ = Depends(reader(True, roles=OFFICE))
HUMAN_READ = Depends(reader(False, roles=OFFICE))
MAX_PARTS_BYTES = 5 * 1024 * 1024


@router.post("/orders/{order_id}/parts-import")
def import_parts(
    order_id: UUID,
    file: UploadFile = File(...),
    actor: Actor = Depends(human_action("order.parts.replace")),
    session: Session = S,
):
    service.require_open_order(session, order_id)
    # Читаем на байт больше предела: так большой файл отклоняется до разбора, не загружаясь в память целиком.
    data = file.file.read(MAX_PARTS_BYTES + 1)
    if len(data) > MAX_PARTS_BYTES:
        raise FileTooLarge(detail={"max_bytes": MAX_PARTS_BYTES})
    parts = parse_parts_table(data, file.filename or "")
    count = service.replace_order_parts(session, actor, order_id, parts)
    return {"parts": count}


@router.get("/orders/{order_id}/parts", dependencies=[HUMAN_READ])
def get_order_parts(order_id: UUID, session: Session = S):
    return [part_payload(part) for part in service.order_parts(session, order_id)]


@router.post("/orders/{order_id}/cutting-plan")
def post_cutting_plan(
    order_id: UUID,
    actor: Actor = Depends(human_action("order.cutting.compute")),
    session: Session = S,
):
    service.compute_cutting_plan(session, actor, order_id)
    return service.cutting_state(session, order_id)


@router.get("/orders/{order_id}/cutting-plan", dependencies=[AGENT_READ])
def get_cutting_plan(order_id: UUID, session: Session = S):
    return service.cutting_state(session, order_id)


@router.get("/orders/{order_id}/cutting-plan/preview")
def get_cutting_plan_preview(
    order_id: UUID,
    principal: Principal = AGENT_READ,
    session: Session = S,
):
    return service.preview_cutting_plan(session, principal.actor(), order_id)


@router.post("/orders/{order_id}/cutting-plan/apply")
def post_apply_cutting_plan(
    order_id: UUID,
    body: CuttingApplyInput,
    actor: Actor = Depends(human_action("order.cutting.apply")),
    session: Session = S,
):
    return service.apply_cutting_variant(
        session,
        actor,
        order_id,
        variant=body.variant,
        fingerprint=body.fingerprint,
    )


@templates_router.get("/templates/parts.xlsx")
def get_parts_template():
    return Response(
        service.parts_template_xlsx(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="parts.xlsx"'},
    )
