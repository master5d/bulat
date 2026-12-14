from datetime import date as Date, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from bulat.api.deps import Principal, current_principal, get_session, human_action, now, reader
from bulat.api.schemas import BlockReasonInput, BlockReasonPatch, TaskCarryInput, TaskEndInput, TaskInput, TaskIssueInput, TaskPatch, TaskReturnInput
from bulat.api.serialize import entity, json_value
from bulat.autonomy.registry import ANY_HUMAN
from bulat.db.models import WorkTask
from bulat.journal import Actor
from bulat.services import work_tasks as service
from bulat.services.users import scope_of


router = APIRouter()
S = Depends(get_session, scope="function")


def task_payload(s: Session, task: WorkTask) -> dict:
    return service.task_payloads(s, [task])[task.id]


@router.get("/tasks", dependencies=[Depends(reader(False, roles=ANY_HUMAN))])
def list_tasks(date: Date, section_id: UUID | None = None, principal: Principal = current_principal, session: Session = S):
    scope = scope_of(principal.user)
    tasks = service.list_tasks(session, scope=scope, task_date=date, section_id=section_id)
    tails = service.list_tails(session, scope=scope, before=date, section_id=section_id)
    awaiting = service.list_awaiting(session, scope=scope, section_id=section_id)
    payloads = service.task_payloads(session, tasks + tails + awaiting)
    return {"date": json_value(date), "tasks": [payloads[t.id] for t in tasks],
            "tails": [payloads[t.id] for t in tails], "awaiting": [payloads[t.id] for t in awaiting]}


@router.post("/tasks", status_code=201)
def post_task(body: TaskInput, response: Response, actor: Actor = Depends(human_action("task.create")),
              principal: Principal = current_principal, session: Session = S):
    task, created = service.create_task(session, actor, service.TaskInput(**body.model_dump()),
                                        scope=scope_of(principal.user))
    if not created:
        response.status_code = 200
    return task_payload(session, task)


@router.patch("/tasks/{task_id}")
def patch_task(task_id: UUID, body: TaskPatch, actor: Actor = Depends(human_action("task.update")),
               principal: Principal = current_principal, session: Session = S):
    task = service.update_task(session, actor, task_id, body.model_dump(exclude_unset=True),
                               scope=scope_of(principal.user))
    return task_payload(session, task)


@router.post("/tasks/issue")
def issue_tasks(body: TaskIssueInput, actor: Actor = Depends(human_action("task.issue")),
                principal: Principal = current_principal, session: Session = S, at: datetime = Depends(now)):
    tasks = service.issue_tasks(session, actor, body.ids, principal.user.id, at, scope=scope_of(principal.user))
    payloads = service.task_payloads(session, tasks)
    return [payloads[task.id] for task in tasks]


@router.post("/tasks/{task_id}/unblock")
def unblock_task(task_id: UUID, actor: Actor = Depends(human_action("task.unblock")),
                 principal: Principal = current_principal, session: Session = S):
    return task_payload(session, service.unblock_task(session, actor, task_id, scope=scope_of(principal.user)))


@router.post("/tasks/{task_id}/accept")
def accept_task(task_id: UUID, actor: Actor = Depends(human_action("task.accept")),
                principal: Principal = current_principal, session: Session = S, at: datetime = Depends(now)):
    task = service.accept_task(session, actor, task_id, user_id=principal.user.id,
                               scope=scope_of(principal.user), now=at)
    return task_payload(session, task)


@router.post("/tasks/{task_id}/return")
def return_task(task_id: UUID, body: TaskReturnInput, actor: Actor = Depends(human_action("task.return")),
                principal: Principal = current_principal, session: Session = S):
    task = service.return_task(session, actor, task_id, note=body.note, scope=scope_of(principal.user))
    return task_payload(session, task)


@router.post("/tasks/{task_id}/cancel")
def cancel_task(task_id: UUID, body: TaskEndInput = TaskEndInput(), actor: Actor = Depends(human_action("task.cancel")),
                principal: Principal = current_principal, session: Session = S):
    task = service.cancel_task(session, actor, task_id, body.ended_at, body.entry_id, scope=scope_of(principal.user))
    return task_payload(session, task)


@router.post("/tasks/{task_id}/carry", status_code=201)
def carry_task(task_id: UUID, body: TaskCarryInput, actor: Actor = Depends(human_action("task.carry")),
               principal: Principal = current_principal, session: Session = S):
    task = service.carry_task(session, actor, task_id, body.id, body.task_date, body.ended_at, body.entry_id,
                              scope=scope_of(principal.user))
    return task_payload(session, task)


@router.get("/block-reasons", dependencies=[Depends(reader(False, roles=ANY_HUMAN))])
def list_reasons(all: bool = False, session: Session = S):
    return [entity(reason) for reason in service.list_reasons(session, active_only=not all)]


@router.post("/block-reasons", status_code=201)
def post_reason(body: BlockReasonInput, actor: Actor = Depends(human_action("block_reason.create")),
                principal: Principal = current_principal, session: Session = S):
    return entity(service.create_reason(session, actor, **body.model_dump(), scope=scope_of(principal.user)))


@router.patch("/block-reasons/{reason_id}")
def patch_reason(reason_id: UUID, body: BlockReasonPatch, actor: Actor = Depends(human_action("block_reason.update")),
                 principal: Principal = current_principal, session: Session = S):
    return entity(service.update_reason(session, actor, reason_id, body.model_dump(exclude_unset=True),
                                        scope=scope_of(principal.user)))
