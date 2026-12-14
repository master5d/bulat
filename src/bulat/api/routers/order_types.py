from uuid import UUID

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.api.schemas import OrderTypeInput, OrderTypePatch
from bulat.api.serialize import entity
from bulat.autonomy.registry import OFFICE
from bulat.journal import Actor
from bulat.services import order_types as service

def entity_public(row):
    return entity(row, exclude=("normalized_name",))


router = APIRouter()
S = Depends(get_session, scope="function")


@router.get("/order-types", dependencies=[Depends(reader(True, roles=OFFICE))])
def get_order_types(include_archived: bool = False, session: Session = S):
    return [entity_public(row) for row in service.list_order_types(session, include_archived=include_archived)]


@router.post("/order-types", status_code=201)
def add_order_type(body: OrderTypeInput, actor: Actor = Depends(human_action("order_type.add")), session: Session = S):
    return entity_public(service.add_order_type(session, actor, name=body.name))


@router.patch("/order-types/{type_id}", dependencies=[Depends(human_action("order_type.archive"))])
def patch_order_type(type_id: UUID, body: OrderTypePatch,
                     actor: Actor = Depends(human_action("order_type.rename")), session: Session = S):
    changes = body.model_dump(exclude_unset=True, exclude={"archived"})
    if changes:
        row = service.update_order_type(session, actor, type_id, **changes)
    if body.archived is not None:
        row = service.set_order_type_archived(session, actor, type_id, archived=body.archived)
    return entity_public(row)
