"""API-маршруты учёта материала по заказу и журнала движений (план 51)."""

from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi.responses import Response
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import MaterialLineInput, MaterialLinePatch, MaterialMovementInput
from bulat.api.serialize import entity, fixed
from bulat.autonomy.registry import OFFICE
from bulat.domain import MovementKind
from bulat.journal import Actor
from bulat.services import material_ledger as service

router = APIRouter()
S = Depends(get_session, scope="function")
HUMAN_READ = Depends(reader(False, roles=OFFICE))


def _ledger_line_payload(line, totals: service.LineTotals, movements) -> dict:
    return {
        **entity(line),
        "issued": fixed(totals.issued, 3),
        "used": fixed(totals.used, 3),
        "returned": fixed(totals.returned, 3),
        "on_hand": fixed(totals.on_hand, 3),
        "missing": fixed(totals.missing, 3),
        "movements": [entity(movement) for movement in movements],
    }


@router.get("/orders/{order_id}/material-lines", dependencies=[HUMAN_READ])
def get_material_lines(order_id: UUID, session: Session = S):
    return [entity(line) for line in service.list_lines(session, order_id)]


@router.post("/orders/{order_id}/material-lines", status_code=201)
def post_material_line(
    order_id: UUID,
    body: MaterialLineInput,
    actor: Actor = Depends(human_action("material_line.add")),
    session: Session = S,
):
    line = service.add_line(
        session,
        actor,
        order_id,
        material_name=body.material_name,
        unit=body.unit,
        need=body.need,
        source=body.source,
        note=body.note,
    )
    return entity(line)


@router.patch("/material-lines/{line_id}")
def patch_material_line(
    line_id: UUID,
    body: MaterialLinePatch,
    actor: Actor = Depends(human_action("material_line.update")),
    session: Session = S,
):
    changes = {field: getattr(body, field) for field in body.model_fields_set}
    return entity(service.update_line(session, actor, line_id, changes))


@router.delete("/material-lines/{line_id}", status_code=204)
def delete_material_line(
    line_id: UUID,
    actor: Actor = Depends(human_action("material_line.remove")),
    session: Session = S,
):
    service.remove_line(session, actor, line_id)
    return Response(status_code=204)


@router.post("/material-lines/{line_id}/issue", status_code=201)
def post_issue_material(
    line_id: UUID,
    body: MaterialMovementInput,
    actor: Actor = Depends(human_action("material.issue")),
    session: Session = S,
):
    return entity(
        service.record_movement(
            session, actor, line_id, kind=MovementKind.ISSUE, qty=body.qty, moved_on=body.moved_on, note=body.note,
        )
    )


@router.post("/material-lines/{line_id}/use", status_code=201)
def post_use_material(
    line_id: UUID,
    body: MaterialMovementInput,
    actor: Actor = Depends(human_action("material.use")),
    session: Session = S,
):
    return entity(
        service.record_movement(
            session, actor, line_id, kind=MovementKind.USE, qty=body.qty, moved_on=body.moved_on, note=body.note,
        )
    )


@router.post("/material-lines/{line_id}/return", status_code=201)
def post_return_material(
    line_id: UUID,
    body: MaterialMovementInput,
    actor: Actor = Depends(human_action("material.return")),
    session: Session = S,
):
    return entity(
        service.record_movement(
            session, actor, line_id, kind=MovementKind.RETURN, qty=body.qty, moved_on=body.moved_on, note=body.note,
        )
    )


@router.get("/orders/{order_id}/material", dependencies=[HUMAN_READ])
def get_order_material(order_id: UUID, session: Session = S):
    rows = service.order_material(session, order_id)
    return {
        "order_id": str(order_id),
        "lines": [_ledger_line_payload(line, totals, movements) for line, totals, movements in rows],
    }
