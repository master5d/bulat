"""Хранение PDF проекта и жизненный цикл разбора заявки."""

import base64
from collections import Counter
from collections.abc import Callable, Sequence
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from itertools import islice
from os import getenv
from time import monotonic
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import func, select, text, tuple_
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, defer, undefer

from bulat.api.schemas import (
    IntakeConfirm, IntakeEditOp, IntakeExclude, IntakeFillEmpty, IntakeMapColumns, IntakeRememberSkipped,
    IntakeRememberTruncated, IntakeSetFields, IntakeSetMark,
)
from bulat.db.models import Inquiry, InquiryFile, InquiryIntake, IntakeHeader, IntakeSeq
from bulat.domain import InquiryStatus
from bulat.errors import (
    BulatError, FileTooLarge, InquiryInvalid, IntakeAccepted, IntakeNotOpen, IntakeOpen, IntakeStale, NotFound,
    ProjectFileInvalid,
)
from bulat.imports.part_fields import check_part_fields
from bulat.intake.consolidate import consolidate
from bulat.intake.elements import consolidate_elements, has_elements
from bulat.intake.flags import intake_flags
from bulat.intake import model_work
from bulat.intake.guarded import read_pdf_guarded, read_step_guarded
from bulat.intake.headers import fields_of, norm_header, valid_element_mapping, valid_mapping
from bulat.intake.pdf_tables import DEFAULT_READ_SECONDS
from bulat.intake.recognize import apply_mapping
from bulat.intake.render import DEFAULT_RENDER_SECONDS, render_page_guarded
from bulat.journal import Actor, acting
from bulat.quoting import mark_name_reason
from bulat.services.inquiry_metal import (
    replace_inquiry_elements, replace_inquiry_parts, require_inquiry, require_inquiry_revision,
)


MAX_PROJECT_BYTES = 30 * 1024 * 1024
MAX_STEP_BYTES = 100 * 1024 * 1024
_HEADER_LENGTH_LIMIT = 128
_SKIPPED_HEADERS_LIMIT = 50
WORK_INTAKES = 20
WORK_ITEMS = 50


class IntakeBlocked(BulatError):
    code = "intake_blocked"
    http_status = 409


def _open_intake(
    session: Session, inquiry_id: UUID, *, file_id: UUID | None = None, for_update: bool = False,
) -> InquiryIntake | None:
    query = select(InquiryIntake).where(
        InquiryIntake.inquiry_id == inquiry_id, InquiryIntake.status == "open",
    ).options(defer(InquiryIntake.data)).execution_options(populate_existing=True)
    if file_id is not None:
        query = query.where(InquiryIntake.file_id == file_id)
    if for_update:
        query = query.with_for_update()
    return session.scalar(query)


def _cancel(intake: InquiryIntake, actor: Actor, now: datetime) -> None:
    intake.status = "cancelled"
    intake.closed_by = actor.label()
    intake.closed_at = now


def _require_intake_revision(intake: InquiryIntake | None, revision: int | None) -> InquiryIntake:
    if intake is None:
        raise IntakeNotOpen()
    if intake.revision != revision:
        raise IntakeStale(intake.revision)
    return intake


def _check_upload_target(previous: InquiryIntake | None, replace: bool, revision: int | None) -> None:
    if replace:
        _require_intake_revision(previous, revision)
    elif previous is not None:
        raise IntakeOpen()


def _next_intake_revision(session: Session, inquiry_id: UUID) -> int:
    # Заявка уже заблокирована. Ревизия журналируется в разборе, счётчик хранит последнее выданное число.
    seq = IntakeSeq.__table__
    statement = insert(seq).values(inquiry_id=inquiry_id, last=1).on_conflict_do_update(
        index_elements=[seq.c.inquiry_id], set_={"last": seq.c.last + 1},
    ).returning(seq.c.last)
    return session.execute(statement).scalar_one()


def upload_project(
    session: Session, actor: Actor, inquiry_id: UUID, stream: BinaryIO, name: str, *, max_bytes: int, replace: bool,
    revision: int | None = None, step_max_bytes: int | None = None,
) -> dict:
    require_inquiry(session, inquiry_id, editable=True)
    _check_upload_target(_open_intake(session, inquiry_id), replace, revision)

    name = name.replace("\\", "/").rsplit("/", 1)[-1].replace("\x00", "")
    lower = name.lower()
    is_pdf = lower.endswith(".pdf")
    is_step = lower.endswith((".stp", ".step"))
    if not is_pdf and not is_step:
        raise ProjectFileInvalid("not_pdf")
    if len(name) > 255:
        ext_len = 5 if lower.endswith(".step") else 4
        name = name[: 255 - ext_len] + name[-ext_len:]

    if is_step:
        limit = step_max_bytes if step_max_bytes is not None else int(getenv("BULAT_STEP_MAX_BYTES", str(MAX_STEP_BYTES)))
    else:
        limit = max_bytes
    content = stream.read(limit + 1)
    if len(content) > limit:
        raise FileTooLarge(detail={"max_bytes": limit})

    seconds = float(getenv("BULAT_PROJECT_PARSE_SECONDS", str(DEFAULT_READ_SECONDS)))
    started_at = monotonic()
    deadline = started_at + seconds
    if is_step:
        data = read_step_guarded(content, seconds=seconds, started_at=started_at)
    else:
        dictionaries = session.execute(
            select(IntakeHeader.kind, func.jsonb_object_agg(IntakeHeader.header, IntakeHeader.field))
            .group_by(IntakeHeader.kind)
        )
        # Плоский JSON для процесса чтения PDF. NUL невозможен в заголовке PostgreSQL.
        headers = {f"{kind}\0{header}": field for kind, words in dictionaries for header, field in words.items()}
        data = read_pdf_guarded(content, seconds=seconds, shop_headers=headers, started_at=started_at)
    digest = sha256(content).hexdigest()
    if monotonic() >= deadline:
        raise ProjectFileInvalid("timeout")

    # За время разбора статус заявки и открытый разбор могли измениться.
    require_inquiry(session, inquiry_id, editable=True, for_update=True)
    previous = _open_intake(session, inquiry_id)
    if monotonic() >= deadline:
        raise ProjectFileInvalid("timeout")
    _check_upload_target(previous, replace, revision)
    next_revision = _next_intake_revision(session, inquiry_id)
    if monotonic() >= deadline:
        raise ProjectFileInvalid("timeout")
    now = datetime.now(timezone.utc)
    with acting(session, actor, action="inquiry.intake.upload"):
        if previous is not None:
            _cancel(previous, actor, now)
        file = InquiryFile(
            inquiry_id=inquiry_id, name=name, size=len(content), pages=data["pages"],
            sha256=digest, content=content, uploaded_by=actor.label(), uploaded_at=now,
        )
        session.add(file)
        # Закрытие прежнего разбора должно вступить в силу до проверки уникальности нового.
        session.flush()
        intake = InquiryIntake(inquiry_id=inquiry_id, file_id=file.id, revision=next_revision, data=data, created_at=now)
        session.add(intake)
        session.flush()
    return {"file_id": file.id, "intake_id": intake.id}


def project_file(session: Session, inquiry_id: UUID, file_id: UUID) -> InquiryFile:
    file = session.scalar(select(InquiryFile).where(
        InquiryFile.inquiry_id == inquiry_id, InquiryFile.id == file_id,
    ).options(undefer(InquiryFile.content)))
    if file is None:
        raise NotFound()
    return file


def delete_project_file(session: Session, actor: Actor, inquiry_id: UUID, file_id: UUID) -> None:
    require_inquiry(session, inquiry_id, for_update=True)
    file = session.scalar(select(InquiryFile).where(InquiryFile.inquiry_id == inquiry_id, InquiryFile.id == file_id))
    if file is None:
        raise NotFound()
    accepted = session.scalar(select(InquiryIntake.id).where(
        InquiryIntake.file_id == file_id, InquiryIntake.status == "accepted",
    ).limit(1))
    if accepted is not None:
        raise IntakeAccepted()
    with acting(session, actor, action="inquiry.intake.file_delete"):
        if (intake := _open_intake(session, inquiry_id, file_id=file_id)) is not None:
            _cancel(intake, actor, datetime.now(timezone.utc))
            # Сохраняем переход статуса в журнале перед каскадным удалением.
            session.flush()
        session.delete(file)
        session.flush()


def _workable(intake_status: str, inquiry_status: InquiryStatus, outcome: object) -> bool:
    # Разбор ждёт работы модели, пока он открыт, а заявка в «черновике» или «на проверке» и без исхода.
    return intake_status == "open" and inquiry_status in (InquiryStatus.DRAFT, InquiryStatus.REVIEW) and outcome is None


def _pending_for_pools(data: dict) -> tuple[list[dict], list[int]]:
    # Сервер модель не зовёт: переменные пулов читает только чтобы сказать, ждёт ли разбор того, кто их настроил.
    # Таблицы нужны текстовому пулу, страницы — пулу зрения; без пула позиций этого вида для сервера нет.
    columns = model_work.pending_columns(data) if getenv("BULAT_LLM_POOL", "").strip() else []
    pages = model_work.pending_pages(data) if getenv("BULAT_VISION_POOL", "").strip() else []
    return columns, pages


def _waiting_model(data: dict) -> int:
    columns, pages = _pending_for_pools(data)
    return len(columns) + len(pages)


def intake_state(session: Session, inquiry_id: UUID) -> dict:
    latest = session.execute(
        select(InquiryIntake, InquiryFile, Inquiry.status, Inquiry.outcome)
        .join(InquiryFile, InquiryFile.id == InquiryIntake.file_id)
        .join(Inquiry, Inquiry.id == InquiryIntake.inquiry_id)
        .where(InquiryIntake.inquiry_id == inquiry_id, InquiryFile.inquiry_id == inquiry_id)
        .order_by(InquiryIntake.created_at.desc(), InquiryIntake.id.desc())
        .limit(1)
    ).one_or_none()
    if latest is None:
        raise NotFound()
    intake, file, inquiry_status, outcome = latest
    data = intake.data
    tables = data["tables"]
    vision = data.get("vision", {})
    flags = intake_flags(data)
    blocking = sum(flag.blocking for flag in flags)
    workable = _workable(intake.status, inquiry_status, outcome)
    summary = {
        "pages": data["pages"],
        "unread_pages": [page for page in data["unread_pages"] if vision.get(str(page)) != "read"],
        "tables": len(tables),
        "unknown_tables": sum(table["kind"] == "unknown" for table in tables),
        "rows": sum(len(table["rows"]) for table in tables),
        "flagged_rows": len({flag.row for flag in flags if flag.row is not None}),
        "blocking": blocking,
        "skipped_no_volume": int(data.get("skipped_no_volume", 0)),
        "step_unit": data.get("step_unit"),
        "step_extent_mm": data.get("step_extent_mm"),
        "waiting_model": _waiting_model(data) if workable else 0,
        "model_failed": (
            sum(table.get("model") == "failed" for table in tables) + sum(verdict == "failed" for verdict in vision.values())
        ),
    }
    can_accept = (
        workable and blocking == 0 and (has_elements(data) or any(
            not row["excluded"] for table in tables if table["kind"] == "spec" and not table["excluded"]
            for row in table["rows"]
        ))
    )
    return {
        "id": intake.id,
        "status": intake.status,
        "revision": intake.revision,
        "file": {"id": file.id, "name": file.name, "size": file.size, "pages": file.pages},
        "summary": summary,
        "vision": dict(vision),
        "tables": tables,
        "flags": flags,
        "can_accept": can_accept,
        "result": intake.data.get("result"),
    }


def _invalid_edit(number: int, field: str, reason: str) -> InquiryInvalid:
    return InquiryInvalid(detail={"op": number, "field": field, "reason": reason})


def _fill_empty_value_reason(field: str, value: str) -> str | None:
    cleaned = value.strip()
    if not cleaned:
        return f"{field}_missing"
    sample = {
        "position": "1",
        "profile": "Уголок 75x75x6",
        "standard": "ГОСТ 8509-93",
        "steel": "С255",
        "length": "1000",
        "quantity": "1",
        "weight": "1.000",
    }
    sample[field] = cleaned
    _, errors = check_part_fields(**sample)
    return errors[0] if errors else None


def _rememberable_headers(
    header: Sequence[str], mapping: dict[str, int], skipped: dict[tuple[str, str], str],
) -> dict[str, str]:
    normalized = [norm_header(cell) for cell in header]
    counts = Counter(normalized)
    remembered: dict[str, str] = {}
    for field, index in mapping.items():
        key = normalized[index]
        if not key:
            continue
        if counts[key] > 1:
            skipped.setdefault((key, "duplicate"), header[index])
        elif len(key) > _HEADER_LENGTH_LIMIT:
            skipped.setdefault((key, "too_long"), header[index])
        else:
            remembered[key] = field
    return remembered


def _skipped_headers_view(skipped: dict[tuple[str, str], str]) -> list[IntakeRememberSkipped | IntakeRememberTruncated]:
    result: list[IntakeRememberSkipped | IntakeRememberTruncated] = []
    for (_, reason), header in islice(skipped.items(), _SKIPPED_HEADERS_LIMIT):
        if len(header) > _HEADER_LENGTH_LIMIT:
            header = header[:_HEADER_LENGTH_LIMIT - 1] + "…"
        result.append(IntakeRememberSkipped(header=header, reason=reason))
    if len(skipped) > _SKIPPED_HEADERS_LIMIT:
        result.append(IntakeRememberTruncated(header="…", reason="truncated", count=len(skipped) - _SKIPPED_HEADERS_LIMIT))
    return result


def _apply_edits(
    data: dict, operations: Sequence[IntakeEditOp],
) -> tuple[dict[tuple[str, str], str], list[str], list[IntakeRememberSkipped | IntakeRememberTruncated]]:
    tables = {table["id"]: table for table in data["tables"]}
    rows = {row["id"]: (table, row) for table in tables.values() for row in table["rows"]}
    remembered: dict[tuple[str, str], str] = {}
    reset_tables: dict[str, None] = {}
    remember_skipped: dict[tuple[str, str], str] = {}
    for number, operation in enumerate(operations, 1):
        row = None
        if isinstance(operation, (IntakeSetFields, IntakeConfirm, IntakeExclude)) and operation.row is not None:
            target = rows.get(operation.row)
            if target is None:
                raise _invalid_edit(number, "row", "unknown_row")
            table, row = target
        else:
            table = tables.get(operation.table)
            if table is None:
                raise _invalid_edit(number, "table", "unknown_table")

        if isinstance(operation, IntakeSetFields):
            if table["kind"] not in ("spec", "elements"):
                raise _invalid_edit(number, "row", "not_spec")
            for field in operation.fields:
                if field not in fields_of(table["kind"]):
                    raise _invalid_edit(number, field, "unknown_field")
            row["fields"].update(operation.fields)
            row["edited"] = True
            if operation.fields and row["origin"] == "vision":
                row["confirmed"] = False
        elif isinstance(operation, IntakeConfirm):
            if row is not None:
                row["confirmed"] = True
            else:
                for table_row in table["rows"]:
                    if not table_row["excluded"]:
                        table_row["confirmed"] = True
        elif isinstance(operation, IntakeExclude):
            target = row if row is not None else table
            target["excluded"] = operation.excluded
        elif isinstance(operation, IntakeMapColumns):
            header = table["header"]
            validate = valid_element_mapping if operation.kind == "elements" else valid_mapping
            if not validate(operation.mapping, len(header)):
                raise _invalid_edit(number, "mapping", "bad_mapping")
            if apply_mapping(table, operation.mapping, kind=operation.kind):
                reset_tables[table["id"]] = None
            if operation.remember:
                words = _rememberable_headers(header, operation.mapping, remember_skipped)
                for key, field in words.items():
                    remembered[key, operation.kind] = field
        elif isinstance(operation, IntakeSetMark):
            if table["kind"] == "elements":
                raise _invalid_edit(number, "table", "not_spec")
            mark = operation.mark
            if mark is not None and mark_name_reason(mark) is not None:
                raise _invalid_edit(number, "mark", "bad_mark")
            if mark is None and operation.mark_count is not None:
                raise _invalid_edit(number, "mark_count", "bad_mark_count")
            table["mark"] = mark.strip() if mark is not None else None
            table["mark_count"] = operation.mark_count
            table["no_mark"] = operation.no_mark
        elif isinstance(operation, IntakeFillEmpty):
            if table["kind"] != "spec":
                raise _invalid_edit(number, "table", "not_spec")
            reason = _fill_empty_value_reason(operation.field, operation.value)
            if reason is not None:
                raise _invalid_edit(number, "value", reason)
            cleaned = operation.value.strip()
            for table_row in table["rows"]:
                if table_row["excluded"] or table_row["fields"] is None:
                    continue
                current = table_row["fields"].get(operation.field)
                if not current or not current.strip():
                    table_row["fields"][operation.field] = cleaned
                    table_row["edited"] = True
                    if table_row["origin"] == "vision":
                        table_row["confirmed"] = False
    return remembered, list(reset_tables), _skipped_headers_view(remember_skipped)


def _save_headers(session: Session, actor: Actor, remembered: dict[tuple[str, str], str]) -> None:
    # Сериализуем обучение между заявками и пишем через ORM, чтобы сохранить журнал.
    session.execute(text("LOCK TABLE intake_headers IN SHARE ROW EXCLUSIVE MODE"))
    known = {(item.header, item.kind): item for item in session.scalars(
        select(IntakeHeader).where(tuple_(IntakeHeader.header, IntakeHeader.kind).in_(remembered))
        .execution_options(populate_existing=True)
    )}
    for (header, kind), field in remembered.items():
        if (header, kind) in known:
            known[header, kind].field = field
        else:
            session.add(IntakeHeader(header=header, kind=kind, field=field, created_by=actor.label()))


def edit_intake(session: Session, actor: Actor, inquiry_id: UUID, revision: int, operations: Sequence[IntakeEditOp]) -> dict:
    require_inquiry(session, inquiry_id, editable=True, for_update=True)
    intake = _require_intake_revision(_open_intake(session, inquiry_id, for_update=True), revision)

    data = deepcopy(intake.data)
    remembered, reset_tables, remember_skipped = _apply_edits(data, operations)
    next_revision = _next_intake_revision(session, inquiry_id)
    with acting(session, actor, action="inquiry.intake.edit"):
        if remembered:
            _save_headers(session, actor, remembered)
        intake.data = data
        intake.revision = next_revision
        session.flush()
    return {**intake_state(session, inquiry_id), "reset_tables": reset_tables, "remember_skipped": remember_skipped}


def accept_intake(session: Session, actor: Actor, inquiry_id: UUID, revision: int, inquiry_revision: int) -> dict[str, int]:
    inquiry = require_inquiry(session, inquiry_id, editable=True, for_update=True)
    require_inquiry_revision(inquiry, inquiry_revision)
    intake = _require_intake_revision(_open_intake(session, inquiry_id, for_update=True), revision)

    data = intake.data
    blocking = sum(flag.blocking for flag in intake_flags(data))
    if blocking:
        raise IntakeBlocked(detail={"blocking": blocking})
    with session.begin_nested():
        if has_elements(data):
            elements, result = consolidate_elements(data)
            counts = {"parts": 0, "elements": replace_inquiry_elements(session, actor, inquiry_id, elements)}
        else:
            parts, result = consolidate(data)
            counts = {"parts": replace_inquiry_parts(session, actor, inquiry_id, parts), "elements": 0}
        with acting(session, actor, action="inquiry.intake.accept"):
            intake.status = "accepted"
            intake.closed_by = actor.label()
            intake.closed_at = datetime.now(timezone.utc)
            intake.data = {**data, "result": result}
            session.flush()
    return counts


def cancel_intake(session: Session, actor: Actor, inquiry_id: UUID, revision: int) -> dict:
    require_inquiry(session, inquiry_id, for_update=True)
    intake = _require_intake_revision(_open_intake(session, inquiry_id), revision)
    with acting(session, actor, action="inquiry.intake.cancel"):
        _cancel(intake, actor, datetime.now(timezone.utc))
        session.flush()
    return intake_state(session, inquiry_id)


def _apply_model_answer(
    session: Session, actor: Actor, inquiry_id: UUID, revision: int, action: str, apply: Callable[[dict], None],
    *, dry_run: bool = False,
) -> dict:
    # Порядок как у edit_intake: заявка, затем открытый разбор с блокировкой и сверкой ревизии.
    # dry_run — сухой прогон для precheck: те же проверки и применение к копии, без блокировок и записи.
    lock = not dry_run
    require_inquiry(session, inquiry_id, editable=True, for_update=lock)
    intake = _require_intake_revision(_open_intake(session, inquiry_id, for_update=lock), revision)

    data = deepcopy(intake.data)
    try:
        apply(data)
    except model_work.ModelWorkRejected as rejected:
        # Причина — из закрытого перечня; текст ответа модели в отказ не попадает.
        raise InquiryInvalid(detail={"reason": rejected.reason}) from None
    if dry_run:
        return {"revision": revision}
    next_revision = _next_intake_revision(session, inquiry_id)
    with acting(session, actor, action=action):
        intake.data = data
        intake.revision = next_revision
        session.flush()
    return {"revision": next_revision}


def apply_model_columns(
    session: Session, actor: Actor, inquiry_id: UUID, revision: int, table: str, outcome: str,
    mapping: dict[str, int] | None, *, kind: str = "spec", dry_run: bool = False,
) -> dict:
    return _apply_model_answer(
        session, actor, inquiry_id, revision, "inquiry.intake.model_columns",
        lambda data: model_work.apply_model_columns(data, table, outcome, mapping, kind=kind), dry_run=dry_run,
    )


def apply_model_page(
    session: Session, actor: Actor, inquiry_id: UUID, revision: int, page: int, outcome: str,
    tables: Sequence[dict], *, dry_run: bool = False,
) -> dict:
    return _apply_model_answer(
        session, actor, inquiry_id, revision, "inquiry.intake.model_page",
        lambda data: model_work.apply_vision(data, page, outcome, tables), dry_run=dry_run,
    )


def intake_work(session: Session) -> dict:
    """Что ждёт модель: открытые разборы заявок в «черновике» и «на проверке» без исхода, старые первыми.

    Позиции видов, для которых пул не задан, не отдаются; разбор, от которого нечего отдать, в предел не считается.
    """
    query = (
        select(InquiryIntake)
        .join(Inquiry, Inquiry.id == InquiryIntake.inquiry_id)
        .where(
            InquiryIntake.status == "open", Inquiry.status.in_((InquiryStatus.DRAFT, InquiryStatus.REVIEW)),
            Inquiry.outcome.is_(None),
        )
        .order_by(InquiryIntake.created_at, InquiryIntake.id)
        .execution_options(populate_existing=True)
    )
    columns: list[dict] = []
    pages: list[dict] = []
    taken = 0
    for intake in session.scalars(query):
        found_columns, found_pages = _pending_for_pools(intake.data)
        if not found_columns and not found_pages:
            continue
        taken += 1
        if taken > WORK_INTAKES:
            break
        columns.extend(
            {"inquiry_id": intake.inquiry_id, "revision": intake.revision, **item} for item in found_columns
        )
        pages.extend({"inquiry_id": intake.inquiry_id, "revision": intake.revision, "page": page} for page in found_pages)
    return {"columns": columns[:WORK_ITEMS], "pages": pages[:WORK_ITEMS]}


def page_image(session: Session, inquiry_id: UUID, page: int) -> dict:
    """Картинка непрочитанной страницы открытого разбора; иначе NotFound: чужие и прочитанные страницы не отдаём."""
    inquiry = require_inquiry(session, inquiry_id)
    intake = _open_intake(session, inquiry_id)
    if (
        intake is None or not _workable(intake.status, inquiry.status, inquiry.outcome)
        or page not in model_work.pending_pages(intake.data)
    ):
        raise NotFound()
    file = project_file(session, inquiry_id, intake.file_id)
    seconds = float(getenv("BULAT_PROJECT_RENDER_SECONDS", str(DEFAULT_RENDER_SECONDS)))
    png = render_page_guarded(file.content, page, seconds=seconds)
    return {"page": page, "media_type": "image/png", "data": base64.b64encode(png).decode("ascii")}
