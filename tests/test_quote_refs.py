import json
from datetime import date
from decimal import Decimal as D
from uuid import UUID, uuid4

import pytest
from sqlalchemy import event, select

from bulat.db.models import JournalEntry, Operation, OperationRate, ShopSettings, TonnageTariff
from bulat.errors import BulatError, DuplicateReference
from bulat.quoting.model import OperationMode
from bulat.services import quote_refs
from factories import SYS, make_shop


SETTINGS = "/api/v1/settings"
TARIFF = {"product_type": "Рама", "class_name": "Лёгкая", "valid_from": "2026-01-01",
          "description": "Демо-класс", "price_per_t": "1200.50"}
OPERATION = {"name": "Обработка кромки", "mode": "per_piece"}
RATE = {"valid_from": "2026-01-01", "hour_price": "340.25", "default_minutes": "2.50"}
REFERENCE_BOUNDS = [
    ("tariffs", "price_per_t", TonnageTariff.price_per_t, "999999999999.99", "1000000000000.00", "tariff.add"),
    ("rates", "hour_price", OperationRate.hour_price, "9999999999.99", "10000000000.00", "operation_rate.add"),
    ("rates", "default_minutes", OperationRate.default_minutes, "999999.99", "1000000.00", "operation_rate.add"),
    ("load-factor", "load_factor", ShopSettings.load_factor_default, "99.9999", "100.0000", "shop.load_factor"),
]


def _post_operation(client):
    response = client.post(f"{SETTINGS}/operations", json=OPERATION)
    assert response.status_code == 201, response.text
    return response.json()


def test_owner_writes_and_office_and_agent_read(client, client_as, agent_client, session):
    make_shop(session)
    staff = client_as("staff", login="quote-office")
    agent = agent_client("quote-reader")
    assert client.get(f"{SETTINGS}/load-factor").json() == {"load_factor": "1.0000"}

    response = client.post(f"{SETTINGS}/tariffs", json=TARIFF)
    assert response.status_code == 201, response.text
    tariff = response.json()
    assert {key: tariff[key] for key in TARIFF} == TARIFF

    operation = _post_operation(client)
    assert {key: operation[key] for key in OPERATION} == OPERATION
    rates_path = f"{SETTINGS}/operations/{operation['id']}/rates"
    response = client.post(rates_path, json=RATE)
    assert response.status_code == 201, response.text
    rate = response.json()
    assert rate["operation_id"] == operation["id"]
    assert {key: rate[key] for key in RATE} == RATE

    factor = {"load_factor": "1.0375"}
    response = client.put(f"{SETTINGS}/load-factor", json=factor)
    assert (response.status_code, response.json()) == (200, factor)
    for reader in (staff, agent):
        for path, payload in (("tariffs", [tariff]), ("operations", [{**operation, "rates": [rate]}]),
                              ("load-factor", factor)):
            response = reader.get(f"{SETTINGS}/{path}")
            assert (response.status_code, response.json()) == (200, payload)

    for method, path, body in (("POST", f"{SETTINGS}/tariffs", TARIFF),
                               ("POST", f"{SETTINGS}/operations", OPERATION),
                               ("POST", rates_path, RATE), ("PUT", f"{SETTINGS}/load-factor", factor)):
        response = staff.request(method, path, json=body)
        assert (response.status_code, response.json()) == (403, {"error": "role_forbidden"})
        response = agent.request(method, path, json=body)
        assert (response.status_code, response.json()) == (403, {"error": "humans_only"})

    journal = session.execute(select(JournalEntry.action, JournalEntry.actor).where(JournalEntry.action.in_(
        ("tariff.add", "operation.create", "operation_rate.add", "shop.load_factor"),
    ))).all()
    assert sorted(journal) == [(name, "human:test") for name in
                               ("operation.create", "operation_rate.add", "shop.load_factor", "tariff.add")]


def test_references_on_uses_latest_eligible_values(session):
    first, second = date(2026, 1, 1), date(2026, 6, 1)
    key = ("Ферма", "Демо")
    operation = quote_refs.create_operation(session, SYS, name="Прогон", mode=OperationMode.PER_LOAD)
    unrated = quote_refs.create_operation(session, SYS, name="Разметка", mode=OperationMode.PER_PIECE)
    for day, price, minutes in ((second, D("20"), D("6")), (first, D("10"), D("2"))):
        quote_refs.add_tariff(session, SYS, product_type=key[0], class_name=key[1], description=None,
                             valid_from=day, price_per_t=price)
        quote_refs.add_operation_rate(session, SYS, operation_id=operation.id, valid_from=day,
                                      hour_price=price, default_minutes=minutes)

    before = quote_refs.references_on(session, date(2025, 12, 31))
    assert key not in before.tariffs
    assert before.operations[operation.id].hour_price is None
    assert before.operations[operation.id].default_minutes == D(0)
    for day, price, minutes in ((date(2026, 5, 31), D("10"), D("2")), (second, D("20"), D("6"))):
        refs = quote_refs.references_on(session, day)
        assert refs.tariffs[key] == price
        assert refs.operations[operation.id].name == "Прогон"
        assert refs.operations[operation.id].mode == OperationMode.PER_LOAD
        assert refs.operations[operation.id].hour_price == price
        assert refs.operations[operation.id].default_minutes == minutes
        assert refs.operations[unrated.id].hour_price is None
        assert refs.operations[unrated.id].default_minutes == D(0)
    assert [tariff.valid_from for tariff in quote_refs.list_tariffs(session)] == [first, second]
    rows = quote_refs.list_operations(session)
    assert [row["operation"].id for row in rows] == [operation.id, unrated.id]
    assert [rate.valid_from for rate in rows[0]["rates"]] == [first, second]
    assert rows[1]["rates"] == []


def test_references_on_reads_operations_and_rates_in_one_statement(session):
    queries = []
    event.listen(session, "do_orm_execute", queries.append)

    quote_refs.references_on(session, date(2026, 1, 1))

    assert len(queries) == 2  # Tariffs, then operations with their rates.


def test_duplicate_reference_does_not_replace_previous_value(client, session):
    operation = _post_operation(client)
    for path, original, price_field, model in (
        (f"{SETTINGS}/tariffs", TARIFF, "price_per_t", TonnageTariff),
        (f"{SETTINGS}/operations/{operation['id']}/rates", RATE, "hour_price", OperationRate),
    ):
        assert client.post(path, json=original).status_code == 201
        response = client.post(path, json={**original, price_field: "1"})
        assert (response.status_code, response.json()) == (409, {"error": "duplicate_reference"})
        row = session.scalars(select(model)).one()
        assert getattr(row, price_field) == D(original[price_field])
    assert session.scalars(select(OperationRate.operation_id)).one() == UUID(operation["id"])
    actions = ("tariff.add", "operation_rate.add")
    entries = session.scalars(select(JournalEntry.action).where(JournalEntry.action.in_(actions))).all()
    assert sorted(entries) == sorted(actions)


def test_duplicate_operation_name_over_http(client, session):
    _post_operation(client)
    response = client.post(f"{SETTINGS}/operations", json={**OPERATION, "name": f" {OPERATION['name']} "})
    assert (response.status_code, response.json()) == (409, {"error": "duplicate_reference"})
    assert session.scalars(select(Operation.name)).all() == [OPERATION["name"]]
    response = client.post(f"{SETTINGS}/operations", json={**OPERATION, "name": "Демо-гибка"})
    assert response.status_code == 201, response.text


def test_duplicate_operation_name_preserves_service_session(session):
    mode = OperationMode.PER_PIECE
    existing = quote_refs.create_operation(session, SYS, name=OPERATION["name"], mode=mode)
    with pytest.raises(DuplicateReference):
        quote_refs.create_operation(session, SYS, name=existing.name, mode=mode)
    assert session.scalars(select(Operation)).all() == [existing]
    next_operation = quote_refs.create_operation(session, SYS, name="Демо-гибка", mode=mode)
    assert next_operation.position == existing.position + 1


def test_unknown_operation(client):
    response = client.post(f"{SETTINGS}/operations/{uuid4()}/rates", json=RATE)
    assert (response.status_code, response.json()) == (404, {"error": "not_found"})


@pytest.mark.parametrize(("resource", "key", "invalid"), [
    ("tariffs", "price_per_t", "-1"),
    ("operations", "name", ""),
    ("operations", "name", "   "),
    ("rates", "hour_price", "-1"),
    ("rates", "default_minutes", "-1"),
    ("load-factor", "load_factor", "0"),
    ("load-factor", "load_factor", "-1"),
] + [(resource, key, invalid) for resource, key in (
    ("tariffs", "price_per_t"), ("rates", "hour_price"), ("rates", "default_minutes"),
    ("load-factor", "load_factor"),
) for invalid in ("NaN", "Infinity", "-Infinity")])
def test_invalid_values_are_rejected(client, session, resource, key, invalid):
    make_shop(session)
    method = "POST"
    path = f"{SETTINGS}/{resource}"
    body = {"tariffs": TARIFF, "operations": OPERATION, "rates": RATE, "load-factor": {}}[resource]
    if resource == "rates":
        operation = _post_operation(client)
        path = f"{SETTINGS}/operations/{operation['id']}/rates"
    if resource == "load-factor":
        method = "PUT"
    response = client.request(method, path, json={**body, key: invalid})
    assert response.status_code == 422, response.text
    error = response.json()
    assert error["error"] == "invalid_request"
    if invalid in ("NaN", "Infinity", "-Infinity"):
        assert [(item["loc"], item["type"]) for item in error["detail"]] == [(["body", key], "finite_number")]


REFERENCE_FIELDS = [
    ("tariffs", "price_per_t"),
    ("rates", "hour_price"),
    ("rates", "default_minutes"),
    ("load-factor", "load_factor"),
]


def _request_with_literal(client, session, resource, key, literal):
    if resource == "load-factor":
        make_shop(session)
        session.commit()
        method, path, body = "PUT", f"{SETTINGS}/load-factor", {}
    elif resource == "rates":
        operation = _post_operation(client)
        method, path, body = "POST", f"{SETTINGS}/operations/{operation['id']}/rates", RATE
    else:
        method, path, body = "POST", f"{SETTINGS}/tariffs", TARIFF
    content = json.dumps({**body, key: "@literal@"}).replace('"@literal@"', literal)
    return client.request(method, path, content=content, headers={"Content-Type": "application/json"})


def _assert_no_reference_write(session, resource):
    if resource == "load-factor":
        assert session.scalar(select(ShopSettings.load_factor_default)) == D("1")
        action = "shop.load_factor"
    else:
        model, action = {
            "tariffs": (TonnageTariff, "tariff.add"),
            "rates": (OperationRate, "operation_rate.add"),
        }[resource]
        assert session.scalars(select(model)).all() == []
    assert session.scalars(select(JournalEntry).where(JournalEntry.action == action)).all() == []


@pytest.mark.parametrize(("resource", "key", "literal"),
                         [(*field, "1.5") for field in REFERENCE_FIELDS]
                         + [("tariffs", "price_per_t", "-1e-400")])
def test_float_rejected_over_http(client, session, resource, key, literal):
    response = _request_with_literal(client, session, resource, key, literal)
    assert response.status_code == 422, response.text
    error = response.json()
    assert error["error"] == "invalid_request"
    assert [item["loc"] for item in error["detail"]] == [["body", key]]
    _assert_no_reference_write(session, resource)


@pytest.mark.parametrize("literal", ["true", "NaN", "Infinity", "-Infinity"])
def test_invalid_raw_decimal_literals(client, session, literal):
    response = _request_with_literal(client, session, "tariffs", "price_per_t", literal)
    assert response.status_code == 422, response.text
    _assert_no_reference_write(session, "tariffs")


@pytest.mark.parametrize(("resource", "key"), REFERENCE_FIELDS)
def test_integer_literal_accepted(client, session, resource, key):
    response = _request_with_literal(client, session, resource, key, "2")
    assert response.status_code == (200 if resource == "load-factor" else 201), response.text
    assert response.json()[key] == ("2.0000" if resource == "load-factor" else "2.00")


@pytest.mark.parametrize(("resource", "key", "value", "expected", "action"), [
    ("tariffs", "price_per_t", "1200.500", "1200.50", "tariff.add"),
    ("rates", "hour_price", "900.10000", "900.10", "operation_rate.add"),
    ("rates", "default_minutes", "3.000", "3.00", "operation_rate.add"),
    ("load-factor", "load_factor", "1.03750", "1.0375", "shop.load_factor"),
])
def test_trailing_zeros_accepted_over_http(client, session, resource, key, value, expected, action):
    response = _request_with_literal(client, session, resource, key, json.dumps(value))
    assert response.status_code == (200 if resource == "load-factor" else 201), response.text
    assert response.json()[key] == expected

    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == action)).one()
    column = {
        "price_per_t": TonnageTariff.price_per_t,
        "hour_price": OperationRate.hour_price,
        "default_minutes": OperationRate.default_minutes,
        "load_factor": ShopSettings.load_factor_default,
    }[key]
    assert entry.after[column.key] == str(session.scalars(select(column)).one()) == expected


def test_service_accepts_trailing_zeros(session):
    tariff = quote_refs.add_tariff(
        session, SYS, product_type="Ферма", class_name="Демо", description=None,
        valid_from=date(2026, 1, 1), price_per_t=D("1200.500"),
    )
    assert str(tariff.price_per_t) == "1200.50"


@pytest.mark.parametrize(("resource", "key"), REFERENCE_FIELDS)
def test_service_rejects_excess_scale(session, resource, key):
    day = date(2026, 1, 1)
    if resource == "load-factor":
        make_shop(session)
        call, params = quote_refs.set_load_factor_default, {"value": D("1.00005")}
    elif resource == "rates":
        operation = quote_refs.create_operation(session, SYS, name="Разметка", mode=OperationMode.PER_PIECE)
        call, params = quote_refs.add_operation_rate, {
            "operation_id": operation.id, "valid_from": day,
            "hour_price": D("20"), "default_minutes": D("2"), key: D("1.005"),
        }
    else:
        call, params = quote_refs.add_tariff, {
            "product_type": "Ферма", "class_name": "Демо", "description": None,
            "valid_from": day, "price_per_t": D("1.005"),
        }
    session.commit()
    with pytest.raises(BulatError) as error:
        call(session, SYS, **params)
    assert (error.value.http_status, error.value.code) == (422, "invalid_request")
    _assert_no_reference_write(session, resource)


@pytest.mark.parametrize(("resource", "key", "column", "maximum", "overflow", "action"), REFERENCE_BOUNDS)
def test_service_column_bounds(session, resource, key, column, maximum, overflow, action):
    day = date(2026, 1, 1)
    if resource == "load-factor":
        make_shop(session)
        call, params, key = quote_refs.set_load_factor_default, {}, "value"
    elif resource == "rates":
        operation = quote_refs.create_operation(session, SYS, name="Разметка", mode=OperationMode.PER_PIECE)
        call, params = quote_refs.add_operation_rate, {
            "operation_id": operation.id, "valid_from": day, "hour_price": D("20"), "default_minutes": D("2"),
        }
    else:
        call, params = quote_refs.add_tariff, {
            "product_type": "Ферма", "class_name": "Демо", "description": None, "valid_from": day,
        }
    session.commit()

    with pytest.raises(BulatError) as error:
        call(session, SYS, **{**params, key: D(overflow)})
    assert (error.value.http_status, error.value.code) == (422, "invalid_request")
    _assert_no_reference_write(session, resource)

    call(session, SYS, **{**params, key: D(maximum)})
    session.commit()
    assert str(session.scalars(select(column)).one()) == maximum
    entry = session.scalars(select(JournalEntry).where(JournalEntry.action == action)).one()
    assert entry.after[column.key] == maximum


@pytest.mark.parametrize(("resource", "key", "overflow"), [
    (resource, key, overflow) for resource, key, _, _, overflow, _ in REFERENCE_BOUNDS
])
def test_http_rejects_column_overflow(client, session, resource, key, overflow):
    response = _request_with_literal(client, session, resource, key, json.dumps(overflow))
    assert response.status_code == 422, response.text
    error = response.json()
    assert error["error"] == "invalid_request"
    assert [item["loc"] for item in error["detail"]] == [["body", key]]
    _assert_no_reference_write(session, resource)
