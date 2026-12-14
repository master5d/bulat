from decimal import Decimal
from uuid import UUID

import pytest
from sqlalchemy import select

from bulat.cutting.model import Rule, Rules, rules_to_json
from bulat.db.models import JournalEntry
from bulat.domain import UserRole
from bulat.intake.elements import ElementLine
from bulat.services.inquiry_metal import replace_inquiry_elements
from factories import SYS
from test_inquiries import PATH, TONNAGE, create, shop, state, tariff, update
from test_inquiry_metal import MARKUP, RULES, expect, put_metal
from test_inquiry_review import confirm, submit


def set_prices(client, *, default="90000", profile="100000"):
    rules = Rules(
        default=Rule(price_per_tonne=None if default is None else Decimal(default)),
        by_key={("Гн.□150×6", None): Rule(price_per_tonne=Decimal(profile))},
    )
    expect(client.put(RULES, json=rules_to_json(rules)))


@pytest.fixture
def path(client, shop):
    path = create(client)
    tariff(client, "2026-03-01", "100")
    expect(update(client, path, positions=[TONNAGE]))
    set_prices(client)
    return path


def accept_elements(session, path):
    replace_inquiry_elements(session, SYS, UUID(path.rsplit("/", 1)[1]), [
        ElementLine("К1", "Гн.□150×6", "С245", Decimal("497"), "t1", "t1r1", 1),
        ElementLine("К2", "Двутавр 20", "С345", Decimal("632"), "t1", "t1r2", 1),
    ])
    session.commit()


def test_element_prices_and_sources(client, path, session):
    accept_elements(session, path)
    card = state(client, path)
    metal = state(client, f"{path}/metal")
    assert metal == card["metal"]
    assert metal["km_waste"] == "0.0500"
    first, second = metal["elements"]
    assert (first["mark"], first["profile"], first["steel"], Decimal(first["total_kg"]),
            Decimal(first["price_per_tonne"]), first["price_source"], first["amount"]) == (
        "К1", "Гн.□150×6", "С245", 497, 100000, "rule", "52185.00",
    )
    assert (second["mark"], Decimal(second["price_per_tonne"]), second["price_source"], second["amount"]) == (
        "К2", 90000, "default", "59724.00",
    )
    line, = card["quote"]["metal"]
    assert line["label"] == "metal_elements"
    assert line["amount_min"] == line["amount_max"] == metal["elements_purchase"] == "111909.00"
    assert card["quote"]["complete"]


def test_large_element_price_in_card_and_list(client, path, session):
    accept_elements(session, path)
    set_prices(client, profile="1e29", default="90001")
    card = state(client, path)
    first, second = card["metal"]["elements"]
    assert (first["mark"], first["amount"]) == ("К1", "52185000000000000000000000000.00")
    assert second["amount"] == "59724.66"
    line, = card["quote"]["metal"]
    expected_purchase = "52185000000000000000000059724.66"
    assert line["amount_min"] == line["amount_max"] == card["metal"]["elements_purchase"] == expected_purchase
    listing, = state(client, PATH)
    assert listing["id"] == card["inquiry"]["id"]
    assert listing["total_min"] == card["quote"]["total_min"]


def test_missing_price_blocks_metal_total(client, path, session):
    set_prices(client, default=None)
    accept_elements(session, path)
    card = state(client, path)
    first, second = card["metal"]["elements"]
    assert first["amount"] == "52185.00"
    assert second["amount"] is second["price_per_tonne"] is None
    assert card["metal"]["elements_purchase"] is None
    line, = card["quote"]["metal"]
    assert (line["label"], line["missing"], line["amount_min"]) == ("metal_elements", "no_metal_price", "0.00")
    assert line["marks"] == ["К2"]
    assert card["quote"]["complete"] is False


@pytest.mark.parametrize("exponent", [40, 80])
def test_element_price_preserves_cents_in_card_and_list(client, path, session, exponent):
    accept_elements(session, path)
    set_prices(client, profile=f"1e{exponent}", default="90001")
    card = state(client, path)
    listing, = state(client, PATH)
    # 497 кг с отходом дают 0.52185 т. Вторая марка стоит 59 724,66, работа — 259,38.
    prefix = "52185" + "0" * (exponent - 10)
    assert card["metal"]["elements_purchase"] == card["quote"]["metal"][0]["amount_min"] == prefix + "59724.66"
    assert listing["total_min"] == card["quote"]["total_min"] == prefix + "59984.04"


def test_manual_metal_refused_with_elements(client, path, session):
    def set_amount(amount):
        return put_metal(client, path, mode="shop", variant="no_splice", manual_amount=amount)

    expect(set_amount("10"))
    accept_elements(session, path)
    before = state(client, path)
    assert Decimal(before["inquiry"]["metal_manual_amount"]) == 10
    assert [line["label"] for line in before["quote"]["metal"]] == ["metal_elements"]
    assert expect(set_amount("12"), 422)["detail"]["reason"] == "elements_present"
    assert state(client, path) == before


@pytest.mark.parametrize("change", ["rule", "km_waste"])
def test_rule_or_waste_change_marks_confirmed_quote_stale(client, path, session, change):
    accept_elements(session, path)
    submit(client, path)
    confirm(client, path, state(client, path))
    before = state(client, path)
    assert before["references_changed"] is False
    if change == "rule":
        set_prices(client, profile="100100")
    else:
        expect(client.put(MARKUP, json={"km_waste": "0.08"}))
    assert state(client, path) == {**before, "references_changed": True}


def test_km_waste_setting(client, client_as, shop, session):
    assert state(client, MARKUP) == {"metal_markup": "0.0000", "km_waste": "0.0500"}
    expect(client.put(MARKUP, json={"metal_markup": "0.15"}))
    expected = {"metal_markup": "0.1500", "km_waste": "0.0800"}
    assert expect(client.put(MARKUP, json={"km_waste": "0.08"})) == expected
    assert state(client, MARKUP) == expected
    entries = session.scalars(select(JournalEntry).where(JournalEntry.action == "shop.metal_markup"))
    assert any("km_waste" in entry.after for entry in entries)
    expect(client.put(MARKUP, json={"metal_markup": "1", "km_waste": "0.6"}), 422)
    assert expect(client.put(MARKUP, json={}), 422)["error"] == "invalid_request"
    staff = client_as(UserRole.STAFF, login="km-staff")
    assert expect(staff.put(MARKUP, json={"km_waste": "0"}), 403)["error"] == "role_forbidden"
    assert state(client, MARKUP) == expected


def test_tiny_element_mass_is_plain_decimal_in_card(client, path, session):
    replace_inquiry_elements(session, SYS, UUID(path.rsplit("/", 1)[1]), [
        ElementLine("К3", "Лист", "С245", Decimal("0.0000001"), "t1", "t1r1", 1),
    ])
    session.commit()
    assert state(client, path)["metal"]["elements"][0]["total_kg"] == "0.0000001"
