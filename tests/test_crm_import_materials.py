from decimal import Decimal

import pytest

from bulat.crm_import.report import render_json, render_text
from bulat.db.models import ExternalLink, Order
from bulat.domain import MovementKind
from bulat.services.material_ledger import order_material, record_movement
from crm_fixture import run_import, sample, setup_import
from factories import SYS
from test_crm_import import counts, items, rows


def _closed_material(session):
    order = rows(session, Order, "number")["CRM-9"]
    assert order.status.value == "closed"
    return order_material(session, order.id)


def test_closed_order_material_ledger(session):
    setup = setup_import(session)
    run_import(session, setup, sample())
    client, stock, reserve = _closed_material(session)
    assert [(line.material_name, line.source.value, line.unit.value, line.need)
            for line, _, _ in (client, stock, reserve)] == [
        ("Тест-Лист", "client", "kg", Decimal("8.125")),
        ("Тест-Профиль", "stock", "m", Decimal("2.500")),
        ("Тест-Резерв", "stock", "m", Decimal("0")),
    ]
    # При одинаковых created_at порядок чтения определяется UUID. Импорт проверяет состав журнала.
    assert sorted((m.kind.value, m.qty) for m in client[2]) == [
        ("issue", Decimal("8.125")), ("return", Decimal("1.125")), ("use", Decimal("7")),
    ]
    assert [(m.kind.value, m.qty) for m in stock[2]] == [("issue", Decimal("2.500"))]
    assert reserve[2] == []
    for _, totals, movements in (client, stock, reserve):
        assert totals.on_hand == totals.issued - totals.used - totals.returned
        assert all(m.moved_on == setup[1].import_day and m.note == "Перенесено из CRM (итоги)"
                   for m in movements)
    links = rows(session, ExternalLink, "external_id")
    for number, (line, _, _) in enumerate((client, stock, reserve), 1):
        link = links[f"demo-line-{number}"]
        assert (link.system, link.organization_id, link.kind, link.local_id, link.number) == (
            "shop-crm", "shop-crm", "material_line", line.id, "9")


@pytest.mark.parametrize(("field", "quantity", "accepted", "on_hand"), [
    ("used", "9", ["issue", "return"], "7"),
    ("returned", "9", ["issue", "use"], "1.125"),
])
def test_inconsistent_movement_preserves_line_and_accepted_movements(session, field, quantity, accepted, on_hand):
    data = sample()
    data["deals"][8]["materials"][0][field] = quantity
    report = run_import(session, setup_import(session), data)
    assert [(item.deal_number, item.field) for item in items(report, "material_inconsistent")] == [(9, field)]
    (_, totals, moves), *_ = _closed_material(session)
    assert sorted(m.kind.value for m in moves) == sorted(accepted)
    assert totals.on_hand == Decimal(on_hand)


def test_unknown_unit_skips_only_that_line(session):
    data = sample()
    data["deals"][8]["materials"][0]["unit"] = "шт"
    report = run_import(session, setup_import(session), data)
    assert [(item.deal_number, item.field) for item in items(report, "unit_unknown")] == [(9, "unit")]
    assert [line.material_name for line, _, _ in _closed_material(session)] == ["Тест-Профиль", "Тест-Резерв"]


def test_repeat_and_changed_material_need(session):
    setup, data = setup_import(session), sample()
    run_import(session, setup, data)
    before = counts(session)
    assert not items(run_import(session, setup, data), "changed_in_crm")
    assert counts(session) == before
    data["deals"][8]["materials"][0]["need"] = "10"
    changed = run_import(session, setup, data)
    assert (9, "need") in [(item.deal_number, item.field) for item in items(changed, "changed_in_crm")]
    assert counts(session) == before
    assert _closed_material(session)[0][0].need == Decimal("8.125")


def test_material_report_counts_only_imported_rows_and_movements(session):
    setup, data = setup_import(session), sample()
    data["deals"][8]["materials"][0]["used"] = "9"
    first = run_import(session, setup, data)
    line = _closed_material(session)[0][0]
    record_movement(session, SYS, line.id, kind=MovementKind.ISSUE, qty=Decimal(1), moved_on=setup[1].import_day,
                    note="Перенесено из CRM (итоги)", allow_closed=True)
    second = run_import(session, setup, data)
    for report, expected in [(first, (3, 3, 0, 0)), (second, (0, 0, 3, 3))]:
        fields = ("lines_created", "movements_created", "lines_linked", "movements_linked")
        counters = render_json(report)["counts"]["materials"]
        assert tuple(counters[field] for field in fields) == expected
        line, = [line for line in render_text(report).splitlines() if line.startswith("materials ")]
        assert all(f"{field}={value}" in line.split() for field, value in zip(fields, expected, strict=True))


def test_inquiry_material_is_preserved_in_deal_link(session):
    data = sample()
    first, last = data["deals"][0], data["deals"][8]
    first["materials"] = last["materials"].copy()
    last["materials"] = []
    report = run_import(session, setup_import(session), data)
    assert {item.deal_number for item in items(report, "material_without_order")} == {1}
    assert not _closed_material(session)
    links = rows(session, ExternalLink, "external_id")
    assert links[first["id"]].data["materials"] == first["materials"]
    assert not any(link.kind == "material_line" for link in links.values())
