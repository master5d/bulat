from bulat.errors import BulatError


def test_bulat_error_contract():
    detail = {"field": "value"}

    default = BulatError()
    assert default.code == "bulat_error"
    assert default.http_status == 422
    assert default.detail is None

    overridden = BulatError(detail, code="custom_error")
    assert overridden.code == "custom_error"
    assert BulatError.code == "bulat_error"
    assert overridden.http_status == 422
    assert overridden.detail is detail
