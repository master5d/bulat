# План 45, задача 1: владелец правит участок цеха (PUT /sections/{id}). Данные вымышленные.
from decimal import Decimal as D
from uuid import UUID, uuid4

from sqlalchemy import select

from bulat.db.models import JournalEntry, OrderSection
from bulat.domain import PayScheme, UserRole
from bulat.services.orders import OrderSectionInput, replace_order_sections
from factories import SYS, make_order, make_section, make_tablet_token, make_worker, make_worker_token

BODY = {"name": "Сварка", "position": 1, "people": 4, "shift_hours": "8", "workdays": [0, 1, 2, 3, 4],
        "auto_approve": False, "planned_rate": "4000"}
CHANGED = {"name": "Сварка и сборка", "position": 3, "people": 6, "shift_hours": "10.5", "workdays": [0, 1, 2, 3, 4, 5],
           "auto_approve": True, "planned_rate": "4500"}


def _body(response):
    return response.status_code, response.json()


def _create(client, **changes):
    response = client.post("/api/v1/sections", json={**BODY, **changes})
    assert response.status_code == 201, response.text
    return response.json()


def test_owner_updates_all_fields(client, session):
    section = _create(client)
    response = client.put(f"/api/v1/sections/{section['id']}", json=CHANGED)
    assert response.status_code == 200, response.text
    expected = {"id": section["id"], "name": "Сварка и сборка", "position": 3, "people": 6, "shift_hours": "10.50",
                "workdays": [0, 1, 2, 3, 4, 5], "auto_approve": True, "planned_rate": "4500.00"}
    assert response.json() == expected
    assert client.get("/api/v1/sections").json() == [expected]
    session.expire_all()
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "section.update")).all()
    assert [(entry.actor, entry.entity, entry.entity_id) for entry in entries] == [
        ("human:test", "sections", section["id"])]


def test_non_owner_forbidden(client, client_as, agent_client, _clients, session):
    section = _create(client)
    url = f"/api/v1/sections/{section['id']}"
    for role in (UserRole.STAFF, UserRole.TECHNOLOGIST):
        assert _body(client_as(role, login=f"e-{role.value}").put(url, json=CHANGED)) == (
            403, {"error": "role_forbidden"}), role
    master = client_as(UserRole.MASTER, login="e-master", section=UUID(section["id"]))
    assert _body(master.put(url, json=CHANGED)) == (403, {"error": "role_forbidden"})
    assert _body(agent_client("edit-bot").put(url, json=CHANGED)) == (403, {"error": "humans_only"})
    floor = make_section(session, "Покраска")
    worker = make_worker(session, floor, PayScheme.HOURLY, D("400"))
    assert _body(_clients(make_worker_token(session, worker)).put(url, json=CHANGED)) == (
        403, {"error": "role_forbidden"})
    assert _body(_clients(make_tablet_token(session, floor)).put(url, json=CHANGED)) == (
        403, {"error": "role_forbidden"})
    # У «Сварки» и «Покраски» одна позиция, а порядок при равной позиции — по случайному UUID: участок ищется по id.
    assert {item["id"]: item["name"] for item in client.get("/api/v1/sections").json()}[section["id"]] == "Сварка"


def test_unknown_section_404(client):
    assert _body(client.put(f"/api/v1/sections/{uuid4()}", json=CHANGED)) == (404, {"error": "not_found"})


def test_duplicate_name_is_field_error(client):
    first = _create(client)
    second = _create(client, name="Резка", position=2)
    # Тот же ответ, что у создания участка с занятым именем: веб относит его к полю name.
    assert _body(client.post("/api/v1/sections", json={**BODY, "position": 5})) == (409, {"error": "conflict"})
    assert _body(client.put(f"/api/v1/sections/{second['id']}", json={**CHANGED, "name": first["name"]})) == (
        409, {"error": "conflict"})
    assert {item["id"]: item for item in client.get("/api/v1/sections").json()} == {
        first["id"]: first, second["id"]: second}


def test_same_name_ok(client):
    section = _create(client)
    response = client.put(f"/api/v1/sections/{section['id']}", json={**CHANGED, "name": section["name"]})
    assert (response.status_code, response.json()["name"], response.json()["people"]) == (200, "Сварка", 6)


def test_existing_order_section_rate_unchanged(client, session):
    section = make_section(session, "Сварка", planned_rate=D("4000"))
    order = make_order(session, number="E-45")
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(section.id, 1, D("10"), None)])
    response = client.put(f"/api/v1/sections/{section.id}", json={**BODY, "planned_rate": "4500"})
    assert (response.status_code, response.json()["planned_rate"]) == (200, "4500.00")
    session.expire_all()
    row = session.scalar(select(OrderSection).where(OrderSection.order_id == order.id))
    assert row.planned_rate == D("4000")


def test_order_plan_without_rate_keeps_its_copy(client, session):
    # Правка плана без ставки не перечитывает ставку участка у строки, уже стоящей в заказе; новая строка берёт текущую.
    welding = make_section(session, "Сварка", planned_rate=D("4000"))
    painting = make_section(session, "Покраска", position=2, planned_rate=D("4000"))
    order = make_order(session, number="E-46")
    replace_order_sections(session, SYS, order.id, [OrderSectionInput(welding.id, 1, D("10"), None)])
    for section, name in ((welding, "Сварка"), (painting, "Покраска")):
        response = client.put(f"/api/v1/sections/{section.id}", json={**BODY, "name": name, "planned_rate": "4500"})
        assert (response.status_code, response.json()["planned_rate"]) == (200, "4500.00")
    url = f"/api/v1/orders/{order.id}/sections"
    welding_row = {"section_id": str(welding.id), "position": 1, "norm_hours": "12"}
    response = client.put(url, json=[welding_row])
    assert (response.status_code, [p["planned_rate"] for p in response.json()]) == (200, ["4000.00"])
    response = client.put(url, json=[welding_row, {"section_id": str(painting.id), "position": 2, "norm_hours": "5"}])
    assert (response.status_code, [(p["section_id"], p["planned_rate"]) for p in response.json()]) == (
        200, [(str(welding.id), "4000.00"), (str(painting.id), "4500.00")])
    session.expire_all()
    rows = session.scalars(select(OrderSection).where(OrderSection.order_id == order.id).order_by(OrderSection.position))
    assert [(row.norm_hours, row.planned_rate) for row in rows] == [(D("12"), D("4000")), (D("5"), D("4500"))]
