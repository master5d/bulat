from decimal import Decimal
from uuid import UUID

import pytest

from bulat.cutting.model import PartLine
from bulat.db.models import Inquiry
from bulat.journal import acting
from bulat.services.inquiry_metal import replace_inquiry_parts
from factories import SYS
from test_inquiries import PATH, TONNAGE, create, mark_confirmed, state, tariff, update
from test_intake_elements_accept import _edit, _project, accept_km
from test_inquiry_intake import inquiry
from test_inquiry_intake_accept import _accept
from test_inquiry_metal import expect, put_metal, shop
from test_inquiry_order import ORDERS, _confirm, order_input
from test_inquiry_review import office, reviewer


KM_TONNAGE = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["К1", "К2"]}


def test_marks_come_from_elements(client, inquiry):
    accept_km(client, inquiry)
    marks = state(client, inquiry)["marks"]
    assert len(marks) == 7
    assert {"mark": "К1", "mass_t": "0.515", "pieces": None} in marks


def test_tonnage_from_element_marks(client, inquiry):
    accept_km(client, inquiry)
    expect(update(client, inquiry, positions=[KM_TONNAGE]))

    result = state(client, inquiry)
    facts, = result["position_facts"]
    assert facts["mass_t"] == "1.129"
    assert facts["pieces"] is None
    assert facts["pieces_per_t"] is None
    unassigned = result["unassigned_marks"]
    assert len(unassigned) == 5
    assert {row["mark"] for row in unassigned} == {row["mark"] for row in result["marks"]} - {"К1", "К2"}
    assert state(client, f"{inquiry}/metal")["unassigned_marks"] == unassigned


def test_unknown_and_reused_element_marks(client, inquiry):
    accept_km(client, inquiry)
    unknown = expect(update(client, inquiry, positions=[{**KM_TONNAGE, "marks": ["Х9"]}]), 422)
    assert unknown["detail"] == {"field": "marks", "reason": "unknown_mark", "position": 1, "line": None}

    reused = expect(update(client, inquiry, positions=[KM_TONNAGE, {**KM_TONNAGE, "marks": ["К1"]}]), 422)
    assert reused["detail"] == {"field": "marks", "reason": "mark_reused", "position": 2, "line": None}


def test_element_mass_rounding_to_zero_rejects_position_without_changes(client, inquiry):
    intake = _project(client, inquiry, "km-elements.pdf")
    intake = _edit(client, inquiry, intake, {"op": "set_fields", "row": "t1r8", "fields": {"total": "0.1"}})
    assert expect(_accept(client, inquiry, intake)) == {"parts": 0, "elements": 8}
    before = state(client, inquiry)

    error = expect(update(client, inquiry, positions=[{**KM_TONNAGE, "marks": ["Р"]}]), 422)

    assert error == {
        "error": "inquiry_invalid",
        "detail": {"field": "marks", "reason": "mass_too_small", "position": 1, "line": None},
    }
    assert state(client, inquiry) == before


@pytest.fixture
def light_part_position(session, inquiry):
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    replace_inquiry_parts(session, SYS, inquiry_id, [
        PartLine(1, "Лист 2", "ГОСТ 19903-2015", "С245", 100, 1, Decimal("0.1"), (("М1", 1),)),
    ])
    session.commit()
    return {**KM_TONNAGE, "marks": ["М1"]}


def test_part_mass_rounding_to_zero_rejects_position_without_changes(client, inquiry, light_part_position):
    before = state(client, inquiry)
    error = expect(update(client, inquiry, positions=[light_part_position]), 422)

    assert error["detail"] == {"field": "marks", "reason": "mass_too_small", "position": 1, "line": None}
    assert state(client, inquiry) == before


def test_existing_light_position_can_be_read_and_corrected(client, session, inquiry, light_part_position):
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    with acting(session, SYS, action="inquiry.update"):
        session.get(Inquiry, inquiry_id).positions = [light_part_position]
        session.flush()
    session.commit()

    before = state(client, inquiry)
    assert before["position_facts"][0]["mass_t"] == "0.000"
    assert state(client, f"{inquiry}/metal")["unassigned_marks"] == []
    assert any(row["id"] == str(inquiry_id) for row in state(client, PATH))
    error = expect(client.post(f"{inquiry}/submit"), 422)
    assert error["detail"] == {"field": "marks", "reason": "mass_too_small", "position": 1, "line": None}

    expect(update(client, inquiry, positions=[TONNAGE]))
    assert state(client, inquiry)["position_facts"][0]["mass_t"] == "2.500"


def test_order_from_km_inquiry_takes_mass_from_elements(client, office, reviewer, shop, order_input):
    tariff(client, "2026-03-01", "100.00")
    path = create(office)
    accept_km(office, path)
    expect(put_metal(office, path, mode="customer", variant="no_splice"))
    expect(update(office, path, positions=[KM_TONNAGE]))

    confirmed = _confirm(office, reviewer, path)
    body = {**order_input, "price_net": confirmed["quote"]["total_min"]}
    order = expect(office.post(f"{path}/order", json=body), 201)
    assert order["mass_t"] == "1.129"
    assert state(office, f"{ORDERS}/{order['id']}/parts") == []


def test_order_from_legacy_confirmed_inquiry_with_light_mark(
    client, office, session, inquiry, light_part_position, order_input,
):
    tariff(client, "2026-03-01", "100.00")
    expect(put_metal(office, inquiry, mode="customer", variant="no_splice"))
    expect(office.post(f"{inquiry}/cutting-plan"))
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    with acting(session, SYS, action="inquiry.update"):
        session.get(Inquiry, inquiry_id).positions = [light_part_position, TONNAGE]
        session.flush()
    session.commit()

    live = state(office, inquiry)
    assert [fact["mass_t"] for fact in live["position_facts"]] == ["0.000", "2.500"]
    assert live["quote"]["complete"] is True
    mark_confirmed(office, session, inquiry)
    confirmed = state(office, inquiry)
    assert confirmed["status"] == "confirmed"
    assert confirmed["quote"] == live["quote"]

    body = {**order_input, "price_net": confirmed["quote"]["total_min"]}
    order = expect(office.post(f"{inquiry}/order", json=body), 201)
    assert order["mass_t"] == "2.500"
