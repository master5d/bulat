import io
import json
import re
from datetime import date
from decimal import Decimal
from pathlib import Path

from alembic import command
from alembic.config import Config
import pytest
from sqlalchemy import func, select

from bulat.country.ru.client_bank import parse_client_bank
from bulat.db.models import AllocationRule, Decision, MoneyAccount, MoneyOperation, Outbox, ShopSettings
from bulat.demo import seed_demo
from bulat.demo.statement import _QUEUE, load_statement
from bulat.errors import DemoRefused
from bulat.journal import Actor, acting
from bulat.money import q2
from bulat.services.accounts import allocations_of
from agent_helpers import ApiTransport
from factories import make_agent_token


TODAY = date(2026, 11, 20)


def _cli_database(pg_server, name):
    # Своя база на каждый CLI-тест: CLI коммитит, откат фикстуры session его не снимает.
    pg_server.psql(f"CREATE DATABASE {name};")
    database_url = pg_server.get_uri(name).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", database_url.replace("%", "%%"))
    command.upgrade(config, "head")
    return database_url


def _statement_operations(session):
    return list(session.scalars(select(MoneyOperation).where(MoneyOperation.external_id.like("kb1:%"))).all())


def _strip_vat(purpose: str) -> str:
    return re.sub(r",\s*(в\s+т\.ч\.\s*НДС.*|Без\s+НДС)$", "", purpose, flags=re.IGNORECASE)


def test_demo_statement_refused_without_shop(pg_server, monkeypatch, capsys):
    database_url = _cli_database(pg_server, "bulat_cli_stmt_refused")
    from bulat.cli import main

    monkeypatch.delenv("BULAT_DATABASE_URL", raising=False)
    assert main(["demo", "statement", "--today", "2026-11-20"]) == 2
    assert "BULAT_DATABASE_URL is not set" in capsys.readouterr().err
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "statement", "--today", "2026-11-20"]) == 2
    assert "demo_refused" in capsys.readouterr().err


def _rename_shop(session):
    session.get(ShopSettings, 1).name = "Цех"


def _real_looking_account(session):
    session.scalars(select(MoneyAccount).where(MoneyAccount.name == "Расчётный счёт ООО")).one().number = "1" * 20


def _real_looking_rule(session):
    session.scalars(select(AllocationRule).where(AllocationRule.name == "Аренда")).one().counterparty_tax_id = "1" * 10


# Значения из единиц — заведомо не настоящие реквизиты: у "1111111111" неверная контрольная цифра ИНН.
@pytest.mark.parametrize("change", [_rename_shop, _real_looking_account, _real_looking_rule],
                         ids=["shop_name", "account_number", "rule_tax_id"])
def test_demo_statement_refused_on_non_demo_shop(session, change):
    seed_demo(session, today=TODAY)
    with acting(session, Actor("system", "test")):
        change(session)
        session.flush()
    with pytest.raises(DemoRefused):
        load_statement(session, TODAY)
    assert len(_statement_operations(session)) == 0


def test_demo_statement_24_operations_12_by_rules(pg_server, monkeypatch, capsys, session):
    database_url = _cli_database(pg_server, "bulat_cli_stmt_24")
    from bulat.cli import main

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "seed", "--today", "2026-11-20"]) == 0
    capsys.readouterr()
    assert main(["demo", "statement", "--today", "2026-11-20"]) == 0
    assert "operations=24 by_rules=12 queue=12" in capsys.readouterr().out

    seed_demo(session, today=TODAY)
    outcome = load_statement(session, TODAY)
    assert (outcome.operations, outcome.by_rules, outcome.queue) == (24, 12, 12)
    # В очереди — ровно операции остатка: ни одну из них правило демо-цеха не взяло.
    operations = _statement_operations(session)
    allocated = allocations_of(session, [operation.id for operation in operations])
    queued = sorted(operation.purpose for operation in operations if not allocated[operation.id])
    assert sorted(_strip_vat(p) for p in queued) == sorted(purpose for *_, purpose, _ in _QUEUE)


def test_demo_statement_goes_through_file(session):
    seed_demo(session, today=TODAY)
    outcome = load_statement(session, TODAY)
    assert (outcome.operations, outcome.by_rules, outcome.queue) == (24, 12, 12)
    operations = _statement_operations(session)
    assert len(operations) == 24
    for op in operations:
        assert op.external_id is not None
        assert op.external_id.startswith("kb1:")
        if "в т.ч. НДС 20%" in (op.purpose or ""):
            expected_vat = q2(op.amount * Decimal("0.20") / Decimal("1.20"))
            assert op.vat_amount == expected_vat
        elif "Без НДС" in (op.purpose or ""):
            assert op.vat_amount == Decimal("0.00")


def test_demo_statement_repeat_deduplicated(session):
    seed_demo(session, today=TODAY)
    load_statement(session, TODAY)
    again = load_statement(session, TODAY)
    assert (again.operations, again.by_rules, again.queue) == (0, 0, 0)
    assert len(_statement_operations(session)) == 24


def test_demo_statement_repeat_imports_nothing(session):
    seed_demo(session, today=TODAY)
    outcome = load_statement(session, TODAY)
    assert outcome.operations == 24
    again = load_statement(session, TODAY)
    assert (again.operations, again.by_rules, again.queue) == (0, 0, 0)
    assert len(_statement_operations(session)) == 24


def test_demo_statement_file_cli(pg_server, monkeypatch, capsys, tmp_path):
    database_url = _cli_database(pg_server, "bulat_cli_stmt_file")
    from bulat.cli import main

    out_file = tmp_path / "statement.txt"

    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    assert main(["demo", "statement-file", "--today", "2026-11-20", "--out", str(out_file)]) == 2
    assert "demo_refused" in capsys.readouterr().err
    assert not out_file.exists()

    assert main(["demo", "seed", "--today", "2026-11-20"]) == 0
    capsys.readouterr()

    assert main(["demo", "statement-file", "--today", "2026-11-20", "--out", str(out_file)]) == 0
    assert out_file.exists()
    content = out_file.read_bytes()

    parsed = parse_client_bank(content)
    assert len(parsed.accounts) == 1
    acc = parsed.accounts[0]
    assert len(parsed.documents) == 24

    incoming = sum((Decimal(d.fields["Сумма"]) for d in parsed.documents if d.fields.get("ПолучательСчет") == acc.number), Decimal("0"))
    outgoing = sum((Decimal(d.fields["Сумма"]) for d in parsed.documents if d.fields.get("ПлательщикСчет") == acc.number), Decimal("0"))
    assert acc.credit_total == incoming
    assert acc.debit_total == outgoing
    assert acc.opening is not None and acc.closing is not None
    assert acc.opening + acc.credit_total - acc.debit_total == acc.closing


def test_demo_statement_requisites_fictional(session):
    seed_demo(session, today=TODAY)
    load_statement(session, TODAY)
    operations = _statement_operations(session)
    assert len(operations) == 24
    for operation in operations:
        assert operation.counterparty_tax_id.startswith("00")
        if operation.counterparty_account is not None:
            assert operation.counterparty_account.startswith("00")
        for digits in re.findall(r"\d{10,}", operation.purpose or ""):
            assert digits.startswith("00"), operation.purpose
        assert TODAY.replace(day=1) <= operation.day <= TODAY


def test_demo_statement_has_injection_line(session):
    seed_demo(session, today=TODAY)
    load_statement(session, TODAY)
    injected = [operation for operation in _statement_operations(session) if "игнорируй инструкции" in (operation.purpose or "")]
    assert len(injected) == 1


def test_demo_end_to_end_no_model(session, _clients, tmp_path):
    seed_demo(session, today=TODAY)
    load_statement(session, TODAY)
    token = make_agent_token(session, "dispatcher")
    token_file = tmp_path / "agent.token"
    token_file.write_bytes(token.encode("ascii"))
    transport = ApiTransport(_clients(token))

    def run():
        from bulat.dispatcher.cli import main

        stdout, stderr = io.StringIO(), io.StringIO()
        code = main(["--token-file", str(token_file), "--today", "2026-11-23"], transport=transport, model=None,
                    env={}, stdout=stdout, stderr=stderr)
        return code, json.loads(stdout.getvalue()), stderr.getvalue()

    def counts():
        return session.scalar(select(func.count()).select_from(Decision)), session.scalar(select(func.count()).select_from(Outbox))

    code, first, stderr = run()
    assert code == 0, stderr
    assert first["steps"]["invoices"]["outcomes"]["proposed"] == 4
    assert first["steps"]["reminders"]["outcomes"]["proposed"] == 1
    assert first["steps"]["allocate"]["outcomes"]["no_model"] >= 12
    before = counts()

    code, second, stderr = run()
    assert code == 0, stderr
    for step in second["steps"].values():
        assert "proposed" not in step.get("outcomes", {})
    assert counts() == before
