"""Отзывы людей и устройств цеха с экранов кабины и приложения рабочего (план 42)."""

import unicodedata
from collections.abc import Sequence
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from uuid import UUID

from sqlalchemy import and_, func, select, text, tuple_
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session, undefer

from bulat.db.models import Feedback, FeedbackFile, JournalEntry
from bulat.domain import FeedbackApp, FeedbackKind, FeedbackStatus
from bulat.errors import (
    FeedbackConflict, FeedbackFilesLimit, FeedbackFileType, FeedbackNotNew, FileTooLarge, NotFound,
)
from bulat.journal import Actor, acting
from bulat.version import build_version


DEVICE_AUTHORS = frozenset({"worker", "tablet"})


def create_feedback(s: Session, actor: Actor, *, id: UUID, kind: FeedbackKind, text: str, screen: str,
                    app: FeedbackApp, author_kind: str, author: str, role: str | None,
                    version: str) -> tuple[Feedback, bool]:
    """Новый отзыв; повтор с тем же id от того же автора возвращает прежнюю запись (False), не дубль."""
    existing = s.get(Feedback, id)
    if existing is not None:
        return _repeat(existing, author_kind, author), False
    action = "feedback.submit" if author_kind in DEVICE_AUTHORS else "feedback.create"
    row = Feedback(
        id=id, created_at=datetime.now(timezone.utc), kind=FeedbackKind(kind), text=text, screen=screen,
        app=FeedbackApp(app), author_kind=author_kind, author=author, role=role, version=version,
        status=FeedbackStatus.NEW,
    )
    with acting(s, actor, action=action):
        try:
            with s.begin_nested():
                s.add(row)
                s.flush()
        except IntegrityError:
            # Параллельный запрос с тем же id успел раньше (двойная выгрузка очереди, двойное нажатие): это повтор.
            existing = s.get(Feedback, id)
            if existing is None:
                raise
            return _repeat(existing, author_kind, author), False
    return row, True


def _repeat(existing: Feedback, author_kind: str, author: str) -> Feedback:
    # Повтор id засчитывается только тому же автору; чужой id — конфликт без раскрытия текста.
    if (existing.author_kind, existing.author) != (author_kind, author):
        raise FeedbackConflict()
    return existing


def list_feedback(s: Session, *, status: FeedbackStatus | None, limit: int = 200) -> list[Feedback]:
    query = select(Feedback)
    if status is not None:
        query = query.where(Feedback.status == status)
    query = query.order_by(Feedback.created_at.desc(), Feedback.id.desc()).limit(limit)
    return list(s.scalars(query).all())


def set_feedback_status(s: Session, actor: Actor, feedback_id: UUID, *, status: FeedbackStatus,
                        note: str | None) -> Feedback:
    row = s.get(Feedback, feedback_id)
    if row is None:
        raise NotFound()
    with acting(s, actor, action="feedback.status"):
        row.status = FeedbackStatus(status)
        row.status_note = note
        s.flush()
    return row


# Заборы лаборатории идут по одному: отметка выдачи нового забора должна видеть отметки предыдущего.
LAB_PULL_LOCK = 4242_0002
TICK = timedelta(microseconds=1)


def pull_for_lab(s: Session, actor: Actor, *, after: tuple[datetime, UUID] | None,
                 limit: int = 500) -> list[Feedback]:
    """Страница отзывов для лаборатории в порядке курсора (lab_pulled_at, id).

    Курсор — серверная отметка выдачи lab_pulled_at и id, а не created_at: created_at ставит приложение до коммита,
    и поздно закоммиченная запись легла бы раньше курсора. Сначала идут уже выданные с ключом после `after`
    (без `after` — все выданные: ответ потерялся, сборщик повторяет), затем никогда не выданные (lab_pulled_at
    IS NULL) по created_at. Новым ставится отметка строго больше любой прежней отметки и присланного курсора,
    по микросекунде на запись, — поэтому повтор с тем же `after` после потерянного ответа отдаёт их снова.
    Каждая выдача, и первая, и повторная, — в журнале действием feedback.lab_pull.
    """
    s.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": LAB_PULL_LOCK})
    handed = Feedback.lab_pulled_at.is_not(None)
    if after is not None:
        handed = and_(handed, tuple_(Feedback.lab_pulled_at, Feedback.id) > tuple_(*after))
    again = list(s.scalars(select(Feedback).where(handed)
                           .order_by(Feedback.lab_pulled_at, Feedback.id).limit(limit)).all())
    fresh: list[Feedback] = []
    if len(again) < limit:
        fresh = list(s.scalars(select(Feedback).where(Feedback.lab_pulled_at.is_(None))
                               .order_by(Feedback.created_at, Feedback.id).limit(limit - len(again))).all())
    if not again and not fresh:
        return []
    with acting(s, actor, action="feedback.lab_pull"):
        if fresh:
            base = datetime.now(timezone.utc)
            floors = [s.scalar(select(func.max(Feedback.lab_pulled_at)))]
            if after is not None:
                floors.append(after[0])
            for floor in floors:
                if floor is not None and base <= floor:
                    base = floor + TICK
            for n, row in enumerate(fresh):
                row.lab_pulled_at = base + n * TICK
        for row in again:
            _journal_redelivery(s, row)
        s.flush()
    return again + fresh


def _journal_redelivery(s: Session, row: Feedback) -> None:
    # Повторная выдача ничего не меняет в записи, поэтому журнал её сам не видит: строку пишем явно.
    stamp = row.lab_pulled_at.isoformat()
    s.add(JournalEntry(
        actor=s.info["bulat.actor"].label(), action=s.info["bulat.action"], entity=Feedback.__tablename__,
        entity_id=str(row.id), before={"lab_pulled_at": stamp}, after={"lab_pulled_at": stamp},
    ))


# Вложения к отзыву (план 44): не больше трёх и не больше 10 МиБ на отзыв; тип — по сигнатуре байтов, не по имени.
MAX_FEEDBACK_FILES = 3
MAX_FEEDBACK_BYTES = 10 * 1024 * 1024
FILE_MIMES = ("image/png", "image/jpeg", "image/webp", "application/pdf")
NAME_MAX = 255
EXT_MAX = 16


def sniff_mime(content: bytes) -> str | None:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if len(content) >= 12 and content[:4] == b"RIFF" and content[8:12] == b"WEBP":
        return "image/webp"
    if content.startswith(b"%PDF-"):
        return "application/pdf"
    return None


def clean_file_name(name: str) -> str:
    # Как у проекта заявки: только последний компонент пути, не длиннее столбца — с сохранением расширения.
    # Без управляющих и форматирующих символов (Cc, Cf): U+202E переворачивает показ и прячет настоящее расширение.
    name = name.replace("\\", "/").rsplit("/", 1)[-1]
    name = "".join(ch for ch in name if unicodedata.category(ch) not in ("Cc", "Cf")).strip()
    if name in ("", ".", ".."):
        return "file"
    if len(name) > NAME_MAX:
        stem, dot, ext = name.rpartition(".")
        if dot and stem and 0 < len(ext) <= EXT_MAX:
            name = stem[:NAME_MAX - len(ext) - 1] + "." + ext
        else:
            name = name[:NAME_MAX]
    return name


def attach_file(s: Session, actor: Actor, feedback_id: UUID, *, id: UUID, name: str, content: bytes,
                author_kind: str, author: str) -> tuple[FeedbackFile, bool]:
    """Вложение к своему отзыву в статусе new; повтор id тем же автором к тому же отзыву — прежняя запись (False)."""
    existing = s.get(FeedbackFile, id)
    if existing is not None:
        return _repeat_file(s, existing, feedback_id, author_kind, author), False
    # Блокировка строки отзыва: параллельные загрузки к нему считают лимиты по очереди.
    row = s.scalar(select(Feedback).where(Feedback.id == feedback_id).with_for_update()
                   .execution_options(populate_existing=True))
    if row is None or (row.author_kind, row.author) != (author_kind, author):
        raise NotFound()
    # Пока ждали блокировку, тот же id мог закоммитить параллельный повтор.
    existing = s.get(FeedbackFile, id)
    if existing is not None:
        return _repeat_file(s, existing, feedback_id, author_kind, author), False
    if row.status != FeedbackStatus.NEW:
        raise FeedbackNotNew()
    mime = sniff_mime(content)
    if mime is None:
        raise FeedbackFileType()
    count, total = s.execute(
        select(func.count(), func.coalesce(func.sum(FeedbackFile.size), 0)).where(FeedbackFile.feedback_id == feedback_id)
    ).one()
    if count >= MAX_FEEDBACK_FILES:
        raise FeedbackFilesLimit(detail={"max_files": MAX_FEEDBACK_FILES})
    if total + len(content) > MAX_FEEDBACK_BYTES:
        raise FileTooLarge(detail={"max_bytes": MAX_FEEDBACK_BYTES})
    file = FeedbackFile(
        id=id, feedback_id=feedback_id, name=clean_file_name(name), mime=mime, size=len(content),
        sha256=sha256(content).hexdigest(), content=content, uploaded_at=datetime.now(timezone.utc),
    )
    action = "feedback.file_submit" if author_kind in DEVICE_AUTHORS else "feedback.file_add"
    with acting(s, actor, action=action):
        try:
            with s.begin_nested():
                s.add(file)
                # Лаборатория уже забрала отзыв без этого файла: снова «никогда не выданный», следующий забор
                # отдаст его с новой отметкой и полным списком вложений.
                if row.lab_pulled_at is not None:
                    row.lab_pulled_at = None
                s.flush()
        except IntegrityError:
            # Параллельный запрос с тем же id файла успел раньше: это повтор.
            existing = s.get(FeedbackFile, id)
            if existing is None:
                raise
            return _repeat_file(s, existing, feedback_id, author_kind, author), False
    return file, True


def _repeat_file(s: Session, existing: FeedbackFile, feedback_id: UUID, author_kind: str, author: str) -> FeedbackFile:
    # Тот же id у другого отзыва — конфликт; к тому же отзыву, но не от его автора — как чужой отзыв, 404.
    if existing.feedback_id != feedback_id:
        raise FeedbackConflict()
    owner = s.get(Feedback, feedback_id)
    if owner is None or (owner.author_kind, owner.author) != (author_kind, author):
        raise NotFound()
    return existing


def files_of(s: Session, feedback_ids: Sequence[UUID]) -> dict[UUID, list[FeedbackFile]]:
    """Вложения отзывов без содержимого, по отзыву, в порядке загрузки."""
    result: dict[UUID, list[FeedbackFile]] = {}
    if not feedback_ids:
        return result
    rows = s.scalars(select(FeedbackFile).where(FeedbackFile.feedback_id.in_(list(feedback_ids)))
                     .order_by(FeedbackFile.uploaded_at, FeedbackFile.id)).all()
    for row in rows:
        result.setdefault(row.feedback_id, []).append(row)
    return result


def feedback_file(s: Session, feedback_id: UUID, file_id: UUID) -> FeedbackFile:
    row = s.scalar(select(FeedbackFile).where(FeedbackFile.feedback_id == feedback_id, FeedbackFile.id == file_id)
                   .options(undefer(FeedbackFile.content)))
    if row is None:
        raise NotFound()
    return row


__all__ = [
    "FILE_MIMES", "MAX_FEEDBACK_BYTES", "MAX_FEEDBACK_FILES", "attach_file", "build_version", "clean_file_name",
    "create_feedback", "feedback_file", "files_of", "list_feedback", "pull_for_lab", "set_feedback_status",
    "sniff_mime",
]
