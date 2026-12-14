"""Тесты групповой правки пустых полей разбора (fill_empty)."""

import pytest

from test_inquiry_intake import inquiry, set_mark_counts, upload_project


def _state(client, inquiry_path):
    response = client.get(f"{inquiry_path}/intake")
    assert response.status_code == 200, response.text
    return response.json()


def _upload(client, inquiry_path, name="two-marks.pdf"):
    response = upload_project(client, inquiry_path, name, replace=False, revision=None)
    assert response.status_code == 201, response.text
    return _state(client, inquiry_path)


def _edit(client, inquiry_path, revision, *ops):
    return client.post(f"{inquiry_path}/intake/edits", json={"revision": revision, "ops": ops})


def _ok(response):
    assert response.status_code == 200, response.text
    return response.json()


def _invalid(response, index, field, reason):
    assert (response.status_code, response.json()) == (
        422,
        {"error": "inquiry_invalid", "detail": {"op": index, "field": field, "reason": reason}},
    )


def test_fill_empty_sets_only_empty(client, inquiry):
    before = _upload(client, inquiry)
    cleared = _ok(
        _edit(
            client,
            inquiry,
            before["revision"],
            {"op": "set_fields", "row": "t1r2", "fields": {"steel": ""}},
        )
    )
    first_steel = cleared["tables"][0]["rows"][0]["fields"]["steel"]
    assert first_steel
    assert cleared["tables"][0]["rows"][1]["fields"]["steel"] == ""
    assert any(
        flag["code"] == "steel_missing" and flag["row"] == "t1r2" and flag["blocking"]
        for flag in cleared["flags"]
    )

    filled = _ok(
        _edit(
            client,
            inquiry,
            cleared["revision"],
            {"op": "fill_empty", "table": "t1", "field": "steel", "value": "С345"},
        )
    )
    assert filled["revision"] == cleared["revision"] + 1
    row1, row2 = filled["tables"][0]["rows"]
    assert row1["fields"]["steel"] == first_steel
    assert row1["edited"] is False
    assert row2["fields"]["steel"] == "С345"
    assert row2["edited"] is True
    assert not any(flag["code"] == "steel_missing" and flag["row"] == "t1r2" for flag in filled["flags"])


def test_fill_empty_skips_excluded(client, inquiry):
    before = _upload(client, inquiry)
    prepared = _ok(
        _edit(
            client,
            inquiry,
            before["revision"],
            {"op": "set_fields", "row": "t1r1", "fields": {"steel": ""}},
            {"op": "set_fields", "row": "t1r2", "fields": {"steel": ""}},
            {"op": "exclude", "row": "t1r1", "excluded": True},
        )
    )
    filled = _ok(
        _edit(
            client,
            inquiry,
            prepared["revision"],
            {"op": "fill_empty", "table": "t1", "field": "steel", "value": "С255"},
        )
    )
    row1, row2 = filled["tables"][0]["rows"]
    assert row1["excluded"] is True
    assert row1["fields"]["steel"] == ""
    assert row2["excluded"] is False
    assert row2["fields"]["steel"] == "С255"
    assert row2["edited"] is True


@pytest.mark.parametrize(
    ("field", "value", "reason"),
    [
        ("steel", "", "steel_missing"),
        ("steel", "   ", "steel_missing"),
        ("steel", "С" * 65, "steel_too_long"),
        ("standard", "", "standard_missing"),
        ("standard", "   ", "standard_missing"),
        ("standard", "Г" * 129, "standard_too_long"),
        ("profile", "", "profile_missing"),
        ("profile", "П" * 129, "profile_too_long"),
    ],
)
def test_fill_empty_value_validated(client, inquiry, field, value, reason):
    before = _upload(client, inquiry)
    response = _edit(
        client,
        inquiry,
        before["revision"],
        {"op": "fill_empty", "table": "t1", "field": field, "value": value},
    )
    _invalid(response, 1, "value", reason)
    assert _state(client, inquiry) == before


def test_fill_empty_unknown_table(client, inquiry):
    before = _upload(client, inquiry)
    response = _edit(
        client,
        inquiry,
        before["revision"],
        {"op": "fill_empty", "table": "t99", "field": "steel", "value": "С255"},
    )
    _invalid(response, 1, "table", "unknown_table")
    assert _state(client, inquiry) == before


def test_fill_empty_standard_and_profile_unlock_accept(client, inquiry):
    before = _upload(client, inquiry)
    marked = set_mark_counts(client, inquiry, before, 2, 3)
    cleared = _ok(
        _edit(
            client,
            inquiry,
            marked["revision"],
            {"op": "set_fields", "row": "t1r1", "fields": {"profile": "", "standard": ""}},
        )
    )
    assert cleared["can_accept"] is False
    filled = _ok(
        _edit(
            client,
            inquiry,
            cleared["revision"],
            {"op": "fill_empty", "table": "t1", "field": "profile", "value": "Уголок 75x75x6"},
            {"op": "fill_empty", "table": "t1", "field": "standard", "value": "ГОСТ 8509-93"},
        )
    )
    assert filled["tables"][0]["rows"][0]["fields"]["profile"] == "Уголок 75x75x6"
    assert filled["tables"][0]["rows"][0]["fields"]["standard"] == "ГОСТ 8509-93"
    assert filled["can_accept"] is True
