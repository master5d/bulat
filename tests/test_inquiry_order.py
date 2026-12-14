from decimal import Decimal
from uuid import UUID, uuid4

import pytest
from sqlalchemy import func, select

from bulat.country.ru import complete_inn
from bulat.db.models import Inquiry, JournalEntry, Order, OrderCostLine, OrderCuttingPlan, OrderPart, OrderSection
from bulat.domain import UserRole
from bulat.errors import BulatError
from bulat.journal import acting
from bulat.services import inquiry_review, orders
from factories import SYS, make_counterparty, make_legal_entity, make_section
from test_inquiries import PATH, TONNAGE, create, mark_confirmed, state, tariff, update
from test_inquiry_metal import expect, put_metal, upload
from test_inquiry_review import confirm, office, priced, reviewer, shop, submit, with_metal


ORDERS = "/api/v1/orders"
OTHER = [
    {"kind": "purchased", "amount": "43.20"},
    {"kind": "subcontract", "amount": "51.17"},
    {"kind": "logistics", "amount": "12.35"},
]
MASS_ERROR = {
    "error": "inquiry_invalid",
    "detail": {"position": None, "line": None, "field": "mass_t", "reason": "total_out_of_range"},
}


@pytest.fixture
def order_input(session):
    entity = make_legal_entity(session)
    counterparty = make_counterparty(session)
    session.commit()
    return {
        "number": "DEMO-ORDER-1", "price_net": "259.38", "vat_rate": "0.20",
        "legal_entity_id": str(entity.id), "counterparty_id": str(counterparty.id),
    }


def _confirm(office, reviewer, path):
    submit(office, path)
    confirm(reviewer, path, state(office, path))
    return state(office, path)


def _counts(session):
    return tuple(session.scalar(select(func.count()).select_from(model))
                 for model in (Order, OrderPart, OrderCostLine, OrderCuttingPlan, OrderSection))


def test_create_order_from_confirmed_range(client, office, reviewer, session, with_metal, order_input):
    expect(client.post("/api/v1/settings/tariffs", json={
        "product_type": TONNAGE["product_type"], "class_name": "Класс Б",
        "valid_from": "2026-03-01", "price_per_t": "200.00",
    }), 201)
    path = with_metal
    expect(put_metal(office, path, mode="customer", variant="no_splice"))
    initial = state(office, path)
    mark = initial["unassigned_marks"][0]
    expect(update(office, path, positions=[
        {**TONNAGE, "alt_class_name": "Класс Б"},
        {**TONNAGE, "mass_t": None, "mass_source": "parts", "marks": [mark["mark"]]},
    ], other_lines=OTHER))
    before = _confirm(office, reviewer, path)
    low, high = (Decimal(before["quote"][key]) for key in ("total_min", "total_max"))
    price = (low + high) / 2
    assert low < price < high
    body = {**order_input, "price_net": str(price.quantize(Decimal("0.01")))}
    order = expect(office.post(f"{path}/order", json=body), 201)
    assert order["status"] == "draft"
    assert Decimal(order["price_net"]) == Decimal(body["price_net"])
    assert Decimal(order["mass_t"]) == Decimal(TONNAGE["mass_t"]) + Decimal(mark["mass_t"])
    assert Decimal(order["vat_rate"]) == Decimal("0.20")
    assert order["title"] == before["inquiry"]["title"]
    assert order["estimate_date"] == before["inquiry"]["inquiry_date"]
    order_path = f"{ORDERS}/{order['id']}"
    assert state(office, f"{order_path}/parts") == state(office, f"{path}/parts")
    assert {(row["kind"], row["amount"], row["source"]) for row in state(office, f"{order_path}/cost-lines")} == {
        (row["kind"], row["amount"], "manual") for row in OTHER
    }
    assert _counts(session) == (1, len(state(office, f"{path}/parts")), 3, 0, 0)
    after = state(office, path)
    assert after["inquiry"]["outcome"] == "order"
    assert after["inquiry"]["order_id"] == order["id"]
    assert after["quote"] == before["quote"]
    assert after["position_facts"] == before["position_facts"]
    assert after["position_facts"][1]["mass_t"] == mark["mass_t"]
    linked = state(office, order_path)
    assert (linked["inquiry_id"], linked["inquiry_metal_mode"]) == (after["inquiry"]["id"], "customer")
    entries = session.execute(select(JournalEntry.action, JournalEntry.entity_id).where(
        JournalEntry.action.in_(["inquiry.create_order", "order.create"]),
    )).all()
    assert set(entries) == {("inquiry.create_order", linked["inquiry_id"]), ("order.create", order["id"])}
    assert expect(office.post(f"{path}/order", json=body), 409)["error"] == "inquiry_closed"
    assert _counts(session)[0] == 1


@pytest.mark.parametrize("side", ["min", "max"])
def test_rejects_price_outside_saved_quote(client, office, reviewer, session, priced, order_input, side):
    before = _confirm(office, reviewer, priced)
    quote = before["quote"]
    tariff(client, "2026-03-15", "125.00")
    assert state(office, priced)["references_changed"] is True
    delta = Decimal("-0.01" if side == "min" else "0.01")
    price = Decimal(quote[f"total_{side}"]) + delta
    response = office.post(f"{priced}/order", json={**order_input, "price_net": str(price)})
    assert expect(response, 422) == {
        "error": "price_outside_quote", "detail": {"min": quote["total_min"], "max": quote["total_max"]},
    }
    assert _counts(session) == (0, 0, 0, 0, 0)
    assert state(office, priced)["inquiry"]["outcome"] is None


@pytest.mark.parametrize("status", ["draft", "review"])
def test_order_requires_confirmation(office, priced, order_input, status):
    if status == "review":
        submit(office, priced)
    assert expect(office.post(f"{priced}/order", json=order_input), 409)["error"] == "inquiry_not_confirmed"


@pytest.mark.parametrize(("failure", "status", "error"), [
    ("duplicate", 409, "conflict"), ("counterparty", 404, "not_found"), ("vat", 422, "invalid_vat_rate"),
])
def test_failed_order_keeps_inquiry_open(
    client, office, reviewer, session, with_metal, order_input, failure, status, error,
):
    path = with_metal
    expect(update(office, path, positions=[TONNAGE], other_lines=OTHER))
    before = _confirm(office, reviewer, path)
    body = {**order_input, "price_net": before["quote"]["total_min"]}
    if failure == "duplicate":
        order = expect(client.post(ORDERS, json={**body, "title": "Демо", "estimate_date": "2026-03-15"}), 201)
        assert order["number"] == body["number"]
    elif failure == "counterparty":
        body["counterparty_id"] = str(uuid4())
    else:
        entity = expect(client.post("/api/v1/legal-entities", json={
            "name": "ИП Демо", "tax_id": complete_inn("0012345678"), "vat_mode": "usn",
        }), 201)
        body["legal_entity_id"] = entity["id"]
    counts = _counts(session)
    assert expect(office.post(f"{path}/order", json=body), status)["error"] == error
    assert _counts(session) == counts
    assert state(office, path) == before


def test_create_order_without_parts(client, office, reviewer, session, priced, order_input):
    expect(put_metal(office, priced, mode="shop", variant="no_splice", manual_amount="1000.00"))
    before = _confirm(office, reviewer, priced)
    assert before["quote"]["total_min"] == before["quote"]["total_max"] == "1259.38"
    tariff(client, "2026-03-15", "125.00")
    assert state(office, priced)["references_changed"] is True
    body = {**order_input, "price_net": before["quote"]["total_min"]}
    order = expect(office.post(f"{priced}/order", json=body), 201)
    assert order["status"] == "draft"
    assert order["price_net"] == "1259.38"
    assert _counts(session) == (1, 0, 0, 0, 0)


def test_operations_only_order_has_no_mass(office, reviewer, session, shop, order_input):
    path = create(office)
    position = {"method": "operations", "title": "Демо-деталь", "quantity": 5, "lines": [],
                "fixture_amount": "259.38"}
    expect(update(office, path, positions=[position]))
    before = _confirm(office, reviewer, path)
    assert before["quote"]["total_min"] == before["quote"]["total_max"] == "259.38"
    order = expect(office.post(f"{path}/order", json=order_input), 201)
    assert order["mass_t"] is None
    assert session.get(Order, UUID(order["id"])).mass_t is None


@pytest.mark.parametrize("invalid_price", ["0", "-0.01"])
def test_order_price_must_be_positive(office, reviewer, session, shop, order_input, invalid_price):
    path = create(office)
    position = {"method": "operations", "title": "Демо-деталь", "quantity": 5, "lines": []}
    expect(update(office, path, positions=[position]))
    before = _confirm(office, reviewer, path)
    assert before["quote"]["total_min"] == before["quote"]["total_max"] == "0.00"
    counts = _counts(session)
    response = office.post(f"{path}/order", json={**order_input, "price_net": invalid_price})
    assert response.status_code == 422, response.text
    assert response.json()["error"] == "invalid_request"
    assert [(error["loc"], error["type"]) for error in response.json()["detail"]] == [
        (["body", "price_net"], "greater_than"),
    ]
    assert _counts(session) == counts
    assert state(office, path) == before


def test_total_mass_limit_includes_resolved_marks(office, reviewer, with_metal, order_input):
    path = with_metal
    mark = state(office, path)["unassigned_marks"][0]
    assert Decimal(mark["mass_t"]) > 0
    manual_mass = Decimal("99999.999") - Decimal(mark["mass_t"])
    positions = [{**TONNAGE, "mass_t": "100000.000"}] * 99 + [
        {**TONNAGE, "mass_t": str(manual_mass)},
        {**TONNAGE, "mass_t": None, "mass_source": "parts", "marks": [mark["mark"]]},
    ]
    expect(update(office, path, positions=positions))
    at_limit = state(office, path)
    positions[-2] = {**TONNAGE, "mass_t": str(manual_mass + Decimal("0.001"))}
    assert expect(update(office, path, positions=positions), 422) == MASS_ERROR
    assert state(office, path) == at_limit

    confirmed = _confirm(office, reviewer, path)
    order = expect(office.post(f"{path}/order", json={
        **order_input, "price_net": confirmed["quote"]["total_min"],
    }), 201)
    assert order["mass_t"] == "9999999.999"


def test_saved_overweight_inquiry_remains_readable_but_cannot_create_order(
    office, session, priced, order_input,
):
    with acting(session, SYS, action="inquiry.update"):
        inquiry = session.get(Inquiry, UUID(priced.rsplit("/", 1)[1]))
        inquiry.positions = [{**TONNAGE, "mass_t": "100000.000"}] * 100
        session.flush()
    session.commit()

    live = state(office, priced)
    assert live["quote"]["complete"] is True
    [summary] = state(office, PATH)
    assert summary["total_min"] == live["quote"]["total_min"]
    mark_confirmed(office, session, priced)
    confirmed = state(office, priced)
    assert confirmed["quote"] == live["quote"]
    assert expect(office.post(f"{priced}/order", json={
        **order_input, "price_net": confirmed["quote"]["total_min"],
    }), 422) == MASS_ERROR
    assert _counts(session) == (0, 0, 0, 0, 0)
    assert state(office, priced) == confirmed


@pytest.mark.parametrize(("field", "value"), [("price_net", 259.38), ("vat_rate", 0.20)])
def test_order_decimal_fields_reject_json_floats(office, reviewer, session, priced, order_input, field, value):
    before = _confirm(office, reviewer, priced)
    result = office.post(f"{priced}/order", json={**order_input, field: value})
    detail = expect(result, 422)["detail"]
    assert any(item["loc"] == ["body", field] and item["type"] == "decimal_as_string_required" for item in detail)
    assert _counts(session)[0] == 0
    assert state(office, priced) == before


def test_late_failure_rolls_back_order_parts_costs_and_journal(
    office, reviewer, session, with_metal, order_input, monkeypatch,
):
    path = with_metal
    expect(update(office, path, positions=[TONNAGE], other_lines=OTHER))
    before = _confirm(office, reviewer, path)
    part_count = len(state(office, f"{path}/parts"))
    journal_before = session.scalar(select(func.count()).select_from(JournalEntry))
    replace_cost_lines = orders.replace_cost_lines

    def fail_after_write(s, actor, order_id, lines):
        replace_cost_lines(s, actor, order_id, lines)
        assert _counts(s)[:3] == (1, part_count, len(OTHER))
        raise BulatError(code="demo_late_failure")

    monkeypatch.setattr(orders, "replace_cost_lines", fail_after_write)
    with pytest.raises(BulatError) as error:
        inquiry_review.create_order_from_inquiry(
            session, SYS, UUID(before["inquiry"]["id"]), number=order_input["number"],
            counterparty_id=UUID(order_input["counterparty_id"]), legal_entity_id=UUID(order_input["legal_entity_id"]),
            vat_rate=Decimal(order_input["vat_rate"]), price_net=Decimal(before["quote"]["total_min"]),
        )
    assert error.value.code == "demo_late_failure"
    assert _counts(session) == (0, 0, 0, 0, 0)
    assert session.scalar(select(func.count()).select_from(JournalEntry)) == journal_before
    assert state(office, path) == before


@pytest.mark.parametrize("status", ["draft", "review", "confirmed", "order"])
def test_outcomes_freeze_inquiry(office, reviewer, session, priced, order_input, status):
    if status != "draft":
        submit(office, priced)
    if status in ("confirmed", "order"):
        confirm(reviewer, priced, state(office, priced))
    before = state(office, priced)
    body = {**order_input, "price_net": before["quote"]["total_min"]}
    if status == "order":
        expect(office.post(f"{priced}/order", json=body), 201)
    else:
        for outcome, reason in (("client_declined", ""), ("client_declined", " \t "), ("order", "Заказ")):
            expect(office.post(f"{priced}/close", json={"outcome": outcome, "reason": reason}), 422)
        expect(office.post(f"{priced}/close", json={"outcome": "client_declined", "reason": "Демо-отказ"}))
        activity = session.scalars(select(JournalEntry).where(JournalEntry.action == "inquiry.close")).one()
        assert activity.entity_id == before["inquiry"]["id"]
    after = state(office, priced)
    assert after["status"] == before["status"]
    assert after["inquiry"]["outcome"] == ("order" if status == "order" else "client_declined")
    assert after["inquiry"]["outcome_at"] is not None
    assert after["quote"] == before["quote"]
    assert after["review"] == before["review"]
    assert session.get(Inquiry, UUID(after["inquiry"]["id"]), populate_existing=True).snapshot is not None
    operations = (
        lambda: update(office, priced),
        lambda: upload(office, priced),
        lambda: put_metal(office, priced, mode="customer", variant="splice"),
        lambda: office.post(f"{priced}/cutting-plan"),
        lambda: office.post(f"{priced}/submit"),
        lambda: reviewer.post(f"{priced}/confirm", json={"fingerprint": before["fingerprint"]}),
        lambda: reviewer.post(f"{priced}/return", json={"note": "Уточнить"}),
        lambda: office.post(f"{priced}/reopen"),
        lambda: office.post(f"{priced}/close", json={"outcome": "shop_declined", "reason": "Демо-отказ"}),
        lambda: office.post(f"{priced}/order", json=body),
    )
    for operation in operations:
        assert expect(operation(), 409)["error"] == "inquiry_closed"
    assert state(office, priced) == after


def test_foreman_cannot_set_outcomes(client_as, session, office, reviewer, priced, order_input):
    before = _confirm(office, reviewer, priced)
    foreman = client_as(UserRole.MASTER, login="order-foreman", section=make_section(session))
    assert expect(foreman.post(f"{priced}/order", json=order_input), 403)["error"] == "role_forbidden"
    assert expect(foreman.post(f"{priced}/close", json={
        "outcome": "shop_declined", "reason": "Демо-отказ",
    }), 403)["error"] == "role_forbidden"
    assert state(office, priced) == before
