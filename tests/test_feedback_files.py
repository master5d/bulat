"""Вложения к отзыву: хранение и маршруты (план 44, задача 1). Тексты, имена и байты файлов — вымышленные."""

import asyncio
import hashlib
import unicodedata
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier
from uuid import UUID, uuid4

from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, func, select

from bulat.db.models import Feedback, FeedbackFile, JournalEntry
from bulat.db.session import BulatSession
from bulat.domain import FeedbackStatus, UserRole
from bulat.errors import BulatError
from bulat.journal import Actor, acting
from bulat.services import feedback as service
from bulat.services.feedback import MAX_FEEDBACK_BYTES, MAX_FEEDBACK_FILES
from bulat.services.users import issue_lab_token
from factories import SYS, make_section, make_tablet_token

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00\x00\x00\rIHDR" + bytes(range(32))
JPEG = b"\xff\xd8\xff\xe0" + bytes(range(24))
WEBP = b"RIFF" + (20).to_bytes(4, "little") + b"WEBPVP8 " + bytes(12)
PDF = b"%PDF-1.4\n%vymysel\n1 0 obj\n<<>>\nendobj\ntrailer\n<<>>\n%%EOF\n"
HTML = b"<html><body><script>alert(1)</script></body></html>"


def _png(size):
    return PNG + b"\x00" * (size - len(PNG))


def _feedback(http, *, device=False, text="Вымышленная ошибка на экране"):
    body = {"id": str(uuid4()), "kind": "bug", "text": text, "screen": "/w" if device else "/orders",
            "app": "worker" if device else "office"}
    response = http.post("/api/v1/worker/feedback" if device else "/api/v1/feedback", json=body)
    assert response.status_code == 201, response.text
    return body["id"]


def _upload(http, feedback_id, content, *, name="shot.png", file_id=None, device=False):
    path = f"/api/v1/{'worker/' if device else ''}feedback/{feedback_id}/files"
    return http.post(path, data={"id": str(file_id or uuid4())},
                     files={"file": (name, content, "application/octet-stream")})


def _files(session, feedback_id):
    session.expire_all()
    return session.scalar(select(func.count()).select_from(FeedbackFile).where(FeedbackFile.feedback_id == feedback_id))


def _journal(session, action):
    session.expire_all()
    return session.scalars(select(JournalEntry).where(JournalEntry.action == action)).all()


def test_author_attaches_png_and_pdf(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-staff")
    feedback_id = _feedback(http)
    file_id = uuid4()
    png = _upload(http, feedback_id, PNG, name="снимок экрана.png", file_id=file_id)
    assert png.status_code == 201, png.text
    data = png.json()
    assert set(data) == {"id", "feedback_id", "name", "mime", "size", "sha256", "uploaded_at"}
    assert (data["id"], data["feedback_id"], data["name"]) == (str(file_id), feedback_id, "снимок экрана.png")
    assert (data["mime"], data["size"], data["sha256"]) == ("image/png", len(PNG), hashlib.sha256(PNG).hexdigest())
    assert data["uploaded_at"]
    pdf = _upload(http, feedback_id, PDF, name="C:\\docs\\акт.pdf")
    assert pdf.status_code == 201, pdf.text
    assert (pdf.json()["mime"], pdf.json()["name"]) == ("application/pdf", "акт.pdf")
    assert _files(session, feedback_id) == 2
    entries = [entry for entry in _journal(session, "feedback.file_add") if entry.entity == "feedback_files"]
    assert [entry.entity_id for entry in entries] == [str(file_id), pdf.json()["id"]]
    for entry in entries:
        assert entry.actor == "human:fbf-staff"
        assert "name" not in entry.after and "content" not in entry.after
        assert entry.after["sha256"] and entry.after["mime"]


def test_device_attaches_via_worker_path(client, _clients, session):
    tablet = _clients(make_tablet_token(session, make_section(session, name="Сварка")))
    feedback_id = _feedback(tablet, device=True)
    response = _upload(tablet, feedback_id, JPEG, name="photo.jpg", device=True)
    assert response.status_code == 201, response.text
    assert response.json()["mime"] == "image/jpeg"
    webp = _upload(tablet, feedback_id, WEBP, name="kadr.webp", device=True)
    assert webp.status_code == 201 and webp.json()["mime"] == "image/webp", webp.text
    entries = _journal(session, "feedback.file_submit")
    assert len(entries) == 2 and all(entry.actor.startswith("tablet:") for entry in entries)
    assert all("name" not in entry.after and "content" not in entry.after for entry in entries)
    # Устройство не ходит путём людей, человек — путём устройств.
    assert _upload(tablet, feedback_id, PNG).status_code == 403
    assert _upload(client, feedback_id, PNG, device=True).status_code == 403


def test_repeat_file_id_is_200_no_duplicate(client, client_as, session):
    http = client_as(UserRole.MASTER, login="fbf-master", section=make_section(session, name="Сборка"))
    feedback_id = _feedback(http)
    file_id = uuid4()
    first = _upload(http, feedback_id, PNG, file_id=file_id)
    assert first.status_code == 201, first.text
    again = _upload(http, feedback_id, PNG, file_id=file_id)
    assert again.status_code == 200, again.text
    assert again.json() == first.json()
    # Повтор после смены статуса владельцем: та же запись, без проверки статуса.
    assert client.put(f"/api/v1/feedback/{feedback_id}/status", json={"status": "done"}).status_code == 200
    late = _upload(http, feedback_id, PDF, file_id=file_id, name="другое.pdf")
    assert late.status_code == 200, late.text
    assert late.json() == first.json()
    assert _files(session, feedback_id) == 1
    assert len(_journal(session, "feedback.file_add")) == 1


def test_type_by_signature_not_name(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-type")
    feedback_id = _feedback(http)
    masked = _upload(http, feedback_id, HTML, name="photo.png")
    assert masked.status_code == 422, masked.text
    assert masked.json()["error"] == "feedback_file_type"
    for content in (b"", b"GIF89a" + bytes(10), b"RIFF\x00\x00\x00\x00WAVEfmt "):
        assert _upload(http, feedback_id, content).json()["error"] == "feedback_file_type"
    renamed = _upload(http, feedback_id, PNG, name="scan.pdf")
    assert renamed.status_code == 201, renamed.text
    assert (renamed.json()["mime"], renamed.json()["name"]) == ("image/png", "scan.pdf")
    assert _files(session, feedback_id) == 1


def test_sniff_mime():
    assert service.sniff_mime(PNG) == "image/png"
    assert service.sniff_mime(JPEG) == "image/jpeg"
    assert service.sniff_mime(WEBP) == "image/webp"
    assert service.sniff_mime(PDF) == "application/pdf"
    assert service.sniff_mime(HTML) is None
    assert service.sniff_mime(PNG[:7]) is None
    assert service.FILE_MIMES == ("image/png", "image/jpeg", "image/webp", "application/pdf")


def test_clean_file_name_drops_control_and_format_chars():
    # U+202E (RIGHT-TO-LEFT OVERRIDE, Cf) показывает «exe.png» как «…gnp.exe» наоборот; ESC — Cc.
    cleaned = service.clean_file_name("\x1bE‮gnp.exe")
    assert cleaned == "Egnp.exe"
    assert not any(unicodedata.category(ch) in ("Cc", "Cf") for ch in cleaned)
    assert service.clean_file_name("a​b\tc\x7f.png") == "abc.png"


def test_clean_file_name_dot_names_become_file():
    for raw in ("..", ".", "", "  ", "‮", "dir/..", "dir\\.", "\x00\x1b"):
        assert service.clean_file_name(raw) == "file", repr(raw)
    assert service.clean_file_name("../../etc/passwd") == "passwd"
    assert service.clean_file_name("снимок экрана.png") == "снимок экрана.png"


def test_fourth_file_is_422_and_total_over_limit_is_413(client_as, session):
    assert (MAX_FEEDBACK_FILES, MAX_FEEDBACK_BYTES) == (3, 10 * 1024 * 1024)
    http = client_as(UserRole.STAFF, login="fbf-limit")
    feedback_id = _feedback(http)
    for content in (PNG, JPEG, PDF):
        assert _upload(http, feedback_id, content).status_code == 201
    fourth = _upload(http, feedback_id, WEBP)
    assert (fourth.status_code, fourth.json()) == (422, {"error": "feedback_files_limit", "detail": {"max_files": 3}})
    assert _files(session, feedback_id) == 3

    big = _feedback(http, text="Второй вымышленный отзыв")
    first = _png(6 * 1024 * 1024)
    assert _upload(http, big, first).status_code == 201
    over = _upload(http, big, _png(MAX_FEEDBACK_BYTES + 1 - len(first)))
    assert (over.status_code, over.json()) == (413, {"error": "file_too_large",
                                                      "detail": {"max_bytes": MAX_FEEDBACK_BYTES}})
    exact = _upload(http, big, _png(MAX_FEEDBACK_BYTES - len(first)))
    assert exact.status_code == 201, exact.text
    assert _files(session, big) == 2


def test_body_over_limit_refused_before_read(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-body")
    feedback_id = _feedback(http)
    for length in (str(MAX_FEEDBACK_BYTES + 64 * 1024 + 1).encode(), None):
        headers = [(b"content-type", b"multipart/form-data; boundary=test"),
                   (b"authorization", http.headers["Authorization"].encode())]
        if length is not None:
            headers.append((b"content-length", length))
        messages = []

        async def receive():
            raise AssertionError("Запрос отклонён слишком поздно: приложение читает тело")

        async def send(message):
            messages.append(message)

        asyncio.run(http.app(
            {"type": "http", "method": "POST", "path": f"/api/v1/feedback/{feedback_id}/files", "headers": headers,
             "query_string": b"", "http_version": "1.1", "scheme": "http", "server": ("test", 80),
             "client": ("test", 1), "root_path": ""},
            receive, send,
        ))
        assert messages[0]["status"] == 413, messages
    assert _files(session, feedback_id) == 0


def test_other_author_or_missing_feedback_is_404(client_as, _clients, session):
    author = client_as(UserRole.STAFF, login="fbf-author")
    stranger = client_as(UserRole.STAFF, login="fbf-stranger")
    feedback_id = _feedback(author)
    refused = _upload(stranger, feedback_id, PNG)
    assert (refused.status_code, refused.json()) == (404, {"error": "not_found"})
    assert _upload(author, uuid4(), PNG).status_code == 404
    tablet = _clients(make_tablet_token(session, make_section(session, name="Покраска")))
    assert _upload(tablet, feedback_id, PNG, device=True).status_code == 404
    # Повтор чужого id файла к тому же отзыву тоже не раскрывает запись.
    file_id = uuid4()
    assert _upload(author, feedback_id, PNG, file_id=file_id).status_code == 201
    assert _upload(stranger, feedback_id, PNG, file_id=file_id).status_code == 404
    assert _files(session, feedback_id) == 1


def test_not_new_feedback_is_409(client, client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-status")
    feedback_id = _feedback(http)
    assert client.put(f"/api/v1/feedback/{feedback_id}/status", json={"status": "in_progress"}).status_code == 200
    response = _upload(http, feedback_id, PNG)
    assert (response.status_code, response.json()) == (409, {"error": "feedback_not_new"})
    assert _files(session, feedback_id) == 0


def test_file_id_of_other_feedback_is_409(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-conflict")
    first, second = _feedback(http), _feedback(http, text="Другой вымышленный отзыв")
    file_id = uuid4()
    assert _upload(http, first, PNG, file_id=file_id).status_code == 201
    response = _upload(http, second, PNG, file_id=file_id)
    assert (response.status_code, response.json()) == (409, {"error": "feedback_conflict"})
    assert (_files(session, first), _files(session, second)) == (1, 0)


def test_parallel_uploads_respect_limit(pg_server):
    # Отдельная БД: две настоящие транзакции видят отзыв после commit и сталкиваются на блокировке строки.
    pg_server.psql("CREATE DATABASE bulat_feedback_files_race;")
    url = pg_server.get_uri("bulat_feedback_files_race").replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    engine = create_engine(url, connect_args={"options": "-c lock_timeout=10000 -c statement_timeout=20000"})
    author = Actor("human", "fbf-race")
    try:
        with BulatSession(engine) as setup:
            row, _ = service.create_feedback(
                setup, author, id=uuid4(), kind="bug", text="Вымышленный отзыв гонки", screen="/orders",
                app="office", author_kind="human", author="fbf-race", role="staff", version="unknown",
            )
            feedback_id = row.id
            setup.commit()
        content = _png(6 * 1024 * 1024)
        start = Barrier(2)

        def attach(n):
            with BulatSession(engine) as concurrent:
                start.wait(timeout=10)
                try:
                    _, created = service.attach_file(
                        concurrent, author, feedback_id, id=uuid4(), name=f"kadr-{n}.png", content=content,
                        author_kind="human", author="fbf-race",
                    )
                    concurrent.commit()
                    return "created" if created else "repeat"
                except BulatError as error:
                    concurrent.rollback()
                    return error.code

        with ThreadPoolExecutor(max_workers=2) as workers:
            results = list(workers.map(attach, (1, 2)))
        assert sorted(results) == ["created", "file_too_large"]
        with BulatSession(engine) as check:
            assert check.scalar(select(func.count()).select_from(FeedbackFile)) == 1
    finally:
        engine.dispose()


def test_owner_reads_file_and_list_has_files(client, client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-read")
    feedback_id = _feedback(http)
    uploaded = _upload(http, feedback_id, PNG, name="экран «заказы».png")
    pdf = _upload(http, feedback_id, PDF, name="акт.pdf")
    assert uploaded.status_code == pdf.status_code == 201
    response = client.get(f"/api/v1/feedback/{feedback_id}/files/{uploaded.json()['id']}")
    assert response.status_code == 200, response.text
    assert response.content == PNG
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["content-disposition"].startswith("inline; filename*=UTF-8''")
    assert "%C2%AB" in response.headers["content-disposition"]
    assert client.get(f"/api/v1/feedback/{feedback_id}/files/{uuid4()}").status_code == 404
    assert client.get(f"/api/v1/feedback/{uuid4()}/files/{uploaded.json()['id']}").status_code == 404

    listed = {row["id"]: row for row in client.get("/api/v1/feedback").json()}
    assert listed[feedback_id]["files"] == [
        {"id": uploaded.json()["id"], "name": "экран «заказы».png", "mime": "image/png", "size": len(PNG)},
        {"id": pdf.json()["id"], "name": "акт.pdf", "mime": "application/pdf", "size": len(PDF)},
    ]
    put = client.put(f"/api/v1/feedback/{feedback_id}/status", json={"status": "in_progress"})
    assert [item["id"] for item in put.json()["files"]] == [uploaded.json()["id"], pdf.json()["id"]]
    other = _feedback(http, text="Отзыв без вложений")
    assert {row["id"]: row for row in client.get("/api/v1/feedback").json()}[other]["files"] == []


def test_non_owner_agent_lab_refused_on_file_read(client_as, agent_client, _clients, session):
    http = client_as(UserRole.STAFF, login="fbf-noread")
    feedback_id = _feedback(http)
    file_id = _upload(http, feedback_id, PNG).json()["id"]
    url = f"/api/v1/feedback/{feedback_id}/files/{file_id}"
    assert http.get(url).status_code == 403
    agent = agent_client("fbf-bot")
    raw, _ = issue_lab_token(session, SYS, "fbf-lab")
    lab = _clients(raw)
    for intruder in (agent, lab):
        assert intruder.get(url).status_code == 403
        assert _upload(intruder, feedback_id, PNG).status_code == 403
        assert _upload(intruder, feedback_id, PNG, device=True).status_code == 403
    assert _files(session, feedback_id) == 1


def test_cascade_delete_removes_files(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-cascade")
    feedback_id = _feedback(http)
    assert _upload(http, feedback_id, PNG).status_code == 201
    assert _files(session, feedback_id) == 1
    session.expire_all()
    with acting(session, SYS, action="test"):
        session.delete(session.get(Feedback, feedback_id))
        session.flush()
    assert _files(session, feedback_id) == 0


def test_files_of_and_feedback_file(client_as, session):
    http = client_as(UserRole.STAFF, login="fbf-service")
    first, empty = (UUID(_feedback(http)), UUID(_feedback(http, text="Пустой вымышленный отзыв")))
    ids = [_upload(http, first, content).json()["id"] for content in (PNG, PDF)]
    session.expire_all()
    files = service.files_of(session, [first, empty])
    assert [str(row.id) for row in files[first]] == ids
    assert files.get(empty, []) == []
    row = service.feedback_file(session, first, UUID(ids[1]))
    assert (row.mime, row.content) == ("application/pdf", PDF)
    assert session.get(Feedback, first).status is FeedbackStatus.NEW
