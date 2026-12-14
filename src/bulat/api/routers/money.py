from datetime import date, datetime
from decimal import Decimal
from typing import Literal
from uuid import UUID
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, File, Query, UploadFile
from fastapi.responses import Response
from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.api.deps import get_session, human_action, reader
from bulat.autonomy.registry import OFFICE
from bulat.api.schemas import (
    AccountInput, AllocationInput, InvoiceInput, MoveRuleInput, ReminderInput, RuleInput,
    StatementInput,
)
from bulat.api.serialize import elba_bill_payload, entity, json_value, money, report_payload
from bulat.autonomy.executors import execute
from bulat.country.ru.elba.client import ElbaClient, ElbaConfigError, elba_from_env
from bulat.db.models import ExternalLink, MoneyAccount, MoneyStatement
from bulat.errors import NotFound
from bulat.journal import Actor
from bulat.profit import ProfitFigure
from bulat.services import accounts as accounts_service
from bulat.services import allocation as allocation_service
from bulat.services import invoices as invoices_service
from bulat.services import outbox as outbox_service
from bulat.services import profit as profit_service
from bulat.services.settings import get_shop
from bulat.services import statements as statements_service

router = APIRouter()
S = Depends(get_session, scope="function")
AGENT_READ = Depends(reader(True, roles=OFFICE))
HUMAN_READ = Depends(reader(False, roles=OFFICE))


def _today(session: Session) -> date:
    return datetime.now(ZoneInfo(get_shop(session).timezone)).date()


def get_elba(session: Session = S) -> ElbaClient | None:
    if "elba_client" in session.info:
        return session.info["elba_client"]
    return elba_from_env()


def _execute_with_elba(session: Session, actor: Actor, action: str, data: dict, elba: ElbaClient | None):
    had = "elba_client" in session.info
    prev = session.info.get("elba_client")
    session.info["elba_client"] = elba
    try:
        return execute(session, actor, action, data)
    finally:
        if had:
            session.info["elba_client"] = prev
        else:
            session.info.pop("elba_client", None)


def _figure_payload(figure: ProfitFigure) -> dict:
    return {
        "start": figure.period.start.isoformat(), "end": figure.period.end.isoformat(),
        "sources": sorted(source.value for source in figure.sources),
        "receipts": money(figure.receipts),
        "write_offs": {key.value: money(figure.write_offs[key]) for key in sorted(figure.write_offs, key=lambda item: item.value)},
        "operating_profit": money(figure.operating_profit),
        "equipment": money(figure.equipment),
        "excluded": {key.value: money(figure.excluded[key]) for key in sorted(figure.excluded, key=lambda item: item.value)},
        "unallocated": {"count": int(figure.unallocated_count), "in": money(figure.unallocated_in), "out": money(figure.unallocated_out)},
        "vat_unknown": int(figure.vat_unknown),
    }


def profit_payload(report: profit_service.ProfitReport) -> dict:
    def rolling(figure):
        result = _figure_payload(figure)
        result["per_month"] = money(figure.operating_profit / Decimal(3))
        return result

    base = None
    if report.base is not None:
        base = {
            "months": [period.start.strftime("%Y-%m") for period in report.base.months],
            "missing": [period.start.strftime("%Y-%m") for period in report.base.missing],
            "sources": sorted(source.value for source in report.base.sources),
            "without_cash": bool(report.base.without_cash),
            "per_month": money(report.base.per_month),
        }
    comparable = None
    if report.comparable_month is not None:
        comparable = {"month": _figure_payload(report.comparable_month), "rolling": rolling(report.comparable_rolling)}
    return {
        "method": report.method, "as_of": report.as_of.isoformat(),
        "month": _figure_payload(report.month), "rolling": rolling(report.rolling),
        "base": base, "comparable": comparable,
    }


@router.post("/accounts", status_code=201)
def post_account(body: AccountInput, actor: Actor = Depends(human_action("account.create")), session: Session = S):
    return entity(accounts_service.create_account(session, actor, **body.model_dump()))


@router.get("/accounts", dependencies=[AGENT_READ])
def get_accounts(session: Session = S):
    return [entity(row) for row in session.scalars(select(MoneyAccount).order_by(MoneyAccount.name)).all()]


@router.post("/accounts/{account_id}/statements", status_code=201)
def post_statement(account_id: UUID, body: StatementInput, actor: Actor = Depends(human_action("statement.import")), session: Session = S):
    operations = [accounts_service.OperationInput(**item.model_dump()) for item in body.operations]
    result, report = allocation_service.import_and_allocate(session, actor, account_id,
        period_start=body.period_start, period_end=body.period_end, operations=operations,
        source_doc=body.source_doc)
    return {"statement": entity(result.statement), "created": len(result.created),
            "duplicates": result.duplicates, "report": report_payload(report, result.statement.id)}


@router.post("/statements/client-bank", status_code=201)
async def post_client_bank(file: UploadFile = File(...), actor: Actor = Depends(human_action("statement.import")), session: Session = S):
    data = await file.read(statements_service.MAX_STATEMENT_BYTES + 1)
    results = statements_service.import_client_bank(
        session, actor, data, source_doc=f"client-bank:{file.filename or 'statement.txt'}",
    )
    return [{
        "account_id": str(item.account_id),
        "statement": entity(item.result.statement),
        "created": len(item.result.created),
        "duplicates": item.result.duplicates,
        "report": report_payload(item.report, item.result.statement.id),
    } for item in results]


@router.get("/accounts/{account_id}/statements", dependencies=[HUMAN_READ])
def get_statements(account_id: UUID, session: Session = S):
    if session.get(MoneyAccount, account_id) is None:
        raise NotFound()
    rows = session.scalars(select(MoneyStatement).where(MoneyStatement.account_id == account_id).order_by(
        MoneyStatement.period_start.desc(), MoneyStatement.created_at.desc(), MoneyStatement.id)).all()
    return [entity(row) for row in rows]


@router.get("/statements/{statement_id}/report", dependencies=[AGENT_READ])
def get_statement_report(statement_id: UUID, session: Session = S):
    if session.get(MoneyStatement, statement_id) is None:
        raise NotFound()
    return report_payload(allocation_service.statement_report(session, statement_id), statement_id)


@router.get("/operations", dependencies=[AGENT_READ])
def get_operations(account_id: UUID | None = None, start: date | None = Query(None, alias="from"),
                   end: date | None = Query(None, alias="to"),
                   status: Literal["allocated", "unallocated"] | None = None, session: Session = S):
    rows = accounts_service.list_operations(session, account_id=account_id, start=start, end=end,
        unallocated=None if status is None else status == "unallocated")
    allocations = accounts_service.allocations_of(session, [row.id for row in rows])
    return [{**entity(row), "status": "allocated" if allocations[row.id] else "unallocated",
             "allocations": [entity(item) for item in allocations[row.id]]} for row in rows]


@router.put("/operations/{operation_id}/allocation")
def put_allocation(operation_id: UUID, body: list[AllocationInput], actor: Actor = Depends(human_action("operation.allocate")), session: Session = S):
    return execute(session, actor, "operation.allocate", {"operation_id": operation_id, "lines": [item.model_dump() for item in body]})


@router.delete("/operations/{operation_id}/allocation", status_code=204)
def delete_allocation(operation_id: UUID, actor: Actor = Depends(human_action("operation.unallocate")), session: Session = S):
    execute(session, actor, "operation.unallocate", {"operation_id": operation_id})
    return Response(status_code=204)


@router.post("/allocation-rules", status_code=201)
def post_rule(body: RuleInput, actor: Actor = Depends(human_action("allocation_rule.create")), session: Session = S):
    return execute(session, actor, "allocation_rule.create", body.model_dump())


@router.get("/allocation-rules", dependencies=[AGENT_READ])
def get_rules(session: Session = S):
    return [entity(row) for row in allocation_service.list_rules(session)]


@router.post("/allocation-rules/{rule_id}/deactivate")
def deactivate_rule(rule_id: UUID, actor: Actor = Depends(human_action("allocation_rule.deactivate")), session: Session = S):
    return execute(session, actor, "allocation_rule.deactivate", {"rule_id": rule_id})


@router.post("/allocation-rules/{rule_id}/move")
def move_rule(rule_id: UUID, body: MoveRuleInput, actor: Actor = Depends(human_action("allocation_rule.move")), session: Session = S):
    return execute(session, actor, "allocation_rule.move", {"rule_id": rule_id, "position": body.position})


@router.post("/allocation/run")
def run_allocation(actor: Actor = Depends(human_action("allocation.run")), session: Session = S):
    return execute(session, actor, "allocation.run", {})


@router.post("/orders/{order_id}/invoices", status_code=201)
def post_invoice(order_id: UUID, body: InvoiceInput, actor: Actor = Depends(human_action("invoice.create")), session: Session = S):
    return execute(session, actor, "invoice.create", {**body.model_dump(), "order_id": order_id})


@router.get("/invoices", dependencies=[AGENT_READ])
def get_invoices(order_id: UUID | None = None, session: Session = S):
    rows = invoices_service.list_invoices(session, order_id=order_id)
    invoice_ids = [row.id for row in rows]
    paid = invoices_service.invoice_paid(session, invoice_ids)
    # Дата последнего напоминания (D7): по ней диспетчер не напоминает дважды за время охлаждения.
    reminded = outbox_service.last_reminders(session, invoice_ids)
    links = session.scalars(
        select(ExternalLink).where(
            ExternalLink.system == "elba",
            ExternalLink.kind == "bill",
            ExternalLink.local_id.in_(invoice_ids),
        )
    ).all() if invoice_ids else []
    links_by_invoice = {link.local_id: link for link in links}
    return [{**entity(row), "paid": money(paid[row.id]), "outstanding": money(Decimal(row.amount) - paid[row.id]),
             "payment_state": invoices_service.payment_state(row.amount, paid[row.id]),
             "last_reminder_on": json_value(reminded.get(row.id)),
             "elba": elba_bill_payload(links_by_invoice.get(row.id))} for row in rows]


@router.post("/invoices/{invoice_id}/issue")
def issue_invoice(invoice_id: UUID, actor: Actor = Depends(human_action("invoice.issue")), session: Session = S):
    return execute(session, actor, "invoice.issue", {"invoice_id": invoice_id})


@router.post("/invoices/{invoice_id}/reminders", status_code=201)
def post_reminder(invoice_id: UUID, body: ReminderInput, actor: Actor = Depends(human_action("reminder.send")), session: Session = S):
    return execute(session, actor, "reminder.send", {**body.model_dump(), "invoice_id": invoice_id})


@router.post("/invoices/{invoice_id}/cancel")
def cancel_invoice(invoice_id: UUID, actor: Actor = Depends(human_action("invoice.cancel")), session: Session = S):
    return execute(session, actor, "invoice.cancel", {"invoice_id": invoice_id})


@router.post("/invoices/{invoice_id}/export")
def export_invoice(invoice_id: UUID, actor: Actor = Depends(human_action("invoice.export")),
                   session: Session = S, elba: ElbaClient | None = Depends(get_elba)):
    return _execute_with_elba(session, actor, "invoice.export", {"invoice_id": invoice_id}, elba)


@router.post("/invoices/{invoice_id}/act")
def create_invoice_act(invoice_id: UUID, actor: Actor = Depends(human_action("invoice.act.create")),
                       session: Session = S, elba: ElbaClient | None = Depends(get_elba)):
    return _execute_with_elba(session, actor, "invoice.act.create", {"invoice_id": invoice_id}, elba)


@router.post("/invoices/{invoice_id}/upd")
def create_invoice_upd(invoice_id: UUID, actor: Actor = Depends(human_action("invoice.upd.create")),
                       session: Session = S, elba: ElbaClient | None = Depends(get_elba)):
    return _execute_with_elba(session, actor, "invoice.upd.create", {"invoice_id": invoice_id}, elba)


@router.get("/integrations", dependencies=[HUMAN_READ])
def get_integrations(session: Session = S):
    # Ключ есть, а адрес или таймаут неверны — Эльба включена: кнопка в кабине нажимается и называет причину.
    try:
        return {"elba": get_elba(session) is not None}
    except ElbaConfigError:
        return {"elba": True}


@router.get("/money/profit", dependencies=[AGENT_READ])
def get_profit(as_of: date | None = None, session: Session = S):
    return profit_payload(profit_service.profit_report(session, as_of or _today(session)))
