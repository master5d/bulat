import pytest
from fastapi.routing import APIRoute, iter_route_contexts
from bulat.domain import UserRole

PREFIX = "/api/v1"
GET_EXEMPT = {f"{PREFIX}/templates/estimate.xlsx", f"{PREFIX}/templates/parts.xlsx", f"{PREFIX}/health"}
MASTER_READABLE = {
    "/auth/me",
    "/workers",
    "/tablets",
    "/time-entries",
    "/tasks",
    "/block-reasons",
    "/worker/me",
    "/worker/orders",
    "/worker/orders/{order_id}",
}

def _get_routes(app):
    return [route for route in iter_route_contexts(app.routes) if isinstance(route.original_route, APIRoute) and "GET" in route.methods]

def _marks(dependant, attr: str):
    found = []
    if hasattr(dependant.call, attr):
        found.append(getattr(dependant.call, attr))
    for sub in dependant.dependencies:
        found.extend(_marks(sub, attr))
    return found

def test_every_get_declares_roles(client):
    routes = _get_routes(client.app)
    assert len(routes) > 10
    for route in routes:
        if route.path in GET_EXEMPT:
            continue
        roles_marks = _marks(route.dependant, "__bulat_reader_roles__")
        assert len(roles_marks) == 1, (route.path, roles_marks)
        roles = roles_marks[0]
        assert isinstance(roles, frozenset), route.path
        assert roles.issubset(set(UserRole)), route.path

def test_master_readable_exact(client):
    routes = _get_routes(client.app)
    master_routes = set()
    for route in routes:
        if route.path in GET_EXEMPT:
            continue
        roles = _marks(route.dependant, "__bulat_reader_roles__")[0]
        if UserRole.MASTER in roles:
            assert route.path.startswith(PREFIX)
            master_routes.add(route.path[len(PREFIX):])
    assert master_routes == MASTER_READABLE


def test_technologist_read_roles_match_staff(client):
    for route in _get_routes(client.app):
        if route.path in GET_EXEMPT:
            continue
        roles = _marks(route.dependant, "__bulat_reader_roles__")[0]
        assert (UserRole.TECHNOLOGIST in roles) == (UserRole.STAFF in roles), route.path


def test_technologist_reads_inquiries(client_as):
    reader = client_as(UserRole.TECHNOLOGIST, login="tech-1")
    response = reader.get(f"{PREFIX}/inquiries")
    assert response.status_code == 200, response.text

from factories import make_section, make_shop


def test_master_cannot_access_inquiry_review(client, client_as, session):
    from test_inquiries import create

    make_shop(session)
    path = create(client)
    master = client_as(UserRole.MASTER, login="review-master", section=make_section(session))
    requests = [master.get(path), master.post(f"{path}/submit"), master.post(f"{path}/reopen")]
    requests.extend((
        master.post(f"{path}/confirm", json={"fingerprint": "x"}),
        master.post(f"{path}/return", json={"note": "Нужна сверка"}),
        master.post(f"{path}/close", json={"outcome": "shop_declined", "reason": "Демо-отказ"}),
    ))
    for response in requests:
        assert (response.status_code, response.json()) == (403, {"error": "role_forbidden"})


@pytest.mark.parametrize(("role", "status"), [
    (UserRole.OWNER, 200), (UserRole.STAFF, 200), (UserRole.TECHNOLOGIST, 200), (UserRole.MASTER, 403),
])
def test_inquiry_intake_edit_roles(client, client_as, session, role, status):
    from test_inquiries import create
    from test_inquiry_intake import upload_project

    make_shop(session)
    path = create(client)
    uploaded = upload_project(client, path)
    assert uploaded.status_code == 201, uploaded.text
    section = make_section(session) if role == UserRole.MASTER else None
    editor = client_as(role, login="intake-editor", section=section)
    response = editor.post(f"{path}/intake/edits", json={
        "revision": 1,
        "ops": [{"op": "exclude", "table": "t1", "excluded": True}],
    })
    assert response.status_code == status, response.text
    if status == 200:
        assert response.json()["tables"][0]["excluded"] is True
    else:
        assert response.json() == {"error": "role_forbidden"}
        assert client.get(f"{path}/intake").json()["revision"] == 1


@pytest.mark.parametrize(("role", "status"), [
    (UserRole.OWNER, 200), (UserRole.STAFF, 200), (UserRole.TECHNOLOGIST, 200), (UserRole.MASTER, 403),
])
def test_inquiry_intake_accept_roles(client, client_as, session, role, status):
    from test_inquiries import create, state
    from test_inquiry_intake import set_mark_counts, upload_project

    make_shop(session)
    path = create(client)
    uploaded = upload_project(client, path)
    assert uploaded.status_code == 201, uploaded.text
    ready = set_mark_counts(client, path, state(client, f"{path}/intake"), 2, 3)
    section = make_section(session) if role == UserRole.MASTER else None
    reviewer = client_as(role, login="intake-reviewer", section=section)
    response = reviewer.post(f"{path}/intake/accept", json={
        "revision": ready["revision"], "inquiry_revision": 1,
    })
    assert response.status_code == status, response.text
    if status == 200:
        assert response.json() == {"parts": 3, "elements": 0}
        assert state(client, f"{path}/intake")["status"] == "accepted"
    else:
        assert response.json() == {"error": "role_forbidden"}
        assert state(client, f"{path}/intake")["status"] == "open"
        assert state(client, f"{path}/parts") == []


@pytest.mark.parametrize(("role", "status"), [(UserRole.TECHNOLOGIST, 200), (UserRole.MASTER, 403)])
def test_inquiry_intake_cancel_roles(client, client_as, session, role, status):
    from test_inquiries import create, state
    from test_inquiry_intake import upload_project

    make_shop(session)
    path = create(client)
    uploaded = upload_project(client, path)
    assert uploaded.status_code == 201, uploaded.text
    before = state(client, f"{path}/intake")
    section = make_section(session) if role == UserRole.MASTER else None
    reviewer = client_as(role, login="intake-cancel", section=section)
    response = reviewer.post(f"{path}/intake/cancel", json={"revision": before["revision"]})
    assert response.status_code == status, response.text
    if status == 200:
        assert response.json()["status"] == "cancelled"
    else:
        assert response.json() == {"error": "role_forbidden"}
        assert state(client, f"{path}/intake") == before


def test_master_403_on_money_and_profit(client_as, session):
    section = make_section(session)
    master_client = client_as(UserRole.MASTER, login="master-1", section=section)
    paths = [
        "/reports/morning", "/money/profit", "/operations", "/accounts", "/invoices", "/integrations", "/orders",
        "/orders/00000000-0000-0000-0000-000000000000/economics",
        "/orders/00000000-0000-0000-0000-000000000000/cutting-plan",
        "/orders/00000000-0000-0000-0000-000000000000/cutting-plan/preview",
        "/reports/orders", "/sections", "/shop",
        "/settings/tariffs", "/settings/operations", "/settings/load-factor", "/settings/metal-markup",
        "/inquiries", "/inquiries/00000000-0000-0000-0000-000000000000",
        "/inquiries/00000000-0000-0000-0000-000000000000/parts",
        "/inquiries/00000000-0000-0000-0000-000000000000/metal",
        "/inquiries/00000000-0000-0000-0000-000000000000/metal-need.xlsx",
        "/inquiries/00000000-0000-0000-0000-000000000000/intake",
        "/intake-work",
        "/inquiries/00000000-0000-0000-0000-000000000000/intake/pages/2/image",
        "/inquiries/00000000-0000-0000-0000-000000000000/project-files/00000000-0000-0000-0000-000000000001",
        "/workers/00000000-0000-0000-0000-000000000000/pay-rates", "/sections/00000000-0000-0000-0000-000000000000/piece-rates"
    ]
    for path in paths:
        response = master_client.get(f"{PREFIX}{path}")
        assert response.status_code == 403, (path, response.status_code, response.text)
        assert response.json() == {"error": "role_forbidden"}, path

def test_master_reads_floor_lists(client_as, session):
    section = make_section(session)
    master_client = client_as(UserRole.MASTER, login="master-1", section=section)

    resp_me = master_client.get(f"{PREFIX}/auth/me")
    assert resp_me.status_code == 200, ("/auth/me", resp_me.status_code, resp_me.text)

    resp_workers = master_client.get(f"{PREFIX}/workers")
    assert resp_workers.status_code == 200, ("/workers", resp_workers.status_code, resp_workers.text)

    resp_tablets = master_client.get(f"{PREFIX}/tablets")
    assert resp_tablets.status_code == 200, ("/tablets", resp_tablets.status_code, resp_tablets.text)

def test_staff_reads_money(client_as, session):
    make_shop(session)
    staff_client = client_as(UserRole.STAFF, login="staff-1")

    resp_morning = staff_client.get(f"{PREFIX}/reports/morning")
    assert resp_morning.status_code == 200, ("/reports/morning", resp_morning.status_code, resp_morning.text)

    resp_profit = staff_client.get(f"{PREFIX}/money/profit")
    assert resp_profit.status_code == 200, ("/money/profit", resp_profit.status_code, resp_profit.text)

    resp_orders = staff_client.get(f"{PREFIX}/orders")
    assert resp_orders.status_code == 200, ("/orders", resp_orders.status_code, resp_orders.text)

    resp_integrations = staff_client.get(f"{PREFIX}/integrations")
    assert resp_integrations.status_code == 200, ("/integrations", resp_integrations.status_code, resp_integrations.text)
