"""Перенос одной копии CRM. Транзакцией и решением о применении владеет вызывающий."""

import json
from collections import Counter, defaultdict
from dataclasses import asdict, dataclass, field, fields, is_dataclass, replace
from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP
from hashlib import sha256
from uuid import UUID

from sqlalchemy import func, select, text, update
from sqlalchemy.exc import DataError, IntegrityError
from sqlalchemy.orm import Session

from bulat.autonomy.registry import OFFICE
from bulat.crm_import.mapping import OwnerMap
from bulat.crm_import.materials import import_deal_materials
from bulat.crm_import.report import ImportReport, PaymentPlanPrecision, ReportItem
from bulat.crm_import.schema import CrmBackup
from bulat.db.models import (
    CostCoefficients, Counterparty, ExternalLink, MoneyAccount, MoneyAllocation, MoneyOperation, Order, User,
)
from bulat.domain import AccountKind, InquiryOutcome, MoneyCategory, MoneyDirection, OrderStatus
from bulat.errors import BulatError, InvalidVatRate, RequisitesInvalid
from bulat.journal import Actor, acting, frame
from bulat.money import q2
from bulat.offers.requisites import COUNTERPARTY_CONTACT_FIELDS, clean_requisites
from bulat.services import accounts, inquiries, inquiry_review, order_types, orders
from bulat.services.invoices import stage_amounts
from bulat.services.settings import create_counterparty


@dataclass(frozen=True)
class ImportOptions:
    legal_entity_id: UUID
    vat_rate: Decimal
    vat_included: bool
    number_prefix: str = "CRM-"
    skip_problem_rows: bool = False
    import_day: date = field(kw_only=True)


SYSTEM = "shop-crm"
ACCOUNT_NAME = "Перенесено из CRM"
ORDER_STAGES = {"prep", "work", "done", "closed"}
class _RowProblem(ValueError):
    """Код локальной проблемы копии для отчёта импорта."""

    def __init__(self, code: str):
        self.code = code
        super().__init__(code)


ROW_ERRORS = (_RowProblem, BulatError, DataError, IntegrityError, InvalidOperation)


def _error_code(exc):
    if isinstance(exc, (_RowProblem, BulatError)):
        return exc.code
    if isinstance(exc, IntegrityError):
        return "conflict"
    return "value_out_of_range"


def _key(name):
    return name.strip().casefold()


def _link(s, kind, external_id):
    return s.scalar(select(ExternalLink).where(
        ExternalLink.system == SYSTEM, ExternalLink.organization_id == SYSTEM,
        ExternalLink.kind == kind, ExternalLink.external_id == external_id))


def _json_value(value):
    if isinstance(value, Decimal):
        return format(value.normalize(), "f")
    if isinstance(value, date):
        return value.isoformat()
    if is_dataclass(value):
        return asdict(value)
    raise TypeError(type(value).__name__)


def _fingerprints(row):
    # Сравниваем принятые типизированные поля, включая вложенные строки, без учёта формы JSON-числа.
    result = {}
    names = {"customer_id": "customerId", "order_type": "orderType"}
    for f in fields(row):
        if f.name == "raw":
            continue
        encoded = json.dumps(getattr(row, f.name), default=_json_value, sort_keys=True)
        result[names.get(f.name, f.name)] = sha256(encoded.encode()).hexdigest()
    return result


def _snapshot_key(data):
    # Даже расширение CRM с таким же именем остаётся в снимке.
    return max((k for k in data if k.rstrip("_") == "bulat_fields"), key=len, default="bulat_fields")


def _save_link(s, kind, row, local_id, status, number=None):
    fingerprints = _fingerprints(row)
    key = _snapshot_key(row.raw) + "_"
    link = ExternalLink(system=SYSTEM, organization_id=SYSTEM, kind=kind, external_id=row.id,
                        local_id=local_id, number=number, status=status, data={key: fingerprints})
    s.add(link)
    s.flush()
    # Журнал фиксирует отпечатки. Произвольные дополнительные поля файла остаются только в ссылке.
    s.execute(update(ExternalLink).where(ExternalLink.id == link.id).values(data=row.raw | {key: fingerprints}))


def _compare(link, row, report, kind, number=None):
    previous = link.data[_snapshot_key(link.data)]
    for name, digest in _fingerprints(row).items():
        if previous.get(name) != digest:
            report.note(kind, "changed_in_crm", number, name)


def _contact_fields(customer, report):
    result = {}
    for field, requisite in (("contact", "contact_name"), ("phone", "phone"), ("note", "note")):
        try:
            result.update(clean_requisites({requisite: getattr(customer, field)}, COUNTERPARTY_CONTACT_FIELDS))
        except RequisitesInvalid as exc:
            if exc.detail.get("reason") != "too_long":
                raise
            report.note("customers", "customer_field_too_long", field=field)
    return result


def _party(s, actor, name, parties_by_name, report, customer=None):
    key = _key(name)
    if not key:
        raise _RowProblem("customer_missing")
    match_ids = parties_by_name[key]
    contacts = _contact_fields(customer, report) if customer else {}
    if match_ids and customer:
        claimed = set(s.scalars(select(ExternalLink.local_id).where(
            ExternalLink.system == SYSTEM, ExternalLink.organization_id == SYSTEM,
            ExternalLink.kind == "customer", ExternalLink.local_id.in_(match_ids))))
        if claimed:
            report.note("customers", "customer_duplicate_name")
            match_ids = [party_id for party_id in match_ids if party_id not in claimed]
    # Строка из кэша имён могла откатиться вместе с предыдущей сделкой.
    if match_ids:
        matches = list(s.scalars(select(Counterparty).where(Counterparty.id.in_(match_ids)).limit(2)))
        if len(matches) > 1:
            raise _RowProblem("customer_ambiguous")
        if matches:
            report.note("customers", "customer_linked_existing", outcome="linked")
            return matches[0]
    party = create_counterparty(
        s, actor, name=name.strip(), tax_id=customer.inn if customer else None,
        **contacts,
    )
    parties_by_name[key].append(party.id)
    report.counts["customers"]["created"] += 1
    return party


def _customers(s, actor, backup, parties_by_name, report):
    needed = {d.customer_id for d in backup.deals}
    parties = {}
    for customer in backup.customers:
        link = _link(s, "customer", customer.id)
        if link:
            parties[customer.id] = link.local_id
            report.counts["customers"]["linked"] += 1
            _compare(link, customer, report, "customers")
        elif customer.archived and customer.id not in needed:
            report.note("customers", "customer_archived_skipped", outcome="skipped")
        else:
            row = ImportReport()
            try:
                with s.begin_nested():
                    party = _party(s, actor, customer.name, parties_by_name, row, customer)
                    _save_link(s, "customer", customer, party.id, "counterparty")
            except ROW_ERRORS as exc:
                parties[customer.id] = None
                report.note("customers", "customer_failed", field=_error_code(exc), outcome="skipped")
            else:
                parties[customer.id] = party.id
                report.merge(row)
    return parties


def _types(s, actor, backup, mapping, report):
    by_name = {_key(t.name): t for t in order_types.list_order_types(s, include_archived=True)}
    names = [d.order_type for d in backup.deals] + list(mapping.extra_order_types)
    result = {}
    for name in names:
        key = _key(name)
        if not key or key in result:
            continue
        if key in by_name:
            result[key] = by_name[key]
            if not by_name[key].archived:
                report.counts["order_types"]["linked"] += 1
            continue
        try:
            with s.begin_nested():
                kind = order_types.add_order_type(s, actor, name=name)
        except ROW_ERRORS as exc:
            result[key] = None
            report.note("order_types", "order_type_failed", field=_error_code(exc), outcome="skipped")
        else:
            result[key] = kind
            report.counts["order_types"]["created"] += 1
    return result


def _stages(s, actor, order, deal, gross, report):
    payments = [(p.name, p.amount, p.due) for p in deal.payments]
    if not payments:
        report.note("stages", "payment_plan_missing", deal.number)
        return
    gap = gross - sum(amount for _, amount, _ in payments)
    if gap < 0:
        report.note("stages", "payment_plan_exceeds", deal.number, gap=-gap)
        return
    if gap:
        payments.append(("Остаток (в CRM не задан)", gap, None))
    step = Decimal("0.0001")
    if len(payments) * step > 1:
        raise _RowProblem("payment_plan_too_many_stages")
    remaining = Decimal(1)
    stages = []
    for pos, (name, amount, due) in enumerate(payments):
        later = len(payments) - pos - 1
        share = remaining
        if later:
            ratio = amount / gross if gross else Decimal(1) / len(payments)
            # Сервис принимает только положительные доли, в том числе у последнего этапа.
            share = min(max(step, ratio.quantize(step, ROUND_HALF_UP)), remaining - later * step)
        remaining -= share
        stages.append(orders.PaymentStageInput(name, share, due))
    saved = orders.replace_payment_stages(s, actor, order.id, stages)
    actual = stage_amounts(s, order)
    deviations = [abs(actual[stage.id] - amount) for stage, (_, amount, _) in zip(saved, payments, strict=True)]
    report.counts["stages"]["created"] += len(saved)
    if gap or any(deviations):
        report.counts["stages"]["discrepancies"] += 1
    if gap:
        report.items.append(ReportItem("payment_plan_incomplete", deal.number, amount_gap=gap))
    if any(deviations):
        report.items.append(PaymentPlanPrecision(
            "payment_plan_precision", deal.number, "share", affected_stages=sum(d != 0 for d in deviations),
            max_deviation=max(deviations), total_deviation=sum(deviations),
        ))


def _create_order(s, actor, options, deal, party_id, number, first_day, owner_id, type_id, report):
    rate = options.vat_rate
    if not rate.is_finite() or not 0 <= rate <= 1:
        raise InvalidVatRate()
    net = q2(deal.amount / (1 + rate)) if options.vat_included else deal.amount
    gross = deal.amount if options.vat_included else q2(net * (1 + rate))
    estimate_date = deal.due or first_day
    if deal.stage != "closed":
        earliest = s.scalar(select(func.min(CostCoefficients.valid_from)))
        if earliest is not None and estimate_date < earliest:
            estimate_date = earliest
            report.note("orders", "estimate_date_clamped", deal.number)
    order = orders.create_order(s, actor, number=number, legal_entity_id=options.legal_entity_id,
                                counterparty_id=party_id, price_net=net, vat_rate=rate,
                                estimate_date=estimate_date, title=deal.title)
    orders.set_order_meta(s, actor, order.id, ready_by=deal.due, responsible_user_id=owner_id, order_type_id=type_id)
    orders.set_order_status(s, actor, order.id, OrderStatus.ACTIVE)
    _stages(s, actor, order, deal, gross, report)
    if deal.stage == "closed":
        orders.set_order_status(s, actor, order.id, OrderStatus.CLOSED)
    return order


def _create_inquiry(s, actor, options, deal, party, number, first_day):
    note = (f"Стадия CRM: {deal.stage}\nОтветственный: {deal.owner}\nСрок: {deal.due or ''}\n"
            f"Тип: {deal.order_type}\nСумма: {deal.amount}\n{deal.note}")
    inquiry = inquiries.create_inquiry(s, actor, number=number, inquiry_date=first_day, client_name=party.name,
                                      title=deal.title, counterparty_id=party.id,
                                      legal_entity_id=options.legal_entity_id, note=note)
    if deal.stage in {"calc", "approval"}:
        inquiry_review.mark_imported_review(s, actor, inquiry.id)
    elif deal.stage == "declined":
        inquiry_review.close_inquiry(s, actor, inquiry.id, outcome=InquiryOutcome.CLIENT_DECLINED,
                                     reason="Перенесено из CRM, стадия «Отказ»")
    return inquiry


def _deal(s, actor, deal, parties, parties_by_name, users, types, mapping, options, report):
    target = "orders" if deal.stage in ORDER_STAGES else "inquiries"
    link = _link(s, "deal", deal.id)
    if link:
        kind = link.status
        _compare(link, deal, report, kind, deal.number)
        if kind != target:
            report.note(kind, "stage_moved_after_import", deal.number, "stage")
        report.counts[kind]["linked"] += 1
        return link.local_id if kind == "orders" else None
    if deal.customer_id in parties:
        party_id = parties[deal.customer_id]
        if party_id is None:
            raise _RowProblem("customer_failed")
        party = s.get(Counterparty, party_id)
    else:
        party = _party(s, actor, deal.client, parties_by_name, report)
    owner_id = users.get(mapping.resolve(deal.owner))
    if deal.owner.strip() and owner_id is None:
        report.note(target, "owner_unmapped", deal.number, "owner")
    first_day = (deal.history[0][0] if deal.history else None) or options.import_day
    number = options.number_prefix + str(deal.number)
    kind = types.get(_key(deal.order_type))
    if kind is not None and kind.archived:
        report.note("order_types", "order_type_archived", deal.number, "orderType")
    if target == "orders":
        if deal.order_type.strip() and kind is None:
            raise _RowProblem("order_type_failed")
        type_id = kind.id if kind is not None and not kind.archived else None
        entity = _create_order(s, actor, options, deal, party.id, number, first_day, owner_id, type_id, report)
    else:
        entity = _create_inquiry(s, actor, options, deal, party, number, first_day)
    _save_link(s, "deal", deal, entity.id, target, str(deal.number))
    report.counts[target]["created"] += 1
    return entity.id if target == "orders" else None


def _crm_accounts():
    return select(MoneyAccount).where(
        MoneyAccount.name == ACCOUNT_NAME, MoneyAccount.kind == AccountKind.CASH,
        MoneyAccount.number.is_(None), MoneyAccount.bank_code.is_(None))


def _existing_receipts(s, external_ids):
    return dict(s.execute(select(MoneyOperation.external_id, MoneyOperation.account_id).where(
        MoneyOperation.account_id.in_(_crm_accounts().with_only_columns(MoneyAccount.id)),
        MoneyOperation.external_id.in_(external_ids))).all())


def _receipt_inputs(s, deal, order, options, report):
    result = []
    for payment in deal.payments:
        for receipt in payment.receipts:
            if order is None:
                report.note("receipts", "receipt_without_order", deal.number, outcome="skipped")
                continue
            day = receipt.date or options.import_day
            external_id = "crm:" + receipt.id
            if not 0 < receipt.amount < 10**12 or len(external_id) > 128:
                raise _RowProblem("invalid_receipt")
            vat = q2(receipt.amount * order.vat_rate / (1 + order.vat_rate))
            operation = accounts.OperationInput(day, MoneyDirection.IN, receipt.amount, external_id, vat_amount=vat)
            result.append((operation, order.id))
    if result and order.legal_entity_id != options.legal_entity_id:
        ids = {op.external_id for op, _ in result}
        if ids.difference(_existing_receipts(s, ids)):
            raise _RowProblem("receipt_entity_mismatch")
    return result


def _receipts(s, actor, legal_entity_id, pending, source_doc, report):
    if not pending:
        return
    ids = [op.external_id for op, _ in pending]
    existing = _existing_receipts(s, ids)
    linked_accounts = set(existing.values())
    targets = {}
    operations = []
    for op, order_id in pending:
        if op.external_id not in existing:
            operations.append(op)
            targets[op.external_id] = order_id
            continue
        report.counts["receipts"]["linked"] += 1
    if operations:
        days = [op.day for op in operations]
        start, end = min(days), max(days)
        account = s.scalar(_crm_accounts().where(
            MoneyAccount.legal_entity_id == legal_entity_id,
            MoneyAccount.opened_on <= start, MoneyAccount.closed_on >= end,
        ).order_by(MoneyAccount.id).limit(1))
        if account is None:
            account = accounts.create_account(s, actor, name=ACCOUNT_NAME, kind=AccountKind.CASH,
                                              legal_entity_id=legal_entity_id, opened_on=start, closed_on=end)
            report.counts["accounts"]["created"] += 1
        else:
            linked_accounts.add(account.id)
        batch = accounts.import_statement(s, actor, account.id, period_start=start, period_end=end,
                                         operations=operations, source_doc=source_doc)
        for op in batch.created:
            allocation = accounts.AllocationInput(op.amount, MoneyCategory.CLIENT_RECEIPT, targets[op.external_id])
            accounts.allocate_operation(s, actor, op.id, [allocation])
        report.counts["receipts"]["created"] += len(batch.created)
    report.counts["accounts"]["linked"] += len(linked_accounts)


def _reconcile(s, expected, report):
    if not expected:
        return
    totals = select(MoneyAllocation.order_id, func.sum(MoneyAllocation.amount)).join(
        MoneyOperation, MoneyAllocation.operation_id == MoneyOperation.id
    ).where(MoneyAllocation.order_id.in_(expected), MoneyAllocation.category == MoneyCategory.CLIENT_RECEIPT,
            MoneyOperation.account_id.in_(_crm_accounts().with_only_columns(MoneyAccount.id)),
            MoneyOperation.direction == MoneyDirection.IN,
            MoneyOperation.external_id.startswith("crm:")).group_by(MoneyAllocation.order_id)
    allocated = dict(s.execute(totals).all())
    for order_id, (number, amount) in expected.items():
        gap = amount - allocated.get(order_id, 0)
        if gap:
            report.note("receipts", "receipt_amount_mismatch", number, "amount", gap)


def import_backup(s: Session, actor: Actor, backup: CrmBackup, owner_map: OwnerMap, options: ImportOptions) -> ImportReport:
    report = ImportReport(by_crm_stage=dict(Counter(d.stage for d in backup.deals)))
    report.items.extend(ReportItem(p.code, p.deal_number, p.field) for p in backup.problems)
    with frame(s, reason="Перенос из CRM", source_doc=backup.source_doc), acting(s, actor, action="crm.import"):
        # Два запуска не должны одновременно выбрать отсутствующую ссылку или создать две кассы.
        s.execute(text("SELECT pg_advisory_xact_lock(hashtext('bulat.crm.import'))"))
        parties_by_name = defaultdict(list)
        for party_id, name in s.execute(select(Counterparty.id, Counterparty.name)):
            parties_by_name[_key(name)].append(party_id)
        parties = _customers(s, actor, backup, parties_by_name, report)
        types = _types(s, actor, backup, owner_map, report)
        users = dict(s.execute(select(User.login, User.id).where(User.active.is_(True), User.role.in_(OFFICE))).all())
        pending = []
        expected = {}
        catalog_names = {item.id: item.name for item in backup.material_catalog}
        for deal in backup.deals:
            row = ImportReport()
            try:
                with s.begin_nested():
                    order_id = _deal(s, actor, deal, parties, parties_by_name, users, types, owner_map, options, row)
                    order = s.get(Order, order_id) if order_id is not None else None
                    receipts = _receipt_inputs(s, deal, order, options, row)
                    if deal.materials:
                        named_materials = tuple(
                            material if material.name.strip() else
                            replace(material, name=catalog_names.get(material.material_id, ""))
                            for material in deal.materials
                        )
                        row.items.extend(import_deal_materials(
                            s, actor, order, replace(deal, materials=named_materials), options.import_day,
                            counts=row.counts["materials"],
                        ))
            except ROW_ERRORS as exc:
                target = "orders" if deal.stage in ORDER_STAGES else "inquiries"
                report.note(target, "deal_failed", deal.number, _error_code(exc), outcome="skipped")
            else:
                pending.extend(receipts)
                if order_id is not None:
                    expected[order_id] = (deal.number, sum((op.amount for op, _ in receipts), Decimal(0)))
                report.merge(row)
        _receipts(s, actor, options.legal_entity_id, pending, backup.source_doc, report)
        _reconcile(s, expected, report)
    return report
