"""Установка цеха: засев демо или выпуск токена без демо-данных в режиме empty."""

import os
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Literal

from sqlalchemy import select
from sqlalchemy.orm import Session

from bulat.db.models import Order, ShopSettings, User
from bulat.errors import DemoRefused

from .reset import demo_enabled, required_demo_credentials
from .seed import seed_demo
from .statement import load_statement

DEMO_SHOP = "Демо-цех"
AGENT = "dispatcher"


def _state(s: Session) -> Literal["empty", "demo", "foreign"]:
    shop = s.get(ShopSettings, 1)
    if shop is not None:
        return "demo" if shop.name == DEMO_SHOP else "foreign"
    if s.scalar(select(Order.id).limit(1)) is not None or s.scalar(select(User.id).limit(1)) is not None:
        return "foreign"
    return "empty"


def _write_token(path: Path, raw: str) -> None:
    # Временное имя рядом и переименование: прерванная запись не оставляет полфайла под настоящим именем.
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.unlink(missing_ok=True)
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        os.write(fd, raw.encode("ascii"))
    finally:
        os.close(fd)
    os.replace(tmp, path)


def bootstrap(
    s: Session, *, today: date, token_out: Path | None = None, empty: bool = False
) -> Literal["seeded", "present", "empty"]:
    from bulat.services.users import CLI, issue_agent_token, revoke_agent_tokens

    demo = demo_enabled()
    if demo:
        required_demo_credentials()
    if (empty and demo) or (token_out is None and not demo):
        raise DemoRefused()
    state = _state(s)
    if empty:
        if state == "demo":
            raise DemoRefused()
        if token_out.exists():
            return "present"
        revoke_agent_tokens(s, CLI, AGENT, now=datetime.now(timezone.utc))
        raw, _ = issue_agent_token(s, CLI, AGENT)
        s.flush()
        _write_token(token_out, raw)
        return "empty"
    if state == "foreign":
        raise DemoRefused()
    outcome: Literal["seeded", "present"] = "present"
    if state == "empty":
        seed_demo(s, today=today)
        load_statement(s, today)
        outcome = "seeded"
    if demo:
        return outcome
    if outcome == "seeded" or not token_out.exists():
        revoke_agent_tokens(s, CLI, AGENT, now=datetime.now(timezone.utc))
        raw, _ = issue_agent_token(s, CLI, AGENT)
        s.flush()
        _write_token(token_out, raw)
    return outcome
