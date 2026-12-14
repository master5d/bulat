from copy import deepcopy
from datetime import date, datetime, timezone
from decimal import Decimal

import pytest
from sqlalchemy import event, func, select

from bulat.db.models import (
    JournalEntry,
    LegalEntity,
    Operation,
    OperationRate,
    ShopSettings,
    TonnageTariff,
)
from bulat.journal import acting
from bulat.quoting.model import OperationMode
from bulat.services.materials import set_material_rules
from bulat.services.quote_refs import add_operation_rate, add_tariff, create_operation
from bulat.services.readiness import offer_readiness
from bulat.services.settings import create_legal_entity, set_legal_requisites
from factories import SYS, make_shop


SHOP_CODES = [
    "tariffs_empty",
    "operations_empty",
    "material_rules_empty",
    "legal_entity_none",
]
SHOP_PATHS = [
    "/settings/tariffs",
    "/settings/operations",
    "/settings/material-rules",
    "/legal-entities",
]
LEGAL_MISSING = [
    "address", "bank_name", "bank_account", "bik", "signer_name", "signer_title",
]
FULL_REQUISITES = {
    "address": "г. Демо, ул. Примерная, д. 1",
    "bank_name": "Демо-Банк",
    "bank_account": "00702810000000000001",
    "bik": "004525001",
    "signer_name": "Демо Подписант",
    "signer_title": "Директор",
}


def codes(report):
    return [item["code"] for item in report["items"]]


def add_entity(session, name="ООО Демо"):
    return create_legal_entity(
        session, SYS, name=name, tax_id="0012345673",
        tax_branch_code="001601001", vat_mode="vat",
    )


def configure_calculation(session):
    add_tariff(
        session, SYS, product_type="Демо-балка", class_name="Демо-класс",
        description=None, valid_from=date(2026, 1, 1), price_per_t=Decimal("0"),
    )
    operation = create_operation(
        session, SYS, name="Демо-обработка", mode=OperationMode.PER_PIECE,
    )
    add_operation_rate(
        session, SYS, operation_id=operation.id, valid_from=date(2026, 1, 1),
        hour_price=Decimal("0"), default_minutes=Decimal("0"),
    )
    set_material_rules(session, SYS, {"default": {"kerf_mm": 3}})


def assert_item_shape(item):
    assert set(item) == {
        "code", "scope", "entity_id", "entity_name", "missing", "where", "what",
    }
    assert isinstance(item["what"], str) and item["what"].strip()
    assert any("а" <= char.lower() <= "я" for char in item["what"])


def test_new_shop_has_four_items_in_order(session):
    make_shop(session)
    report = offer_readiness(session)
    assert set(report) == {"ready", "items", "warnings"}
    assert report["warnings"] == []
    assert report["ready"] is False
    assert codes(report) == SHOP_CODES
    assert [item["where"] for item in report["items"]] == SHOP_PATHS
    for item in report["items"]:
        assert_item_shape(item)
        assert item["scope"] == "shop"
        assert item["entity_id"] is None
        assert item["entity_name"] is None
        assert item["missing"] == []


def test_report_without_shop_settings_row_is_not_an_error(session):
    # Совсем пустая база: настроек цеха ещё нет — отчёт строится, а не отвечает 404.
    report = offer_readiness(session)
    assert report["ready"] is False
    assert codes(report) == SHOP_CODES


def test_tariff_removes_only_tariffs_item_even_if_future_and_zero(session):
    make_shop(session)
    before = offer_readiness(session)
    add_tariff(
        session, SYS, product_type="Демо-балка", class_name="Демо-класс",
        description=None, valid_from=date(2099, 1, 1), price_per_t=Decimal("0"),
    )
    assert offer_readiness(session) == {"ready": False, "items": before["items"][1:], "warnings": []}


def test_operation_requires_at_least_one_rate(session):
    make_shop(session)
    before = offer_readiness(session)
    operation = create_operation(
        session, SYS, name="Демо-обработка", mode=OperationMode.PER_PIECE,
    )
    assert offer_readiness(session) == before
    add_operation_rate(
        session, SYS, operation_id=operation.id, valid_from=date(2099, 1, 1),
        hour_price=Decimal("0"), default_minutes=Decimal("0"),
    )
    assert offer_readiness(session) == {
        "ready": False,
        "items": [item for item in before["items"] if item["code"] != "operations_empty"],
        "warnings": [],
    }


@pytest.mark.parametrize("rules", [
    {"default": {"kerf_mm": 3}},
    {"rules": [{"group": "Демо-профиль"}]},
])
def test_material_rules_remove_only_materials_item(session, rules):
    make_shop(session)
    before = offer_readiness(session)
    set_material_rules(session, SYS, rules)
    assert offer_readiness(session) == {
        "ready": False,
        "items": [item for item in before["items"] if item["code"] != "material_rules_empty"],
        "warnings": [],
    }


def test_empty_normalized_material_rules_still_need_configuration(session):
    make_shop(session)
    before = offer_readiness(session)
    set_material_rules(session, SYS, {})
    assert offer_readiness(session) == before


@pytest.mark.parametrize(("requisites", "missing"), [
    ({}, LEGAL_MISSING),
    ({"address": FULL_REQUISITES["address"], "bank_name": FULL_REQUISITES["bank_name"]},
     ["bank_account", "bik", "signer_name", "signer_title"]),
    (FULL_REQUISITES, []),
])
def test_legal_requisites_report_exact_missing_fields(session, requisites, missing):
    make_shop(session)
    entity = add_entity(session)
    set_legal_requisites(session, SYS, entity.id, requisites)
    report = offer_readiness(session)
    assert report["ready"] is False
    assert codes(report)[:3] == SHOP_CODES[:3]
    assert "legal_entity_none" not in codes(report)
    if not missing:
        assert len(report["items"]) == 3
    else:
        assert len(report["items"]) == 4
        item = report["items"][-1]
        assert_item_shape(item)
        assert {key: value for key, value in item.items() if key != "what"} == {
            "code": "legal_requisites_incomplete", "scope": "legal_entity",
            "entity_id": str(entity.id), "entity_name": entity.name,
            "missing": missing, "where": f"/legal-entities/{entity.id}/requisites",
        }


def test_missing_legal_identity_is_also_reported(session):
    make_shop(session)
    entity = add_entity(session)
    with acting(session, SYS):
        entity.name = " "
        entity.tax_id = ""
        session.flush()
    assert offer_readiness(session)["items"][-1]["missing"] == ["name", *LEGAL_MISSING]


def test_only_archived_entity_does_not_satisfy_legal_entity_requirement(session):
    make_shop(session)
    entity = add_entity(session)
    with acting(session, SYS):
        entity.archived_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        session.flush()
    assert codes(offer_readiness(session)) == SHOP_CODES


def test_entities_follow_shop_items_in_name_and_id_order(session):
    make_shop(session)
    entities = [add_entity(session, name) for name in ("Я Демо", "А Демо", "А Демо")]
    archived = add_entity(session, "Б Архив Демо")
    with acting(session, SYS):
        archived.archived_at = datetime(2026, 1, 1, tzinfo=timezone.utc)
        session.flush()
    report = offer_readiness(session)
    assert codes(report) == [*SHOP_CODES[:3], *["legal_requisites_incomplete"] * 3]
    assert [item["entity_id"] for item in report["items"][3:]] == [
        str(entity.id) for entity in sorted(entities, key=lambda entity: (entity.name, entity.id))
    ]


def test_fully_configured_shop_is_ready(session):
    make_shop(session)
    configure_calculation(session)
    entity = add_entity(session)
    set_legal_requisites(session, SYS, entity.id, FULL_REQUISITES)
    assert offer_readiness(session) == {"ready": True, "items": [], "warnings": []}


def test_readiness_is_repeatable_and_does_not_write(session):
    make_shop(session)
    configure_calculation(session)
    for name in ("А Демо", "Б Демо", "В Демо", "Г Демо", "Д Демо"):
        add_entity(session, name)
    tables = [model.__table__ for model in (
        ShopSettings, TonnageTariff, Operation, OperationRate, LegalEntity, JournalEntry,
    )]

    def snapshot():
        return [
            (session.scalar(select(func.count()).select_from(table)),
             deepcopy(session.execute(select(table).order_by(*table.primary_key.columns)).mappings().all()))
            for table in tables
        ]

    before = snapshot()
    statements = []

    def record_sql(connection, cursor, statement, parameters, context, executemany):
        statements.append(statement)

    connection = session.connection()
    event.listen(connection, "before_cursor_execute", record_sql)
    try:
        first = offer_readiness(session)
        first_statements = list(statements)
        statements.clear()
        second = offer_readiness(session)
        second_statements = list(statements)
    finally:
        event.remove(connection, "before_cursor_execute", record_sql)

    assert first == second
    assert snapshot() == before
    assert not session.new and not session.dirty and not session.deleted
    for invocation in (first_statements, second_statements):
        assert invocation
        assert all(statement.lstrip().upper().startswith("SELECT") for statement in invocation)
        assert len(invocation) <= 4  # Запросы не умножаются на число юрлиц.


def test_readiness_does_not_autoflush_pending_changes(session):
    shop = make_shop(session)
    before = offer_readiness(session)
    shop.name = "Несохранённое демо-имя"
    pending = TonnageTariff(
        product_type="Демо-балка", class_name="Демо-класс", valid_from=date(2026, 1, 1),
        price_per_t=Decimal("0"),
    )
    session.add(pending)
    try:
        assert offer_readiness(session) == before
        assert shop in session.dirty
        assert pending in session.new
        assert pending.id is None
    finally:
        session.expunge(pending)
        session.expire(shop)
