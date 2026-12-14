"""Токен лаборатории и забор отзывов `GET /lab/feedback` (план 42, задача 2). Тексты отзывов — вымышленные."""

import hashlib
import os
import stat
from datetime import datetime, timedelta, timezone
from decimal import Decimal as D
from pathlib import Path
from uuid import UUID, uuid4

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, select, text
from sqlalchemy.exc import IntegrityError

from bulat.db.models import ApiToken, Feedback, JournalEntry
from bulat.domain import PayScheme, TokenKind, UserRole
from bulat.journal import Actor, acting
from bulat.security import token_hash
from bulat.services.feedback import attach_file, create_feedback, pull_for_lab
from bulat.services.users import issue_lab_token, resolve_token
from factories import SYS, make_section, make_tablet_token, make_worker, make_worker_token
from test_users import _cli_database, _session

URL = "/api/v1/lab/feedback"
LAB_FIELDS = {"id", "created_at", "kind", "text", "screen", "app", "author_kind", "role", "version"}


def _feedback(session, text, *, created_at=None, author="lab-test-author"):
    row, created = create_feedback(
        session, SYS, id=uuid4(), kind="bug", text=text, screen="/orders", app="office",
        author_kind="human", author=author, role="staff", version="unknown",
    )
    assert created
    if created_at is not None:
        with acting(session, SYS, action="test"):
            row.created_at = created_at
            session.flush()
    session.commit()
    return row


def _cursor(row, *, z=True) -> str:
    # Курсор — серверная отметка выдачи lab_pulled_at и id; время в UTC с «Z».
    at = row.lab_pulled_at.astimezone(timezone.utc).isoformat()
    return f"{at.replace('+00:00', 'Z') if z else at}|{row.id}"


@pytest.fixture
def lab_client(session, _clients):
    def factory(name="lab-feedback"):
        raw, _ = issue_lab_token(session, SYS, name)
        return _clients(raw)

    return factory


def _ids(response):
    assert response.status_code == 200, response.text
    return [item["id"] for item in response.json()["items"]]


def _pulls(session):
    return session.scalars(select(JournalEntry).where(JournalEntry.action == "feedback.lab_pull")
                           .order_by(JournalEntry.id)).all()


def test_lab_pull_pages_by_cursor(lab_client, session):
    rows = [_feedback(session, f"Вымышленный отзыв {n}") for n in range(3)]
    lab = lab_client()
    first = lab.get(URL, params={"limit": 2})
    assert first.status_code == 200, first.text
    page = first.json()
    assert len(page["items"]) == 2 and page["next"]
    second = lab.get(URL, params={"after": page["next"], "limit": 2})
    assert second.status_code == 200, second.text
    rest = second.json()
    assert len(rest["items"]) == 1 and rest["next"]
    got = [item["id"] for item in page["items"] + rest["items"]]
    expected = sorted(rows, key=lambda row: (row.created_at, row.id))
    assert got == [str(row.id) for row in expected]
    # Курсор — отметка выдачи и id последнего элемента страницы, время с «Z» (без «+», который ломает query).
    session.expire_all()
    last = session.get(Feedback, UUID(page["items"][1]["id"]))
    assert page["next"] == _cursor(last) and "Z|" in page["next"] and "+" not in page["next"]
    # Дальше курсора пусто; next не уходит назад от after.
    tail = lab.get(URL, params={"after": rest["next"]}).json()
    assert tail == {"items": [], "next": rest["next"]}


def test_lab_cursor_accepts_z_and_offset(lab_client, session):
    one, two = _feedback(session, "Первый вымышленный"), _feedback(session, "Второй вымышленный")
    lab = lab_client()
    assert _ids(lab.get(URL)) == [str(one.id), str(two.id)]
    session.expire_all()
    one = session.get(Feedback, one.id)
    for cursor in (_cursor(one), _cursor(one, z=False)):
        assert _ids(lab.get(URL, params={"after": cursor})) == [str(two.id)], cursor


def test_lab_pull_marks_once_and_resends_without_cursor(lab_client, session):
    one, two = _feedback(session, "Первый вымышленный"), _feedback(session, "Второй вымышленный")
    lab = lab_client()
    first = lab.get(URL).json()
    assert [item["id"] for item in first["items"]] == [str(one.id), str(two.id)]
    session.expire_all()
    marked = {row.id: row.lab_pulled_at for row in session.scalars(select(Feedback)).all()}
    assert all(marked.values())
    entries = _pulls(session)
    assert {entry.actor for entry in entries} == {"agent:lab:lab-feedback"}
    assert sorted(entry.entity_id for entry in entries) == sorted([str(one.id), str(two.id)])
    # С курсором сборщика выданное не повторяется.
    assert _ids(lab.get(URL, params={"after": first["next"]})) == []
    # Без курсора — всё, что выдавалось (сборщик без сохранённого курсора начинает с начала); отметки прежние.
    assert _ids(lab.get(URL)) == [str(one.id), str(two.id)]
    session.expire_all()
    assert {row.id: row.lab_pulled_at for row in session.scalars(select(Feedback)).all()} == marked
    # Повторная выдача тоже в журнале, тем же действием.
    again = _pulls(session)[len(entries):]
    assert sorted(entry.entity_id for entry in again) == sorted([str(one.id), str(two.id)])
    assert {entry.actor for entry in again} == {"agent:lab:lab-feedback"}


def test_lost_first_response_is_resent_without_cursor(lab_client, session):
    # (a) Первый забор без курсора, ответ потерялся: повтор без курсора отдаёт ту же запись.
    row = _feedback(session, "Отзыв, чей ответ потерялся")
    lab = lab_client()
    assert _ids(lab.get(URL)) == [str(row.id)]
    assert _ids(lab.get(URL)) == [str(row.id)]


def test_lost_response_with_late_row_is_resent_with_same_cursor(lab_client, session):
    # (b) Поздно закоммиченная A (created_at раньше курсора C) выдана с after=C, ответ потерялся:
    # повтор с тем же after=C отдаёт A снова.
    now = datetime.now(timezone.utc)
    late_b = _feedback(session, "Отзыв B", created_at=now)
    lab = lab_client()
    first = lab.get(URL).json()
    assert [item["id"] for item in first["items"]] == [str(late_b.id)]
    acked = first["next"]
    row_a = _feedback(session, "Отзыв A", created_at=now - timedelta(minutes=5))
    assert _ids(lab.get(URL, params={"after": acked})) == [str(row_a.id)]
    assert _ids(lab.get(URL, params={"after": acked})) == [str(row_a.id)]


def test_late_committed_row_is_not_lost(lab_client, session):
    # created_at ставит приложение до коммита: запись, закоммиченная позже, может нести более раннее время.
    now = datetime.now(timezone.utc)
    late_b = _feedback(session, "Отзыв B", created_at=now)
    lab = lab_client()
    first = lab.get(URL).json()
    assert [item["id"] for item in first["items"]] == [str(late_b.id)]
    acked = first["next"]
    row_a = _feedback(session, "Отзыв A", created_at=now - timedelta(minutes=5))
    assert row_a.created_at < late_b.created_at
    # Следующий забор с курсором сборщика (после B) — A приходит.
    second = lab.get(URL, params={"after": acked}).json()
    assert [item["id"] for item in second["items"]] == [str(row_a.id)]
    # Никогда не выданная запись приходит, сколько бы ни ушёл курсор вперёд.
    row_c = _feedback(session, "Отзыв C", created_at=now - timedelta(minutes=10))
    assert _ids(lab.get(URL, params={"after": second["next"]})) == [str(row_c.id)]


def test_pull_for_lab_marks_after_every_issued_cursor(session):
    # Новая отметка строго больше любой выданной раньше и любого присланного курсора — даже если часы равны
    # или отстают.
    actor = Actor("agent", "lab:lab-feedback")
    future = datetime.now(timezone.utc) + timedelta(hours=1)
    early = _feedback(session, "Выдан «в будущем»")
    with acting(session, SYS, action="test"):
        early.lab_pulled_at = future
        session.flush()
    fresh = [_feedback(session, f"Свежий {n}") for n in range(2)]
    rows = pull_for_lab(session, actor, after=(future, early.id))
    assert [row.id for row in rows] == [row.id for row in sorted(fresh, key=lambda r: (r.created_at, r.id))]
    marks = [row.lab_pulled_at for row in rows]
    assert future < marks[0] < marks[1]
    # Присланный курсор впереди всех отметок: свежая запись всё равно ляжет после него.
    ahead = future + timedelta(days=1)
    late = _feedback(session, "После курсора из будущего")
    rows = pull_for_lab(session, actor, after=(ahead, uuid4()))
    assert [row.id for row in rows] == [late.id] and late.lab_pulled_at > ahead


def test_lab_items_have_no_author_and_status(lab_client, client, session):
    row = _feedback(session, "Вымышленный отзыв со статусом", author="secret-login")
    assert client.put(f"/api/v1/feedback/{row.id}/status",
                      json={"status": "in_progress", "note": "Заметка владельца"}).status_code == 200
    response = lab_client().get(URL)
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert set(item) == LAB_FIELDS | {"files"} and item["files"] == []
    assert item["id"] == str(row.id) and item["author_kind"] == "human" and item["role"] == "staff"
    assert "secret-login" not in response.text and "Заметка владельца" not in response.text


# Вложения в выдаче лаборатории (план 44, задача 2). Байты собираются здесь же, вымышленные.
PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(range(40))
PDF = b"%PDF-1.4\n%vymysel-lab\ntrailer\n<<>>\n%%EOF\n"


def _attach(session, row, content, *, name="shot.png", author="lab-test-author"):
    file, created = attach_file(session, SYS, row.id, id=uuid4(), name=name, content=content,
                                author_kind="human", author=author)
    assert created
    session.commit()
    return file


def _file_url(feedback_id, file_id):
    return f"{URL}/{feedback_id}/files/{file_id}"


def test_lab_item_lists_files_without_author(lab_client, session):
    row = _feedback(session, "Вымышленный отзыв со снимком", author="secret-login")
    png = _attach(session, row, PNG, name="снимок.png", author="secret-login")
    pdf = _attach(session, row, PDF, name="акт.pdf", author="secret-login")
    response = lab_client().get(URL)
    assert response.status_code == 200, response.text
    [item] = response.json()["items"]
    assert set(item) == LAB_FIELDS | {"files"}
    assert not {"author", "status", "status_note", "lab_pulled_at"} & set(item)
    assert item["files"] == [
        {"id": str(png.id), "name": "снимок.png", "mime": "image/png", "size": len(PNG),
         "sha256": hashlib.sha256(PNG).hexdigest()},
        {"id": str(pdf.id), "name": "акт.pdf", "mime": "application/pdf", "size": len(PDF),
         "sha256": hashlib.sha256(PDF).hexdigest()},
    ]
    assert "secret-login" not in response.text


def test_lab_reads_file_content(lab_client, session):
    row = _feedback(session, "Вымышленный отзыв с PDF")
    pdf = _attach(session, row, PDF, name="акт.pdf")
    lab = lab_client()
    before = len(session.scalars(select(JournalEntry)).all())
    response = lab.get(_file_url(row.id, pdf.id))
    assert response.status_code == 200, response.text
    assert response.content == PDF
    assert response.headers["content-type"].startswith("application/pdf")
    assert response.headers["x-content-type-options"] == "nosniff"
    # Чтение файла журнал не пишет: выдачу журналит забор (feedback.lab_pull).
    session.expire_all()
    assert len(session.scalars(select(JournalEntry)).all()) == before


def test_lab_file_of_other_feedback_is_404(lab_client, session):
    one, two = _feedback(session, "Первый вымышленный"), _feedback(session, "Второй вымышленный")
    file = _attach(session, one, PNG)
    lab = lab_client()
    assert lab.get(_file_url(two.id, file.id)).status_code == 404
    assert lab.get(_file_url(one.id, uuid4())).status_code == 404
    assert lab.get(_file_url(uuid4(), file.id)).status_code == 404
    assert lab.get(f"{URL}/{one.id}/files/not-a-uuid").status_code == 422


def test_human_agent_device_refused_on_lab_file(client, client_as, agent_client, anon_client, _clients, session):
    row = _feedback(session, "Вымышленный отзыв")
    path = _file_url(row.id, _attach(session, row, PNG).id)
    assert client.get(path).status_code == 403
    assert client_as(UserRole.STAFF, login="lab-file-staff").get(path).status_code == 403
    assert agent_client("lab-feedback").get(path).status_code == 403
    section = make_section(session, name="Лаб-участок файлов")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    assert _clients(make_worker_token(session, worker)).get(path).status_code == 403
    assert _clients(make_tablet_token(session, section)).get(path).status_code == 403
    assert anon_client.get(path).status_code == 401


def test_late_attachment_redelivers_feedback(lab_client, session):
    row = _feedback(session, "Отзыв, к которому файл пришёл позже")
    first_file = _attach(session, row, PNG)
    lab = lab_client()
    first = lab.get(URL).json()
    assert [(item["id"], len(item["files"])) for item in first["items"]] == [(str(row.id), 1)]
    acked = first["next"]
    assert _ids(lab.get(URL, params={"after": acked})) == []
    # Планшет долго был без связи: второе вложение пришло после забора — отзыв снова «никогда не выданный».
    late_file = _attach(session, row, PDF, name="акт.pdf")
    session.expire_all()
    assert session.get(Feedback, row.id).lab_pulled_at is None
    second = lab.get(URL, params={"after": acked})
    assert second.status_code == 200, second.text
    page = second.json()
    [item] = page["items"]
    assert item["id"] == str(row.id)
    assert [file["id"] for file in item["files"]] == [str(first_file.id), str(late_file.id)]
    assert page["next"] != acked
    session.expire_all()
    again = session.get(Feedback, row.id)
    assert page["next"] == _cursor(again)
    stamp, _, _ = acked.rpartition("|")
    assert again.lab_pulled_at > datetime.fromisoformat(stamp)
    assert _ids(lab.get(URL, params={"after": page["next"]})) == []


def test_lab_bad_cursor_and_limit(lab_client):
    lab = lab_client()
    for after in ("x", "2026-12-06T10:00:00|not-uuid", f"not-a-date|{uuid4()}", f"2026-12-06T10:00:00|{uuid4()}"):
        response = lab.get(URL, params={"after": after})
        assert response.status_code == 422, (after, response.text)
        assert response.json()["error"] == "invalid_cursor"
    assert lab.get(URL, params={"limit": 0}).status_code == 422
    assert lab.get(URL, params={"limit": 501}).status_code == 422


def test_lab_token_refused_elsewhere(lab_client, session):
    lab = lab_client()
    for path in ("/orders", "/feedback", "/reports/morning", "/auth/me", "/actions", "/worker/me"):
        response = lab.get(f"/api/v1{path}")
        assert response.status_code == 403, (path, response.text)
    body = {"id": str(uuid4()), "kind": "idea", "text": "Вымышленный", "screen": "/orders", "app": "office"}
    assert lab.post("/api/v1/feedback", json=body).status_code == 403
    assert lab.post("/api/v1/worker/feedback", json={**body, "app": "worker"}).status_code == 403
    assert lab.post("/api/v1/auth/logout").status_code == 403
    # Отказ на чужих путях не отзывает токен: забор работает.
    assert lab.get(URL).status_code == 200


# Без токена открыты: вход, проверка здоровья, шаблоны, вход рабочего (public_router). /lab/feedback — свой reader.
OPEN_ROUTES = {"/api/v1/auth/login", "/api/v1/health", "/api/v1/templates/estimate.xlsx",
               "/api/v1/templates/parts.xlsx", "/api/v1/worker/sign-in"}


def _calls(dependant):
    yield dependant.call
    for sub in dependant.dependencies:
        yield from _calls(sub)


def test_every_route_but_lab_feedback_refuses_lab_token(client):
    # Структурно: каждый маршрут API, кроме открытых и забора лаборатории, зависит от get_principal (он отказывает
    # токену lab), а resolve_principal без get_principal есть только у /lab/feedback и файлов отзыва под ним.
    from fastapi.routing import APIRoute, iter_route_contexts

    from bulat.api.deps import get_principal, resolve_principal

    routes = [route for route in iter_route_contexts(client.app.routes) if isinstance(route.original_route, APIRoute)]
    assert len(routes) > 40
    seen_open, lab_only = set(), set()
    for route in routes:
        calls = set(_calls(route.dependant))
        if route.path in OPEN_ROUTES:
            seen_open.add(route.path)
            assert resolve_principal not in calls or get_principal in calls, route.path
            continue
        if get_principal in calls:
            continue
        lab_only.add(route.path)
        assert resolve_principal in calls, (route.path, route.methods)
    assert lab_only == {"/api/v1/lab/feedback", "/api/v1/lab/feedback/{feedback_id}/files/{file_id}"}
    assert seen_open == OPEN_ROUTES


def test_agent_and_human_refused_on_lab_feedback(client, client_as, agent_client, anon_client, _clients, session):
    _feedback(session, "Вымышленный отзыв")
    assert client.get(URL).status_code == 403
    assert client_as(UserRole.STAFF, login="lab-staff").get(URL).status_code == 403
    assert agent_client("lab-feedback").get(URL).status_code == 403
    section = make_section(session, name="Лаб-участок")
    worker = make_worker(session, section, PayScheme.HOURLY, D("400"))
    assert _clients(make_worker_token(session, worker)).get(URL).status_code == 403
    assert _clients(make_tablet_token(session, section)).get(URL).status_code == 403
    assert anon_client.get(URL).status_code == 401
    session.expire_all()
    assert session.scalars(select(Feedback.lab_pulled_at)).all() == [None]


def test_lab_token_constraints(session):
    def rejected(row):
        with pytest.raises(IntegrityError):
            with session.begin_nested(), acting(session, SYS):
                session.add(row)
                session.flush()

    rejected(ApiToken(token_hash="31" * 32, kind=TokenKind.LAB))
    rejected(ApiToken(token_hash="32" * 32, kind=TokenKind.LAB, agent_name="lab-x",
                      expires_at=datetime(2027, 1, 1, tzinfo=timezone.utc)))
    rejected(ApiToken(token_hash="33" * 32, kind=TokenKind.LAB, agent_name="lab-x", label="x"))
    raw, token = issue_lab_token(session, SYS, "lab-feedback")
    assert raw.startswith("bulat_l_")
    assert (token.kind, token.agent_name, token.expires_at) == (TokenKind.LAB, "lab-feedback", None)
    assert resolve_token(session, raw, now=datetime.now(timezone.utc)) is token


def test_lab_token_migration_roundtrip(pg_server):
    url = _cli_database(pg_server, "bulat_lab_token_roundtrip")
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    insert = text("INSERT INTO api_tokens (id, token_hash, kind, agent_name) VALUES (:id, :hash, 'lab', 'lab-feedback')")
    engine = create_engine(url)
    try:
        with engine.begin() as conn:
            conn.execute(insert, {"id": uuid4(), "hash": "41" * 32})
        command.downgrade(config, "0018")
        with engine.begin() as conn:
            assert conn.execute(text("SELECT count(*) FROM api_tokens WHERE kind = 'lab'")).scalar() == 0
        with pytest.raises(IntegrityError), engine.begin() as conn:
            conn.execute(insert, {"id": uuid4(), "hash": "42" * 32})
        command.upgrade(config, "head")
        with engine.begin() as conn:
            conn.execute(insert, {"id": uuid4(), "hash": "43" * 32})
    finally:
        engine.dispose()


def test_cli_lab_token_writes_file_and_journal(pg_server, tmp_path, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_lab_token")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    out_file = tmp_path / "lab-feedback.token"
    assert main(["lab", "token", "--name", "lab-feedback", "--out", str(out_file)]) == 0
    captured = capsys.readouterr()
    assert "token_id=" in captured.out and "name=lab-feedback" in captured.out and "file=" in captured.out
    raw = out_file.read_text(encoding="utf-8")
    assert raw.startswith("bulat_l_")
    assert raw not in captured.out and raw not in captured.err
    if os.name == "posix":
        assert stat.S_IMODE(out_file.stat().st_mode) == 0o600

    # Занятый путь: файл не трогаем, второго токена нет.
    assert main(["lab", "token", "--name", "lab-feedback", "--out", str(out_file)]) == 2
    assert "file_exists" in capsys.readouterr().err
    assert out_file.read_text(encoding="utf-8") == raw
    # Неверное имя: ни токена, ни файла.
    bad = tmp_path / "bad.token"
    assert main(["lab", "token", "--name", "Lab Feedback", "--out", str(bad)]) == 2
    assert "invalid_agent_name" in capsys.readouterr().err
    assert not bad.exists()

    with _session(database_url) as s:
        token = s.scalars(select(ApiToken)).one()
        assert (token.kind, token.agent_name, token.expires_at, token.token_hash) == (
            TokenKind.LAB, "lab-feedback", None, token_hash(raw),
        )
        entries = s.scalars(select(JournalEntry).where(JournalEntry.action == "lab_token.issue")).all()
        assert [entry.actor for entry in entries] == ["system:cli"]
        assert raw not in str([entry.before for entry in entries] + [entry.after for entry in entries])


def test_lab_revoke(pg_server, tmp_path, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_lab_revoke")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["lab", "token", "--name", "lab-feedback", "--out", str(tmp_path / "lab.token")]) == 0
    # Агент с тем же именем — другой вид токена: отзыв лаборатории его не трогает.
    assert main(["agents", "token", "--agent", "lab-feedback", "--out", str(tmp_path / "agent.token")]) == 0
    capsys.readouterr()
    assert main(["lab", "revoke", "--name", "lab-feedback"]) == 0
    assert "revoked=1" in capsys.readouterr().out
    assert main(["lab", "revoke", "--name", "lab-feedback"]) == 0
    assert "revoked=0" in capsys.readouterr().out

    now = datetime.now(timezone.utc)
    with _session(database_url) as s:
        assert resolve_token(s, (tmp_path / "lab.token").read_text(encoding="utf-8"), now=now) is None
        assert resolve_token(s, (tmp_path / "agent.token").read_text(encoding="utf-8"), now=now) is not None
        actors = s.scalars(select(JournalEntry.actor).where(JournalEntry.action == "lab_token.revoke")).all()
        assert set(actors) == {"system:cli"}
