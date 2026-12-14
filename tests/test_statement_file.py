import json
from datetime import date
from decimal import Decimal as D
from pathlib import Path

from sqlalchemy import func, select

from bulat.cli import main
from bulat.country.ru.client_bank import write_client_bank
from bulat.db.models import JournalEntry, MoneyAllocation, MoneyOperation, MoneyStatement
from bulat.domain import AccountKind, MoneyCategory, UserRole
from bulat.journal import Actor
from bulat.services.accounts import create_account
from bulat.services.allocation import create_rule
from bulat.services.statements import import_client_bank
from factories import SYS, make_legal_entity, make_section, make_shop


ACCOUNT = "00901234567890123456"


def _file(number=ACCOUNT, *, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31), extra=None):
    documents = [{
        "Номер": "00-1", "Дата": "05.10.2026", "ДатаПоступило": "05.10.2026", "Сумма": "1500",
        "ПолучательСчет": number, "ПлательщикСчет": "00900000000000000001",
        "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата",
    }]
    documents.extend(extra or [])
    total = sum((D(row["Сумма"]) for row in documents), D("0"))
    return write_client_bank([
        {"НомерСчета": number, "НачальныйОстаток": "0", "ВсегоПоступило": str(total),
         "ВсегоСписано": "0", "КонечныйОстаток": str(total)},
    ], documents, period_start=period_start, period_end=period_end)


def test_import_file_creates_and_allocates(session):
    make_shop(session)
    entity = make_legal_entity(session)
    account = create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)
    create_rule(session, SYS, name="По ИНН", category=MoneyCategory.CLIENT_RECEIPT, counterparty_tax_id="0012345678")
    unmatched = [
        {"Номер": f"00-{number}", "Дата": "06.10.2026", "ДатаПоступило": "06.10.2026",
         "Сумма": "2500", "ПолучательСчет": ACCOUNT, "ПлательщикСчет": f"0090000000000000000{number}",
         "Плательщик1": "ООО Другой Демо", "ПлательщикИНН": tax_id, "НазначениеПлатежа": "Оплата"}
        for number, tax_id in ((2, "0098765432"), (3, "0098765433"))
    ]
    result = import_client_bank(session, Actor("system", "test"), _file(extra=unmatched),
                                source_doc="client-bank:folder/kl_to_1c.txt")
    assert len(result) == 1
    assert (result[0].account_id, result[0].result.duplicates, len(result[0].result.created)) == (account.id, 0, 3)
    assert session.scalar(select(func.count()).select_from(MoneyStatement)) == 1
    assert session.scalar(select(func.count()).select_from(MoneyOperation)) == 3
    assert result[0].report.by_rules == 1
    assert result[0].report.queue == 2
    journal = session.scalar(select(JournalEntry).where(JournalEntry.action == "statement.import"))
    assert journal.source_doc == "client-bank:kl_to_1c.txt"


def test_import_unknown_account_writes_nothing(session):
    make_shop(session)
    entity = make_legal_entity(session)
    create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)
    unknown = "00909999999999999999"
    data = write_client_bank([
        {"НомерСчета": ACCOUNT}, {"НомерСчета": unknown},
    ], [], period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))
    try:
        import_client_bank(session, Actor("system", "test"), data, source_doc="client-bank:x.txt")
    except Exception as error:
        assert error.code == "unknown_account"
        assert error.detail == {"numbers": [unknown]}
    else:
        raise AssertionError("unknown account was accepted")
    assert session.scalar(select(func.count()).select_from(MoneyStatement)) == 0
    assert session.scalar(select(func.count()).select_from(JournalEntry).where(JournalEntry.action == "statement.import")) == 0


def test_import_overlap_counts_duplicates(session):
    make_shop(session)
    entity = make_legal_entity(session)
    account = create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)
    create_rule(session, SYS, name="По ИНН", category=MoneyCategory.CLIENT_RECEIPT, counterparty_tax_id="0012345678")
    october_documents = [
        {"Номер": f"00-{number}", "Дата": f"{day:02d}.10.2026", "ДатаПоступило": f"{day:02d}.10.2026",
         "Сумма": str(amount), "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000001",
         "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата"}
        for number, day, amount in ((1, 5, 1500), (2, 12, 2500), (3, 20, 3500))
    ]
    first = write_client_bank(
        [{"НомерСчета": ACCOUNT, "НачальныйОстаток": "0", "ВсегоПоступило": "7500",
          "ВсегоСписано": "0", "КонечныйОстаток": "7500"}], october_documents,
        period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))
    import_client_bank(session, Actor("system", "test"), first, source_doc="client-bank:october.txt")
    before = {row.external_id: row.id for row in session.scalars(select(MoneyOperation)).all()}
    allocations_before = {
        row.operation_id: (row.amount, row.category)
        for row in session.scalars(select(MoneyAllocation)).all()
    }

    november = {"Номер": "00-4", "Дата": "05.11.2026", "ДатаПоступило": "05.11.2026", "Сумма": "4500",
                "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000001",
                "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата"}
    november_unmatched = {"Номер": "00-5", "Дата": "18.11.2026", "ДатаПоступило": "18.11.2026", "Сумма": "6000",
                         "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000002",
                         "Плательщик1": "ООО Другой Плательщик", "ПлательщикИНН": "0098765432",
                         "НазначениеПлатежа": "Оплата"}
    second = write_client_bank(
        [{"НомерСчета": ACCOUNT, "НачальныйОстаток": "0", "ВсегоПоступило": "18000",
          "ВсегоСписано": "0", "КонечныйОстаток": "18000"}], october_documents + [november, november_unmatched],
        period_start=date(2026, 10, 1), period_end=date(2026, 11, 30))
    result = import_client_bank(session, Actor("system", "test"), second, source_doc="client-bank:quarter.txt")

    assert result[0].result.duplicates == 3
    assert len(result[0].result.created) == 2
    after = {row.external_id: row.id for row in session.scalars(select(MoneyOperation)).all()}
    assert all(after[key] == value for key, value in before.items())
    allocations_after = {
        row.operation_id: (row.amount, row.category)
        for row in session.scalars(select(MoneyAllocation)).all()
    }
    first_operation_ids = set(before.values())
    assert {key: value for key, value in allocations_after.items() if key in first_operation_ids} == allocations_before
    assert result[0].report.by_rules == 1
    assert result[0].report.queue == 1


def test_import_two_accounts_one_file(session):
    make_shop(session)
    entity = make_legal_entity(session)
    first_number = ACCOUNT
    second_number = "00901234567890123457"
    first_account = create_account(session, SYS, name="Банк 1", kind=AccountKind.BANK, legal_entity_id=entity.id, number=first_number)
    second_account = create_account(session, SYS, name="Банк 2", kind=AccountKind.BANK, legal_entity_id=entity.id, number=second_number)
    documents = [
        {"Номер": "00-1", "Дата": "05.10.2026", "ДатаПоступило": "05.10.2026", "Сумма": "1500",
         "ПолучательСчет": first_number, "ПлательщикСчет": "00900000000000000001", "Плательщик1": "ООО Демо",
         "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата 1"},
        {"Номер": "00-2", "Дата": "06.10.2026", "ДатаПоступило": "06.10.2026", "Сумма": "2500",
         "ПолучательСчет": second_number, "ПлательщикСчет": "00900000000000000002", "Плательщик1": "ООО Демо",
         "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата 2"},
    ]
    data = write_client_bank([
        {"НомерСчета": first_number, "НачальныйОстаток": "0", "ВсегоПоступило": "1500", "ВсегоСписано": "0", "КонечныйОстаток": "1500"},
        {"НомерСчета": second_number, "НачальныйОстаток": "0", "ВсегоПоступило": "2500", "ВсегоСписано": "0", "КонечныйОстаток": "2500"},
    ], documents, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))
    results = import_client_bank(session, Actor("system", "test"), data, source_doc="client-bank:two.txt")

    assert {item.account_id for item in results} == {first_account.id, second_account.id}
    assert session.scalar(select(func.count()).select_from(MoneyStatement)) == 2
    rows = session.scalars(select(MoneyOperation).order_by(MoneyOperation.amount)).all()
    assert [(row.account_id, row.amount) for row in rows] == [(first_account.id, D("1500")), (second_account.id, D("2500"))]


def test_import_file_api_roles_and_size(client_as, session):
    make_shop(session)
    entity = make_legal_entity(session)
    create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)
    staff = client_as(UserRole.STAFF, login="statement-staff")
    response = staff.post("/api/v1/statements/client-bank", files={"file": ("x.txt", _file(), "text/plain")})
    assert response.status_code == 201
    master = client_as(UserRole.MASTER, login="statement-master", section=make_section(session))
    assert master.post("/api/v1/statements/client-bank", files={"file": ("x.txt", _file(), "text/plain")}).status_code == 403
    too_large = staff.post("/api/v1/statements/client-bank", files={"file": ("x.txt", b"x" * (10 * 1024 * 1024 + 1), "text/plain")})
    assert too_large.status_code == 413 and too_large.json()["error"] == "file_too_large"
    invalid = staff.post("/api/v1/statements/client-bank", files={"file": ("bad.txt", b"not a statement", "text/plain")})
    assert invalid.status_code == 422 and invalid.json()["error"] == "not_client_bank"

    # Документ без поля Сумма возвращает 422 invalid_amount, а не 500
    doc_without_amount = write_client_bank([
        {"НомерСчета": ACCOUNT, "НачальныйОстаток": "0", "ВсегоПоступило": "100", "ВсегоСписано": "0", "КонечныйОстаток": "100"},
    ], [{
        "Номер": "00-1", "Дата": "05.10.2026", "ДатаПоступило": "05.10.2026",
        "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000001",
        "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата",
    }], period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))
    resp_no_amount = staff.post("/api/v1/statements/client-bank", files={"file": ("no_sum.txt", doc_without_amount, "text/plain")})
    assert resp_no_amount.status_code == 422
    assert resp_no_amount.json()["error"] == "invalid_amount"


def test_import_deduplicates_amounts_with_different_formatting(session):
    make_shop(session)
    entity = make_legal_entity(session)
    create_account(session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)

    doc1 = [{
        "Номер": "00-1", "Дата": "05.10.2026", "ДатаПоступило": "05.10.2026", "Сумма": "1500",
        "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000001",
        "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата",
    }]
    file1 = write_client_bank([
        {"НомерСчета": ACCOUNT, "НачальныйОстаток": "0", "ВсегоПоступило": "1500", "ВсегоСписано": "0", "КонечныйОстаток": "1500"},
    ], doc1, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))

    doc2 = [{
        "Номер": "00-1", "Дата": "05.10.2026", "ДатаПоступило": "05.10.2026", "Сумма": "1500.00",
        "ПолучательСчет": ACCOUNT, "ПлательщикСчет": "00900000000000000001",
        "Плательщик1": "ООО Демо", "ПлательщикИНН": "0012345678", "НазначениеПлатежа": "Оплата",
    }]
    file2 = write_client_bank([
        {"НомерСчета": ACCOUNT, "НачальныйОстаток": "0", "ВсегоПоступило": "1500.00", "ВсегоСписано": "0", "КонечныйОстаток": "1500.00"},
    ], doc2, period_start=date(2026, 10, 1), period_end=date(2026, 10, 31))

    res1 = import_client_bank(session, Actor("system", "test"), file1, source_doc="client-bank:f1.txt")
    assert res1[0].result.duplicates == 0
    assert len(res1[0].result.created) == 1

    res2 = import_client_bank(session, Actor("system", "test"), file2, source_doc="client-bank:f2.txt")
    assert res2[0].result.duplicates == 1
    assert len(res2[0].result.created) == 0



def test_cli_statement_import(monkeypatch, pg_server, tmp_path, capsys):
    from test_users import _cli_database, _session

    database_url = _cli_database(pg_server, "bulat_statement_import")
    with _session(database_url) as seed_session:
        make_shop(seed_session)
        entity = make_legal_entity(seed_session)
        create_account(seed_session, SYS, name="Банк", kind=AccountKind.BANK, legal_entity_id=entity.id, number=ACCOUNT)
        seed_session.commit()
    monkeypatch.setenv("BULAT_DATABASE_URL", database_url)
    path = Path(tmp_path) / "statement.txt"
    path.write_bytes(_file())
    assert main(["statement", "import", "--file", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)[0]["created"] == 1
    bad_path = Path(tmp_path) / "bad.txt"
    bad_path.write_bytes(b"not a statement")
    assert main(["statement", "import", "--file", str(bad_path)]) == 2
    captured = capsys.readouterr()
    assert captured.err == "statement: not_client_bank\n"
    assert ACCOUNT not in captured.out + captured.err
