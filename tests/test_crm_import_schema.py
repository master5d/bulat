import json
from datetime import date
from decimal import Decimal
from pathlib import Path

import pytest

from bulat.crm_import.mapping import MapFileError, load_map
from bulat.crm_import.schema import CrmFileError, parse_backup


SAMPLE = Path(__file__).with_name("data") / "crm_backup_sample.json"


def test_backup_sample():
    backup = parse_backup(SAMPLE.read_bytes())
    assert backup.problems == ()
    assert backup.schema == 2
    assert backup.next_number == 10
    assert len(backup.deals) == 9
    assert {deal.stage for deal in backup.deals} == {
        "new", "calc", "approval", "prep", "work", "done", "closed", "declined",
    }
    assert backup.deals[0].amount == backup.deals[1].amount == Decimal("1234.50")
    assert backup.deals[0].history == ((date(2026, 12, 17), "Тест-Запись истории"),)
    assert backup.deals[0].payments[0].receipts[0].amount == Decimal("400.25")
    assert backup.deals[2].client == "Тест-Цех"
    assert backup.deals[2].customer_id not in {customer.id for customer in backup.customers}
    assert len(backup.customers) == 4
    archived = {customer.id for customer in backup.customers if customer.archived}
    assert len(archived) == 2
    assert len(archived & {deal.customer_id for deal in backup.deals}) == 1
    assert sum(not customer.phone for customer in backup.customers) == 1
    assert len(backup.material_catalog) == 2
    full, partial = backup.deals[3], backup.deals[8]
    assert sum(payment.amount for payment in full.payments) == full.amount
    assert 0 < sum(payment.amount for payment in partial.payments) < partial.amount
    assert any(not deal.payments for deal in backup.deals)
    assert partial.stage == "closed"
    assert {(line.source, line.unit) for line in partial.materials} == {("client", "кг"), ("stock", "м")}
    assert partial.materials[0].need == Decimal("8.125")
    assert any(line.issued == line.used == line.returned == 0 for line in partial.materials)


def test_amount_is_read_without_binary_float():
    raw = SAMPLE.read_text(encoding="utf-8").replace(
        '"amount": 1234.50', '"amount": 9007199254740993.01', 1,
    )
    assert parse_backup(raw).deals[1].amount == Decimal("9007199254740993.01")


def test_raw_objects_preserve_json_types_and_unknown_fields_without_changing_repr_or_equality():
    data = json.loads(SAMPLE.read_bytes())
    original = parse_backup(json.dumps(data))
    data["customers"][0]["extension"] = {"private": "Тест-Скрыто"}
    data["deals"][0]["extension"] = [None, False, 1.25, "Тест-Скрыто"]
    data["deals"][0]["amount"] = 1234.5
    backup = parse_backup(json.dumps(data))
    assert backup == original
    assert backup.customers[0].raw == data["customers"][0]
    assert backup.deals[0].raw == data["deals"][0]
    assert "Тест-Скрыто" not in repr(backup)
    data["deals"][0]["due"] = "Тест-Скрыто"
    problem, = parse_backup(json.dumps(data)).problems
    assert "Тест-Скрыто" not in repr(problem) + str(problem)


def _string_values(value):
    if isinstance(value, dict):
        for item in value.values():
            yield from _string_values(item)
    elif isinstance(value, list):
        for item in value:
            yield from _string_values(item)
    elif isinstance(value, str) and value:
        yield value


@pytest.mark.parametrize(
    ("label", "key"),
    [
        ("Новая заявка", "new"), ("Согласование", "approval"), ("Подготовка", "prep"),
        ("В работе", "work"), ("Готово", "done"), ("Закрыта", "closed"), ("Отказ", "declined"),
        (" в РАБОТЕ ", "work"),
    ],
)
def test_stage_accepts_russian_labels_of_the_live_crm(label, key):
    raw = json.loads(SAMPLE.read_bytes())
    raw["deals"][0]["stage"] = label
    backup = parse_backup(json.dumps(raw).encode())
    assert backup.problems == ()
    assert backup.deals[0].stage == key


def test_history_accepts_iso_moment_of_the_live_crm():
    raw = json.loads(SAMPLE.read_bytes())
    raw["deals"][0]["history"] = [{"date": "2026-12-07T06:05:24.846Z", "text": "Стадия: Новая заявка → В работе"}]
    backup = parse_backup(json.dumps(raw).encode())
    assert backup.problems == ()
    assert backup.deals[0].history == ((date(2026, 12, 7), "Стадия: Новая заявка → В работе"),)


@pytest.mark.parametrize(
    ("path", "field", "value", "code"),
    [
        (("deals", 1), "id", "demo-deal-1", "duplicate_id"),
        (("deals", 1), "stage", "Тест-Секрет", "stage_unknown"),
        (("deals", 1), "amount", "Тест-Секрет", "amount_invalid"),
        (("deals", 1), "amount", -1, "amount_invalid"),
        (("deals", 1), "amount", "1.001", "amount_invalid"),
        (("deals", 1), "amount", True, "amount_invalid"),
        (("deals", 1), "amount", "NaN", "amount_invalid"),
        (("deals", 1), "due", "2026-02-30", "date_invalid"),
        (("deals", 2), "client", "  ", "customer_missing"),
        (("deals", 0, "payments", 0), "amount", "Тест-Секрет", "amount_invalid"),
        (("deals", 0, "payments", 0, "receipts", 0), "date", "Тест-Секрет", "date_invalid"),
        (("deals", 8, "materials", 0), "source", "Тест-Секрет", "source_unknown"),
        (("deals", 8, "materials", 0), "unit", "Тест-Секрет", "unit_unknown"),
        (("deals", 8, "materials", 0), "need", "Тест-Секрет", "quantity_invalid"),
        (("deals", 8, "materials", 0), "issued", "-1", "quantity_invalid"),
        (("deals", 8, "materials", 0), "used", "1.0001", "quantity_invalid"),
        (("customers", 3), "id", "demo-customer-3", "duplicate_id"),
    ],
)
def test_problem_skips_only_the_affected_row(path, field, value, code):
    raw = json.loads(SAMPLE.read_bytes())
    row = raw
    for key in path:
        row = row[key]
    row[field] = value

    backup = parse_backup(json.dumps(raw))
    (problem,) = backup.problems
    assert problem.code == code
    assert problem.field == ("customerId" if code == "customer_missing" else field)
    assert problem.deal_number == (path[1] + 1 if path[0] == "deals" else None)
    for sample_value in {*_string_values(raw), "Тест-Секрет"}:
        assert sample_value not in problem.detail
        assert sample_value not in str(problem)

    expected_rows = raw
    for key in path[:-1]:
        expected_rows = expected_rows[key]
    del expected_rows[path[-1]]
    expected = parse_backup(json.dumps(raw))
    assert expected.problems == ()
    assert backup.deals == expected.deals
    assert backup.customers == expected.customers
    assert backup.material_catalog == expected.material_catalog


@pytest.mark.parametrize(
    ("raw", "code"),
    [
        ("{", "not_json"),
        (b"\xff", "not_json"),
        ("[]", "bad_root"),
        ('{"schema": 3, "deals": [], "customers": []}', "schema_unsupported"),
        ('{"schema": "2", "deals": [], "customers": []}', "schema_unsupported"),
        ('{"schema": 2, "customers": []}', "lists_missing"),
        ('{"schema": 2, "deals": [], "customers": null}', "lists_missing"),
    ],
)
def test_file_errors(raw, code):
    with pytest.raises(CrmFileError) as caught:
        parse_backup(raw)
    assert caught.value.code == code
    assert str(caught.value) == code


def test_load_map(tmp_path):
    path = tmp_path / "map.json"
    path.write_text(json.dumps({
        "owners": {"  Никс Маяков ": "demo-login", "Н. Маяков": "demo-login", "Вега Кленова": None},
        "extra_order_types": ["Тест-Дополнительный тип"],
    }), encoding="utf-8")
    mapping = load_map(path)
    assert mapping.resolve("никс МАЯКОВ") == mapping.resolve(" Н. МАЯКОВ ") == "demo-login"
    assert mapping.resolve("вега кленова") is None
    assert mapping.resolve("Тест-Неизвестный") is None
    assert tuple(mapping.extra_order_types) == ("Тест-Дополнительный тип",)


@pytest.mark.parametrize(
    "raw",
    [
        "{",
        "[]",
        '{"owners": [], "extra_order_types": []}',
        '{"owners": {"Test": 1}, "extra_order_types": []}',
        '{"owners": {}, "extra_order_types": [null]}',
        '{"owners": {}, "extra_order_types": [], "extra": null}',
        '{"owners": {"Test": "demo-login", " test ": null}, "extra_order_types": []}',
    ],
)
def test_bad_map(tmp_path, raw):
    path = tmp_path / "map.json"
    path.write_text(raw, encoding="utf-8")
    with pytest.raises(MapFileError):
        load_map(path)


def test_missing_map(tmp_path):
    with pytest.raises(MapFileError):
        load_map(tmp_path / "missing.json")
