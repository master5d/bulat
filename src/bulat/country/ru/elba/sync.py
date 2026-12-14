"""Синхронизация счетов, актов, УПД и ленты новостей Контур.Эльбы (D8, D9)."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.country.ru import RU
from bulat.country.ru.elba.client import ElbaClient, ElbaError
from bulat.db.models import Counterparty, ExternalLink, Invoice, LegalEntity, MoneyAccount, Order
from bulat.domain import AccountKind, InvoiceStatus
from bulat.errors import BulatError, InvoiceNotIssued, NotFound
from bulat.journal import Actor, acting
from bulat.money import q2


class ElbaSyncError(ElbaError, BulatError):
    """Отказ синхронизации с Эльбой, совместимый одновременно с ElbaError и BulatError."""

    def __init__(self, code: str, detail: dict[str, Any] | None = None, *, http_status: int = 422):
        self.code = code
        self.detail = dict(detail) if detail else None
        self.http_status = http_status
        Exception.__init__(self, code, self.detail)


@dataclass(frozen=True)
class PollOutcome:
    news: int
    bills: int


_VAT_RATE_MAP: dict[Decimal, str] = {
    Decimal("0.20"): "nds20",
    Decimal("0.22"): "nds22",
    Decimal("0.10"): "nds10",
    Decimal("0.05"): "nds5",
    Decimal("0.00"): "nds0",
}


def _map_nds_rate(vat_mode: str, vat_rate: Decimal) -> tuple[bool, str]:
    with_nds = RU.is_vat_payer(vat_mode)
    if not with_nds:
        return False, "withoutNds"
    nds_rate = _VAT_RATE_MAP.get(Decimal(vat_rate))
    if nds_rate is None:
        raise ElbaSyncError("elba_vat_rate_unsupported", http_status=422)
    return True, nds_rate


def _find_link(s: Session, kind: str, local_id: UUID, organization_id: str | None = None) -> ExternalLink | None:
    stmt = select(ExternalLink).where(
        ExternalLink.system == "elba",
        ExternalLink.kind == kind,
        ExternalLink.local_id == local_id,
    )
    if organization_id is not None:
        stmt = stmt.where(ExternalLink.organization_id == organization_id)
    return s.scalars(stmt).one_or_none()


def _resolve_organization(
    s: Session, client: ElbaClient, legal_entity: LegalEntity
) -> tuple[str, ExternalLink | None]:
    existing = _find_link(s, "organization", legal_entity.id)
    if existing is not None:
        return existing.external_id, None

    if not legal_entity.tax_id:
        # Организацию в Эльбе ищем только по ИНН: без него сравнение NULL с NULL связало бы чужую.
        raise ElbaSyncError("elba_organization_not_found", {"reason": "tax_id_missing"}, http_status=422)
    orgs = client.organizations()
    target_kpp = legal_entity.tax_branch_code or None
    for org in orgs:
        if org.get("inn") == legal_entity.tax_id and (org.get("kpp") or None) == target_kpp:
            org_id = str(org["id"])
            link = ExternalLink(
                system="elba",
                kind="organization",
                local_id=legal_entity.id,
                external_id=org_id,
                organization_id=org_id,
                data={},
            )
            return org_id, link

    raise ElbaSyncError("elba_organization_not_found", http_status=422)


def _resolve_contractor(
    s: Session, client: ElbaClient, org_id: str, counterparty: Counterparty
) -> tuple[str, ExternalLink | None]:
    existing = _find_link(s, "contractor", counterparty.id, organization_id=org_id)
    if existing is not None:
        return existing.external_id, None

    tax_id = counterparty.tax_id or None
    if tax_id:
        found = client.search_contractors(org_id, inn=tax_id, kpp=counterparty.tax_branch_code)
    else:
        # Без ИНН пустой фильтр вернул бы всех контрагентов организации — ищем по имени. Связь контрагента пишется в базу
        # вместе с документом и откатывается при сбое шага, а контрагент в Эльбе остаётся: без этого поиска повтор
        # заводил бы дубль. Берём только точное имя и только контрагента без ИНН (тёзка с ИНН — другое лицо).
        name = counterparty.name.strip()
        found = [
            row for row in client.search_contractors(org_id, name=name)
            if (row.get("name") or "").strip().casefold() == name.casefold() and not row.get("inn")
        ]
    if found:
        contractor_id = str(found[0]["id"])
    else:
        body: dict[str, Any] = {"name": counterparty.name}
        if tax_id is not None:
            body["inn"] = tax_id
            if counterparty.tax_branch_code is not None:
                body["kpp"] = counterparty.tax_branch_code
        try:
            created = client.create_contractor(org_id, body)
            contractor_id = str(created["id"])
        except ElbaError as err:
            if err.code != "elba_conflict" or tax_id is None:
                raise
            retry = client.search_contractors(org_id, inn=counterparty.tax_id, kpp=counterparty.tax_branch_code)
            if not retry:
                raise
            contractor_id = str(retry[0]["id"])

    link = ExternalLink(
        system="elba",
        kind="contractor",
        local_id=counterparty.id,
        external_id=contractor_id,
        organization_id=org_id,
        data={},
    )
    return contractor_id, link


def _match_bank_account_id(s: Session, client: ElbaClient, org_id: str, legal_entity_id: UUID) -> str | None:
    local_numbers = {
        num
        for num in s.scalars(
            select(MoneyAccount.number).where(
                MoneyAccount.legal_entity_id == legal_entity_id,
                MoneyAccount.kind == AccountKind.BANK,
            )
        ).all()
        if num
    }
    if not local_numbers:
        return None
    for acc in client.bank_accounts(org_id):
        if not acc.get("closed", False) and acc.get("accountNumber") in local_numbers:
            return str(acc["id"])
    return None


def _sync_document(
    s: Session,
    actor: Actor,
    invoice_id: UUID,
    client: ElbaClient | None,
    *,
    kind: str,
    action: str,
) -> ExternalLink:
    invoice = s.get(Invoice, invoice_id)
    if invoice is None:
        raise NotFound()
    if invoice.status != InvoiceStatus.ISSUED:
        raise InvoiceNotIssued()

    existing_doc = _find_link(s, kind, invoice.id)
    if existing_doc is not None:
        return existing_doc

    if client is None:
        raise ElbaSyncError("elba_disabled", http_status=422)

    legal_entity = s.get(LegalEntity, invoice.legal_entity_id)
    counterparty = s.get(Counterparty, invoice.counterparty_id)
    order = s.get(Order, invoice.order_id)
    if legal_entity is None or counterparty is None or order is None:
        raise NotFound()

    with_nds, nds_rate = _map_nds_rate(legal_entity.vat_mode, Decimal(order.vat_rate))

    try:
        org_id, new_org_link = _resolve_organization(s, client, legal_entity)
        contractor_id, new_contractor_link = _resolve_contractor(s, client, org_id, counterparty)
        bank_account_id = _match_bank_account_id(s, client, org_id, legal_entity.id)

        product_name = f"Оплата по заказу {order.number}: {order.title}"[:2000]
        item: dict[str, Any] = {
            "productName": product_name,
            "unitName": "усл.",
            "quantity": 1,
            "price": float(invoice.amount),
            "ndsRate": nds_rate,
        }
        if kind == "upd":
            item["productType"] = "service"

        body: dict[str, Any] = {
            "number": invoice.number,
            "date": invoice.issued_on.isoformat(),
            "contractorId": contractor_id,
            "sumsWithNDS": True,
            "warehouseItems": [item],
        }
        if bank_account_id is not None:
            body["bankAccountId"] = bank_account_id

        if kind == "bill":
            body["withNDS"] = with_nds
            created = client.create_bill(org_id, body)
            doc_status: str | None = "notPaid"
            doc_paid: Decimal | None = Decimal("0.00")
        elif kind == "act":
            body["withNDS"] = with_nds
            created = client.create_act(org_id, body)
            doc_status = None
            doc_paid = None
        elif kind == "upd":
            upd_status = "status1" if with_nds else "status2"
            body["status"] = upd_status
            created = client.create_upd(org_id, body)
            doc_status = upd_status
            doc_paid = None
        else:
            raise ValueError(f"Unsupported kind: {kind}")
    except ElbaSyncError:
        raise
    except ElbaError as err:
        raise ElbaSyncError(err.code, err.detail or None, http_status=err.http_status) from None

    now = datetime.now(timezone.utc)
    doc_link = ExternalLink(
        system="elba",
        kind=kind,
        local_id=invoice.id,
        external_id=str(created["id"]),
        organization_id=org_id,
        number=invoice.number,
        status=doc_status,
        paid=doc_paid,
        data={},
        updated_at=now,
    )
    with acting(s, actor, action=action):
        if new_org_link is not None:
            new_org_link.updated_at = now
            s.add(new_org_link)
        if new_contractor_link is not None:
            new_contractor_link.updated_at = now
            s.add(new_contractor_link)
        s.add(doc_link)
        s.flush()
    return doc_link


def export_invoice(s: Session, actor: Actor, invoice_id: UUID, client: ElbaClient | None) -> ExternalLink:
    return _sync_document(s, actor, invoice_id, client, kind="bill", action="invoice.export")


def create_act(s: Session, actor: Actor, invoice_id: UUID, client: ElbaClient | None) -> ExternalLink:
    return _sync_document(s, actor, invoice_id, client, kind="act", action="invoice.act.create")


def create_upd(s: Session, actor: Actor, invoice_id: UUID, client: ElbaClient | None) -> ExternalLink:
    return _sync_document(s, actor, invoice_id, client, kind="upd", action="invoice.upd.create")


def poll_news(
    s: Session,
    client: ElbaClient,
    *,
    actor: Actor = Actor("system", "elba"),
) -> PollOutcome:
    org_links = list(
        s.scalars(
            select(ExternalLink)
            .where(ExternalLink.system == "elba", ExternalLink.kind == "organization")
            .order_by(ExternalLink.id)
        ).all()
    )
    if not org_links:
        return PollOutcome(news=0, bills=0)

    total_news = 0
    updated_bills = 0
    now = datetime.now(timezone.utc)
    org_updates: list[tuple[ExternalLink, dict[str, Any]]] = []
    bill_updates: list[tuple[ExternalLink, str | None, Decimal | None]] = []

    try:
        for org_link in org_links:
            org_id = org_link.external_id
            data = dict(org_link.data or {})
            changed = False
            if not data.get("subscribed"):
                client.subscribe_news(org_id)
                data["subscribed"] = True
                changed = True

            offset = int(data.get("offset", 0))
            last_news_id = int(data.get("last_news_id", 0))
            max_seen_id = last_news_id

            while True:
                batch = client.news(org_id, offset=offset, limit=100)
                if not batch:
                    break
                offset += len(batch)
                data["offset"] = offset
                changed = True
                for item in batch:
                    item_id = item.get("id")
                    if isinstance(item_id, int):
                        if item_id <= last_news_id:
                            continue
                        if item_id > max_seen_id:
                            max_seen_id = item_id
                    total_news += 1
                    if item.get("newsType") == "billPaymentNews":
                        content = item.get("newsContent") or {}
                        bill_ext_id = content.get("billId")
                        if isinstance(bill_ext_id, str):
                            bill_link = s.scalars(
                                select(ExternalLink).where(
                                    ExternalLink.system == "elba",
                                    ExternalLink.kind == "bill",
                                    ExternalLink.organization_id == org_id,
                                    ExternalLink.external_id == bill_ext_id,
                                )
                            ).first()
                            if bill_link is not None:
                                status_val = content.get("billStatus")
                                paid_raw = content.get("relatedPaymentsSum")
                                paid_val = q2(Decimal(str(paid_raw))) if paid_raw is not None else bill_link.paid
                                bill_updates.append(
                                    (
                                        bill_link,
                                        status_val if isinstance(status_val, str) else bill_link.status,
                                        paid_val,
                                    )
                                )
                                updated_bills += 1
                if max_seen_id > last_news_id:
                    data["last_news_id"] = max_seen_id
                    changed = True
                if len(batch) < 100:
                    break

            if changed:
                org_updates.append((org_link, data))
    except ElbaSyncError:
        raise
    except ElbaError as err:
        raise ElbaSyncError(err.code, err.detail or None, http_status=err.http_status) from None

    if org_updates or bill_updates:
        with acting(s, actor, action="elba.sync", reason=f"news={total_news} bills={updated_bills}"):
            for org_link, new_data in org_updates:
                org_link.data = new_data
                org_link.updated_at = now
            for bill_link, new_status, new_paid in bill_updates:
                bill_link.status = new_status
                bill_link.paid = new_paid
                bill_link.updated_at = now
            s.flush()

    return PollOutcome(news=total_news, bills=updated_bills)


__all__ = [
    "ElbaSyncError",
    "PollOutcome",
    "create_act",
    "create_upd",
    "export_invoice",
    "poll_news",
]
