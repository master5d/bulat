"""Отзывы с экранов кабины и приложения рабочего (план 42, задача 1). Тексты отзывов — вымышленные."""

from decimal import Decimal as D
from uuid import uuid4

from sqlalchemy import func, select

from bulat.db.models import Feedback, JournalEntry
from bulat.domain import PayScheme, UserRole
from factories import make_section, make_shop, make_tablet_token, make_worker, make_worker_token


def _body(**overrides):
    body = {
        "id": str(uuid4()),
        "kind": "bug",
        "text": "Кнопка сохранения не нажимается",
        "screen": "/orders",
        "app": "office",
    }
    body.update(overrides)
    return body


def _journal(session, action):
    session.expire_all()
    return session.scalars(select(JournalEntry).where(JournalEntry.action == action)).all()


def _count(session, feedback_id=None):
    query = select(func.count()).select_from(Feedback)
    if feedback_id is not None:
        query = query.where(Feedback.id == feedback_id)
    return session.scalar(query)


def test_office_feedback_created_with_principal_author(client_as, session):
    http = client_as(UserRole.STAFF, login="fb-staff")
    body = _body(kind="inconvenience", text="  Неудобно искать заказ по номеру  ", screen="/orders?page=2", app="office")
    response = http.post("/api/v1/feedback", json=body)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["id"] == body["id"]
    assert data["kind"] == "inconvenience"
    assert data["text"] == "Неудобно искать заказ по номеру"
    assert data["screen"] == "/orders"
    assert data["app"] == "office"
    assert (data["author_kind"], data["author"], data["role"]) == ("human", "fb-staff", "staff")
    assert data["status"] == "new"
    # Заметка владельца и отметка выгрузки в лабораторию автору не показываются.
    assert "status_note" not in data
    assert "lab_pulled_at" not in data
    assert data["version"] == "unknown"
    assert data["created_at"]
    entries = [entry for entry in _journal(session, "feedback.create") if entry.entity_id == body["id"]]
    assert [entry.actor for entry in entries] == ["human:fb-staff"]


def test_author_fields_from_client_are_refused(client_as, session):
    http = client_as(UserRole.MASTER, login="fb-master", section=make_section(session, name="Сварка"))
    response = http.post("/api/v1/feedback", json=_body(author="кто-то другой"))
    assert response.status_code == 422, response.text
    ok = http.post("/api/v1/feedback", json=_body(app="master", screen="/w/master"))
    assert ok.status_code == 201, ok.text
    assert (ok.json()["author"], ok.json()["role"], ok.json()["app"]) == ("fb-master", "master", "master")


def test_repeat_same_id_returns_same_record(client_as, session):
    http = client_as(UserRole.TECHNOLOGIST, login="fb-tech")
    body = _body(kind="idea", text="Добавить фильтр по участку")
    first = http.post("/api/v1/feedback", json=body)
    assert first.status_code == 201, first.text
    again = http.post("/api/v1/feedback", json=body)
    assert again.status_code == 200, again.text
    changed = http.post("/api/v1/feedback", json={**body, "text": "Другой текст того же отзыва"})
    assert changed.status_code == 200, changed.text
    assert again.json()["id"] == changed.json()["id"] == body["id"]
    assert changed.json()["text"] == "Добавить фильтр по участку"
    for response in (again, changed):
        assert "status_note" not in response.json() and "lab_pulled_at" not in response.json()
    assert _count(session, body["id"]) == 1
    assert len([entry for entry in _journal(session, "feedback.create") if entry.entity_id == body["id"]]) == 1


def _race_feedback_get(session, monkeypatch, feedback_id):
    # Два одновременных запроса с одним id: второй не увидел запись первого и упёрся в первичный ключ при вставке.
    session.expunge(session.get(Feedback, feedback_id))
    real_get = session.get
    missed = []

    def racing_get(model, key, *args, **kwargs):
        if model is Feedback and not missed:
            missed.append(key)
            return None
        return real_get(model, key, *args, **kwargs)

    monkeypatch.setattr(session, "get", racing_get)
    return missed


def test_same_id_race_returns_existing(client_as, session, monkeypatch):
    http = client_as(UserRole.STAFF, login="fb-race")
    body = _body(text="Двойное нажатие отправки")
    assert http.post("/api/v1/feedback", json=body).status_code == 201
    missed = _race_feedback_get(session, monkeypatch, body["id"])
    again = http.post("/api/v1/feedback", json=body)
    assert again.status_code == 200, again.text
    assert again.json()["id"] == body["id"]
    assert [str(key) for key in missed] == [body["id"]]
    assert _count(session, body["id"]) == 1
    assert len([entry for entry in _journal(session, "feedback.create") if entry.entity_id == body["id"]]) == 1


def test_same_id_race_of_other_author_is_conflict(client_as, session, monkeypatch):
    body = _body()
    assert client_as(UserRole.STAFF, login="fb-race-one").post("/api/v1/feedback", json=body).status_code == 201
    other = client_as(UserRole.STAFF, login="fb-race-two")
    missed = _race_feedback_get(session, monkeypatch, body["id"])
    response = other.post("/api/v1/feedback", json=body)
    assert response.status_code == 409, response.text
    assert [str(key) for key in missed] == [body["id"]]
    assert _count(session, body["id"]) == 1


def test_repeat_id_of_other_author_is_conflict(client_as):
    body = _body()
    assert client_as(UserRole.STAFF, login="fb-one").post("/api/v1/feedback", json=body).status_code == 201
    response = client_as(UserRole.STAFF, login="fb-two").post("/api/v1/feedback", json=body)
    assert response.status_code == 409, response.text
    assert "text" not in response.json()


def test_worker_and_tablet_feedback(_clients, session):
    make_shop(session)
    section = make_section(session, name="Сборка")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))

    phone = _clients(make_worker_token(session, worker))
    body = _body(kind="bug", text="Не видно моих часов за вчера", screen="/w/today", app="worker")
    response = phone.post("/api/v1/worker/feedback", json=body)
    assert response.status_code == 201, response.text
    data = response.json()
    assert data["id"] == body["id"]
    assert (data["author_kind"], data["author"], data["role"]) == ("worker", worker.personnel_no, None)
    assert "status_note" not in data and "lab_pulled_at" not in data
    replay = phone.post("/api/v1/worker/feedback", json=body)
    assert replay.status_code == 200, replay.text
    assert replay.json()["id"] == body["id"]
    assert "status_note" not in replay.json() and "lab_pulled_at" not in replay.json()
    assert _count(session, body["id"]) == 1

    tablet = _clients(make_tablet_token(session, section))
    tablet_body = _body(kind="idea", text="Крупнее цифры на табло", screen="/w", app="worker")
    response = tablet.post("/api/v1/worker/feedback", json=tablet_body)
    assert response.status_code == 201, response.text
    assert response.json()["author_kind"] == "tablet"
    assert response.json()["role"] is None

    actors = {entry.actor for entry in _journal(session, "feedback.submit")}
    assert f"worker:{worker.personnel_no}" in actors
    assert any(actor.startswith("tablet:") for actor in actors)

    # Устройство не ходит человеческим путём, человек — путём устройств.
    assert phone.post("/api/v1/feedback", json=_body()).status_code == 403
    assert tablet.get("/api/v1/feedback").status_code == 403


def test_human_cannot_use_device_route(client):
    assert client.post("/api/v1/worker/feedback", json=_body(app="worker")).status_code == 403


def test_text_blank_or_too_long_is_422(client_as, session):
    http = client_as(UserRole.STAFF, login="fb-limits")
    for text in ("   ", "", "я" * 4001):
        response = http.post("/api/v1/feedback", json=_body(text=text))
        assert response.status_code == 422, (len(text), response.text)
        assert any(item["loc"][-1] == "text" for item in response.json()["detail"]), response.text
    assert http.post("/api/v1/feedback", json=_body(text="я" * 4000)).status_code == 201
    assert http.post("/api/v1/feedback", json=_body(kind="praise")).status_code == 422
    assert http.post("/api/v1/feedback", json=_body(app="lab")).status_code == 422
    assert http.post("/api/v1/feedback", json=_body(screen="/" + "x" * 255)).status_code == 422
    assert _count(session) == 1


def test_owner_lists_and_sets_status(client, client_as, session):
    staff = client_as(UserRole.STAFF, login="fb-list")
    first, second, third = (_body(text=f"Вымышленный отзыв {n}") for n in (1, 2, 3))
    for body in (first, second, third):
        assert staff.post("/api/v1/feedback", json=body).status_code == 201

    listed = client.get("/api/v1/feedback")
    assert listed.status_code == 200, listed.text
    assert [row["id"] for row in listed.json()] == [third["id"], second["id"], first["id"]]
    # Владелец видит служебные поля, скрытые от автора.
    assert all(row["status_note"] is None and row["lab_pulled_at"] is None for row in listed.json())
    assert [row["id"] for row in client.get("/api/v1/feedback", params={"limit": 2}).json()] == [
        third["id"], second["id"],
    ]

    response = client.put(f"/api/v1/feedback/{second['id']}/status",
                          json={"status": "in_progress", "note": "  Разбираем на этой неделе  "})
    assert response.status_code == 200, response.text
    assert (response.json()["status"], response.json()["status_note"]) == ("in_progress", "Разбираем на этой неделе")
    entries = [entry for entry in _journal(session, "feedback.status") if entry.entity_id == second["id"]]
    assert [entry.actor for entry in entries] == ["human:test"]

    assert [row["id"] for row in client.get("/api/v1/feedback", params={"status": "new"}).json()] == [
        third["id"], first["id"],
    ]
    assert [row["id"] for row in client.get("/api/v1/feedback", params={"status": "in_progress"}).json()] == [
        second["id"],
    ]

    done = client.put(f"/api/v1/feedback/{second['id']}/status", json={"status": "done"})
    assert done.status_code == 200, done.text
    assert (done.json()["status"], done.json()["status_note"]) == ("done", None)

    assert client.put(f"/api/v1/feedback/{uuid4()}/status", json={"status": "done"}).status_code == 404
    assert client.put(f"/api/v1/feedback/{first['id']}/status", json={"status": "closed"}).status_code == 422
    assert client.put(f"/api/v1/feedback/{first['id']}/status",
                      json={"status": "done", "note": "я" * 2001}).status_code == 422
    assert client.get("/api/v1/feedback", params={"limit": 0}).status_code == 422


def test_non_owner_cannot_list_or_set_status(client, client_as, session):
    body = _body()
    assert client.post("/api/v1/feedback", json=body).status_code == 201
    section = make_section(session, name="Покраска")
    for role in (UserRole.STAFF, UserRole.MASTER, UserRole.TECHNOLOGIST):
        http = client_as(role, login=f"fb-no-{role.value}", section=section if role == UserRole.MASTER else None)
        assert http.get("/api/v1/feedback").status_code == 403
        response = http.put(f"/api/v1/feedback/{body['id']}/status", json={"status": "done"})
        assert response.status_code == 403


def test_agent_token_refused_on_feedback(client, agent_client):
    agent = agent_client("fb-bot")
    body = _body()
    assert agent.get("/api/v1/feedback").status_code == 403
    assert agent.post("/api/v1/feedback", json=body).status_code == 403
    assert agent.post("/api/v1/worker/feedback", json=_body(app="worker")).status_code == 403
    assert client.post("/api/v1/feedback", json=body).status_code == 201
    assert agent.put(f"/api/v1/feedback/{body['id']}/status", json={"status": "done"}).status_code == 403
