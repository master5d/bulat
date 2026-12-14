"""План 46, задача 1: коэффициенты затрат — доли от 0 до 5 (0…500 %), иначе 422 у поля.

Пилот 2026-12-06: в поле доли ввели 30 и 15 (проценты) — сервер сохранил 3000 % и 1500 %.
"""

import pytest

URL = "/api/v1/coefficients"


def _post(client, payroll_charges: str, overhead: str):
    return client.post(URL, json={"valid_from": "2026-01-01", "payroll_charges": payroll_charges, "overhead": overhead})


@pytest.mark.parametrize("value", ["0", "5", "5.0", "0.30"])
def test_share_inside_range_is_accepted(client, value):
    response = _post(client, value, value)
    assert response.status_code == 201, response.json()


@pytest.mark.parametrize("field", ["payroll_charges", "overhead"])
@pytest.mark.parametrize("value", ["5.01", "-0.01", "30"])
def test_share_outside_range_is_rejected_at_the_field(client, field, value):
    body = {"payroll_charges": "0.30", "overhead": "0.15", field: value}
    response = _post(client, **body)
    assert response.status_code == 422
    payload = response.json()
    assert payload["error"] == "invalid_request"
    assert [error["loc"] for error in payload["detail"]] == [["body", field]]
    assert payload["detail"][0]["type"] in {"greater_than_equal", "less_than_equal"}
    # Отказ ничего не записал.
    assert client.get(URL).json() == []


def test_pilot_percent_input_is_rejected(client):
    # Та самая ошибка пилота: проценты вместо долей.
    response = _post(client, "30", "15")
    assert response.status_code == 422
    assert sorted(error["loc"][1] for error in response.json()["detail"]) == ["overhead", "payroll_charges"]


@pytest.mark.parametrize("field", ["payroll_charges", "overhead"])
@pytest.mark.parametrize("value", ["NaN", "Infinity", "-Infinity"])
def test_non_number_share_is_rejected_at_the_field(client, field, value):
    body = {"payroll_charges": "0.30", "overhead": "0.15", field: value}
    response = _post(client, **body)
    assert response.status_code == 422
    payload = response.json()
    assert payload["error"] == "invalid_request"
    assert [error["loc"] for error in payload["detail"]] == [["body", field]]
    # Отказ ничего не записал.
    assert client.get(URL).json() == []
