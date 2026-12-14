import json
from datetime import date, datetime, timezone
from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy.orm import sessionmaker

from bulat.api.routers.orders import get_orders, get_stages
from bulat.cli import main
from bulat.crm_import import importer
from bulat.db import session as db_session
from bulat.db.models import Inquiry, JournalEntry, OrderMaterialMovement
from bulat.services import offers
from bulat.services.settings import create_legal_entity
from crm_fixture import sample, setup_import
from factories import SYS
from test_crm_import import counts, rows


@pytest.fixture
def crm_cli(session, monkeypatch, tmp_path):
    mapping, _ = setup_import(session)
    connection = session.get_bind()
    session.commit()
    # Отдельная сессия CLI с настоящими commit/rollback внутри внешней транзакции теста.
    factory = sessionmaker(bind=connection, class_=db_session.BulatSession, join_transaction_mode="create_savepoint")
    monkeypatch.setattr(db_session, "make_session_factory", lambda _url: factory)
    monkeypatch.setenv("BULAT_DATABASE_URL", "test")
    map_path = tmp_path / "owners.json"
    map_path.write_text(json.dumps(dict(owners=mapping.owners, extra_order_types=mapping.extra_order_types)),
                        encoding="utf-8")

    def run(*args, data=None, path=None):
        session.commit()
        backup = tmp_path / "crm.json"
        if path is None:
            backup.write_text(json.dumps(sample() if data is None else data), encoding="utf-8")
        return main(["crm", "import", str(backup if path is None else path), "--map", str(map_path), *args])

    return run


def test_dry_run_and_apply_are_idempotent(session, crm_cli, capsys, tmp_path):
    path = tmp_path / "report.json"
    before = counts(session)
    assert crm_cli("--vat-included", "--report", str(path)) == 0
    dry_output = capsys.readouterr().out
    dry = json.loads(path.read_text(encoding="utf-8"))
    assert "СУХОЙ ПРОГОН — ничего не записано" in dry_output
    assert counts(session) == before
    assert crm_cli("--apply", "--vat-included", "--report", str(path)) == 0
    assert "ПЕРЕНЕСЕНО" in capsys.readouterr().out
    applied = json.loads(path.read_text(encoding="utf-8"))
    assert dry["counts"] == applied["counts"]
    assert {o["number"] for o in get_orders(session)} == {"CRM-4", "CRM-5", "CRM-6", "CRM-7", "CRM-9"}
    assert set(rows(session, Inquiry, "number")) == {"CRM-1", "CRM-2", "CRM-3", "CRM-8"}
    before = counts(session)
    assert crm_cli("--apply", "--vat-included", "--report", str(path)) == 0
    assert counts(session) == before
    repeated = json.loads(path.read_text(encoding="utf-8"))
    assert not any(i["code"] == "changed_in_crm" for i in repeated["items"])


def test_import_day_uses_shop_timezone(session, crm_cli, monkeypatch):
    class FrozenClock(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2025, 2, 7, 22, 30, tzinfo=timezone.utc).astimezone(tz)

    monkeypatch.setattr(offers, "datetime", FrozenClock)
    assert crm_cli("--apply", "--vat-included") == 0
    local_day = date(2025, 2, 8)  # В Москве уже следующий день.
    assert rows(session, Inquiry, "number")["CRM-2"].inquiry_date == local_day
    assert {m.moved_on for m in rows(session, OrderMaterialMovement, "id").values()} == {local_day}


@pytest.mark.parametrize("mode", [(), ("--apply",)])
def test_vat_choice_required(crm_cli, capsys, mode):
    assert crm_cli(*mode) == 2
    assert "vat_choice_required" in capsys.readouterr().err


def test_vat_flags_mutually_exclusive(crm_cli, capsys):
    with pytest.raises(SystemExit) as exc:
        crm_cli("--vat-included", "--vat-excluded")
    assert exc.value.code == 2
    assert "--vat-excluded" in capsys.readouterr().err


def test_problems_refuse_apply_unless_explicit_skip(session, crm_cli, capsys, tmp_path):
    data = sample()
    data["deals"][3].update(stage="Тест-Неизвестная стадия", number=123456)
    report = tmp_path / "report.json"
    before = counts(session)
    assert crm_cli("--apply", "--vat-included", "--report", str(report), data=data) == 2
    output = capsys.readouterr()
    assert "problems_present" in output.err
    assert "stage_unknown" in output.out
    assert "123456" not in output.out
    assert counts(session) == before
    assert crm_cli("--apply", "--skip-problem-rows", "--vat-included", "--report", str(report), data=data) == 0
    output = capsys.readouterr().out
    assert "Тест-Неизвестная стадия" not in output
    assert "123456" not in output and "340" not in output
    items = json.loads(report.read_text(encoding="utf-8"))["items"]
    assert any(i["code"] == "stage_unknown" and i["deal_number"] == 123456 for i in items)
    assert any(i["code"] == "payment_plan_incomplete" and i["deal_number"] == 9 and Decimal(i["amount_gap"]) == 340
               for i in items)
    assert {o["number"] for o in get_orders(session)} == {"CRM-5", "CRM-6", "CRM-7", "CRM-9"}


def test_file_errors(crm_cli, capsys, tmp_path):
    assert crm_cli("--vat-included", path=tmp_path / "missing.json") == 2
    assert "file_error" in capsys.readouterr().err
    assert crm_cli("--vat-included", data=sample() | {"schema": 3}) == 2
    assert "file_error" in capsys.readouterr().err


def test_map_error(crm_cli, capsys, tmp_path):
    assert crm_cli("--vat-included", "--map", str(tmp_path / "missing.json")) == 2
    assert "map_error" in capsys.readouterr().err


def test_select_legal_entity_and_vat(session, crm_cli, capsys):
    legal = create_legal_entity(session, SYS, name="Демо без НДС", tax_id="0012345673",
                                tax_branch_code="001601001", vat_mode="usn")
    assert crm_cli("--vat-excluded") == 2
    assert "legal_entity_required" in capsys.readouterr().err
    assert crm_cli("--vat-excluded", "--legal-entity", str(legal.id)) == 0
    assert crm_cli("--apply", "--vat-excluded", "--legal-entity", legal.name, "--number-prefix", "TEST-") == 0
    assert all(o["legal_entity_id"] == str(legal.id) and Decimal(o["vat_rate"]) == 0
               and o["number"].startswith("TEST-") for o in get_orders(session))


def test_unexpected_error_rolls_back_apply(session, crm_cli, capsys, monkeypatch):
    before = counts(session)
    real_import = importer.import_backup

    def fail_after_writing(*args):
        real_import(*args)
        raise RuntimeError("Тест-значение из исключения")

    monkeypatch.setattr(importer, "import_backup", fail_after_writing)
    assert crm_cli("--apply", "--vat-included") == 1
    output = capsys.readouterr()
    assert "ПЕРЕНЕСЕНО" not in output.out and "Тест-значение" not in output.err
    assert counts(session) == before


def test_imported_orders_via_read_services(session, crm_cli):
    data = sample()
    # У части заказов в исходном образце план пуст. Добавляем этапы для проверки
    # суммы долей у всех заказов, сохраняя неполный план последней сделки.
    for deal in data["deals"]:
        if deal["stage"] in {"prep", "work", "done", "closed"} and not deal["payments"]:
            deal["payments"] = [dict(id=f"demo-plan-{deal['number']}", name="Тест-Этап", amount=deal["amount"])]
    assert crm_cli("--apply", "--vat-included", "--vat-rate", "0.20", data=data) == 0
    orders = {o["number"]: o for o in get_orders(session)}
    assert set(orders) == {"CRM-4", "CRM-5", "CRM-6", "CRM-7", "CRM-9"}
    for order in orders.values():
        assert sum(Decimal(p["share"]) for p in get_stages(UUID(order["id"]), session)) == 1
    assert orders["CRM-5"]["responsible_user_id"] and orders["CRM-5"]["order_type_id"]
    assert any(e.action == "crm.import" and e.reason == "Перенос из CRM"
               for e in rows(session, JournalEntry, "id").values())
