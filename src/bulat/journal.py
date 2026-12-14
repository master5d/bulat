from contextlib import contextmanager
from dataclasses import dataclass
from datetime import date, datetime, time
from decimal import Decimal
from enum import Enum
from hashlib import sha256
from typing import Any, Literal
from uuid import UUID

from sqlalchemy import event, inspect
from sqlalchemy.orm import Session

from bulat.errors import JournalActorMissing


REDACTED = "<redacted>"
_FRAME_KEY = "bulat.frame"


@dataclass(frozen=True)
class Frame:
    reason: str | None
    source_doc: str | None


def _join_reasons(*reasons: str | None) -> str | None:
    return "; ".join(reason for reason in reasons if reason) or None


@dataclass(frozen=True)
class Actor:
    kind: Literal["human", "agent", "system", "worker", "tablet"]
    name: str

    def label(self) -> str:
        return f"{self.kind}:{self.name}"


def parse_actor(label: str) -> Actor:
    parts = label.split(":", 1)
    if len(parts) != 2 or parts[0] not in {"human", "agent", "system", "worker", "tablet"} or not parts[1]:
        raise ValueError("invalid actor label")
    return Actor(parts[0], parts[1])


def _json(value: Any) -> Any:
    if isinstance(value, Enum):
        return value.value
    if isinstance(value, (Decimal, UUID)):
        return str(value)
    if isinstance(value, (date, datetime, time)):
        return value.isoformat()
    if isinstance(value, dict):
        return {str(k): _json(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json(v) for v in value]
    return value


def _set_python_defaults(obj: Any) -> None:
    mapper = inspect(obj).mapper
    for column in mapper.columns:
        if column.key in inspect(obj).dict:
            continue
        default = column.default
        if default is None or not default.is_scalar and not default.is_callable:
            continue
        # Defaults that read execution context via ctx.get_current_parameters() are not supported here.
        value = default.arg(None) if default.is_callable else default.arg
        setattr(obj, column.key, value)


def _record(session: Session, flush_context: Any, instances: Any) -> None:
    from bulat.autonomy.registry import safe_payload
    from bulat.db.models import Decision, IntakeHeader, JournalEntry

    objects = [(obj, "insert") for obj in session.new if not isinstance(obj, JournalEntry)]
    objects += [(obj, "update") for obj in session.dirty if not isinstance(obj, JournalEntry) and session.is_modified(obj, include_collections=False)]
    objects += [(obj, "delete") for obj in session.deleted if not isinstance(obj, JournalEntry)]
    if not objects:
        return
    context = session.info.get("bulat.actor")
    if context is None:
        raise JournalActorMissing()
    reason, source_doc = session.info.get("bulat.reason"), session.info.get("bulat.source_doc")
    frame_ = session.info.get(_FRAME_KEY)
    if frame_ is not None:
        # D8: причины рамки и acting — через "; ", документ acting важнее документа рамки. Без рамки — как было.
        reason = _join_reasons(frame_.reason, reason)
        source_doc = source_doc or frame_.source_doc
    for obj, operation in objects:
        state = inspect(obj)
        table = state.mapper.local_table
        redacted = {key for key, column in state.mapper.columns.items() if column.info.get("journal") == "redact"}
        omitted = {key for key, column in state.mapper.columns.items() if column.info.get("journal") == "omit"}
        is_intake_header = isinstance(obj, IntakeHeader)
        if is_intake_header:
            omitted.add("header")

        def value(key: str, raw: Any) -> Any:
            # Хэш пароля и токена в журнал не попадает: вместо значения — метка, NULL остаётся NULL (D1a).
            return REDACTED if key in redacted and raw is not None else _json(raw)

        if operation == "insert":
            _set_python_defaults(obj)
            after = {}
            for column in state.mapper.columns:
                if column.key in omitted:
                    continue
                if column.key in state.dict:
                    after[column.key] = value(column.key, getattr(obj, column.key))
                elif column.server_default is None:
                    after[column.key] = None
            before = None
        elif operation == "delete":
            before = {
                column.key: value(column.key, getattr(obj, column.key))
                for column in state.mapper.columns if column.key not in omitted
            }
            after = None
        else:
            before, after = {}, {}
            for attr in state.attrs:
                if attr.key in omitted:
                    continue
                history = attr.history
                if history.has_changes():
                    before[attr.key] = value(attr.key, history.deleted[0] if history.deleted else None)
                    after[attr.key] = value(attr.key, history.added[-1] if history.added else getattr(obj, attr.key))
            if not before and not after:
                continue
        if isinstance(obj, Decision):
            # Решение скрытого действия: текст из PDF в payload в журнал не идёт (общий помощник с MCP).
            for side in (before, after):
                if side is not None and isinstance(side.get("payload"), dict):
                    side["payload"] = safe_payload(obj.action, side["payload"])
        if is_intake_header:
            kind = obj.kind or "spec"  # До INSERT серверное значение по умолчанию ещё не загружено.
            header_sha = sha256(obj.header.encode("utf-8")).hexdigest()[:16]
            entity_id = header_sha  # Сохраняем связь с прежними записями spec.
            if kind != "spec":
                entity_id = sha256(f"{kind}\x00{obj.header}".encode("utf-8")).hexdigest()[:16]
            if before is not None:
                before = {
                    "kind": before.get("kind", kind), "field": before.get("field", obj.field), "header_sha": header_sha,
                }
            if after is not None:
                after = {
                    "kind": after.get("kind", kind), "field": after.get("field", obj.field), "header_sha": header_sha,
                }
        else:
            pk = state.mapper.primary_key[0]
            entity_id = _json(getattr(obj, pk.key))
        action = session.info.get("bulat.action") or f"{table.name}.{operation}"
        session.add(JournalEntry(
            actor=session.info["bulat.actor"].label(),
            action=action,
            entity=table.name,
            entity_id=str(entity_id),
            before=before,
            after=after,
            reason=reason,
            source_doc=source_doc,
        ))


def install(session_class: type[Session]) -> None:
    if not getattr(session_class, "_bulat_journal_installed", False):
        event.listen(session_class, "before_flush", _record)
        session_class._bulat_journal_installed = True


@contextmanager
def acting(session: Session, actor: Actor, *, action: str | None = None, reason: str | None = None, source_doc: str | None = None):
    keys = {"bulat.actor": actor, "bulat.action": action, "bulat.reason": reason, "bulat.source_doc": source_doc}
    previous = {key: session.info.get(key) for key in keys}
    for key, value in keys.items():
        if value is None:
            session.info.pop(key, None)
        else:
            session.info[key] = value
    try:
        yield session
    finally:
        for key, value in previous.items():
            if value is None:
                session.info.pop(key, None)
            else:
                session.info[key] = value


@contextmanager
def frame(session: Session, *, reason: str | None, source_doc: str | None):
    # Рамка живёт отдельно от ключей acting: вложенный acting(reason=None) снимает только свою причину, не рамку.
    outer = session.info.get(_FRAME_KEY)
    if outer is None:
        current = Frame(reason, source_doc)
    else:
        current = Frame(_join_reasons(outer.reason, reason), source_doc or outer.source_doc)
    session.info[_FRAME_KEY] = current
    try:
        yield session
    finally:
        if outer is None:
            session.info.pop(_FRAME_KEY, None)
        else:
            session.info[_FRAME_KEY] = outer
