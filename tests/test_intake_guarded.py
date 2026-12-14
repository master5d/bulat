import json
import tempfile
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from functools import partial
from io import BytesIO
from multiprocessing import get_context
from os import name as os_name, urandom
from pathlib import Path
from threading import Event
from time import monotonic, sleep
from types import SimpleNamespace
from uuid import UUID

import pytest
from reportlab.pdfgen.canvas import Canvas


def _never_returns(_data: bytes, *, budget_s: float, marker: Path) -> None:
    marker.touch()
    Event().wait()


def _slow_build(_parsed, _headers, *, marker: Path, delay: float) -> dict:
    marker.touch()
    sleep(delay)
    return {}


def _out_of_memory(_data: bytes, *, budget_s: float):
    raise MemoryError


def test_worker_memory_error_has_a_bounded_reason(monkeypatch):
    from bulat.errors import ProjectFileInvalid
    from bulat.intake import guarded
    from test_inquiry_intake import project_pdf

    monkeypatch.setattr(guarded, "read_pdf", _out_of_memory)
    with pytest.raises(ProjectFileInvalid) as failure:
        guarded.read_pdf_guarded(project_pdf(), seconds=10)
    assert failure.value.detail == {"reason": "too_large"}


@pytest.mark.skipif(os_name != "posix", reason="Windows не поддерживает resource.RLIMIT_AS")
def test_worker_sets_address_space_limit(monkeypatch):
    import resource

    from bulat.intake import guarded

    calls = []
    monkeypatch.setenv("BULAT_PROJECT_PARSE_MEMORY_MB", "768")
    monkeypatch.setattr(resource, "getrlimit", lambda kind: (resource.RLIM_INFINITY, resource.RLIM_INFINITY))
    monkeypatch.setattr(resource, "setrlimit", lambda kind, limit: calls.append((kind, limit)))
    guarded._limit_memory()
    assert calls == [(resource.RLIMIT_AS, (768 * 1024**2, 768 * 1024**2))]


def test_parser_does_not_emit_pdf_operands(capfd, caplog):
    from bulat.intake.guarded import read_pdf_guarded
    from bulat.intake.pdf_tables import read_pdf

    marker = "BULAT_DEMO_PDF_OPERAND_742"
    buffer = BytesIO()
    pdf = Canvas(buffer)
    pdf.addLiteral(f"({marker}) MP")
    pdf.drawString(72, 72, "Demo")
    pdf.save()
    content = buffer.getvalue()

    # Проверяем, что операнд действительно появляется в диагностике библиотеки.
    assert read_pdf(content).pages == 1
    assert marker in caplog.text
    caplog.clear()
    capfd.readouterr()

    assert read_pdf_guarded(content, seconds=10)["pages"] == 1
    assert marker not in capfd.readouterr().err
    assert marker not in caplog.text


def _observe_temporary_directories(monkeypatch, tmp_path):
    directories = []
    create_directory = tempfile.mkdtemp

    def record_directory(*args, **kwargs):
        path = create_directory(*args, **kwargs)
        directories.append(Path(path))
        return path

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.setattr(tempfile, "mkdtemp", record_directory)
    return directories


def _assert_temporary_directories_removed(directories):
    [directory] = directories
    assert not directory.exists()


def test_guarded_read_matches_direct_read(monkeypatch, tmp_path):
    from bulat.intake.guarded import read_pdf_guarded
    from bulat.intake.pdf_tables import read_pdf
    from bulat.intake.recognize import build_intake
    from test_inquiry_intake import project_pdf
    from test_intake_recognize import FIELDS, SHOP_HEADER

    pdf = project_pdf("unknown-headers.pdf")
    headers = dict(zip(SHOP_HEADER, FIELDS, strict=True))
    expected = build_intake(read_pdf(pdf), headers)
    directories = _observe_temporary_directories(monkeypatch, tmp_path)
    assert read_pdf_guarded(pdf, seconds=10, shop_headers=headers) == expected
    assert expected["tables"][0]["mapped_by"] == "shop"
    _assert_temporary_directories_removed(directories)


def test_guarded_read_uses_path_for_large_pdf(monkeypatch, tmp_path):
    import pytest

    from bulat.errors import ProjectFileInvalid
    from bulat.intake import guarded

    data = b"\0" + urandom(25 * 1024 * 1024 - 1)
    process_type = get_context("spawn").Process
    start_child = process_type.start
    input_paths = []
    headers = {"Фиктивный заголовок": "profile"}

    def record_input_and_start(child):
        args = child._args
        assert all(not isinstance(arg, bytes) for arg in args)
        input_paths.extend(
            Path(arg) for arg in args if isinstance(arg, str) and Path(arg).is_file()
        )
        assert len(input_paths) == 2
        pdf_path, headers_path = input_paths
        assert pdf_path.stat().st_size == len(data)
        assert json.loads(headers_path.read_text(encoding="utf-8")) == headers
        return start_child(child)

    monkeypatch.setattr(process_type, "start", record_input_and_start)
    directories = _observe_temporary_directories(monkeypatch, tmp_path)
    seconds = 3
    start = monotonic()
    with pytest.raises(ProjectFileInvalid) as failure:
        guarded.read_pdf_guarded(data, seconds=seconds, shop_headers=headers)
    assert monotonic() - start < seconds + 2
    assert failure.value.detail == {"reason": "not_pdf"}
    assert all(path.parent == directories[0] for path in input_paths)
    _assert_temporary_directories_removed(directories)


def test_guarded_read_rechecks_deadline_after_json_decode(monkeypatch, tmp_path):
    import pytest

    from bulat.errors import ProjectFileInvalid
    from bulat.intake import guarded
    from test_inquiry_intake import project_pdf

    seconds = 10
    elapsed = 0

    def decode(data):
        nonlocal elapsed
        result = json.loads(data)
        elapsed += seconds
        return result

    directories = _observe_temporary_directories(monkeypatch, tmp_path)
    monkeypatch.setattr(guarded, "json", SimpleNamespace(loads=decode, dump=json.dump))
    monkeypatch.setattr(guarded, "monotonic", lambda: monotonic() + elapsed)
    with pytest.raises(ProjectFileInvalid) as failure:
        guarded.read_pdf_guarded(project_pdf(), seconds=seconds)
    assert failure.value.detail == {"reason": "timeout"}
    _assert_temporary_directories_removed(directories)


def test_guarded_read_terminates_its_child_on_timeout(monkeypatch, tmp_path):
    import pytest

    from bulat.errors import ProjectFileInvalid
    from bulat.intake import guarded
    from test_inquiry_intake import project_pdf

    marker = tmp_path / "parser-started"
    directories = _observe_temporary_directories(monkeypatch, tmp_path)
    monkeypatch.setattr(guarded, "read_pdf", partial(_never_returns, marker=marker))
    process_type = get_context("spawn").Process
    close = process_type.close
    child_states = []

    def record_state_and_close(child):
        child_states.append((child.pid, child.is_alive(), child.exitcode))
        close(child)

    monkeypatch.setattr(process_type, "close", record_state_and_close)
    seconds = 3
    start = monotonic()
    with pytest.raises(ProjectFileInvalid) as failure:
        guarded.read_pdf_guarded(project_pdf(), seconds=seconds)
    assert failure.value.detail == {"reason": "timeout"}
    assert monotonic() - start < seconds + 2
    assert marker.exists()
    [(pid, alive, exitcode)] = child_states
    assert pid is not None and not alive and exitcode not in (None, 0)
    _assert_temporary_directories_removed(directories)


def test_upload_timeout_leaves_inquiry_available_for_edits(monkeypatch, tmp_path, pg_server):
    from fastapi.testclient import TestClient
    from sqlalchemy import select

    from bulat.api import create_app
    from bulat.db.models import Inquiry, InquiryFile, InquiryIntake
    from bulat.db.session import BulatSession
    from bulat.domain import UserRole
    from bulat.intake import guarded
    from factories import make_human_token, make_shop, make_user
    from test_inquiries import create, update
    from test_inquiry_intake import upload_project
    from test_inquiry_metal import inquiry_lock_database

    marker = tmp_path / "parser-started"
    monkeypatch.setattr(guarded, "read_pdf", partial(_never_returns, marker=marker))
    seconds = 3
    monkeypatch.setenv("BULAT_PROJECT_PARSE_SECONDS", str(seconds))
    with ExitStack() as stack:
        engine = stack.enter_context(inquiry_lock_database(pg_server, "bulat_intake_lock"))
        with BulatSession(bind=engine) as setup:
            make_shop(setup)
            token = make_human_token(setup, make_user(setup, "lock-test", UserRole.OWNER))
            setup.commit()
        app = create_app(lambda: stack.enter_context(BulatSession(bind=engine)))
        client = stack.enter_context(TestClient(app, headers={"Authorization": f"Bearer {token}"}))
        pool = stack.enter_context(ThreadPoolExecutor(1))
        path = create(client)
        inquiry_id = UUID(path.rsplit("/", 1)[1])
        start = monotonic()
        upload = pool.submit(upload_project, client, path)
        while not marker.exists() and not upload.done() and monotonic() - start < seconds:
            sleep(0.01)
        assert marker.exists() and not upload.done()
        with BulatSession(bind=engine) as other:
            row = select(Inquiry.id).where(Inquiry.id == inquiry_id).with_for_update(nowait=True)
            assert other.scalar(row) == inquiry_id

        rejected = upload.result(timeout=max(0, seconds + 2 - (monotonic() - start)))
        assert monotonic() - start < seconds + 2
        assert (rejected.status_code, rejected.json()) == (
            422, {"error": "project_file_invalid", "detail": {"reason": "timeout"}},
        )
        assert client.get(f"{path}/intake").status_code == 404
        with BulatSession(bind=engine) as other:
            assert other.scalar(select(InquiryFile.id).where(InquiryFile.inquiry_id == inquiry_id)) is None
            assert other.scalar(select(InquiryIntake.id).where(InquiryIntake.inquiry_id == inquiry_id)) is None
        start = monotonic()
        edited = update(client, path, title="Опора демо", revision=1)
        assert edited.status_code == 200, edited.text
        assert monotonic() - start < 2
        rejected_edit = client.post(f"{path}/intake/edits", json={
            "revision": 1,
            "ops": [{"op": "exclude", "table": "t1", "excluded": True}],
        })
        assert (rejected_edit.status_code, rejected_edit.json()) == (409, {"error": "intake_not_open"})
