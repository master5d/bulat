"""Исполнители агентских действий (D6): одна реализация на путь агента, одобрение решения и маршрут человека."""

from collections.abc import Callable
from dataclasses import asdict, dataclass
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal, Self
from uuid import UUID, uuid4, uuid5
from zoneinfo import ZoneInfo

from pydantic import Field, StrictBool, StrictInt, model_validator
from sqlalchemy.orm import Session

from bulat.api.schemas import (
    AllocationInput, APIModel, CuttingApplyInput, InquiryCreateInput, InquiryMetalInput, InquiryUpdate, InvoiceInput,
    OfferCreateInput, OfferUpdateInput, OrderInput, PaymentStageInput, PayRateInput,
    PieceRateInput, PlanDayPayload, ReminderInput, RuleInput,
)
from bulat.api.serialize import (
    entity, inquiry_payload, invoice_payload, offer_payload, order_payload, outbox_payload, report_payload,
)
from bulat.country.ru.elba.client import ElbaClient, elba_from_env
from bulat.country.ru.elba import sync as elba_sync
from bulat.db.models import Order, PaymentStage, Section, Worker, WorkTask
from bulat.domain import AllocationMethod, OrderStatus
from bulat.errors import InvalidInvoice, NotFound
from bulat.journal import Actor
from bulat.quoting import header_from_values
from bulat.services import accounts as accounts_service
from bulat.services import allocation as allocation_service
from bulat.services import autonomy as autonomy_service
from bulat.services import inquiries as inquiries_service
from bulat.services import inquiry_intake as inquiry_intake_service
from bulat.services import inquiry_metal as inquiry_metal_service
from bulat.services import inquiry_review as inquiry_review_service
from bulat.services import invoices as invoices_service
from bulat.services import materials as materials_service
from bulat.services import offers as offers_service
from bulat.services import orders as orders_service
from bulat.services import outbox as outbox_service
from bulat.services import settings as settings_service
from bulat.services import day_plan as day_plan_service
from bulat.services import work_tasks as work_tasks_service
from bulat.workcal import is_working_day


@dataclass(frozen=True)
class Executor:
    payload: type[APIModel]
    # Результат — то, что отдаёт маршрут человека: dict, list (разнесение, этапы оплаты) или None (снятие разнесения).
    run: Callable[[Session, Actor, APIModel], Any]
    precheck: Callable[[Session, APIModel], APIModel] | None = None


# Payload — схема тела маршрута плюс id пути; extra=forbid унаследован от APIModel.
class AllocatePayload(APIModel):
    operation_id: UUID
    lines: list[AllocationInput]


class InquiryUpdatePayload(InquiryUpdate):
    inquiry_id: UUID


class InquiryIdPayload(APIModel):
    inquiry_id: UUID


class InquiryMetalPayload(InquiryMetalInput):
    inquiry_id: UUID


class OperationPayload(APIModel):
    operation_id: UUID


class EmptyPayload(APIModel):
    pass


class RulePayload(APIModel):
    rule_id: UUID


class MoveRulePayload(APIModel):
    rule_id: UUID
    position: int = Field(ge=1)


class InvoicePayload(InvoiceInput):
    order_id: UUID


class InvoiceIdPayload(APIModel):
    invoice_id: UUID


class ReminderPayload(ReminderInput):
    invoice_id: UUID


class PaymentStagesPayload(APIModel):
    order_id: UUID
    stages: list[PaymentStageInput]


class PayRatePayload(PayRateInput):
    worker_id: UUID


class PieceRatePayload(PieceRateInput):
    section_id: UUID


class SetStagePayload(APIModel):
    action: str
    stage: int = Field(ge=0, le=2)


class IntakeModelColumnsPayload(APIModel):
    inquiry_id: UUID
    revision: StrictInt
    table: str = Field(max_length=16)
    outcome: Literal["mapped", "not_spec", "failed"]
    mapping: dict[str, StrictInt] | None = None
    kind: Literal["spec", "elements"] = "spec"

    # Тексты ошибок без присланных значений: в ячейках и ключах разметки бывает текст из PDF.
    @model_validator(mode="after")
    def check_mapping(self) -> Self:
        if (self.outcome == "mapped") != (self.mapping is not None):
            raise ValueError("mapping_only_with_mapped")
        return self


class IntakeVisionTable(APIModel):
    mark: str | None = Field(default=None, max_length=64)
    units_ok: StrictBool
    rows: list[dict[str, str]] = Field(min_length=1, max_length=200)


class IntakeModelPagePayload(APIModel):
    inquiry_id: UUID
    revision: StrictInt
    page: int = Field(strict=True, ge=1)
    outcome: Literal["rows", "empty", "failed"]
    tables: list[IntakeVisionTable] = Field(default_factory=list, max_length=10)

    @model_validator(mode="after")
    def check_tables(self) -> Self:
        if (self.outcome == "rows") != bool(self.tables):
            raise ValueError("tables_only_with_rows")
        return self


class CuttingApplyPayload(CuttingApplyInput):
    order_id: UUID
    max_cost: Decimal = Field(ge=0)


class OfferCreatePayload(OfferCreateInput):
    inquiry_id: UUID


class OfferUpdatePayload(OfferUpdateInput):
    offer_id: UUID


def _intake_model_columns(s: Session, actor: Actor, payload: IntakeModelColumnsPayload) -> dict:
    return inquiry_intake_service.apply_model_columns(
        s, actor, payload.inquiry_id, payload.revision, payload.table, payload.outcome, payload.mapping,
        kind=payload.kind,
    )


def _intake_model_page(s: Session, actor: Actor, payload: IntakeModelPagePayload) -> dict:
    return inquiry_intake_service.apply_model_page(
        s, actor, payload.inquiry_id, payload.revision, payload.page, payload.outcome,
        [table.model_dump() for table in payload.tables],
    )


# Сухой прогон того же пути без записи: негодный ответ не становится решением в очереди.
def _precheck_intake_model_columns(s: Session, payload: IntakeModelColumnsPayload) -> IntakeModelColumnsPayload:
    inquiry_intake_service.apply_model_columns(
        s, Actor("system", "precheck"), payload.inquiry_id, payload.revision, payload.table, payload.outcome,
        payload.mapping, kind=payload.kind, dry_run=True,
    )
    return payload


def _precheck_intake_model_page(s: Session, payload: IntakeModelPagePayload) -> IntakeModelPagePayload:
    inquiry_intake_service.apply_model_page(
        s, Actor("system", "precheck"), payload.inquiry_id, payload.revision, payload.page, payload.outcome,
        [table.model_dump() for table in payload.tables], dry_run=True,
    )
    return payload


def _today(s: Session) -> date:
    return datetime.now(ZoneInfo(settings_service.get_shop(s).timezone)).date()


def _allocate(s: Session, actor: Actor, payload: AllocatePayload) -> list[dict]:
    # Метод разнесения следует исполнителю: агент на ступени 2 — agent, человек (в том числе одобривший) — manual.
    method = AllocationMethod.AGENT if actor.kind == "agent" else AllocationMethod.MANUAL
    lines = [accounts_service.AllocationInput(**line.model_dump()) for line in payload.lines]
    rows = accounts_service.allocate_operation(s, actor, payload.operation_id, lines, method=method)
    return [entity(row) for row in rows]


def _unallocate(s: Session, actor: Actor, payload: OperationPayload) -> None:
    accounts_service.clear_allocation(s, actor, payload.operation_id)
    return None


def _run_rules(s: Session, actor: Actor, payload: EmptyPayload) -> dict:
    outcome = allocation_service.run_rules(s, actor)
    return report_payload(outcome.report) | {"run_id": str(outcome.run_id), "initiated_by": outcome.initiated_by}


def _create_rule(s: Session, actor: Actor, payload: RuleInput) -> dict:
    return entity(allocation_service.create_rule(s, actor, **payload.model_dump()))


def _deactivate_rule(s: Session, actor: Actor, payload: RulePayload) -> dict:
    return entity(allocation_service.deactivate_rule(s, actor, payload.rule_id))


def _move_rule(s: Session, actor: Actor, payload: MoveRulePayload) -> dict:
    return entity(allocation_service.move_rule(s, actor, payload.rule_id, payload.position))


def _create_invoice(s: Session, actor: Actor, payload: InvoicePayload) -> dict:
    if (payload.payment_stage_id is None) == (payload.amount is None):
        raise InvalidInvoice(code="invoice_needs_stage_or_amount")
    data = payload.model_dump(exclude={"order_id", "payment_stage_id", "amount", "issued_on"})
    issued_on = payload.issued_on or _today(s)
    if payload.payment_stage_id is not None:
        stage = s.get(PaymentStage, payload.payment_stage_id)
        if stage is None or stage.order_id != payload.order_id:
            raise NotFound()
        invoice = invoices_service.create_stage_invoice(s, actor, payload.payment_stage_id, issued_on=issued_on, **data)
    else:
        invoice = invoices_service.create_invoice(s, actor, payload.order_id, amount=payload.amount,
                                                  issued_on=issued_on, **data)
    return invoice_payload(s, invoice)


def _issue_invoice(s: Session, actor: Actor, payload: InvoiceIdPayload) -> dict:
    return invoice_payload(s, invoices_service.issue_invoice(s, actor, payload.invoice_id))


def _cancel_invoice(s: Session, actor: Actor, payload: InvoiceIdPayload) -> dict:
    return invoice_payload(s, invoices_service.cancel_invoice(s, actor, payload.invoice_id))


def _elba_client(s: Session) -> ElbaClient | None:
    if "elba_client" in s.info:
        return s.info["elba_client"]
    return elba_from_env()


def _export_invoice(s: Session, actor: Actor, payload: InvoiceIdPayload) -> dict:
    return entity(elba_sync.export_invoice(s, actor, payload.invoice_id, _elba_client(s)))


def _create_act(s: Session, actor: Actor, payload: InvoiceIdPayload) -> dict:
    return entity(elba_sync.create_act(s, actor, payload.invoice_id, _elba_client(s)))


def _create_upd(s: Session, actor: Actor, payload: InvoiceIdPayload) -> dict:
    return entity(elba_sync.create_upd(s, actor, payload.invoice_id, _elba_client(s)))


def _send_reminder(s: Session, actor: Actor, payload: ReminderPayload) -> list[dict]:
    # Текст напоминания ставится в очередь как есть; доставки нет (D7).
    row = outbox_service.queue_reminder(s, actor, payload.invoice_id, subject=payload.subject, body=payload.body)
    return [outbox_payload(row)]


def _create_inquiry(s: Session, actor: Actor, payload: InquiryCreateInput) -> dict:
    return inquiry_payload(inquiries_service.create_inquiry(s, actor, **payload.model_dump()))


def _precheck_inquiry_create(_: Session, payload: InquiryCreateInput) -> InquiryCreateInput:
    header = header_from_values(payload.number, payload.client_name, payload.title, payload.note)
    return payload.model_copy(update=asdict(header))


def _update_inquiry(s: Session, actor: Actor, payload: InquiryUpdatePayload) -> dict:
    return inquiry_payload(inquiries_service.update_inquiry(s, actor, payload.inquiry_id, payload))


def _precheck_inquiry_update(s: Session, payload: InquiryUpdatePayload) -> InquiryUpdatePayload:
    _, header, _ = inquiries_service.check_inquiry_update(s, payload.inquiry_id, payload)
    return payload.model_copy(update=asdict(header))


def _set_inquiry_metal(s: Session, actor: Actor, payload: InquiryMetalPayload) -> dict:
    inquiry = inquiry_metal_service.set_inquiry_metal(
        s, actor, payload.inquiry_id, mode=payload.mode, variant=payload.variant, revision=payload.revision,
        manual_amount=payload.manual_amount,
    )
    return inquiry_payload(inquiry)


def _precheck_inquiry_metal(s: Session, payload: InquiryMetalPayload) -> InquiryMetalPayload:
    inquiry_metal_service.check_inquiry_metal(
        s, payload.inquiry_id, mode=payload.mode, variant=payload.variant, revision=payload.revision,
        manual_amount=payload.manual_amount,
    )
    return payload


def _compute_inquiry_metal(s: Session, actor: Actor, payload: InquiryIdPayload) -> dict:
    inquiry_metal_service.compute_inquiry_cutting(s, actor, payload.inquiry_id)
    return inquiry_metal_service.inquiry_metal_state(s, payload.inquiry_id)


def _precheck_inquiry_cutting(s: Session, payload: InquiryIdPayload) -> InquiryIdPayload:
    inquiry_metal_service.cutting_parts(s, payload.inquiry_id)
    return payload


def _submit_inquiry(s: Session, actor: Actor, payload: InquiryIdPayload) -> dict:
    return inquiry_payload(inquiry_review_service.submit_inquiry(s, actor, payload.inquiry_id))


def _precheck_inquiry_submit(s: Session, payload: InquiryIdPayload) -> InquiryIdPayload:
    inquiry_review_service.check_inquiry_submit(s, payload.inquiry_id)
    return payload


def _create_order(s: Session, actor: Actor, payload: OrderInput) -> dict:
    data = payload.model_dump()
    if data["estimate_date"] is None:
        data["estimate_date"] = _today(s)
    return order_payload(orders_service.create_order(s, actor, **data))


def _replace_stages(s: Session, actor: Actor, payload: PaymentStagesPayload) -> list[dict]:
    stages = [orders_service.PaymentStageInput(**stage.model_dump()) for stage in payload.stages]
    return [entity(row) for row in orders_service.replace_payment_stages(s, actor, payload.order_id, stages)]


def _add_pay_rate(s: Session, actor: Actor, payload: PayRatePayload) -> dict:
    return entity(settings_service.add_pay_rate(s, actor, **payload.model_dump()))


def _add_piece_rate(s: Session, actor: Actor, payload: PieceRatePayload) -> dict:
    return entity(settings_service.add_piece_rate(s, actor, **payload.model_dump()))


def _set_stage(s: Session, actor: Actor, payload: SetStagePayload) -> dict:
    return {"name": payload.action, "stage": autonomy_service.set_stage(s, actor, payload.action, payload.stage)}


def _apply_cutting(s: Session, actor: Actor, payload: CuttingApplyPayload) -> dict:
    return materials_service.apply_cutting_variant(
        s,
        actor,
        payload.order_id,
        variant=payload.variant,
        fingerprint=payload.fingerprint,
        max_cost=payload.max_cost,
        compute_if_missing=True,
    )


def _create_offer(s: Session, actor: Actor, payload: OfferCreatePayload) -> dict:
    return offer_payload(s, offers_service.create_offer(s, actor, payload.inquiry_id, vat_rate=payload.vat_rate))


def _update_offer(s: Session, actor: Actor, payload: OfferUpdatePayload) -> dict:
    fields = payload.model_fields_set - {"offer_id", "revision"}
    kwargs = {name: getattr(payload, name) for name in fields}
    offer = offers_service.update_offer(
        s, actor, payload.offer_id, offers_service.OfferUpdate(revision=payload.revision, **kwargs),
    )
    return offer_payload(s, offer)


def _plan_day(s: Session, actor: Actor, payload: PlanDayPayload) -> dict:
    # Задания получают детерминированные id от решения; устаревшая позиция пропускается, а не роняет решение.
    # Решение кладёт свой id в session.info; прямое исполнение на ступени 2 берёт случайный корень.
    decision_id = s.info.get("bulat.decision_id") or uuid4()
    created = 0
    skipped: list[dict] = []
    for index, item in enumerate(payload.items):
        task_id = uuid5(decision_id, str(index))
        if s.get(WorkTask, task_id) is not None:
            skipped.append({"index": index, "reason": "exists"})
            continue
        worker = s.get(Worker, item.worker_id)
        if worker is None or worker.archived_at is not None:
            skipped.append({"index": index, "reason": "worker_archived"})
            continue
        section = s.get(Section, item.section_id)
        if section is None or not is_working_day(settings_service.shop_calendar(s, section), payload.date):
            skipped.append({"index": index, "reason": "section_not_working"})
            continue
        if item.order_id is not None:
            order = s.get(Order, item.order_id)
            if order is None or order.status != OrderStatus.ACTIVE:
                skipped.append({"index": index, "reason": "order_closed"})
                continue
        # Пока решение ждало, технолог мог занять работника вручную: лимит заданий и смену проверяем заново.
        count, hours = day_plan_service.worker_load(s, item.worker_id, payload.date)
        if count >= day_plan_service.DAY_LIMIT or hours + item.norm_hours > section.shift_hours:
            skipped.append({"index": index, "reason": "worker_busy"})
            continue
        data = work_tasks_service.TaskInput(id=task_id, worker_id=item.worker_id,
                         section_id=item.section_id, order_id=item.order_id, task_date=payload.date,
                         text=item.text, norm_hours=item.norm_hours)
        _, was_created = work_tasks_service.create_task(s, actor, data)
        if was_created:
            created += 1
        else:
            skipped.append({"index": index, "reason": "exists"})
    return {"created": created, "skipped": skipped}


EXECUTORS: dict[str, Executor] = {
    "operation.allocate": Executor(AllocatePayload, _allocate),
    "operation.unallocate": Executor(OperationPayload, _unallocate),
    "allocation.run": Executor(EmptyPayload, _run_rules),
    "allocation_rule.create": Executor(RuleInput, _create_rule),
    "allocation_rule.deactivate": Executor(RulePayload, _deactivate_rule),
    "allocation_rule.move": Executor(MoveRulePayload, _move_rule),
    "invoice.create": Executor(InvoicePayload, _create_invoice),
    "invoice.issue": Executor(InvoiceIdPayload, _issue_invoice),
    "invoice.cancel": Executor(InvoiceIdPayload, _cancel_invoice),
    "invoice.export": Executor(InvoiceIdPayload, _export_invoice),
    "invoice.act.create": Executor(InvoiceIdPayload, _create_act),
    "invoice.upd.create": Executor(InvoiceIdPayload, _create_upd),
    "reminder.send": Executor(ReminderPayload, _send_reminder),
    "inquiry.create": Executor(InquiryCreateInput, _create_inquiry, precheck=_precheck_inquiry_create),
    "inquiry.update": Executor(InquiryUpdatePayload, _update_inquiry, precheck=_precheck_inquiry_update),
    "inquiry.metal.set": Executor(InquiryMetalPayload, _set_inquiry_metal, precheck=_precheck_inquiry_metal),
    "inquiry.metal.compute": Executor(InquiryIdPayload, _compute_inquiry_metal, precheck=_precheck_inquiry_cutting),
    "inquiry.submit": Executor(InquiryIdPayload, _submit_inquiry, precheck=_precheck_inquiry_submit),
    # Ответы модели по разбору проекта: маршрута человека нет, ими пользуется только путь агента и одобрение решения.
    "inquiry.intake.model_columns": Executor(
        IntakeModelColumnsPayload, _intake_model_columns, precheck=_precheck_intake_model_columns,
    ),
    "inquiry.intake.model_page": Executor(IntakeModelPagePayload, _intake_model_page, precheck=_precheck_intake_model_page),
    # Исход и создание заказа из заявки выполняются на маршрутах человека.
    "order.create": Executor(OrderInput, _create_order),
    "order.payment_stages.replace": Executor(PaymentStagesPayload, _replace_stages),
    "order.cutting.apply": Executor(CuttingApplyPayload, _apply_cutting),
    "offer.create": Executor(OfferCreatePayload, _create_offer),
    "offer.update": Executor(OfferUpdatePayload, _update_offer),
    "pay_rate.add": Executor(PayRatePayload, _add_pay_rate),
    "piece_rate.add": Executor(PieceRatePayload, _add_piece_rate),
    "action.set_stage": Executor(SetStagePayload, _set_stage),
    "task.plan_day": Executor(PlanDayPayload, _plan_day),
}


def execute(s: Session, actor: Actor, name: str, data: dict) -> Any:
    # Маршрут человека исполняет то же, что путь агента и одобрение решения (D6): одна реализация, один ответ.
    executor = EXECUTORS[name]
    return executor.run(s, actor, executor.payload.model_validate(data))


__all__ = ["EXECUTORS", "Executor", "execute"]
