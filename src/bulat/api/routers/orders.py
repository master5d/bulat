from uuid import UUID

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.serialize import cost_line_payload, entity, money, order_detail_payload, order_payload
from bulat.api.deps import get_session, human_action, reader
from bulat.autonomy.registry import OFFICE
from bulat.api.schemas import CompletedInput, CostInput, CostLineInput, OrderInput, OrderMetaInput, OrderSectionInput, OrderStatusInput, PaymentStageInput
from bulat.autonomy.executors import execute
from bulat.db.models import Order, OrderCostLine, OrderSection, PaymentStage, Section
from bulat.domain import CostLine
from bulat.journal import Actor
from bulat.services import feed as feed_service
from bulat.services import invoices as invoices_service
from bulat.services import orders as service
from bulat.errors import EmptyEstimate, FileTooLarge, NotFound
from bulat.imports.estimate_table import estimate_template_xlsx, parse_estimate_table

router = APIRouter()
# Открытый маршрут без токена: шаблон сметы не содержит данных цеха (D1).
templates_router = APIRouter()
S = Depends(get_session, scope="function")
AGENT_READ = Depends(reader(True, roles=OFFICE))
HUMAN_READ = Depends(reader(False, roles=OFFICE))
MAX_ESTIMATE_BYTES = 5 * 1024 * 1024


def _detail(session, order_id):
    row = session.execute(service.orders_with_names().where(Order.id == order_id)).one_or_none()
    if row is None:
        raise NotFound()
    order, responsible, kind = row
    return order_detail_payload(order, service.order_inquiry(session, order_id), responsible, kind)


@router.post("/orders", status_code=201)
def post_order(body: OrderInput, actor: Actor = Depends(human_action("order.create")), session: Session = S):
    return execute(session, actor, "order.create", body.model_dump())


@router.get("/orders", dependencies=[AGENT_READ])
def get_orders(session: Session = S):
    return [order_payload(*row) for row in session.execute(service.orders_with_names().order_by(Order.number))]


@router.get("/orders/{order_id}", dependencies=[AGENT_READ])
def get_order(order_id: UUID, session: Session = S):
    return _detail(session, order_id)


@router.patch("/orders/{order_id}/meta")
def patch_meta(order_id: UUID, body: OrderMetaInput, actor: Actor = Depends(human_action("order.meta")),
               session: Session = S):
    service.set_order_meta(session, actor, order_id, **body.model_dump(exclude_unset=True))
    return _detail(session, order_id)


@router.post("/orders/{order_id}/status")
def post_status(order_id: UUID, body: OrderStatusInput, actor: Actor = Depends(human_action("order.status")), session: Session = S):
    service.set_order_status(session, actor, order_id, body.status)
    return order_payload(*session.execute(service.orders_with_names().where(Order.id == order_id)).one())


@router.put("/orders/{order_id}/sections")
def put_sections(order_id: UUID, body: list[OrderSectionInput], actor: Actor = Depends(human_action("order.sections.replace")), session: Session = S):
    rows = service.replace_order_sections(session, actor, order_id, [service.OrderSectionInput(**v.model_dump()) for v in body])
    return [entity(v) for v in rows]


@router.get("/orders/{order_id}/sections", dependencies=[HUMAN_READ])
def get_order_sections(order_id: UUID, session: Session = S):
    if session.get(Order, order_id) is None:
        raise NotFound()
    # Форма — тело PUT плюс completed_at (только чтение): правка отправляет прочитанное назад без него.
    fields = ("section_id", "position", "norm_hours", "planned_rate", "planned_quantity", "unit", "planned_start",
              "planned_end", "completed_at")
    rows = session.scalars(select(OrderSection).where(OrderSection.order_id == order_id).order_by(OrderSection.position, OrderSection.id)).all()
    return [{key: row[key] for key in fields} for row in map(entity, rows)]


@router.get("/orders/{order_id}/cost-lines", dependencies=[HUMAN_READ])
def get_cost_lines(order_id: UUID, session: Session = S):
    if session.get(Order, order_id) is None:
        raise NotFound()
    rows = session.scalars(select(OrderCostLine).where(OrderCostLine.order_id == order_id).order_by(
        OrderCostLine.kind, OrderCostLine.amount, OrderCostLine.id)).all()
    return [cost_line_payload(row) for row in rows]


@router.get("/orders/{order_id}/feed", dependencies=[HUMAN_READ])
def get_feed(order_id: UUID, limit: int = Query(50, ge=1, le=200), session: Session = S):
    return feed_service.order_feed(session, order_id, limit=limit)


@router.put("/orders/{order_id}/cost-lines")
def put_cost_lines(order_id: UUID, body: list[CostLineInput], actor: Actor = Depends(human_action("order.cost_lines.replace")), session: Session = S):
    rows = service.replace_cost_lines(session, actor, order_id, [CostLine(**v.model_dump()) for v in body])
    return [entity(v) for v in rows]


@router.put("/orders/{order_id}/payment-stages")
def put_stages(order_id: UUID, body: list[PaymentStageInput], actor: Actor = Depends(human_action("order.payment_stages.replace")), session: Session = S):
    return execute(session, actor, "order.payment_stages.replace", {"order_id": order_id, "stages": [v.model_dump() for v in body]})


@router.get("/orders/{order_id}/payment-stages", dependencies=[AGENT_READ])
def get_stages(order_id: UUID, session: Session = S):
    order = session.get(Order, order_id)
    if order is None:
        raise NotFound()
    amounts = invoices_service.stage_amounts(session, order)
    stages = session.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id).order_by(PaymentStage.position, PaymentStage.id)).all()
    result = []
    for stage in stages:
        row = entity(stage)
        result.append({key: row[key] for key in ("id", "position", "name", "share", "due_date")} | {"amount": money(amounts[stage.id])})
    return result


@router.post("/orders/{order_id}/sections/{section_id}/complete")
def complete(order_id: UUID, section_id: UUID, body: CompletedInput, actor: Actor = Depends(human_action("order.section.complete")), session: Session = S):
    return entity(service.complete_order_section(session, actor, order_id, section_id, completed_at=body.completed_at))


@router.post("/orders/{order_id}/costs", status_code=201)
def post_cost(order_id: UUID, body: CostInput, actor: Actor = Depends(human_action("order.cost.add")), session: Session = S):
    return entity(service.add_order_cost(session, actor, order_id, **body.model_dump()))


@router.post("/orders/{order_id}/estimate-import")
def import_estimate(order_id: UUID, file: UploadFile = File(...), actor: Actor = Depends(human_action("order.sections.replace")), session: Session = S):
    if session.get(Order, order_id) is None:
        raise NotFound()
    # Читаем на байт больше предела: так большой файл отклоняется до разбора, не загружаясь в память целиком.
    data = file.file.read(MAX_ESTIMATE_BYTES + 1)
    if len(data) > MAX_ESTIMATE_BYTES:
        raise FileTooLarge(detail={"max_bytes": MAX_ESTIMATE_BYTES})
    sections = session.scalars(select(Section)).all()
    sections_by_name = {_section.name.strip().casefold(): _section.id for _section in sections}
    imported = parse_estimate_table(data, file.filename or "", sections_by_name)
    if not imported.plans and not imported.cost_lines:
        raise EmptyEstimate()
    service.replace_order_sections(session, actor, order_id, imported.plans)
    service.replace_cost_lines(session, actor, order_id, imported.cost_lines)
    return {"sections": len(imported.plans), "cost_lines": len(imported.cost_lines)}


@templates_router.get("/templates/estimate.xlsx")
def get_estimate_template():
    return Response(
        estimate_template_xlsx(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": 'attachment; filename="estimate.xlsx"'},
    )
