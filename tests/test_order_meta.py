from uuid import uuid4

import pytest

from sqlalchemy import event

from bulat.domain import OrderStatus, PayScheme
from bulat.services.orders import set_order_status
from factories import (SYS, make_order, make_section, make_tablet_token, make_user, make_worker,
                       make_worker_token)


def patch(client, order, **fields):
    return client.patch(f"/api/v1/orders/{order.id}/meta", json=fields)


def set_all(session, client):
    order = make_order(session)
    person = make_user(session, "meta-office", "staff")
    response = client.post("/api/v1/order-types", json={"name": "Гибка"})
    assert response.status_code == 201
    fields = {"ready_by": "2027-02-11", "responsible_user_id": str(person.id), "order_type_id": response.json()["id"]}
    result = patch(client, order, **fields)
    assert result.status_code == 200, result.text
    return order, fields | {"responsible_name": "meta-office", "order_type_name": "Гибка"}


def test_meta_set_and_read(session, client):
    order, expected = set_all(session, client)
    detail = client.get(f"/api/v1/orders/{order.id}").json()
    assert patch(client, order, ready_by=expected["ready_by"]).json() == detail
    [row] = client.get("/api/v1/orders").json()
    for body in (detail, row):
        assert {key: body[key] for key in expected} == expected


def test_list_loads_metadata_in_one_query(session, client):
    order, expected = set_all(session, client)
    second = make_order(session, "T-2")
    assert patch(client, second, order_type_id=expected["order_type_id"]).status_code == 200
    session.expire_all()
    statements = []

    def capture(conn, cursor, statement, parameters, context, executemany):
        if statement.lstrip().lower().startswith("select"):
            statements.append(statement.lower())

    connection = session.connection()
    event.listen(connection, "before_cursor_execute", capture)
    try:
        rows = client.get("/api/v1/orders").json()
    finally:
        event.remove(connection, "before_cursor_execute", capture)
    assert [r["order_type_name"] for r in rows] == [expected["order_type_name"]] * 2
    reads = [q for q in statements if "from orders" in q or "order_types" in q]
    assert len(reads) == 1
    assert "users" in reads[0]


def test_meta_partial_patch_keeps_omitted(session, client):
    order, expected = set_all(session, client)
    expected["ready_by"] = "2027-02-12"
    body = patch(client, order, ready_by=expected["ready_by"]).json()
    assert {key: body[key] for key in expected} == expected


def test_meta_null_clears(session, client):
    order, expected = set_all(session, client)
    body = patch(client, order, ready_by=None, responsible_user_id=None, order_type_id=None).json()
    assert all(body[key] is None for key in expected)
    detail = client.get(f"/api/v1/orders/{order.id}").json()
    assert all(detail[key] is None for key in expected)


def test_meta_closed_order_editable(session, client):
    order = make_order(session, active=True)
    set_order_status(session, SYS, order.id, OrderStatus.CLOSED)
    response = patch(client, order, ready_by="2027-02-11")
    assert response.status_code == 200
    assert (response.json()["status"], response.json()["ready_by"]) == ("closed", "2027-02-11")


@pytest.mark.parametrize("kind", ["inactive", "master", "unknown"])
def test_meta_invalid_responsible(session, client, kind):
    order = make_order(session)
    if kind == "inactive":
        user = make_user(session, "inactive", "staff")
        assert client.post("/api/v1/users/inactive/deactivate").status_code == 200
        uid = user.id
    elif kind == "master":
        uid = make_user(session, "foreman", "master", section_id=make_section(session).id).id
    else:
        uid = uuid4()
    session.commit()
    response = patch(client, order, responsible_user_id=str(uid))
    assert (response.status_code, response.json()) == (422, {"error": "invalid_responsible"})


def test_meta_unknown_type_404(session, client):
    order = make_order(session)
    assert patch(client, order, order_type_id=None).status_code == 200
    response = patch(client, order, order_type_id=str(uuid4()))
    assert (response.status_code, response.json()) == (404, {"error": "not_found"})
    assert client.patch(f"/api/v1/orders/{uuid4()}/meta", json={"ready_by": None}).status_code == 404


def test_meta_archived_type_rules(session, client):
    order, fields = set_all(session, client)
    other = make_order(session, "T-2")
    type_id = fields["order_type_id"]
    assert client.patch(f"/api/v1/order-types/{type_id}", json={"archived": True}).status_code == 200
    for change in ({"ready_by": None}, {"order_type_id": type_id}):
        result = patch(client, order, **change)
        assert result.status_code == 200 and result.json()["order_type_name"] == "Гибка"
    result = patch(client, other, order_type_id=type_id)
    assert (result.status_code, result.json()) == (409, {"error": "order_type_archived"})


@pytest.mark.parametrize("role", ["owner", "staff", "technologist", "master", "worker", "tablet", "agent"])
def test_meta_roles(session, client_as, agent_client, _clients, role):
    order = make_order(session)
    section = make_section(session)
    if role == "agent":
        client = agent_client()
    elif role == "tablet":
        client = _clients(make_tablet_token(session, section))
    elif role == "worker":
        worker = make_worker(session, section, PayScheme.HOURLY, 100)
        client = _clients(make_worker_token(session, worker))
    else:
        client = client_as(role, login="meta-reader", section=section if role == "master" else None)
    assert patch(client, order, ready_by="2027-02-11").status_code == (
        200 if role in {"owner", "staff", "technologist"} else 403
    )
