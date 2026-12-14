from contextlib import contextmanager
from datetime import datetime
from decimal import Decimal, ROUND_HALF_UP
from io import BytesIO
from uuid import UUID

import pytest
from openpyxl import load_workbook
from sqlalchemy import event, select

from bulat.cutting.model import PartLine, rules_to_json
from bulat.db.models import Inquiry, InquiryCuttingPlan, JournalEntry
from bulat.demo.kmd_package import FILES, build_package, demo_rules, part_rows
from bulat.domain import InquiryStatus, UserRole
from bulat.journal import acting
from bulat.money import q2
from bulat.quoting.model import MAX_MARK_NAME_LENGTH, positions_from_json
from bulat.services.materials import compute_cutting_plan, replace_order_parts
from factories import SYS, make_order, make_section
from test_inquiries import TONNAGE, create, shop, state, tariff, update


MARKUP = "/api/v1/settings/metal-markup"
RULES = "/api/v1/settings/material-rules"


def upload(client, path, data=None):
    name = FILES["parts"]
    return client.post(f"{path}/parts-import", files={"file": (name, data or build_package()[name])})


def expect(response, status=200):
    assert response.status_code == status, response.text
    return response.json()


def put_metal(client, path, *, mode, variant, revision=None, **values):
    if revision is None:
        revision = state(client, path)["inquiry"]["revision"]
    values.setdefault("manual_amount", None)
    return client.put(f"{path}/metal", json={"mode": mode, "variant": variant, "revision": revision, **values})


def need_workbook_rows(client, inquiry):
    response = client.get(f"{inquiry}/metal-need.xlsx")
    assert response.status_code == 200
    book = load_workbook(BytesIO(response.content))
    try:
        return list(book.active.values)
    finally:
        book.close()


def assert_workbook_need(rows, metal):
    need = metal["need"]
    assert rows[4:-1] == [
        (
            "Прокат" if row["kind"] == "rolled" else "Лист",
            row["profile"], row["standard"], row["steel"],
            ", ".join(f"{length} × {count}" for length, count in sorted(
                row["bars_by_stock"].items(), key=lambda item: int(item[0]),
            )) or None,
            float(row["purchased_kg"]),
        )
        for row in need
    ]
    tonnes = sum(Decimal(row["purchased_kg"]) for row in need) / 1000
    expected = tonnes.quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    assert metal["need_total_t"] == str(expected)
    assert rows[-1] == ("Итого, т", None, None, None, None, float(metal["need_total_t"]))


@pytest.fixture
def inquiry(client, shop, monkeypatch):
    monkeypatch.setattr("bulat.services.inquiry_metal.cutting_budget", lambda: 0)
    expect(client.put(RULES, json=rules_to_json(demo_rules())))
    return create(client)


def test_metal_put_checks_and_bumps_revision(client, inquiry):
    body = {"mode": "customer", "variant": "no_splice", "revision": 1, "manual_amount": None}
    assert expect(client.put(f"{inquiry}/metal", json=body))["revision"] == 2
    assert expect(client.put(f"{inquiry}/metal", json=body), 409) == {
        "error": "inquiry_stale", "detail": {"revision": 2},
    }
    assert expect(client.put(f"{inquiry}/metal", json={**body, "revision": 2}))["revision"] == 2


def test_parts_import_bumps_revision(client, inquiry):
    assert state(client, inquiry)["inquiry"]["revision"] == 1
    expect(upload(client, inquiry))
    assert state(client, inquiry)["inquiry"]["revision"] == 2
    expect(upload(client, inquiry))
    assert state(client, inquiry)["inquiry"]["revision"] == 2


@pytest.mark.parametrize("mode_after_removal", ["shop", "customer"])
def test_manual_metal_roundtrip_and_revision(client, inquiry, mode_after_removal):
    assert expect(update(client, inquiry, positions=[TONNAGE]))["revision"] == 2
    body = {"mode": "shop", "variant": "no_splice", "revision": 2, "manual_amount": "1000"}
    assert expect(client.put(f"{inquiry}/metal", json=body))["revision"] == 3
    assert state(client, inquiry)["metal"]["manual_amount"] == "1000.00"
    assert state(client, f"{inquiry}/metal")["manual_amount"] == "1000.00"
    assert expect(client.put(f"{inquiry}/metal", json={**body, "manual_amount": "-1.00"}), 409) == {
        "error": "inquiry_stale", "detail": {"revision": 3},
    }
    repeat = {**body, "manual_amount": "1000.00", "revision": 3}
    assert expect(client.put(f"{inquiry}/metal", json=repeat))["revision"] == 3
    removed = {**repeat, "mode": mode_after_removal, "manual_amount": None}
    assert expect(client.put(f"{inquiry}/metal", json=removed))["revision"] == 4
    metal = state(client, inquiry)["metal"]
    assert metal["manual_amount"] is None and metal["mode"] == mode_after_removal


@pytest.mark.parametrize(("mode", "parts", "amount", "reason"), [
    ("shop", True, "1000.00", "parts_present"),
    ("customer", False, "0", "customer_metal"),
    ("shop", False, "-0.01", "out_of_range"),
    ("shop", False, "1.001", "precision"),
])
def test_invalid_manual_metal_does_not_change_inquiry(client, inquiry, mode, parts, amount, reason):
    expect(update(client, inquiry, positions=[TONNAGE]))
    if parts:
        expect(upload(client, inquiry))
    before = state(client, inquiry)
    response = put_metal(client, inquiry, mode=mode, variant="splice", manual_amount=amount)
    assert expect(response, 422) == {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": "manual_amount", "reason": reason},
    }
    assert state(client, inquiry) == before


@pytest.mark.parametrize("source", ["xlsx", "pdf"])
def test_parts_import_clears_manual_metal(client, inquiry, source):
    expect(update(client, inquiry, positions=[TONNAGE]))
    expect(put_metal(client, inquiry, mode="shop", variant="no_splice", manual_amount="1000.00"))
    before = state(client, inquiry)
    assert before["metal"]["manual_amount"] == "1000.00"
    assert [line["label"] for line in before["quote"]["metal"]] == ["metal_manual"]
    if source == "xlsx":
        expect(upload(client, inquiry))
    else:
        from test_inquiry_intake import set_mark_counts, upload_project

        expect(upload_project(client, inquiry), 201)
        intake = set_mark_counts(client, inquiry, state(client, f"{inquiry}/intake"), 2, 3)
        expect(client.post(f"{inquiry}/intake/accept", json={
            "revision": intake["revision"], "inquiry_revision": before["inquiry"]["revision"],
        }))
    after = state(client, inquiry)
    assert after["inquiry"]["revision"] == before["inquiry"]["revision"] + 1
    assert after["metal"]["manual_amount"] is None
    assert [line["label"] for line in after["quote"]["metal"]] == ["metal_parts"]


def test_manual_metal_needs_a_tonnage_position(client, inquiry):
    before = state(client, inquiry)
    response = put_metal(client, inquiry, mode="shop", variant="no_splice", manual_amount="1000.00")
    assert expect(response, 422) == {
        "error": "inquiry_invalid",
        "detail": {"position": None, "line": None, "field": "manual_amount", "reason": "no_tonnage"},
    }
    assert state(client, inquiry) == before


def test_removing_tonnage_positions_clears_manual_metal(client, inquiry):
    expect(update(client, inquiry, positions=[TONNAGE]))
    expect(put_metal(client, inquiry, mode="shop", variant="no_splice", manual_amount="1000.00"))
    expect(update(client, inquiry, positions=[]))
    assert state(client, inquiry)["metal"]["manual_amount"] is None
    expect(update(client, inquiry, positions=[TONNAGE]))
    after = state(client, inquiry)
    assert after["metal"]["manual_amount"] is None
    assert [line["missing"] for line in after["quote"]["metal"]] == ["no_manual_metal"]


def test_metal_put_requires_manual_amount_field(client, inquiry):
    body = {"mode": "shop", "variant": "no_splice", "revision": state(client, inquiry)["inquiry"]["revision"]}
    assert client.put(f"{inquiry}/metal", json=body).status_code == 422


def test_import_errors_preserve_parts_and_plan(client, inquiry):
    expect(upload(client, inquiry))
    expect(client.post(f"{inquiry}/cutting-plan"))
    before = state(client, f"{inquiry}/metal")
    parts = state(client, f"{inquiry}/parts")

    for column, value, reason in (
        (5, "ошибка", "bad_length"),
        (9, f"{'М' * (MAX_MARK_NAME_LENGTH + 1)} (14)", "too_long"),
    ):
        book = load_workbook(BytesIO(build_package()[FILES["parts"]]))
        book.active.cell(7, column, value)
        buffer = BytesIO()
        book.save(buffer)
        book.close()
        error = expect(upload(client, inquiry, buffer.getvalue()), 422)
        assert error == {"error": "parts_import_error", "detail": {"rows": [{"row": 7, "code": reason}]}}
        assert state(client, f"{inquiry}/parts") == parts
        assert state(client, f"{inquiry}/metal") == before


def test_cutting_and_purchase(client, session, inquiry):
    response = client.post(f"{inquiry}/cutting-plan")
    assert expect(response, 422)["error"] == "inquiry_has_no_parts"
    expect(upload(client, inquiry))
    initial = state(client, inquiry)
    assert initial["metal"]["need"] == []
    assert initial["metal"]["need_total_t"] is None
    assert initial["quote"]["metal"][0]["missing"] == "metal_not_computed"
    assert initial["quote"]["complete"] is False
    expect(client.post(f"{inquiry}/cutting-plan"))
    no_splice = state(client, inquiry)
    assert no_splice["quote"]["complete"] is True
    expect(put_metal(client, inquiry, mode="shop", variant="splice"))
    splice = state(client, inquiry)
    assert splice["quote"]["complete"] is True
    assert splice["fingerprint"] != no_splice["fingerprint"]
    assert splice["metal"]["need"] != no_splice["metal"]["need"]
    assert splice["quote"]["work"][0]["label"] == "splices"
    assert Decimal(splice["quote"]["work"][0]["amount_min"]) > Decimal(no_splice["quote"]["work"][0]["amount_min"])

    from bulat.services.inquiry_metal import inquiry_parts

    order = make_order(session)
    replace_order_parts(session, SYS, order.id, inquiry_parts(session, UUID(inquiry.rsplit("/", 1)[1])))
    order_plan = compute_cutting_plan(session, SYS, order.id, budget_seconds=0)
    expected_variant = next(v for v in order_plan.data["variants"] if v["key"] == "splice")
    session.commit()
    expected = {
        (row["group"], row["standard"], row["steel"]): (row["bars_by_stock"], row["purchased_kg"])
        for row in expected_variant["groups"]
    }
    actual = {
        (row["profile"], row["standard"], row["steel"]): (row["bars_by_stock"], row["purchased_kg"])
        for row in splice["metal"]["need"] if row["kind"] == "rolled"
    }
    assert actual == expected
    metal_total = Decimal(splice["quote"]["metal_total"])
    splice_total = q2(expected_variant["splices"] * demo_rules().splice_price)
    assert Decimal(splice["quote"]["work"][0]["amount_min"]) == splice_total
    assert metal_total == Decimal(expected_variant["cost"]) - splice_total > 0
    expect(client.put(MARKUP, json={"metal_markup": "0.05"}))
    assert Decimal(state(client, inquiry)["quote"]["metal_total"]) == q2(metal_total * Decimal("1.05"))

    expect(put_metal(client, inquiry, mode="customer", variant="splice"))
    customer = state(client, inquiry)
    assert customer["quote"]["metal_total"] == "0.00"
    assert customer["quote"]["work"] == splice["quote"]["work"]
    assert customer["metal"]["need"] == splice["metal"]["need"]
    assert {row["kind"] for row in customer["metal"]["need"]} == {"rolled", "plate"}
    listing = state(client, "/api/v1/inquiries")
    assert listing[0]["total_min"] == customer["quote"]["total_min"]
    rows = need_workbook_rows(client, inquiry)
    header = " ".join(row[0] for row in rows[:3])
    assert "с учётом раскроя" in header and "со стыками" in header and "3 %" in header
    assert_workbook_need(rows, customer["metal"])

    changed_rules = rules_to_json(demo_rules())
    changed_rules["default"]["kerf_mm"] += 1
    expect(client.put(RULES, json=changed_rules))
    stale = state(client, inquiry)
    assert stale["metal"]["plan"]["stale"] is True
    assert stale["metal"]["need"] == []
    assert stale["metal"]["need_total_t"] is None
    assert stale["quote"]["metal"][0]["missing"] == "metal_not_computed"
    assert stale["quote"]["complete"] is False
    assert expect(client.get(f"{inquiry}/metal-need.xlsx"), 409)["error"] == "cutting_plan_stale"

    long_tube_rule = next(rule for rule in changed_rules["rules"] if rule["group"] == "Труба 140x140x5")
    long_tube_rule["max_splices"] = 0
    expect(client.put(RULES, json=changed_rules))
    expect(client.post(f"{inquiry}/cutting-plan"))
    uncuttable = state(client, inquiry)["quote"]
    assert uncuttable["metal"][0]["missing"] == "metal_uncuttable"
    assert uncuttable["complete"] is False


def test_plate_need_keeps_groups_and_matches_plan_total(client, inquiry):
    book = load_workbook(BytesIO(build_package()[FILES["parts"]]))
    sheet = book.active
    sheet.delete_rows(7, sheet.max_row - 6)
    sheet.append([1, "-12x300", "ГОСТ 19903-2015", "С255", 300, 1, 10.004, 10.004, "К1 (1)"])
    sheet.append([2, "-20x400", "ГОСТ 19903-2015", "С355", 400, 1, 20.004, 20.004, "К1 (1)"])
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    expect(upload(client, inquiry, buffer.getvalue()))
    metal = expect(client.post(f"{inquiry}/cutting-plan"))
    need = metal["need"]
    assert len(need) == 2
    assert {(row["profile"], row["standard"], row["steel"]) for row in need} == {
        ("Лист 12", "ГОСТ 19903-2015", "С255"), ("Лист 20", "ГОСТ 19903-2015", "С355"),
    }
    for row in need:
        assert (row["kind"], row["bars_by_stock"], Decimal(row["allowance"])) == ("plate", {}, Decimal("0.03"))
    assert sorted(Decimal(row["purchased_kg"]) for row in need) in (
        [Decimal("10.30"), Decimal("20.61")], [Decimal("10.31"), Decimal("20.60")],
    )
    assert sum(Decimal(row["purchased_kg"]) for row in need) == Decimal(metal["plan"]["variants"][0]["plate_kg"])
    assert state(client, f"{inquiry}/metal")["need"] == need
    assert_workbook_need(need_workbook_rows(client, inquiry), metal)


@pytest.mark.parametrize("compute_plan", [False, True])
def test_parts_fingerprint_changes_when_unassigned_mark_is_renamed(client, inquiry, compute_plan):
    expect(upload(client, inquiry))
    if compute_plan:
        expect(client.post(f"{inquiry}/cutting-plan"))
    before = state(client, inquiry)
    assert any(mark["mark"] == "К1" for mark in before["unassigned_marks"])

    book = load_workbook(BytesIO(build_package()[FILES["parts"]]))
    for (cell,) in book.active.iter_rows(min_row=7, min_col=9, max_col=9):
        if isinstance(cell.value, str):
            cell.value = cell.value.replace("К1 (", "Демо-К1 (")
    buffer = BytesIO()
    book.save(buffer)
    book.close()
    renamed = buffer.getvalue()
    expect(upload(client, inquiry, renamed))
    after = state(client, inquiry)
    assert any(mark["mark"] == "Демо-К1" for mark in after["unassigned_marks"])
    assert after["metal"]["plan"] == before["metal"]["plan"]
    if compute_plan:
        assert after["metal"]["plan"]["stale"] is False
    assert after["quote"] == before["quote"]
    assert after["fingerprint"] != before["fingerprint"]

    expect(upload(client, inquiry, renamed))
    assert state(client, inquiry)["fingerprint"] == after["fingerprint"]


def test_unpriced_metal_matters_only_in_shop_mode(client, inquiry):
    rules = rules_to_json(demo_rules())
    rules["default"]["price_per_tonne"] = None
    expect(client.put(RULES, json=rules))
    expect(upload(client, inquiry))
    expect(client.post(f"{inquiry}/cutting-plan"))
    quote = state(client, inquiry)["quote"]
    assert quote["metal"][0]["missing"] == "no_metal_price"
    assert quote["complete"] is False
    expect(put_metal(client, inquiry, mode="customer", variant="no_splice"))
    assert state(client, inquiry)["quote"]["complete"] is True


def test_marks_supply_position_mass(client, inquiry):
    expect(upload(client, inquiry))
    tariff(client, "2026-03-01", "1000")
    masses = {}
    for row in part_rows():
        for mark, count in row.marks:
            masses[mark] = masses.get(mark, Decimal(0)) + row.weight_kg * count
    marks = ["К1", "ФС1"]
    position = {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": marks}
    expect(update(client, inquiry, positions=[position], load_factor="1"))
    result = state(client, inquiry)
    mass_t = (sum(masses[m] for m in marks) / 1000).quantize(Decimal("0.001"))
    line = result["quote"]["positions"][0]["lines"][0]
    assert Decimal(line["amount_min"]) == mass_t * 1000
    assert line["origin"] == "reference"
    assert {v["mark"]: Decimal(v["mass_t"]) for v in result["unassigned_marks"]} == {
        m: (mass / 1000).quantize(Decimal("0.001")) for m, mass in masses.items() if m not in marks
    }
    for positions, reason, index in (
        ([position, position], "mark_reused", 2),
        ([{**position, "marks": ["Нет такой марки"]}], "unknown_mark", 1),
    ):
        error = expect(update(client, inquiry, positions=positions), 422)
        assert error["error"] == "inquiry_invalid"
        assert error["detail"] == {"position": index, "line": None, "field": "marks", "reason": reason}
    expect(update(client, inquiry, positions=[{**position, "marks": list(masses)}]))


def test_position_facts():
    from bulat.services.inquiry_metal import position_facts

    parts = [
        PartLine(1, "Демо", None, None, 1_000, 2, Decimal("100.000"), (("А", 2),)),
        PartLine(2, "Демо", None, None, 500, 6, Decimal("50.000"), (("А", 6),)),
        PartLine(3, "Демо", None, None, 250, 4, Decimal("25.000"), (("Б", 4),)),
        PartLine(4, "Демо", None, None, 100, 1, Decimal("0.000"), (("В", 1),)),
    ]
    parts_position = {**TONNAGE, "mass_source": "parts", "mass_t": None}
    positions = positions_from_json([
        {**parts_position, "marks": ["А", "Б"]},
        TONNAGE,
        {"method": "operations", "title": "Партия", "quantity": 3, "lines": []},
        {**parts_position, "marks": ["В"]},
    ])
    assert position_facts(positions, parts) == [
        {"index": 1, "mass_t": "0.600", "marks": 2, "pieces": 12, "pieces_per_t": "20.0",
         "mark_mass_min_t": "0.100", "mark_mass_max_t": "0.500"},
        {"index": 2, "mass_t": "2.500", "marks": None, "pieces": None, "pieces_per_t": None,
         "mark_mass_min_t": None, "mark_mass_max_t": None},
        {"index": 3, "mass_t": None, "marks": None, "pieces": None, "pieces_per_t": None,
         "mark_mass_min_t": None, "mark_mass_max_t": None},
        {"index": 4, "mass_t": "0.000", "marks": 1, "pieces": 1, "pieces_per_t": None,
         "mark_mass_min_t": "0.000", "mark_mass_max_t": "0.000"},
    ]
    assert position_facts((), parts) == []


def test_roles_markup_and_journal(client, client_as, agent_client, session, inquiry):
    master = client_as(UserRole.MASTER, login="master", section=make_section(session))
    tech = client_as(UserRole.TECHNOLOGIST, login="tech")
    agent = agent_client()
    metal = {"mode": "customer", "variant": "splice"}
    for response in (
        upload(master, inquiry), master.get(f"{inquiry}/parts"),
        put_metal(master, inquiry, **metal, revision=1), master.post(f"{inquiry}/cutting-plan"),
        master.get(f"{inquiry}/metal"), master.get(f"{inquiry}/metal-need.xlsx"),
        master.get(MARKUP), master.put(MARKUP, json={"metal_markup": "0.05"}),
        tech.put(MARKUP, json={"metal_markup": "0.05"}),
    ):
        assert expect(response, 403)["error"] == "role_forbidden"
    assert agent.get(f"{inquiry}/metal-need.xlsx").status_code == 403
    assert expect(tech.get(MARKUP))["metal_markup"] == "0.0000"
    for literal in ('0.05', '"NaN"'):
        response = client.put(
            MARKUP, content='{"metal_markup": ' + literal + '}', headers={"Content-Type": "application/json"},
        )
        expect(response, 422)
    expect(client.put(MARKUP, json={"metal_markup": "0.05"}))
    expect(upload(tech, inquiry))
    assert expect(tech.get(f"{inquiry}/parts"))
    assert state(tech, inquiry)["inquiry"]["last_edited_by"] == "human:tech"
    expect(put_metal(client, inquiry, **metal))
    expect(tech.post(f"{inquiry}/cutting-plan"))
    assert state(tech, inquiry)["inquiry"]["last_edited_by"] == "human:test"
    assert expect(tech.get(f"{inquiry}/metal"))["need"]
    assert tech.get(f"{inquiry}/metal-need.xlsx").status_code == 200
    assert {
        (row.action, row.actor) for row in session.scalars(select(JournalEntry))
    } >= {
        ("inquiry.parts.replace", "human:tech"), ("inquiry.metal.set", "human:test"),
        ("inquiry.metal.compute", "human:tech"), ("shop.metal_markup", "human:test"),
    }


def test_closed_inquiry_blocks_metal_changes(client, inquiry):
    expect(client.post(f"{inquiry}/close", json={"outcome": "client_declined", "reason": "Демо-отказ"}))
    for response in (
        upload(client, inquiry),
        put_metal(client, inquiry, mode="shop", variant="splice"),
        client.post(f"{inquiry}/cutting-plan"),
        update(client, inquiry),
    ):
        assert expect(response, 409)["error"] == "inquiry_closed"


def test_metal_settings_affect_fingerprint_before_parts_are_uploaded(client, client_as, inquiry):
    office = client_as(UserRole.STAFF, login="metal-office")
    before = state(office, inquiry)
    expect(put_metal(office, inquiry, mode="customer", variant="no_splice"))
    changed_mode = state(office, inquiry)
    assert changed_mode["quote"] == before["quote"]
    assert changed_mode["fingerprint"] != before["fingerprint"]
    assert changed_mode["review"]["last_edited_by"] == "human:metal-office"

    expect(put_metal(client, inquiry, mode="customer", variant="splice"))
    changed_variant = state(office, inquiry)
    assert changed_variant["quote"]["metal"] == []
    assert changed_variant["fingerprint"] != changed_mode["fingerprint"]
    assert changed_variant["review"]["last_edited_by"] == "human:test"


def test_metal_changes_allowed_in_review_until_confirmation(client, session, inquiry):
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    metal = {"mode": "shop", "variant": "splice"}
    with acting(session, SYS, action="inquiry.update"):
        session.get(Inquiry, inquiry_id).status = InquiryStatus.REVIEW
        session.flush()
    session.commit()
    expect(upload(client, inquiry))
    expect(put_metal(client, inquiry, **metal))
    expect(client.post(f"{inquiry}/cutting-plan"))
    assert state(client, inquiry)["inquiry"]["status"] == "review"
    with acting(session, SYS, action="inquiry.update"):
        session.get(Inquiry, inquiry_id).status = InquiryStatus.CONFIRMED
        session.flush()
    session.commit()
    for response in (
        upload(client, inquiry), put_metal(client, inquiry, **metal), client.post(f"{inquiry}/cutting-plan"),
    ):
        assert expect(response, 409)["error"] == "inquiry_not_draft"


def test_agent_compute_stages(client, agent_client, session, inquiry):
    expect(upload(client, inquiry))
    agent = agent_client()
    name = "inquiry.metal.compute"
    inquiry_id = UUID(inquiry.rsplit("/", 1)[1])
    url = f"/api/v1/agent/actions/{name}"
    payload = {"payload": {"inquiry_id": str(inquiry_id)}, "reason": "Ведомость деталей загружена"}
    stage = f"/api/v1/actions/{name}/stage"
    expect(client.put(stage, json={"stage": 1}))
    proposed = expect(agent.post(url, json=payload), 201)["decision"]
    assert (proposed["action"], proposed["status"]) == (name, "pending")
    assert session.get(InquiryCuttingPlan, inquiry_id) is None
    expect(client.put(stage, json={"stage": 2}))
    expect(agent.post(url, json=payload))
    assert session.get(InquiryCuttingPlan, inquiry_id) is not None
    assert session.scalar(select(JournalEntry).where(
        JournalEntry.action == name, JournalEntry.actor == "agent:tester",
    ))


@contextmanager
def inquiry_lock_database(pg_server, database):
    from pathlib import Path

    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine

    pg_server.psql(f"CREATE DATABASE {database};")
    url = pg_server.get_uri(database).replace("postgresql://", "postgresql+psycopg://", 1)
    config = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    config.set_main_option("sqlalchemy.url", url.replace("%", "%%"))
    command.upgrade(config, "head")
    db_engine = create_engine(url)
    try:
        yield db_engine
    finally:
        db_engine.dispose()


@pytest.fixture(scope="module")
def inquiry_lock_engine(pg_server):
    with inquiry_lock_database(pg_server, "bulat_inquiry_lock") as engine:
        yield engine


@pytest.fixture(scope="module")
def inquiry_lock_pair(inquiry_lock_engine):
    from datetime import date

    from bulat.cutting.model import PartLine
    from bulat.db.session import BulatSession
    from bulat.services import inquiries, inquiry_metal
    from factories import make_human_token, make_shop, make_user
    from test_inquiries import CREATE

    with BulatSession(bind=inquiry_lock_engine) as writer:
        make_shop(writer)
        token = make_human_token(writer, make_user(writer, "lock-test", UserRole.OWNER))
        header = {**CREATE, "inquiry_date": date.fromisoformat(CREATE["inquiry_date"])}
        first = inquiries.create_inquiry(writer, SYS, **{**header, "number": "A"}).id
        second = inquiries.create_inquiry(writer, SYS, **{**header, "number": "B"}).id
        part = PartLine(1, "-12x300", "ГОСТ 19903-2015", "С255", 300, 1, Decimal("10"), (("К1", 1),))
        inquiry_metal.replace_inquiry_parts(writer, SYS, second, [part])
        inquiry_metal.compute_inquiry_cutting(writer, SYS, second, budget_seconds=0)
        writer.commit()
    return first, second, token


@pytest.mark.parametrize("suffix", ["", "/{id}", "/{id}/metal", "/{id}/parts", "/{id}/metal-need.xlsx"])
def test_inquiry_http_reads_while_writer_holds_lock(inquiry_lock_engine, inquiry_lock_pair, suffix):
    from fastapi.testclient import TestClient
    from sqlalchemy import text

    from bulat.api import create_app
    from bulat.db.session import BulatSession
    from bulat.services import inquiry_metal
    from test_inquiries import PATH

    _, inquiry_id, token = inquiry_lock_pair
    with BulatSession(bind=inquiry_lock_engine) as reader, BulatSession(bind=inquiry_lock_engine) as writer:
        pending = inquiry_metal.compute_inquiry_cutting(writer, SYS, inquiry_id, budget_seconds=0)

        def read_session():
            reader.execute(text("SET LOCAL lock_timeout = '100ms'"))
            return reader

        with TestClient(create_app(read_session), headers={"Authorization": f"Bearer {token}"}) as client:
            response = client.get(PATH + suffix.format(id=inquiry_id))
            assert response.status_code == 200, response.text
            if suffix == "/{id}/metal":
                assert datetime.fromisoformat(response.json()["plan"]["computed_at"]) < pending.computed_at


def test_list_does_not_lock_inquiries(inquiry_lock_engine, inquiry_lock_pair):
    from bulat.api.schemas import InquiryUpdate
    from bulat.db.session import BulatSession
    from bulat.services import inquiries
    from test_inquiries import UPDATE

    first, second, _ = inquiry_lock_pair
    with BulatSession(bind=inquiry_lock_engine) as reader, BulatSession(bind=inquiry_lock_engine) as writer:
        ids = {row["id"] for row in inquiries.list_inquiries(reader)}
        assert {str(first), str(second)} <= ids
        assert reader.in_transaction()
        row = select(Inquiry.id).where(Inquiry.id == first).with_for_update(nowait=True)
        assert writer.scalar(row) == first
        updated = inquiries.update_inquiry(writer, SYS, first, InquiryUpdate(**{**UPDATE, "number": "A", "revision": 1}))
        assert updated.last_edited_by == SYS.label()


def test_inquiry_writes_lock_and_reads_refresh_in_one_statement(inquiry_lock_engine, inquiry_lock_pair):
    from datetime import date

    from psycopg.errors import LockNotAvailable
    from sqlalchemy.exc import OperationalError

    from bulat.api.schemas import InquiryUpdate
    from bulat.cutting.model import PartLine
    from bulat.db.session import BulatSession
    from bulat.domain import MetalMode
    from bulat.services import inquiries, inquiry_metal
    from test_inquiries import CREATE, UPDATE

    marked = InquiryUpdate(**{**UPDATE, "revision": 2, "positions": [
        {**TONNAGE, "mass_source": "parts", "mass_t": None, "marks": ["К1"]},
    ]})
    unmarked = InquiryUpdate(**{**UPDATE, "revision": 3, "positions": [TONNAGE]})
    part = PartLine(1, "-12x300", "ГОСТ 19903-2015", "С255", 300, 1, Decimal("10"), (("К1", 1),))
    replacement = PartLine(1, "-20x400", "ГОСТ 19903-2015", "С355", 400, 1, Decimal("20"), (("Б1", 1),))

    with BulatSession(bind=inquiry_lock_engine) as writer:
        inquiry_id = inquiries.create_inquiry(
            writer, SYS, **{**CREATE, "inquiry_date": date.fromisoformat(CREATE["inquiry_date"])},
        ).id
        inquiry_metal.replace_inquiry_parts(writer, SYS, inquiry_id, [part])
        inquiries.update_inquiry(writer, SYS, inquiry_id, marked)
        inquiry_metal.compute_inquiry_cutting(writer, SYS, inquiry_id, budget_seconds=0)
        writer.commit()

    # FOR KEY SHARE совместим с обычной правкой полей, но конфликтует с FOR UPDATE.
    row = select(Inquiry.id).where(Inquiry.id == inquiry_id).with_for_update(nowait=True, read=True, key_share=True)
    for write in (
        lambda s: inquiries.update_inquiry(s, SYS, inquiry_id, marked.model_copy(update={"revision": 3})),
        lambda s: inquiry_metal.replace_inquiry_parts(s, SYS, inquiry_id, [part]),
        lambda s: inquiry_metal.set_inquiry_metal(
            s, SYS, inquiry_id, mode=MetalMode.CUSTOMER, variant="splice", revision=3, manual_amount=None,
        ),
        lambda s: inquiry_metal.compute_inquiry_cutting(s, SYS, inquiry_id, budget_seconds=0),
    ):
        with BulatSession(bind=inquiry_lock_engine) as writer, BulatSession(bind=inquiry_lock_engine) as other:
            write(writer)
            with pytest.raises(OperationalError) as error:
                other.scalar(row)
            assert isinstance(error.value.orig, LockNotAvailable)

    with BulatSession(bind=inquiry_lock_engine) as reader, BulatSession(bind=inquiry_lock_engine) as writer:
        cached_inquiry = reader.get(Inquiry, inquiry_id)
        cached_plan = reader.get(InquiryCuttingPlan, inquiry_id)
        old_plan_fingerprint = cached_plan.fingerprint
        assert cached_inquiry.positions[0]["marks"] == ["К1"]
        inquiries.update_inquiry(writer, SYS, inquiry_id, unmarked)
        inquiry_metal.replace_inquiry_parts(writer, SYS, inquiry_id, [replacement])
        inquiry_metal.compute_inquiry_cutting(writer, SYS, inquiry_id, budget_seconds=0)
        writer.commit()

        reads = []
        tables = ("inquiries", "inquiry_parts", "inquiry_cutting_plans")

        def before_query(_conn, _cursor, statement, *_args):
            if any(table in statement for table in tables):
                reads.append(statement)

        connection = reader.connection()
        event.listen(connection, "before_cursor_execute", before_query)
        try:
            card = inquiries.inquiry_state(reader, inquiry_id)
        finally:
            event.remove(connection, "before_cursor_execute", before_query)
        assert len(reads) == 1, reads
        assert all(table in reads[0] for table in tables)
        assert card["positions"][0]["mass_source"] == "manual"
        assert card["metal"]["plan"]["stale"] is False
        assert inquiry_metal.metal_input(reader, cached_inquiry).plan_fingerprint != old_plan_fingerprint
        assert inquiry_metal.inquiry_parts(reader, inquiry_id) == [replacement]
