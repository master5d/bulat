import json
from datetime import date
from decimal import Decimal as D
from hashlib import sha256

import pytest
from sqlalchemy import func, select

from bulat.crm_import.mapping import OwnerMap
from bulat.crm_import.report import render_json, render_text
from bulat.db.base import Base
from bulat.db.models import (
    Counterparty, ExternalLink, Inquiry, JournalEntry, MoneyAccount, MoneyAllocation,
    MoneyOperation, MoneyStatement, Order, OrderType, PaymentStage, User,
)
from bulat.domain import AccountKind, MoneyCategory, MoneyDirection
from bulat.errors import InquiryIncomplete
from bulat.services import accounts
from bulat.services.inquiry_review import submit_inquiry
from bulat.services.invoices import stage_amounts
from bulat.services.order_types import add_order_type, set_order_type_archived
from bulat.services.profit import profit_report
from bulat.services.reports import order_economics_on
from bulat.services.settings import create_counterparty, create_legal_entity, set_started_on
from bulat.services.users import deactivate_user
from crm_fixture import rounded_plans, run_import, sample, setup_import, single_order
from factories import SYS, make_coefficients, make_section, make_user


def counts(session):
    return {t.name: session.scalar(select(func.count()).select_from(t)) for t in Base.metadata.tables.values()}


def rows(session, model, key):
    return {getattr(row, key): row for row in session.scalars(select(model))}


def items(report, code):
    return [item for item in report.items if item.code == code]


def test_deals_customers_owners_and_types(session):
    setup = setup_import(session)
    data = sample()
    existing = create_counterparty(session, SYS, name="   зАКАЗЧИК-1 ")
    data["deals"][6]["owner"] = "Тест-Неизвестный"
    report = run_import(session, setup, data)
    inquiries = rows(session, Inquiry, "number")
    orders = rows(session, Order, "number")
    assert {n: i.status.value for n, i in inquiries.items()} == {
        "CRM-1": "draft", "CRM-2": "review", "CRM-3": "review", "CRM-8": "draft",
    }
    assert inquiries["CRM-8"].outcome.value == "client_declined"
    assert inquiries["CRM-1"].inquiry_date == date(2026, 12, 17)
    assert inquiries["CRM-2"].inquiry_date == setup[1].import_day
    assert inquiries["CRM-3"].client_name == "Тест-Цех"
    for field in ("stage", "note", "owner", "due", "orderType", "amount"):
        assert str(data["deals"][1][field]) in inquiries["CRM-2"].note
    with pytest.raises(InquiryIncomplete):
        submit_inquiry(session, SYS, inquiries["CRM-1"].id)
    assert {n: o.status.value for n, o in orders.items()} == {
        "CRM-4": "active", "CRM-5": "active", "CRM-6": "active", "CRM-7": "closed", "CRM-9": "closed",
    }
    users = rows(session, User, "login")
    types = rows(session, OrderType, "name")
    assert set(types) == {d["orderType"] for d in data["deals"]} | {"Тест-Запасной"}
    for number, login in [(4, "demo-first"), (5, "demo-first"), (6, "demo-second"), (7, None)]:
        order = orders[f"CRM-{number}"]
        assert order.ready_by == order.estimate_date == date(2026, 12, 24)
        assert order.responsible_user_id == (users[login].id if login else None)
        assert order.order_type_id == types[data["deals"][number - 1]["orderType"]].id
    assert orders["CRM-4"].counterparty_id == existing.id
    assert len([p for p in rows(session, Counterparty, "id").values()
                if p.name.strip().casefold() == "заказчик-1"]) == 1
    assert len(items(report, "customer_linked_existing")) == len(items(report, "customer_archived_skipped")) == 1
    assert [i.deal_number for i in items(report, "owner_unmapped")] == [7]
    links = rows(session, ExternalLink, "external_id")
    assert links["demo-customer-3"].local_id == orders["CRM-7"].counterparty_id
    assert session.get(Counterparty, links["demo-customer-3"].local_id).requisites["phone"] == data["customers"][2]["phone"]
    assert "demo-customer-4" not in links
    for raw in data["customers"][:3] + data["deals"]:
        link = links[raw["id"]]
        assert link.system == link.organization_id == "shop-crm"
        assert {key: link.data[key] for key in raw} == raw
        if "number" in raw:
            assert link.number == str(raw["number"])
    assert report.by_crm_stage == {d["stage"]: 2 if d["stage"] == "closed" else 1 for d in data["deals"]}


def test_plans_and_receipts(session):
    setup = setup_import(session)
    data = sample()
    plan = data["deals"][3]["payments"]
    plan[0]["amount"] = "380.05"
    plan.append(dict(id="demo-balance", name="Тест-Остаток", amount="380.05", receipts=[]))
    data["deals"][4]["payments"] = [dict(id="demo-over", name="Тест-Этап", amount="800")]
    report = run_import(session, setup, data)
    orders = rows(session, Order, "number")
    assert orders["CRM-4"].price_net == D("633.42")
    stages = list(session.scalars(select(PaymentStage).order_by(PaymentStage.position)))
    for number, total, expected in [(4, "760.10", ["380.05", "380.05"]), (9, "940", ["600", "340"])]:
        plan = [p for p in stages if p.order_id == orders[f"CRM-{number}"].id]
        assert sum(p.share for p in plan) == 1
        assert [(D(total) * p.share).quantize(D(".01")) for p in plan] == list(map(D, expected))
    remainder, = [p for p in stages if p.order_id == orders["CRM-9"].id and p.position == 1]
    assert (remainder.name, remainder.due_date) == ("Остаток (в CRM не задан)", None)
    assert [(i.deal_number, i.amount_gap) for i in items(report, "payment_plan_incomplete")] == [(9, D("340"))]
    assert [i.deal_number for i in items(report, "payment_plan_exceeds")] == [5]
    assert {i.deal_number for i in items(report, "payment_plan_missing")} == {6, 7}
    assert {p.order_id for p in stages} == {orders["CRM-4"].id, orders["CRM-9"].id}
    account = session.scalars(select(MoneyAccount)).one()
    assert (account.name, account.kind.value, account.legal_entity_id, account.number) == (
        "Перенесено из CRM", "cash", setup[1].legal_entity_id, None)
    statement = session.scalars(select(MoneyStatement)).one()
    operations = rows(session, MoneyOperation, "external_id")
    assert set(operations) == {"crm:demo-receipt-2", "crm:demo-receipt-3"}
    allocations = rows(session, MoneyAllocation, "operation_id")
    for suffix, number, amount in [(2, 9, "600"), (3, 4, "760.10")]:
        op = operations[f"crm:demo-receipt-{suffix}"]
        allocation = allocations[op.id]
        assert (op.statement_id, op.account_id, op.direction.value) == (statement.id, account.id, "in")
        assert (allocation.order_id, allocation.category.value) == (orders[f"CRM-{number}"].id, "client_receipt")
        assert allocation.amount == op.amount == D(amount)
    assert [i.deal_number for i in items(report, "receipt_without_order")] == [1]


def test_vat_excluded(session):
    report = run_import(session, setup_import(session), sample(), vat_included=False, number_prefix="D-")
    assert rows(session, Order, "number")["D-4"].price_net == D("760.10")
    assert (4, D("152.02")) in [(i.deal_number, i.amount_gap) for i in items(report, "payment_plan_incomplete")]


def test_duplicate_customer_name_keeps_each_deal(session):
    setup, data = setup_import(session), sample()
    first, second = data["customers"][:2]
    second["name"] = "  " + first["name"].upper() + "  "
    existing = create_counterparty(session, SYS, name=first["name"])
    data["customers"] = [first, second]
    data["deals"] = data["deals"][3:5]
    report = run_import(session, setup, data)
    assert len(items(report, "customer_duplicate_name")) == 1
    assert len(items(report, "customer_linked_existing")) == 1
    links = rows(session, ExternalLink, "external_id")
    orders = rows(session, Order, "number")
    assert orders["CRM-4"].counterparty_id == links[first["id"]].local_id == existing.id
    assert orders["CRM-5"].counterparty_id == links[second["id"]].local_id != existing.id
    before = counts(session)
    assert run_import(session, setup, data).counts["customers"]["linked"] == 2
    assert counts(session) == before


def test_long_customer_fields_keep_originals_and_deal(session):
    setup, data = setup_import(session), single_order()
    customer = data["customers"][0]
    customer.update(contact="А" * 256, phone="0" * 256, note="Б" * 2001)
    report = run_import(session, setup, data)
    assert sorted(i.field for i in items(report, "customer_field_too_long")) == ["contact", "note", "phone"]
    link = rows(session, ExternalLink, "external_id")[customer["id"]]
    assert rows(session, Order, "number")["CRM-4"].counterparty_id == link.local_id
    reqs = session.get(Counterparty, link.local_id).requisites
    for source, target in [("contact", "contact_name"), ("phone", "phone"), ("note", "note")]:
        assert link.data[source] == customer[source]
        assert target not in reqs


def test_profit_preserves_cash_coverage_and_nets_receipt_vat(session):
    setup, data = setup_import(session), single_order()
    start, end = date(2025, 6, 1), date(2025, 6, 30)
    set_started_on(session, SYS, date(2025, 7, 1))
    for kind, value in [(AccountKind.BANK, "60"), (AccountKind.CASH, "30")]:
        account = accounts.create_account(session, SYS, name=kind.value, kind=kind,
                                          number="0001" if kind == AccountKind.BANK else None,
                                          legal_entity_id=setup[1].legal_entity_id)
        op, = accounts.import_statement(session, SYS, account.id, period_start=start, period_end=end,
                                        operations=[accounts.OperationInput(start, MoneyDirection.IN,
                                                                            D(value), vat_amount=D(0))]).created
        accounts.allocate_operation(session, SYS, op.id, [accounts.AllocationInput(D(value), MoneyCategory.CLIENT_RECEIPT)])
    before = profit_report(session, date(2026, 12, 25))
    assert before.base.per_month == 90 and not before.base.without_cash
    run_import(session, setup, data)
    after = profit_report(session, date(2026, 12, 25))
    assert after.base == before.base
    assert after.month.operating_profit == D("633.42")
    assert after.month.vat_unknown == 0
    crm = rows(session, MoneyAccount, "name")["Перенесено из CRM"]
    assert crm.opened_on == crm.closed_on == date(2026, 12, 21)
    assert crm.legal_entity_id == setup[1].legal_entity_id


def test_import_without_receipts_creates_no_account(session):
    setup, data = setup_import(session), single_order()
    data["deals"][0]["payments"] = []
    run_import(session, setup, data)
    assert not rows(session, MoneyAccount, "id")


def test_linked_order_cannot_book_new_receipt_to_another_entity(session):
    setup, data = setup_import(session), single_order()
    other = create_legal_entity(session, SYS, name="Тест-второе юрлицо", vat_mode="usn")
    run_import(session, setup, data)
    before = counts(session)
    repeat = run_import(session, setup, data, legal_entity_id=other.id, vat_rate=D(0))
    assert repeat.counts["receipts"]["linked"] == 1
    data["deals"][0]["payments"][0]["receipts"].append(dict(id="demo-extra", amount="12"))
    report = run_import(session, setup, data, legal_entity_id=other.id, vat_rate=D(0))
    assert [(item.deal_number, item.field) for item in items(report, "deal_failed")] == [(4, "receipt_entity_mismatch")]
    assert counts(session) == before


def test_old_active_order_economics_uses_earliest_coefficients(session):
    setup, data = setup_import(session), single_order()
    coefficients = make_coefficients(session)
    deal = data["deals"][0]
    deal["due"] = "2025-12-31"
    report = run_import(session, setup, data)
    order = rows(session, Order, "number")["CRM-4"]
    economics = order_economics_on(session, order.id, setup[1].import_day)
    assert economics.margin_forecast == order.price_net
    assert order.estimate_date == coefficients.valid_from
    assert order.ready_by == date(2025, 12, 31)
    assert rows(session, ExternalLink, "external_id")[deal["id"]].data["due"] == deal["due"]
    assert [i.deal_number for i in items(report, "estimate_date_clamped")] == [4]


def test_rounded_plans_persist_and_report_actual_amounts(session):
    setup = setup_import(session)
    data, expected = rounded_plans()
    report = run_import(session, setup, data, vat_rate=D(0))
    orders = rows(session, Order, "number")
    links = rows(session, ExternalLink, "external_id")
    precision = [i for i in json.loads(json.dumps(render_json(report)))["items"]
                 if i["code"] == "payment_plan_precision"]
    assert len(precision) == len(expected)
    for deal, (amounts, maximum, total) in zip(data["deals"], expected, strict=True):
        order = orders[f"CRM-{deal['number']}"]
        stages = list(session.scalars(select(PaymentStage).where(PaymentStage.order_id == order.id)
                                     .order_by(PaymentStage.position)))
        actual = stage_amounts(session, order)
        assert [actual[stage.id] for stage in stages] == list(map(D, amounts))
        assert sum(actual.values()) == D(deal["amount"])
        names = [p["name"] for p in deal["payments"]]
        if deal is data["deals"][0]:
            names.append("Остаток (в CRM не задан)")
        assert [stage.name for stage in stages] == names
        assert links[deal["id"]].data["payments"] == deal["payments"]
        item, = [i for i in precision if i["deal_number"] == deal["number"]]
        assert (item["affected_stages"], D(item["max_deviation"]), D(item["total_deviation"])) == (
            2, D(maximum), D(total))
    assert [(i.deal_number, i.amount_gap) for i in items(report, "payment_plan_incomplete")] == [(4, D("3400"))]
    assert report.counts["stages"]["discrepancies"] == len(expected)
    assert "6000.02" not in render_text(report)
    before = counts(session)
    repeat = run_import(session, setup, data, vat_rate=D(0))
    assert repeat.counts["stages"] == dict(created=0, linked=0, skipped=0, discrepancies=0)
    assert counts(session) == before


def test_archived_type_preserves_orders_and_source(session):
    setup, data = setup_import(session), sample()
    data["deals"] = [data["deals"][4], data["deals"][8]]
    kind = add_order_type(session, SYS, name=data["deals"][0]["orderType"].upper())
    set_order_type_archived(session, SYS, kind.id, archived=True)
    report = run_import(session, setup, data)
    assert not items(report, "deal_failed")
    assert report.counts["order_types"]["linked"] == 0
    assert [i.deal_number for i in items(report, "order_type_archived")] == [5, 9]
    orders = rows(session, Order, "number")
    links = rows(session, ExternalLink, "external_id")
    for deal in data["deals"]:
        assert orders[f"CRM-{deal['number']}"].order_type_id is None
        assert links[deal["id"]].data["orderType"] == deal["orderType"]
    assert kind.archived


def test_ambiguous_customer_skips_dependent_order(session):
    setup, data = setup_import(session), sample()
    customer = data["customers"][0]
    first = create_counterparty(session, SYS, name=customer["name"])
    second = create_counterparty(session, SYS, name="  " + customer["name"].upper())
    data["customers"] = [customer]
    data["deals"] = [data["deals"][3]]
    report = run_import(session, setup, data)
    assert [i.field for i in items(report, "customer_failed")] == ["customer_ambiguous"]
    assert [i.field for i in items(report, "deal_failed")] == ["customer_failed"]
    assert set(rows(session, Counterparty, "id")) == {first.id, second.id}
    assert not rows(session, ExternalLink, "external_id")
    assert not rows(session, Order, "number")


def test_mapped_inactive_and_nonoffice_owners(session):
    (mapping, options), data = setup_import(session), sample()
    deactivate_user(session, SYS, "demo-first")
    master = make_user(session, "demo-master", "master", section_id=make_section(session).id)
    data["deals"] = [data["deals"][3], data["deals"][5]]
    first, second = data["deals"]
    mapping = OwnerMap({first["owner"]: "demo-first", second["owner"]: master.login}, mapping.extra_order_types)
    report = run_import(session, (mapping, options), data)
    assert [(i.deal_number, i.field) for i in items(report, "owner_unmapped")] == [(4, "owner"), (6, "owner")]
    orders = rows(session, Order, "number")
    links = rows(session, ExternalLink, "external_id")
    for deal in data["deals"]:
        assert orders[f"CRM-{deal['number']}"].responsible_user_id is None
        assert links[deal["id"]].data["owner"] == deal["owner"]


def test_party_name_lookup_after_deal_rollback(session):
    setup, data = setup_import(session), sample()
    data["customers"] = []
    data["deals"] = data["deals"][3:6]
    first, second, third = data["deals"]
    first["payments"][0]["receipts"][0]["amount"] = 0
    second["client"] = first["client"].upper()
    third["client"] = " " + first["client"] + " "
    report = run_import(session, setup, data)
    assert [i.deal_number for i in items(report, "deal_failed")] == [first["number"]]
    orders = rows(session, Order, "number")
    party, = session.scalars(select(Counterparty))
    assert [orders[f"CRM-{d['number']}"].counterparty_id for d in (second, third)] == [party.id, party.id]
    assert report.counts["customers"] == dict(created=1, linked=1, skipped=0, discrepancies=0)


def test_repeat_and_changed_fields(session):
    setup, data = setup_import(session), sample()
    run_import(session, setup, data)
    before = counts(session)
    data["deals"][3]["amount"] = 760.1
    repeat = run_import(session, setup, data)
    assert not items(repeat, "changed_in_crm")
    assert counts(session) == before
    data["deals"][3].update(title="Тест-Изменение", amount=800)
    data["deals"][0]["stage"] = "work"
    changed = run_import(session, setup, data)
    assert {(i.deal_number, i.field) for i in items(changed, "changed_in_crm") if i.deal_number == 4} == {
        (4, "title"), (4, "amount")}
    assert [i.deal_number for i in items(changed, "stage_moved_after_import")] == [1]
    assert counts(session) == before
    assert rows(session, Order, "number")["CRM-4"].title == "Тест-Изделие-4"
    assert rows(session, ExternalLink, "external_id")["demo-deal-4"].data["amount"] == "760.10"
    assert "CRM-1" in rows(session, Inquiry, "number")


def test_dry_run_journal_and_report(session):
    setup, data = setup_import(session), sample()
    session.commit()
    before = counts(session)
    old_entries = set(rows(session, JournalEntry, "id"))
    dry = run_import(session, setup, data)
    session.rollback()
    assert counts(session) == before
    report = run_import(session, setup, data)
    session.commit()
    assert dry.counts == report.counts
    assert report.counts["orders"]["created"] == 5
    assert report.counts["inquiries"]["created"] == 4
    entries = [e for e in rows(session, JournalEntry, "id").values() if e.id not in old_entries]
    assert "crm.import" in {e.action for e in entries}
    digest = sha256(json.dumps(data).encode()).hexdigest()[:12]
    assert all(e.reason == "Перенос из CRM" and digest in e.source_doc for e in entries)
    output = render_text(report)
    assert "payment_plan_incomplete" in output
    def strings(value):
        if isinstance(value, str) and value:
            yield value
        elif isinstance(value, (dict, list)):
            for v in value.values() if isinstance(value, dict) else value:
                yield from strings(v)
    # Исходные имена, даты, заметки и денежные значения в stdout не выводятся.
    for value in strings(data):
        if value not in report.by_crm_stage and value not in {"client", "stock", "кг", "м"}:
            assert value not in output
    payload = json.loads(json.dumps(render_json(report)))
    assert any(i["code"] == "payment_plan_incomplete" and i["deal_number"] == 9 and D(i["amount_gap"]) == 340
               for i in payload["items"])


def test_failed_deal_does_not_abort_other_rows(session):
    setup = setup_import(session)
    entity = create_legal_entity(session, SYS, name="Демо без НДС", tax_id="0012345673",
                                 tax_branch_code="001601001", vat_mode="usn")
    report = run_import(session, setup, sample(), legal_entity_id=entity.id)
    assert {(i.deal_number, i.field) for i in items(report, "deal_failed")} == {
        (number, "invalid_vat_rate") for number in (4, 5, 6, 7, 9)}
    assert len(rows(session, Inquiry, "id")) == 4
    assert not rows(session, Order, "id")
    assert report.counts["orders"]["created"] == 0
    assert not rows(session, MoneyOperation, "id")


def test_failed_receipt_rolls_back_created_deal_and_its_counts(session):
    data = sample()
    data["deals"][3]["payments"][0]["receipts"][0]["amount"] = 0
    report = run_import(session, setup_import(session), data)
    assert [i.deal_number for i in items(report, "deal_failed")] == [4]
    assert "CRM-4" not in rows(session, Order, "number")
    assert "demo-deal-4" not in rows(session, ExternalLink, "external_id")
    assert set(rows(session, MoneyOperation, "external_id")) == {"crm:demo-receipt-2"}
    assert report.counts["orders"]["created"] == 4
    assert report.counts["stages"]["created"] == 2


def test_reconcile_removed_and_new_receipts_on_linked_orders(session):
    setup, data = setup_import(session), sample()
    run_import(session, setup, data)
    data["deals"][3]["payments"][0]["receipts"] = []
    extra_payment = data["deals"][8]["payments"][0]
    extra_payment["receipts"].append(dict(id="demo-receipt-extra", amount="12.34"))
    report = run_import(session, setup, data, vat_rate=D(0))
    assert [(i.deal_number, i.amount_gap) for i in items(report, "receipt_amount_mismatch")] == [(4, D("-760.10"))]
    assert report.counts["receipts"]["created"] == 1
    assert set(rows(session, MoneyOperation, "external_id")) == {
        "crm:demo-receipt-2", "crm:demo-receipt-3", "crm:demo-receipt-extra"}
    extra = rows(session, MoneyOperation, "external_id")["crm:demo-receipt-extra"]
    assert extra.vat_amount == D("2.06")  # Ставка сохранённого заказа.
    account = session.get(MoneyAccount, extra.account_id)
    assert account.opened_on == account.closed_on == setup[1].import_day
    assert run_import(session, setup, data).counts["receipts"]["created"] == 0
