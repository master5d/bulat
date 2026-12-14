from datetime import date, datetime
from datetime import date as Date
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from fastapi.responses import JSONResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.deps import (
    DEVICES,
    Principal,
    current_principal,
    device_action,
    get_session,
    now,
    reader,
)
from bulat.api.routers import feedback as feedback_routes
from bulat.api.schemas import (
    FeedbackInput, PinCheckInput, SignInInput, TaskBlockInput, TaskStartInput, TaskSubmitInput, WorkerTimeEntryInput,
)
from bulat.api.serialize import entity, json_value
from bulat.autonomy.registry import ANY_HUMAN
from bulat.costing import effective
from bulat.db.models import PayRate, Worker, WorkTask
from bulat.domain import EntrySource, TokenKind
from bulat.errors import BulatError, NoEffectiveRate, NotFound, RoleForbidden, SectionForbidden
from bulat.services import time_entries as service_time_entries
from bulat.services import work_tasks, worker_app, worker_auth

public_router = APIRouter()
router = APIRouter()

S = Depends(get_session, scope="function")


@public_router.post("/worker/sign-in", status_code=201)
def sign_in(body: SignInInput, session: Session = S, at: datetime = Depends(now)):
    raw, token, worker = worker_auth.sign_in_badge(session, body.badge, now=at)
    return {
        "token": raw,
        "expires_at": json_value(token.expires_at),
        "worker": {
            "id": json_value(worker.id),
            "full_name": worker.full_name,
            "personnel_no": worker.personnel_no,
            "section_id": json_value(worker.section_id),
        },
    }


@router.post("/worker/tablet/pin")
def tablet_pin(
    body: PinCheckInput,
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    if principal.kind != TokenKind.TABLET:
        raise RoleForbidden()
    check = worker_auth.check_pin(session, principal.token, personnel_no=body.personnel_no, pin=body.pin, now=at)
    if check.locked_until is not None:
        return JSONResponse(
            {"error": "pin_locked", "detail": {"until": json_value(check.locked_until)}},
            status_code=429,
        )
    if check.worker is None:
        return JSONResponse({"error": "pin_rejected"}, status_code=403)

    today = worker_app.shop_today(session, at)
    rates = list(session.scalars(select(PayRate).where(PayRate.worker_id == check.worker.id)).all())
    try:
        rate = effective(rates, today)
        scheme = rate.scheme.value if hasattr(rate.scheme, "value") else str(rate.scheme)
    except NoEffectiveRate:
        scheme = None

    return {
        "worker": {
            "id": json_value(check.worker.id),
            "full_name": check.worker.full_name,
            "personnel_no": check.worker.personnel_no,
            "section_id": json_value(check.worker.section_id),
            "scheme": scheme,
        },
        "summary": worker_app.worker_summary(session, check.worker.id, on=today, include_pay=True),
    }


@router.post("/worker/time-entries", status_code=201)
def submit_worker_time_entry(
    body: WorkerTimeEntryInput,
    principal: Principal = Depends(device_action("time_entry.submit", DEVICES)),
    session: Session = S,
    at: datetime = Depends(now),
):
    if principal.kind == TokenKind.WORKER:
        if body.worker_id is not None and body.worker_id != principal.worker_id:
            raise RoleForbidden()
        worker_id = principal.worker_id
        source = EntrySource.PHONE
    elif principal.kind == TokenKind.TABLET:
        if body.worker_id is None:
            raise BulatError(code="missing_worker")
        worker = session.get(Worker, body.worker_id)
        if worker is None or worker.archived_at is not None:
            raise NotFound()
        if body.section_id != principal.token.section_id:
            raise SectionForbidden()
        worker_id = body.worker_id
        source = EntrySource.TABLET
    else:
        raise RoleForbidden()

    input_data = service_time_entries.TimeEntryInput(
        id=body.id,
        worker_id=worker_id,
        order_id=body.order_id,
        section_id=body.section_id,
        source=source,
        started_at=body.started_at,
        ended_at=body.ended_at,
        work_date=body.work_date,
        quantity=body.quantity,
    )
    row, created = service_time_entries.submit_time_entry(
        session, principal.actor(), input_data, now=at
    )
    response = entity(row)
    if not created:
        return JSONResponse(response, status_code=200)
    return response


@router.post("/worker/feedback", status_code=201)
def submit_worker_feedback(
    body: FeedbackInput,
    principal: Principal = Depends(device_action("feedback.submit", DEVICES)),
    session: Session = S,
):
    # Рабочий и планшет — через офлайн-очередь: клиентский id возвращается тем же, повтор — 200 (план 42).
    return feedback_routes.submit(session, principal, body, role=None)


@router.get("/worker/me", dependencies=[Depends(reader(False, roles=ANY_HUMAN, devices=DEVICES))])
def get_worker_me(
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    return worker_app.worker_me(session, principal, now=at)


@router.get("/worker/orders", dependencies=[Depends(reader(False, roles=ANY_HUMAN, devices=DEVICES))])
def get_worker_orders(
    session: Session = S,
):
    return worker_app.worker_orders(session)


@router.get("/worker/orders/{order_id}", dependencies=[Depends(reader(False, roles=ANY_HUMAN, devices=DEVICES))])
def get_worker_order(
    order_id: UUID,
    session: Session = S,
):
    orders = worker_app.worker_orders(session, order_id=order_id)
    return orders[0]


@router.get("/worker/summary", dependencies=[Depends(reader(False, roles=frozenset(), devices=DEVICES))])
def get_worker_summary(
    on: date | None = None,
    worker_id: UUID | None = None,
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    summary_on = on if on is not None else worker_app.shop_today(session, at)
    if principal.kind == TokenKind.WORKER:
        if worker_id is not None and worker_id != principal.worker_id:
            raise RoleForbidden()
        target_id = principal.worker_id
        include_pay = True
    elif principal.kind == TokenKind.TABLET:
        if worker_id is None:
            raise BulatError(code="missing_worker")
        target_id = worker_id
        include_pay = False
    else:
        raise RoleForbidden()

    return worker_app.worker_summary(session, target_id, on=summary_on, include_pay=include_pay)


@router.get(
    "/worker/tablet/roster",
    dependencies=[Depends(reader(False, roles=frozenset(), devices=frozenset({TokenKind.TABLET})))],
)
def get_tablet_roster(
    principal: Principal = current_principal,
    session: Session = S,
    at: datetime = Depends(now),
):
    return worker_app.tablet_roster(session, principal.token.section_id, now=at)


__all__ = ["public_router", "router"]



def _task_worker(s: Session, principal: Principal, worker_id: UUID | None) -> tuple[UUID, UUID | None, EntrySource]:
    if principal.kind == TokenKind.WORKER:
        if worker_id is not None and worker_id != principal.worker_id:
            raise RoleForbidden()
        return principal.worker_id, None, EntrySource.PHONE
    if principal.kind != TokenKind.TABLET:
        raise RoleForbidden()
    if worker_id is None:
        raise BulatError(code="missing_worker")
    worker = s.get(Worker, worker_id)
    if worker is None or worker.archived_at is not None:
        raise NotFound()
    return worker_id, principal.token.section_id, EntrySource.TABLET


def _task_response(s: Session, result: tuple[WorkTask, bool], response: Response) -> dict:
    task, created = result
    if not created:
        response.status_code = 200
    return work_tasks.task_payloads(s, [task])[task.id]


@router.get("/worker/tasks", dependencies=[Depends(reader(False, roles=frozenset(), devices=DEVICES))])
def list_worker_tasks(
    date: Date | None = None, worker_id: UUID | None = None, principal: Principal = current_principal,
    session: Session = S, at: datetime = Depends(now),
):
    target, section_id, _ = _task_worker(session, principal, worker_id)
    on = date if date is not None else worker_app.shop_today(session, at)
    return worker_app.worker_tasks(session, worker_id=target, on=on, section_id=section_id)


@router.get("/worker/block-reasons", dependencies=[Depends(reader(False, roles=frozenset(), devices=DEVICES))])
def list_worker_block_reasons(session: Session = S):
    return [entity(reason) for reason in work_tasks.list_reasons(session, active_only=True)]


@router.post("/worker/tasks/{task_id}/start", status_code=201)
def start_worker_task(
    task_id: UUID, body: TaskStartInput, response: Response,
    principal: Principal = Depends(device_action("task.start", DEVICES)),
    session: Session = S, at: datetime = Depends(now),
):
    worker_id, section_id, _ = _task_worker(session, principal, body.worker_id)
    result = work_tasks.start_task(session, principal.actor(), task_id, worker_id=worker_id, at=body.at, now=at,
                                   section_id=section_id)
    return _task_response(session, result, response)


@router.post("/worker/tasks/{task_id}/submit", status_code=201)
def submit_worker_task(
    task_id: UUID, body: TaskSubmitInput, response: Response,
    principal: Principal = Depends(device_action("task.submit", DEVICES)),
    session: Session = S, at: datetime = Depends(now),
):
    worker_id, section_id, source = _task_worker(session, principal, body.worker_id)
    result = work_tasks.submit_task(session, principal.actor(), task_id, worker_id=worker_id, entry_id=body.entry_id,
                                    ended_at=body.ended_at, quantity=body.quantity, source=source, now=at,
                                    section_id=section_id)
    return _task_response(session, result, response)


@router.post("/worker/tasks/{task_id}/block", status_code=201)
def block_worker_task(
    task_id: UUID, body: TaskBlockInput, response: Response,
    principal: Principal = Depends(device_action("task.block", DEVICES)),
    session: Session = S, at: datetime = Depends(now),
):
    worker_id, section_id, source = _task_worker(session, principal, body.worker_id)
    result = work_tasks.block_task(session, principal.actor(), task_id, worker_id=worker_id, reason_id=body.reason_id,
                                   note=body.note, at=body.at, entry_id=body.entry_id, source=source, now=at,
                                   section_id=section_id)
    return _task_response(session, result, response)
