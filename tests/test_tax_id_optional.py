"""План 40: ИНН контрагента и юрлица необязателен — нехватка ИНН предупреждает, но не блокирует."""

import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect, select, text

from bulat.country.ru import complete_inn
from bulat.country.ru.elba.client import ElbaClient, ElbaError
from bulat.country.ru.elba.sync import export_invoice
from bulat.db.models import Counterparty, ExternalLink, JournalEntry, LegalEntity
from bulat.demo.materials import seed_materials
from bulat.domain import AccountKind, MoneyCategory, MoneyDirection, OfferStatus
from bulat.errors import DemoRefused, InvalidTaxBranchCode, InvalidTaxId
from bulat.offers.requisites import missing_counterparty, missing_legal, warnings_counterparty, warnings_legal
from bulat.services import invoices as invoices_service
from bulat.services.accounts import OperationInput, allocations_of, create_account
from bulat.services.allocation import create_rule, import_and_allocate
from bulat.services.offers import OfferUpdate, create_offer, issue_offer, update_offer, warnings_for_issue
from bulat.services.orders import create_order
from bulat.services.readiness import offer_readiness
from bulat.services.settings import (
    create_counterparty,
    create_legal_entity,
    set_counterparty_requisites,
    set_legal_requisites,
    upsert_shop,
)
from elba_stub import ElbaStub
from factories import SYS, make_bank_account, make_counterparty, make_legal_entity, make_shop
from test_offer_requisites import FULL_LEGAL_REQUISITES
from test_offers import (  # noqa: F401 — фикстуры КП
    OFFICE_ACTOR,
    _create_priced_inquiry,
    confirmed_inquiry,
    counterparty,
    legal_entity,
    offer_tariffs,
    office,
    reviewer,
)
from test_inquiries import state
from test_inquiry_review import confirm, submit


DAY = date(2026, 11, 2)
# Вымышленные ИНН демо — с «00».
OTHER_CLIENT = complete_inn("002222222")


# --- Сервис настроек ---------------------------------------------------------

@pytest.mark.parametrize("blank", [None, "", "   "])
def test_counterparty_without_tax_id_is_stored_as_null(session, blank):
    make_shop(session)
    counterparty = create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=blank)
    session.flush()
    session.expire_all()
    stored = session.get(Counterparty, counterparty.id)
    assert stored.tax_id is None
    assert stored.tax_branch_code is None
    entry = session.scalars(
        select(JournalEntry).where(JournalEntry.action == "counterparty.create", JournalEntry.entity_id == str(counterparty.id))
    ).one()
    assert entry.after["tax_id"] is None


@pytest.mark.parametrize("blank", [None, "", "  "])
def test_legal_entity_without_tax_id_is_stored_as_null(session, blank):
    make_shop(session)
    entity = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=blank, tax_branch_code=blank, vat_mode="usn")
    session.flush()
    session.expire_all()
    stored = session.get(LegalEntity, entity.id)
    assert stored.tax_id is None
    assert stored.tax_branch_code is None
    assert session.scalars(
        select(JournalEntry).where(JournalEntry.action == "legal_entity.create", JournalEntry.entity_id == str(entity.id))
    ).one().after["tax_id"] is None


def test_nonempty_invalid_tax_id_still_refused(session):
    make_shop(session)
    with pytest.raises(InvalidTaxId):
        create_counterparty(session, SYS, name="Клиент Демо", tax_id="0098765430")
    with pytest.raises(InvalidTaxId):
        create_counterparty(session, SYS, name="Клиент Демо", tax_id="abc")
    with pytest.raises(InvalidTaxId):
        create_legal_entity(session, SYS, name="ООО Демо", tax_id="0012345674", tax_branch_code="001601001", vat_mode="vat")


def test_tax_id_is_trimmed_before_check(session):
    make_shop(session)
    counterparty = create_counterparty(session, SYS, name="Клиент Демо", tax_id="  0098765437 ")
    assert counterparty.tax_id == "0098765437"


def test_tax_branch_code_without_tax_id(session):
    make_shop(session)
    with pytest.raises(InvalidTaxBranchCode):
        create_counterparty(session, SYS, name="Клиент Демо", tax_id=None, tax_branch_code="плохой")
    with pytest.raises(InvalidTaxBranchCode):
        create_legal_entity(session, SYS, name="ООО Демо", tax_id=None, tax_branch_code="плохой", vat_mode="vat")
    counterparty = create_counterparty(session, SYS, name="Клиент Демо", tax_id="", tax_branch_code="001601001")
    assert (counterparty.tax_id, counterparty.tax_branch_code) == (None, "001601001")
    entity = create_legal_entity(session, SYS, name="ООО Демо", tax_id=None, tax_branch_code="001601001", vat_mode="vat")
    assert (entity.tax_id, entity.tax_branch_code) == (None, "001601001")


def test_ten_digit_legal_tax_id_still_requires_branch_code(session):
    make_shop(session)
    with pytest.raises(InvalidTaxBranchCode):
        create_legal_entity(session, SYS, name="ООО Демо", tax_id="0012345673", tax_branch_code="", vat_mode="vat")


# --- API ---------------------------------------------------------------------

def test_api_creates_counterparty_and_legal_entity_without_tax_id(client, session):
    make_shop(session)
    cp = client.post("/api/v1/counterparties", json={"name": "Клиент без ИНН Демо"})
    assert cp.status_code == 201, cp.text
    assert cp.json()["tax_id"] is None
    cp_blank = client.post("/api/v1/counterparties", json={"name": "Клиент Демо-2", "tax_id": "  ", "tax_branch_code": ""})
    assert cp_blank.status_code == 201, cp_blank.text
    assert (cp_blank.json()["tax_id"], cp_blank.json()["tax_branch_code"]) == (None, None)
    legal = client.post("/api/v1/legal-entities", json={"name": "ООО Без ИНН Демо", "tax_id": None, "vat_mode": "usn"})
    assert legal.status_code == 201, legal.text
    assert legal.json()["tax_id"] is None

    listed = client.get("/api/v1/counterparties").json()
    assert {row["name"]: row["tax_id"] for row in listed} == {"Клиент без ИНН Демо": None, "Клиент Демо-2": None}
    assert [row["tax_id"] for row in client.get("/api/v1/legal-entities").json()] == [None]

    bad = client.post("/api/v1/counterparties", json={"name": "Клиент Демо", "tax_id": "0098765430"})
    assert bad.status_code == 422
    assert bad.json()["error"] == "invalid_tax_id"


# --- Реквизиты, готовность ---------------------------------------------------

def test_requisites_report_tax_id_as_warning_only():
    from types import SimpleNamespace

    legal = SimpleNamespace(name="ООО Демо", tax_id=None, requisites=dict(FULL_LEGAL_REQUISITES))
    assert missing_legal(legal) == []
    assert warnings_legal(legal) == ["tax_id"]
    cp = SimpleNamespace(name="Клиент Демо", tax_id="  ", requisites={"address": "г. Демо"})
    assert missing_counterparty(cp) == []
    assert warnings_counterparty(cp) == ["tax_id"]
    full = SimpleNamespace(name="Клиент Демо", tax_id="0098765437", requisites={"address": "г. Демо"})
    assert warnings_counterparty(full) == []
    nameless = SimpleNamespace(name=" ", tax_id=None, requisites={})
    assert missing_counterparty(nameless) == ["name", "address"]


def test_readiness_warns_about_legal_tax_id_without_blocking(session):
    make_shop(session)
    entity = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=None, vat_mode="usn")
    set_legal_requisites(session, SYS, entity.id, FULL_LEGAL_REQUISITES)
    report = offer_readiness(session)
    assert "legal_requisites_incomplete" not in [item["code"] for item in report["items"]]
    assert report["warnings"] == [{
        "code": "legal_tax_id_missing", "scope": "legal_entity",
        "entity_id": str(entity.id), "entity_name": entity.name, "missing": ["tax_id"],
        "where": "/legal-entities", "what": "ИНН юрлица не указан: документы выйдут без ИНН",
    }]


def test_readiness_api_carries_warnings(client, session):
    make_shop(session)
    legal = client.post("/api/v1/legal-entities", json={"name": "ООО Без ИНН Демо", "vat_mode": "usn"})
    assert legal.status_code == 201, legal.text
    report = client.get("/api/v1/settings/offer-readiness").json()
    assert [item["code"] for item in report["warnings"]] == ["legal_tax_id_missing"]
    incomplete = next(item for item in report["items"] if item["code"] == "legal_requisites_incomplete")
    assert "tax_id" not in incomplete["missing"]


# --- Выпуск КП -----------------------------------------------------------------

@pytest.fixture
def no_tax_parties(session):
    make_shop(session)
    entity = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=None, vat_mode="vat")
    set_legal_requisites(session, SYS, entity.id, FULL_LEGAL_REQUISITES)
    counterparty = create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=None)
    set_counterparty_requisites(session, SYS, counterparty.id, {"address": "г. Демо, ул. Заводская, д. 5"})
    session.flush()
    return entity, counterparty


def test_offer_issues_without_tax_ids_and_carries_warnings(office, reviewer, session, offer_tariffs, no_tax_parties, client):
    entity, counterparty = no_tax_parties
    path = _create_priced_inquiry(office, number="OFF-NOTAX", legal_entity_id=entity.id, counterparty_id=counterparty.id)
    submit(office, path)
    confirm(reviewer, path, state(reviewer, path))
    offer = create_offer(session, OFFICE_ACTOR, UUID(path.rsplit("/", 1)[1]))
    offer = update_offer(session, OFFICE_ACTOR, offer.id, OfferUpdate(
        revision=offer.revision, price_net=D(offer.snapshot["quote"]["total_min"]),
        vat_rate=D("0.20"), valid_until=date(2026, 12, 31), payment_terms=[{"share": "100", "days": 0}],
    ))
    assert warnings_for_issue(session, offer) == ["legal.tax_id", "counterparty.tax_id"]

    payload = client.get(f"/api/v1/offers/{offer.id}").json()
    assert payload["missing"] == []
    assert payload["warnings"] == ["legal.tax_id", "counterparty.tax_id"]

    issued = issue_offer(session, OFFICE_ACTOR, offer.id)
    assert issued.status is OfferStatus.ISSUED
    assert issued.snapshot["parties"]["counterparty"]["tax_id"] is None


def test_offer_with_tax_ids_has_no_warnings(client, session, confirmed_inquiry):
    offer = create_offer(session, OFFICE_ACTOR, confirmed_inquiry[0])
    assert warnings_for_issue(session, offer) == []
    assert client.get(f"/api/v1/offers/{offer.id}").json()["warnings"] == []


# --- Сопоставление платежей ----------------------------------------------------

def _order_with_no_tax_client(session, number="NT-1"):
    entity = make_legal_entity(session)
    counterparty = create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=None)
    order = create_order(
        session, SYS, number=number, legal_entity_id=entity.id, counterparty_id=counterparty.id,
        title="Заказ без ИНН", price_net=D("1000"), vat_rate=D("0.20"), estimate_date=DAY,
    )
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("1200"), issued_on=DAY)
    return entity, invoices_service.issue_invoice(session, SYS, draft.id)


def _op(amount, *, tax_id=None, purpose=None):
    return OperationInput(DAY, MoneyDirection.IN, D(amount), counterparty_tax_id=tax_id, purpose=purpose)


def test_payment_never_matches_invoice_of_counterparty_without_tax_id(session):
    entity, invoice = _order_with_no_tax_client(session)
    account = make_bank_account(session, entity)
    purpose = f"Оплата по счету № {invoice.number}"
    result, report = import_and_allocate(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[
            _op("1200", tax_id=None, purpose=purpose),
            _op("1200", tax_id="", purpose=purpose),
            _op("1200", tax_id=OTHER_CLIENT, purpose=purpose),
            _op("1200", tax_id=OTHER_CLIENT),
        ],
    )
    assert report.by_rules == 0
    rows = allocations_of(session, [operation.id for operation in result.created])
    assert all(rows[operation.id] == [] for operation in result.created)


def test_rule_with_tax_id_ignores_operation_without_tax_id(session):
    entity, _ = _order_with_no_tax_client(session, number="NT-2")
    account = make_bank_account(session, entity)
    create_rule(session, SYS, name="Аренда", category=MoneyCategory.RENT, counterparty_tax_id=OTHER_CLIENT)
    result, report = import_and_allocate(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[_op("500", tax_id=None, purpose="Аренда")],
    )
    assert report.by_rules == 0


def test_legal_entity_without_tax_id_is_not_own_transfer_marker(session):
    make_shop(session)
    no_tax = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=None, vat_mode="usn")
    account = make_bank_account(session, no_tax)
    result, report = import_and_allocate(
        session, SYS, account.id, period_start=DAY, period_end=DAY,
        operations=[_op("700", tax_id=None, purpose="Поступление")],
    )
    assert report.by_rules == 0


# --- Эльба ---------------------------------------------------------------------

def _issued_invoice_for(session, entity, counterparty, number):
    order = create_order(
        session, SYS, number=number, legal_entity_id=entity.id, counterparty_id=counterparty.id,
        title="Заказ Демо", price_net=D("10000.00"), vat_rate=D("0.20"), estimate_date=date(2026, 11, 1),
    )
    draft = invoices_service.create_invoice(session, SYS, order.id, amount=D("12000.00"), issued_on=date(2026, 11, 5))
    return invoices_service.issue_invoice(session, SYS, draft.id)


def test_elba_export_without_counterparty_tax_id_creates_contractor_by_name(session):
    entity = make_legal_entity(session)
    counterparty = create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=None)
    invoice = _issued_invoice_for(session, entity, counterparty, "E-NT-1")
    stub = ElbaStub()
    org = stub.add_organization(inn=entity.tax_id, kpp=entity.tax_branch_code)
    # Чужой контрагент в Эльбе: пустой фильтр поиска вернул бы его — с ним связывать нельзя.
    stranger = stub.add_contractor(org["id"], name="Чужой Демо", inn=OTHER_CLIENT, kpp=None)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)

    export_invoice(session, SYS, invoice.id, elba)

    contractors = stub.contractors[org["id"]]
    assert len(contractors) == 2
    created = next(c for c in contractors if c["id"] != stranger["id"])
    assert created["name"] == counterparty.name
    assert not created.get("inn")
    link = session.scalars(select(ExternalLink).where(ExternalLink.kind == "contractor")).one()
    assert link.external_id == created["id"]
    # Поиск без ИНН идёт только по имени — пустого фильтра (он вернул бы всех) нет (план 40, задача 4).
    searches = [json.loads(r["body"]) for r in stub.requests if r["url"].endswith("/contractors/search")]
    assert searches and all(body.get("filter") == {"name": counterparty.name} for body in searches)


def test_elba_export_without_legal_tax_id_is_refused_with_clear_code(session):
    make_shop(session)
    entity = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=None, vat_mode="vat")
    invoice = _issued_invoice_for(session, entity, make_counterparty(session), "E-NT-2")
    stub = ElbaStub()
    stub.add_organization(inn=None, kpp=None)
    elba = ElbaClient("https://elba.example", stub.api_key, transport=stub)
    with pytest.raises(ElbaError) as exc_info:
        export_invoice(session, SYS, invoice.id, elba)
    assert exc_info.value.code == "elba_organization_not_found"
    assert exc_info.value.detail == {"reason": "tax_id_missing"}
    assert session.scalars(select(ExternalLink)).all() == []


# --- Демо ------------------------------------------------------------------------

def test_demo_materials_refuse_shop_without_tax_ids(session):
    from datetime import time

    upsert_shop(session, SYS, name="Демо-цех", timezone="Europe/Moscow", unpaid_breaks=[(time(12), time(13))])
    entity = create_legal_entity(session, SYS, name="ООО Без ИНН Демо", tax_id=None, vat_mode="usn")
    create_account(session, SYS, name="Расчётный счёт ООО", kind=AccountKind.BANK, legal_entity_id=entity.id,
                   number="00702810000000000001")
    create_counterparty(session, SYS, name="Клиент без ИНН Демо", tax_id=None)
    with pytest.raises(DemoRefused):
        seed_materials(session)


# --- Миграция --------------------------------------------------------------------

def test_tax_id_optional_migration_roundtrip(pg_server):
    pg_server.psql("CREATE DATABASE bulat_mig17;")
    url = pg_server.get_uri("bulat_mig17").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    engine = create_engine(url)

    def nullable():
        with engine.connect() as conn:
            inspector = inspect(conn)
            return tuple(
                next(c for c in inspector.get_columns(table) if c["name"] == "tax_id")["nullable"]
                for table in ("counterparties", "legal_entities")
            )

    try:
        command.upgrade(config, "0016")
        assert nullable() == (False, False)
        for _ in range(2):
            command.upgrade(config, "0017")
            assert nullable() == (True, True)
            command.downgrade(config, "0016")
            assert nullable() == (False, False)
        command.upgrade(config, "0017")
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO counterparties (id, name, tax_id) VALUES (:id, 'Клиент Демо', NULL)"), {"id": uuid4()})
        with pytest.raises(Exception, match="tax_id"):
            command.downgrade(config, "0016")
        assert nullable() == (True, True)
    finally:
        engine.dispose()
