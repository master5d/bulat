from decimal import Decimal

import pytest

from factories import make_shop
from test_inquiries import TONNAGE, create, state, update
from test_inquiry_metal import expect, put_metal


SETTINGS = "/api/v1/settings"
TARIFFS = f"{SETTINGS}/tariffs"


def _post(client, path, **body):
    response = client.post(path, json=body)
    assert response.status_code == 201, response.text
    return response.json()


def _tariff(client, class_name, price, valid_from="2026-03-01"):
    return _post(client, TARIFFS, product_type=TONNAGE["product_type"], class_name=class_name,
                 valid_from=valid_from, price_per_t=price)


def _operation(client, name, mode, hour_price, default_minutes):
    operation = _post(client, f"{SETTINGS}/operations", name=name, mode=mode)
    _post(client, f"{SETTINGS}/operations/{operation['id']}/rates", valid_from="2026-03-01",
          hour_price=hour_price, default_minutes=default_minutes)
    return operation["id"]


def _update_quote(client, path, positions, **fields):
    response = update(client, path, positions=positions, **fields)
    assert response.status_code == 200, response.text
    return state(client, path)


def _bounds(quote):
    return quote["total_min"], quote["total_max"]


def test_equivalent_inquiry_edits_keep_quote_and_fingerprint(client, session):
    make_shop(session)
    _tariff(client, "Класс А", "100.00")
    path = create(client)
    first = _update_quote(client, path, [TONNAGE])
    equivalent = _update_quote(
        client, path, [{**TONNAGE, "class_name": "Класс А ", "mass_t": "2.5"}],
        load_factor="1.037500", urgency_factor="1.000000",
    )
    assert equivalent["quote"] == first["quote"]
    assert equivalent["fingerprint"] == first["fingerprint"]
    assert equivalent["positions"][0]["mass_t"] == "2.5"
    assert equivalent["inquiry"]["revision"] == first["inquiry"]["revision"] + 1
    assert equivalent["position_facts"] == first["position_facts"]
    assert first["position_facts"][0]["mass_t"] == "2.500"


@pytest.mark.parametrize("field, value", [
    ("number", "DEMO-2"), ("inquiry_date", "2026-03-16"), ("client_name", "Другой демо-клиент"),
    ("title", "Другая демо-опора"), ("note", "Уточнить габариты"),
])
def test_each_review_header_field_affects_fingerprint(client, session, field, value):
    make_shop(session)
    _tariff(client, "Класс А", "100.00")
    path = create(client)
    first = _update_quote(client, path, [TONNAGE])
    updated = _update_quote(client, path, [TONNAGE], **{field: value})
    assert updated["quote"] == first["quote"]
    assert updated["fingerprint"] != first["fingerprint"]


def test_demo_inquiry_from_empty_catalogs_to_live_repricing(client, session):
    make_shop(session)
    for catalog in (TARIFFS, f"{SETTINGS}/operations"):
        response = client.get(catalog)
        assert response.status_code == 200 and response.json() == []

    path = create(client)
    single = {**TONNAGE, "mass_t": "1.000"}
    quote = _update_quote(client, path, [single])["quote"]
    assert quote["complete"] is False
    missing, = quote["positions"][0]["lines"]
    assert missing["missing"] == "no_tariff"
    assert quote["metal"][0]["missing"] == "no_manual_metal"
    assert _bounds(quote) == ("0.00", "0.00")

    expect(put_metal(client, path, mode="shop", variant="no_splice", manual_amount="0"))
    original = _tariff(client, "Класс А", "100.00")
    _tariff(client, "Класс Б", "140.00")
    _tariff(client, "Класс В", "200.00")
    quote = state(client, path)["quote"]
    assert quote["complete"] is True
    assert _bounds(quote["positions"][0]) == _bounds(quote) == ("103.75", "103.75")

    ranged = {**single, "alt_class_name": "Класс Б"}
    second = {**single, "title": "Удлинённая опора", "mass_t": "2.000", "alt_class_name": "Класс В"}
    quote = _update_quote(client, path, [ranged, second])["quote"]
    assert [_bounds(position) for position in quote["positions"]] == [
        ("103.75", "145.25"), ("207.50", "415.00"),
    ]
    assert _bounds(quote) == ("311.25", "560.25")

    load = _operation(client, "Раскрой макета", "per_load", "120.00", "4.00")
    piece = _operation(client, "Гибка макета", "per_piece", "180.00", "0.01")
    operations = {
        "method": "operations", "title": "Партия пластин", "quantity": 5, "fixture_amount": "17.25",
        "lines": [
            {"operation_id": load, "loads": 3, "program_minutes": "11.00", "program_origin": "program",
             "setup_minutes": "5.00", "setup_origin": "expert"},
            {"operation_id": piece, "program_minutes": "2.50", "program_origin": "expert",
             "setup_minutes": "2.00", "setup_origin": "program"},
        ],
    }
    current = _update_quote(client, path, [ranged, second, operations],
                            other_lines=[{"kind": "logistics", "note": "Коробка для макета", "amount": "2.34"}])
    quote = current["quote"]
    assert quote["complete"] is True
    batch = quote["positions"][2]
    # Загрузки: 11 минут программы + 3 × 4 минуты + 5 минут наладки по 2 за минуту.
    # Штуки: 5 × (2.5 + 0.01) минуты и ещё 2 минуты наладки по 3 за минуту.
    assert [(line["label"], line["origin"], line["base_min"], line["amount_min"]) for line in batch["lines"]] == [
        ("program", "program", "22.00", "22.83"),
        ("loads", "reference", "24.00", "24.90"),
        ("setup", "expert", "10.00", "10.38"),
        ("program", "expert", "37.50", "38.91"),
        ("per_piece_default", "reference", "0.15", "0.16"),
        ("setup", "program", "6.00", "6.23"),
        ("fixture", "expert", "17.25", "17.25"),
    ]
    assert all(line["amount_min"] == line["amount_max"] for line in batch["lines"])
    assert _bounds(batch) == ("120.66", "120.66")
    assert _bounds(quote) == ("434.25", "683.25")

    lines = [line for position in quote["positions"] for line in position["lines"]] + quote["metal"] + quote["other"]
    assert [line["origin"] for line in (lines[0], lines[1], lines[-1])] == ["manual", "manual", "manual"]
    for bound in ("min", "max"):
        provenance = quote[f"provenance_{bound}"]
        assert set(provenance) == {"reference", "program", "expert", "manual"}
        for origin, amount in provenance.items():
            assert Decimal(amount) == sum(Decimal(line[f"amount_{bound}"]) for line in lines if line["origin"] == origin)
        assert sum(map(Decimal, provenance.values())) == Decimal(quote[f"total_{bound}"])

    _tariff(client, "Класс А", "900.00", valid_from="2026-03-16")
    assert state(client, path)["fingerprint"] == current["fingerprint"]
    replacement = _tariff(client, "Класс А", "120.00", valid_from="2026-03-15")
    repriced = state(client, path)
    assert repriced["inquiry"]["status"] == "draft"
    assert repriced["fingerprint"] != current["fingerprint"]
    assert _bounds(repriced["quote"]) == ("496.50", "683.25")

    history = client.get(TARIFFS)
    assert history.status_code == 200, history.text
    assert original in history.json()
    assert replacement in history.json()
