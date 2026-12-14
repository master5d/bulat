import os
import stat
from datetime import date, datetime, timezone

import pytest
from sqlalchemy import func, select

from bulat.db.models import ApiToken, MoneyOperation, Order, ShopSettings, User
from bulat.demo import seed_demo
from bulat.demo.bootstrap import bootstrap
from bulat.domain import TokenKind
from bulat.errors import DemoRefused
from bulat.services.users import CLI, add_user, resolve_token
from bulat.domain import UserRole
from factories import make_order, make_shop

TODAY = date(2026, 11, 5)


def _agent_tokens(session):
    return session.scalar(select(func.count()).select_from(ApiToken).where(
        ApiToken.kind == TokenKind.AGENT, ApiToken.revoked_at.is_(None)))


def test_bootstrap_empty_db_seeds_and_writes_token(session, tmp_path):
    out = tmp_path / "dispatcher.token"
    assert bootstrap(session, today=TODAY, token_out=out) == "seeded"
    assert session.scalar(select(func.count()).select_from(Order)) > 0
    assert session.scalar(select(func.count()).select_from(MoneyOperation)) > 0
    token = resolve_token(session, out.read_text(encoding="ascii"), now=datetime.now(timezone.utc))
    assert (token.kind, token.agent_name) == (TokenKind.AGENT, "dispatcher")
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert not list(tmp_path.glob(".*.tmp"))


def test_bootstrap_demo_mode_skips_agent(session, tmp_path, monkeypatch):
    monkeypatch.setenv("BULAT_DEMO", "1")
    monkeypatch.setenv("BULAT_DEMO_PASSWORD", "synthetic-bootstrap-password")
    monkeypatch.setenv("BULAT_DEMO_PIN", "593671")
    out = tmp_path / "dispatcher.token"
    assert bootstrap(session, today=TODAY, token_out=out) == "seeded"
    assert bootstrap(session, today=TODAY, token_out=out) == "present"
    assert not out.exists()
    assert _agent_tokens(session) == 0


def test_bootstrap_second_run_noop(session, tmp_path):
    out = tmp_path / "dispatcher.token"
    bootstrap(session, today=TODAY, token_out=out)
    before = (session.scalar(select(func.count()).select_from(Order)),
              session.scalar(select(func.count()).select_from(MoneyOperation)), _agent_tokens(session), out.read_bytes())
    assert bootstrap(session, today=TODAY, token_out=out) == "present"
    after = (session.scalar(select(func.count()).select_from(Order)),
             session.scalar(select(func.count()).select_from(MoneyOperation)), _agent_tokens(session), out.read_bytes())
    assert after == before


def test_bootstrap_present_rewrites_missing_token(session, tmp_path):
    out = tmp_path / "dispatcher.token"
    bootstrap(session, today=TODAY, token_out=out)
    old = out.read_text(encoding="ascii")
    out.unlink()
    assert bootstrap(session, today=TODAY, token_out=out) == "present"
    now = datetime.now(timezone.utc)
    assert resolve_token(session, old, now=now) is None
    assert resolve_token(session, out.read_text(encoding="ascii"), now=now) is not None
    assert _agent_tokens(session) == 1


def test_bootstrap_foreign_data_refused(session, tmp_path):
    make_shop(session)
    out = tmp_path / "dispatcher.token"
    with pytest.raises(DemoRefused):
        bootstrap(session, today=TODAY, token_out=out)
    assert not out.exists()
    assert session.scalar(select(func.count()).select_from(Order)) == 0


def test_seed_refuses_users_without_orders(session):
    add_user(session, CLI, login="owner", display_name="Владелец", role=UserRole.OWNER)
    with pytest.raises(DemoRefused):
        seed_demo(session, today=TODAY)


def test_bootstrap_cli_output(pg_server, monkeypatch, capsys, tmp_path):
    from test_users import _cli_database

    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", _cli_database(pg_server, "bulat_bootstrap"))
    out = tmp_path / "dispatcher.token"
    assert main(["demo", "bootstrap", "--today", "2026-11-05", "--agent-token-out", str(out)]) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == "bootstrap=seeded"
    assert out.read_text(encoding="ascii") not in printed.out + printed.err
    assert main(["demo", "bootstrap", "--today", "2026-11-05", "--agent-token-out", str(out)]) == 0
    assert capsys.readouterr().out.strip() == "bootstrap=present"


def _shop_rows(session):
    return tuple(
        session.execute(select(model.__table__)).all()
        for model in (Order, User, MoneyOperation, ShopSettings)
    )


def test_bootstrap_empty_mode_issues_token_without_seed(session, tmp_path, monkeypatch):
    def unexpected_seed(*args, **kwargs):
        pytest.fail("empty mode must not call seed_demo or load_statement")

    monkeypatch.setattr("bulat.demo.bootstrap.seed_demo", unexpected_seed)
    monkeypatch.setattr("bulat.demo.bootstrap.load_statement", unexpected_seed)
    out = tmp_path / "dispatcher.token"
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "empty"
    token = resolve_token(session, out.read_text(encoding="ascii"), now=datetime.now(timezone.utc))
    assert (token.kind, token.agent_name) == (TokenKind.AGENT, "dispatcher")
    assert _shop_rows(session) == ([], [], [], [])
    assert _agent_tokens(session) == 1
    if os.name == "posix":
        assert stat.S_IMODE(out.stat().st_mode) == 0o600
    assert not list(tmp_path.glob(".*.tmp"))


def test_bootstrap_empty_mode_second_run_keeps_token(session, tmp_path):
    out = tmp_path / "dispatcher.token"
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "empty"
    before = out.read_bytes()
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "present"
    assert out.read_bytes() == before
    assert _agent_tokens(session) == 1
    assert session.scalar(select(func.count()).select_from(ApiToken)) == 1
    assert _shop_rows(session) == ([], [], [], [])


def test_bootstrap_empty_mode_rewrites_missing_token(session, tmp_path):
    out = tmp_path / "dispatcher.token"
    bootstrap(session, today=TODAY, token_out=out, empty=True)
    old = out.read_text(encoding="ascii")
    out.unlink()
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "empty"
    new = out.read_text(encoding="ascii")
    assert new != old
    now = datetime.now(timezone.utc)
    assert resolve_token(session, old, now=now) is None
    token = resolve_token(session, new, now=now)
    assert (token.kind, token.agent_name) == (TokenKind.AGENT, "dispatcher")
    assert _agent_tokens(session) == 1
    assert _shop_rows(session) == ([], [], [], [])


@pytest.mark.parametrize("existing_token", [False, True])
def test_bootstrap_empty_mode_refuses_demo_shop(session, tmp_path, existing_token):
    seed_demo(session, today=TODAY)
    out = tmp_path / "dispatcher.token"
    if existing_token:
        bootstrap(session, today=TODAY, token_out=out)
    before = _shop_rows(session)
    tokens_before = session.execute(select(ApiToken.__table__)).all()
    raw_before = out.read_bytes() if existing_token else None
    with pytest.raises(DemoRefused):
        bootstrap(session, today=TODAY, token_out=out, empty=True)
    if existing_token:
        assert out.read_bytes() == raw_before
    else:
        assert not out.exists()
    assert _agent_tokens(session) == int(existing_token)
    assert session.execute(select(ApiToken.__table__)).all() == tokens_before
    assert _shop_rows(session) == before


def test_bootstrap_empty_mode_accepts_real_shop(session, tmp_path):
    make_shop(session)
    add_user(session, CLI, login="owner", display_name="Владелец", role=UserRole.OWNER)
    make_order(session)
    before = _shop_rows(session)
    out = tmp_path / "dispatcher.token"
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "empty"
    raw = out.read_text(encoding="ascii")
    token = resolve_token(session, raw, now=datetime.now(timezone.utc))
    assert (token.kind, token.agent_name) == (TokenKind.AGENT, "dispatcher")
    assert _shop_rows(session) == before
    assert bootstrap(session, today=TODAY, token_out=out, empty=True) == "present"
    assert out.read_text(encoding="ascii") == raw
    assert _agent_tokens(session) == 1
    assert _shop_rows(session) == before


def test_bootstrap_cli_empty_output(pg_server, monkeypatch, capsys, tmp_path):
    from test_users import _cli_database

    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", _cli_database(pg_server, "bulat_bootstrap_empty"))
    # Отделяем логи миграций тестовой базы от вывода проверяемой команды.
    capsys.readouterr()
    out = tmp_path / "dispatcher.token"
    args = ["demo", "bootstrap", "--today", "2026-11-05", "--agent-token-out", str(out), "--empty"]
    assert main(args) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == "bootstrap=empty"
    assert printed.err == ""
    raw = out.read_text(encoding="ascii")
    assert raw not in printed.out + printed.err
    assert main(args) == 0
    printed = capsys.readouterr()
    assert printed.out.strip() == "bootstrap=present"
    assert printed.err == ""
    assert raw not in printed.out + printed.err
    assert out.read_text(encoding="ascii") == raw


def test_bootstrap_cli_empty_refuses_demo_shop(pg_server, monkeypatch, capsys, tmp_path):
    from test_users import _cli_database

    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", _cli_database(pg_server, "bulat_bootstrap_empty_refused"))
    out = tmp_path / "dispatcher.token"
    args = ["demo", "bootstrap", "--today", "2026-11-05", "--agent-token-out", str(out)]
    assert main(args) == 0
    capsys.readouterr()
    raw = out.read_text(encoding="ascii")
    assert main([*args, "--empty"]) == 2
    printed = capsys.readouterr()
    assert printed.out == ""
    assert printed.err.strip() == "demo_refused"
    assert raw not in printed.out + printed.err
    assert out.read_text(encoding="ascii") == raw
