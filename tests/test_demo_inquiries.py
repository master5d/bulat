from collections import defaultdict
from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy import func, select

from bulat.api.schemas import InquiryUpdate
from bulat.cli import main
from bulat.db.models import (
    AllocationRule, Counterparty, Inquiry, InquiryCuttingPlan, InquiryFile, InquiryIntake, InquiryPart, JournalEntry,
    LegalEntity, MoneyOperation, Offer, Operation, OperationRate, Order, TonnageTariff,
)
from bulat.db.session import make_session_factory
from bulat.demo.kmd_package import demo_rules, part_rows
from bulat.domain import InquiryStatus, OfferStatus
from bulat.journal import Actor
from bulat.quoting.model import OperationMode
from bulat.services import inquiries, inquiry_review, quote_refs
from bulat.services.inquiries import inquiry_state
from bulat.services.inquiry_intake import intake_state
from bulat.services.materials import material_rules
from bulat.services.offers import missing_for_issue
from factories import make_shop
from test_demo_materials import TODAY, _cli_database

_SEED_INQUIRIES = ["demo", "inquiries", "--budget", "0"]
_DISPATCHER = Actor("human", "dispatcher")


@pytest.fixture
def cli_session(pg_server, monkeypatch, request):
    def open_database(name):
        url = _cli_database(pg_server, name)
        monkeypatch.setenv("BULAT_DATABASE_URL", url)
        session = make_session_factory(url)()
        request.addfinalizer(session.get_bind().dispose)
        request.addfinalizer(session.close)
        return session

    return open_database


@pytest.mark.parametrize("foreign_shop", [False, True], ids=["empty", "foreign"])
def test_demo_inquiries_cli_refuses_other_databases(cli_session, capsys, foreign_shop):
    session = cli_session(f"bulat_demo_inquiries_refused_{int(foreign_shop)}")
    if foreign_shop:
        make_shop(session)
        session.commit()
    capsys.readouterr()  # Отделяем вывод миграций от stderr команды.
    assert main(["demo", "inquiries"]) == 2
    assert capsys.readouterr().err.strip() == "demo_refused"
    assert session.scalars(select(Inquiry)).all() == []
    assert session.scalars(select(TonnageTariff)).all() == []


def _counts(session):
    return {
        model: session.scalar(select(func.count()).select_from(model))
        for model in (
            Inquiry, InquiryPart, InquiryCuttingPlan, InquiryFile, InquiryIntake, Offer,
            TonnageTariff, Operation, OperationRate, Order, JournalEntry,
        )
    }


def _assert_seed_skipped(session, capsys):
    counts = _counts(session)
    ids = list(session.scalars(select(Inquiry.id)))
    states = {inquiry_id: inquiry_state(session, inquiry_id) for inquiry_id in ids}
    session.rollback()
    capsys.readouterr()

    code = main(_SEED_INQUIRIES)
    captured = capsys.readouterr()
    assert (code, captured.out.strip(), captured.err) == (
        0, "уже наполнено: заявки уже есть, засев пропущен", "",
    )
    assert _counts(session) == counts
    assert {inquiry_id: inquiry_state(session, inquiry_id) for inquiry_id in ids} == states


def test_demo_inquiries_cli_seeds_complete_quotes_once(cli_session, capsys):
    session = cli_session("bulat_demo_inquiries_cli")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    capsys.readouterr()
    for budget in ("-1", "nan", "inf", "abc"):
        assert main(["demo", "inquiries", "--budget", budget]) == 2
        assert capsys.readouterr().err.strip() == "cutting_budget_invalid"

    assert main(_SEED_INQUIRIES) == 0
    assert capsys.readouterr().out.strip() == "inquiries=2"
    ids = {row.status.value: row.id for row in session.scalars(select(Inquiry))}
    counts = _counts(session)
    assert counts[Inquiry] == 2 and set(ids) == {"confirmed", "draft"}
    states = {status: inquiry_state(session, inquiry_id) for status, inquiry_id in ids.items()}
    structure, batch = states["confirmed"], states["draft"]
    assert counts[Offer] == 1
    offer = session.scalars(select(Offer)).one()
    assert offer.inquiry_id == ids["confirmed"]
    assert offer.status is OfferStatus.DRAFT
    assert offer.issued_at is None
    assert missing_for_issue(session, offer) == []
    assert Decimal(structure["quote"]["total_min"]) <= offer.price_net <= Decimal(structure["quote"]["total_max"])
    offer_entity = session.get(LegalEntity, offer.legal_entity_id)
    offer_cp = session.get(Counterparty, offer.counterparty_id)
    assert offer_entity.requisites["bank_account"].startswith("00")
    assert offer_entity.requisites["bik"].startswith("00")
    assert offer_cp.requisites["address"]
    assert counts[InquiryIntake] == counts[InquiryFile] == 1
    project = intake_state(session, ids["draft"])
    assert project["status"] == "open" and project["can_accept"] is True
    assert project["revision"] == 2
    assert project["result"] is None
    assert project["file"]["name"] == "demo-project.pdf"
    assert project["summary"]["unread_pages"] == [3]
    assert [table["title"] for table in project["tables"]] == [
        "Спецификация стали. Марка Ф1", "Спецификация стали. Марка Ф2",
    ]
    assert [(table["mark"], table["mark_count"]) for table in project["tables"]] == [("Ф1", 2), ("Ф2", 3)]
    assert all(table.get("no_mark", False) is False for table in project["tables"])
    assert [flag.code for flag in project["flags"]] == ["page_unread", "total_mismatch"]
    f2 = next(table for table in project["tables"] if table["mark"] == "Ф2")
    [mismatch] = [flag for flag in project["flags"] if flag.code == "total_mismatch"]
    assert mismatch.table == f2["id"]
    assert mismatch.blocking is False
    assert project["summary"]["blocking"] == 0
    file = session.scalars(select(InquiryFile)).one()
    expected_pdf = Path(__file__).resolve().parents[1] / "src/bulat/demo/data/demo-project.pdf"
    assert file.inquiry_id == ids["draft"] and file.content == expected_pdf.read_bytes()
    assert all(state["quote"]["complete"] is True for state in states.values())
    assert structure["metal"]["manual_amount"] is batch["metal"]["manual_amount"] is None
    created = session.scalars(select(JournalEntry).where(JournalEntry.action == "inquiry.create")).all()
    assert {entry.entity_id for entry in created} == {str(inquiry_id) for inquiry_id in ids.values()}
    assert all(entry.after["last_edited_by"] == entry.actor == "system:demo-inquiries" for entry in created)
    assert material_rules(session) == demo_rules()
    assert Decimal(structure["metal"]["markup"]) > 0
    assert structure["metal"]["mode"] == "customer"
    assert structure["metal"]["plan"]["stale"] is False
    assert structure["metal"]["need"]
    assert structure["unassigned_marks"] == []
    assert counts[InquiryPart] == len(part_rows()) and counts[InquiryCuttingPlan] == 1
    assert len(structure["positions"]) >= 2
    assert all(p["method"] == "tonnage" and p["mass_source"] == "parts" and p["marks"]
               for p in structure["positions"])
    assert {mark for p in structure["positions"] for mark in p["marks"]} == {
        mark for part in part_rows() for mark, _ in part.marks
    }
    assert structure["other_lines"]

    [position] = batch["positions"]
    assert position["method"] == "operations" and position["material_mode"] == "shop"
    assert Decimal(position["material_amount"]) > 0 and Decimal(position["fixture_amount"]) > 0
    assert len(set(position["compare_quantities"]) - {position["quantity"]}) >= 2
    assert any(Decimal(line["setup_minutes"]) > 0 for line in position["lines"])
    [priced_batch] = batch["quote"]["positions"]
    assert {line["label"] for line in priced_batch["lines"]} >= {"setup", "fixture", "per_piece_default", "loads"}
    assert [row["quantity"] for row in priced_batch["comparisons"]] == position["compare_quantities"]
    assert Decimal(batch["quote"]["metal_total"]) == Decimal(position["material_amount"])
    operations = {str(op.id): op.mode for op in session.scalars(select(Operation))}
    assert {operations[line["operation_id"]] for line in position["lines"]} == set(OperationMode)

    classes = defaultdict(set)
    for tariff in session.scalars(select(TonnageTariff)):
        classes[tariff.product_type].add(tariff.class_name)
    assert sum(len(names) >= 2 for names in classes.values()) >= 2
    tax_ids = [
        *session.scalars(select(LegalEntity.tax_id)), *session.scalars(select(Counterparty.tax_id)),
        *session.scalars(select(MoneyOperation.counterparty_tax_id)), *session.scalars(select(AllocationRule.counterparty_tax_id)),
    ]
    assert all(value.startswith("00") for value in tax_ids if value is not None)

    _assert_seed_skipped(session, capsys)


@pytest.mark.parametrize("rename_count", [1, 2], ids=["one", "both"])
def test_demo_inquiries_cli_skips_after_renumbering(cli_session, capsys, rename_count):
    session = cli_session(f"bulat_demo_inquiries_renumber_{rename_count}")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    assert main(_SEED_INQUIRIES) == 0

    rows = session.scalars(select(Inquiry).order_by(Inquiry.number).limit(rename_count)).all()
    assert len(rows) == rename_count
    for index, row in enumerate(rows, 1):
        if row.status is InquiryStatus.CONFIRMED:
            inquiry_review.reopen_inquiry(session, _DISPATCHER, row.id)
        number = f"ПЕРЕНУМЕРОВАНА-{index}"
        inquiries.update_inquiry(session, _DISPATCHER, row.id, InquiryUpdate(
            number=number, inquiry_date=row.inquiry_date, client_name=row.client_name, title=row.title,
            revision=row.revision,
            counterparty_id=row.counterparty_id, legal_entity_id=row.legal_entity_id,
            load_factor=row.load_factor, urgency_factor=row.urgency_factor,
            positions=row.positions, other_lines=row.other_lines,
        ))
        assert row.number == number
    session.commit()

    _assert_seed_skipped(session, capsys)


def test_demo_inquiries_cli_skips_database_with_manual_inquiry(cli_session, capsys):
    session = cli_session("bulat_demo_inquiries_manual")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    inquiries.create_inquiry(
        session, _DISPATCHER, number="РУЧНАЯ-ДЕМО-1", inquiry_date=TODAY,
        client_name="Вымышленный заказчик", title="Ручная заявка",
    )
    session.commit()
    counts = _counts(session)
    assert counts[Inquiry] == 1 and counts[TonnageTariff] == counts[Operation] == counts[OperationRate] == 0

    _assert_seed_skipped(session, capsys)


@pytest.mark.parametrize(("conflict", "expected_detail"), [
    ("mode", "Операция «Галтовка ушек Демо» отличается по режиму учёта."),
    ("tariff", "Тариф для «Рамы склада Демо» / «Составные узлы» на {date} отличается по цене за тонну."),
    ("hour_price", "Ставка операции «Галтовка ушек Демо» на {date} отличается по цене часа или времени по умолчанию."),
    ("default_minutes", "Ставка операции «Галтовка ушек Демо» на {date} отличается по цене часа или времени по умолчанию."),
])
def test_demo_inquiries_cli_refuses_conflicting_reference(cli_session, capsys, conflict, expected_detail):
    session = cli_session(f"bulat_demo_inquiries_conflict_{conflict}")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    effective = TODAY.replace(day=1)
    if conflict == "tariff":
        quote_refs.add_tariff(
            session, _DISPATCHER, product_type="Рамы склада Демо", class_name="Составные узлы",
            description=None, valid_from=effective, price_per_t=Decimal("15900.25"),
        )
    else:
        operation = quote_refs.create_operation(
            session, _DISPATCHER, name="Галтовка ушек Демо",
            mode=OperationMode.PER_PIECE if conflict == "mode" else OperationMode.PER_LOAD,
        )
        if conflict != "mode":
            quote_refs.add_operation_rate(
                session, _DISPATCHER, operation_id=operation.id, valid_from=effective,
                hour_price=Decimal("617.25" if conflict == "hour_price" else "1370"),
                default_minutes=Decimal("5.20" if conflict == "default_minutes" else "13.60"),
            )
    session.commit()
    counts = _counts(session)
    assert counts[Inquiry] == 0
    session.rollback()
    capsys.readouterr()

    code = main(_SEED_INQUIRIES)
    captured = capsys.readouterr()
    assert (code, captured.out, captured.err.splitlines(), _counts(session)) == (
        2, "", ["demo_refused", expected_detail.format(date=effective)], counts,
    )


def test_demo_inquiries_cli_reuses_existing_references(cli_session, capsys):
    session = cli_session("bulat_demo_inquiries_references")
    assert main(["demo", "seed", "--today", TODAY.isoformat()]) == 0
    effective = TODAY.replace(day=1)
    tariffs = [
        quote_refs.add_tariff(
            session, _DISPATCHER, product_type=product, class_name=class_name,
            description="Заведён вручную", valid_from=effective, price_per_t=price,
        )
        for product, class_name, price in (
            ("Рамы склада Демо", "Прямые узлы", Decimal("27340")),
            ("Рамы склада Демо", "Составные узлы", Decimal("32980")),
            ("Элементы связей Демо", "Один профиль", Decimal("21670")),
            ("Элементы связей Демо", "Сборные", Decimal("25810")),
        )
    ]
    drill = quote_refs.create_operation(session, _DISPATCHER, name="Сверление ушек Демо", mode=OperationMode.PER_PIECE)
    deburr = quote_refs.create_operation(session, _DISPATCHER, name="Галтовка ушек Демо", mode=OperationMode.PER_LOAD)
    rate = quote_refs.add_operation_rate(
        session, _DISPATCHER, operation_id=drill.id, valid_from=effective,
        hour_price=Decimal("1850"), default_minutes=Decimal("2.40"),
    )
    tariff_prices = {tariff.id: tariff.price_per_t for tariff in tariffs}
    drill_id, deburr_id, rate_id = drill.id, deburr.id, rate.id
    session.commit()
    counts = _counts(session)
    assert counts[Inquiry] == 0
    capsys.readouterr()

    code = main(_SEED_INQUIRIES)
    captured = capsys.readouterr()
    assert (code, captured.out.strip(), captured.err) == (0, "inquiries=2", "")
    session.rollback()

    stored_tariffs = session.scalars(select(TonnageTariff)).all()
    assert {row.id: row.price_per_t for row in stored_tariffs} == tariff_prices
    assert all(row.description == "Заведён вручную" for row in stored_tariffs)
    assert {row.id: row.mode for row in session.scalars(select(Operation))} == {
        drill_id: OperationMode.PER_PIECE, deburr_id: OperationMode.PER_LOAD,
    }
    rates = {row.operation_id: row for row in session.scalars(select(OperationRate))}
    assert set(rates) == {drill_id, deburr_id}
    assert rates[drill_id].id == rate_id
    assert rates[drill_id].hour_price == Decimal("1850")
    assert rates[drill_id].default_minutes == Decimal("2.40")
    assert rates[deburr_id].valid_from == effective
    states = [inquiry_state(session, inquiry_id) for inquiry_id in session.scalars(select(Inquiry.id))]
    assert {state["status"] for state in states} == {"confirmed", "draft"}
    assert all(state["quote"]["complete"] is True for state in states)
    batch = next(state for state in states if state["status"] == "draft")
    [position] = batch["positions"]
    assert {line["operation_id"] for line in position["lines"]} == {str(drill_id), str(deburr_id)}
    [priced_batch] = batch["quote"]["positions"]
    assert {line["label"] for line in priced_batch["lines"]} >= {"per_piece_default", "loads"}
