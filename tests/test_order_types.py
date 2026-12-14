from uuid import uuid4

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from bulat.db.models import JournalEntry
from bulat.errors import NotFound, OrderTypeExists
from bulat.services import order_types
from factories import SYS, make_section

PATH = "/api/v1/order-types"


def add(client, name):
    response = client.post(PATH, json={"name": name})
    assert response.status_code == 201, response.text
    return response.json()


def patch(client, row, **changes):
    return client.patch(f"{PATH}/{row['id']}", json=changes)


def test_add_appends(client):
    first = add(client, " Гибка ")
    assert first == {"id": first["id"], "name": "Гибка", "position": 1, "archived": False}
    assert add(client, "Сборка")["position"] == 2


def test_duplicate_name_casefold_and_trim_409(client):
    add(client, "Резка")
    other = add(client, "Сборка")
    for response in (client.post(PATH, json={"name": " резка "}), patch(client, other, name="РЕЗКА")):
        assert (response.status_code, response.json()) == (409, {"error": "order_type_exists"})


def test_yo_and_ye_are_different_names(client):
    add(client, "Лёгкая")
    assert client.post(PATH, json={"name": "Легкая"}).status_code == 201


def test_migrated_order_type_constraint_names(session):
    names = session.scalars(text("""
        SELECT conname FROM pg_constraint
        WHERE conrelid = 'order_types'::regclass AND contype IN ('p', 'u', 'c', 'f')
    """))
    assert set(names) == {
        "pk_order_types", "uq_order_types_name", "uq_order_types_normalized_name",
        "ck_order_types_position_positive",
    }
    keys = session.execute(text("""
        SELECT a.attname, c.conname, c.confrelid::regclass::text
        FROM pg_constraint c JOIN pg_attribute a
          ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
        WHERE c.conrelid = 'orders'::regclass AND c.contype = 'f'
          AND a.attname IN ('responsible_user_id', 'order_type_id')
    """))
    assert set(keys) == {
        ("responsible_user_id", "fk_orders_responsible_user_id_users", "users"),
        ("order_type_id", "fk_orders_order_type_id_order_types", "order_types"),
    }


def insert_type(session, name, normalized_name):
    session.execute(text(
        "INSERT INTO order_types (id, name, normalized_name, position) "
        "VALUES (:id, :name, :normalized_name, 2)"
    ), {"id": uuid4(), "name": name, "normalized_name": normalized_name})


@pytest.mark.parametrize(("name", "normalized_name", "constraint"), [
    (" РЕЗКА ", "резка", "uq_order_types_normalized_name"),
    ("Резка", "другой ключ", "uq_order_types_name"),
])
def test_database_rejects_duplicate(session, client, name, normalized_name, constraint):
    add(client, "Резка")
    with pytest.raises(IntegrityError) as failure, session.begin_nested():
        insert_type(session, name, normalized_name)
    assert failure.value.orig.diag.constraint_name == constraint


@pytest.mark.parametrize("operation", ["add", "rename"])
def test_service_translates_exact_name_conflict_at_flush(session, monkeypatch, operation):
    row = order_types.add_order_type(session, SYS, name="Сборка")
    # Снимок до конфликтующей вставки пропускает дубль при предварительной проверке имени.
    snapshot = order_types.list_order_types(session, include_archived=True)
    insert_type(session, "Резка", "другой ключ")
    monkeypatch.setattr(order_types, "list_order_types", lambda *args, **kwargs: snapshot)
    with pytest.raises(OrderTypeExists):
        if operation == "add":
            order_types.add_order_type(session, SYS, name="Резка")
        else:
            order_types.update_order_type(session, SYS, row.id, name="Резка")
    assert row.name == "Сборка"


def test_rename_to_own_name_ok(client):
    row = add(client, "Резка")
    result = patch(client, row, name=" РЕЗКА ")
    assert result.status_code == 200 and result.json() == row | {"name": "РЕЗКА"}


def test_reorder_renumbers_atomically(client):
    a, b, c = [add(client, name) for name in ("А", "Б", "В")]
    def positions():
        return [(r["id"], r["position"]) for r in client.get(PATH, params={"include_archived": True}).json()]
    assert patch(client, c, position=1).status_code == 200
    assert positions() == [(c["id"], 1), (a["id"], 2), (b["id"], 3)]
    assert patch(client, c, position=20).status_code == 200
    assert patch(client, c, position=0, archived=True).status_code == 422
    assert positions() == [(a["id"], 1), (b["id"], 2), (c["id"], 3)]
    assert client.get(PATH).json() == [a, b, c]


def test_archive_and_restore(session, client):
    row = add(client, "Резка")
    result = patch(client, row, name="Сборка", archived=True)
    assert result.status_code == 200 and result.json() == row | {"name": "Сборка", "archived": True}
    actions = session.scalars(select(JournalEntry.action).where(JournalEntry.entity_id == row["id"])).all()
    assert sorted(actions) == ["order_type.add", "order_type.archive", "order_type.rename"]
    assert patch(client, row, archived=False).json() == row | {"name": "Сборка"}


def test_combined_patch_rolls_back_on_archive_failure(session, client, monkeypatch):
    row = add(client, "Резка")

    def failed_archive(*args, **kwargs):
        raise NotFound()

    monkeypatch.setattr("bulat.services.order_types.set_order_type_archived", failed_archive)
    assert patch(client, row, name="Сборка", archived=True).status_code == 404
    assert client.get(PATH).json() == [row]
    assert session.scalars(select(JournalEntry.action).where(JournalEntry.entity_id == row["id"])).all() == [
        "order_type.add"
    ]


def test_list_hides_archived_by_default(client):
    a, b = add(client, "Резка"), add(client, "Сборка")
    assert patch(client, a, archived=True).status_code == 200
    assert client.get(PATH).json() == [b]
    assert client.get(PATH, params={"include_archived": True}).json() == [a | {"archived": True}, b]


@pytest.mark.parametrize("role", ["owner", "staff", "technologist", "master", "agent"])
def test_roles(session, client, client_as, agent_client, role):
    a = add(client, "Резка")
    caller = agent_client() if role == "agent" else client_as(
        role, login="type-editor", section=make_section(session) if role == "master" else None
    )
    assert caller.get(PATH).status_code == (403 if role == "master" else 200)
    permitted = role in {"owner", "staff", "technologist"}
    assert caller.post(PATH, json={"name": "Гибка"}).status_code == (201 if permitted else 403)
    for fields in ({"name": "Сборка"}, {"archived": True}):
        assert patch(caller, a, **fields).status_code == (200 if permitted else 403)


def test_patch_requires_a_field(client):
    row = add(client, "Резка")
    assert patch(client, row).status_code == 422
