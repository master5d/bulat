from copy import deepcopy

import pytest

from bulat.intake.flags import Flag, intake_flags
from bulat.intake.headers import FIELDS
from bulat.intake.model_work import (
    VISION_HEADER,
    ModelWorkRejected,
    apply_model_columns,
    apply_vision,
    pending_columns,
    pending_pages,
)
from bulat.intake.pdf_tables import PdfRead, RawTable
from bulat.intake.recognize import build_intake

UNKNOWN_HEADER = ("Номер", "Сортамент", "Документ", "Материал", "Размер", "Штук", "Вес 1", "Вес всего")
TUBE = ("1", "Труба 140x140x5", "ГОСТ 30245-2003", "С355", "12300", "1", "254,49", "254,49")
ANGLE_F1 = ("2", "Уголок 75x6", "ГОСТ 8509-93", "С255", "1 450", "4", "9,99", "39,96")
PLATE = ("3", "-10x200", "ГОСТ 19903-2015", "С255", "300", "6", "4,71", "28,26")
CHANNEL = ("4", "Швеллер 16П", "ГОСТ 8240-97", "С255", "2400", "2", "34,08", "68,16")
IDENTITY = dict(zip(FIELDS, range(len(FIELDS))))
TITLE = "Спецификация стали. Марка Ф1"


def _unknown(*, unread=(), extra_rows=()):
    raw = RawTable(1, TITLE, (UNKNOWN_HEADER, TUBE, ANGLE_F1, *extra_rows))
    data = build_intake(PdfRead(max(2, *unread) if unread else 1, tuple(unread), (raw,)))
    data["tables"][0]["mark_count"] = 1
    return data


def _vision_row(source):
    return dict(zip(FIELDS, source))


def _vision_table(rows, *, mark="Ф3", units_ok=True):
    return {"mark": mark, "units_ok": units_ok, "rows": rows}


def _scan():
    data = _unknown(unread=(2,))
    assert data["unread_pages"] == [2]
    return data


def test_pending_columns_truncates_rows_and_cells():
    rows = tuple(("%d" % n, "А" * 200, "x", "y", "5", "1", "1", "1") for n in range(1, 8))
    raw = RawTable(1, TITLE, (UNKNOWN_HEADER, *rows))
    data = build_intake(PdfRead(1, (), (raw,)))
    (item,) = pending_columns(data)
    assert item["table"] == "t1"
    assert item["header"] == list(UNKNOWN_HEADER)
    assert len(item["rows"]) == 5
    assert all(len(cell) <= 80 for row in item["rows"] for cell in row)
    assert len(item["rows"][0][1]) == 80


def test_model_elements_mapping_applied():
    data = _unknown()
    before = deepcopy(data)
    with pytest.raises(ModelWorkRejected, match="^bad_mapping$"):
        apply_model_columns(data, "t1", "mapped", {"mark": 0}, kind="elements")
    with pytest.raises(ModelWorkRejected, match="^bad_mapping$"):
        apply_model_columns(data, "t1", "mapped", IDENTITY, kind="parts")
    assert data == before

    apply_model_columns(data, "t1", "mapped", {"mark": 0, "total": 5}, kind="elements")
    (table,) = data["tables"]
    assert (table["kind"], table["mapped_by"]) == ("elements", "model")
    assert table["rows"][0]["fields"] == {
        "mark": "1", "profile": "", "steel": "", "quantity": "", "weight": "", "total": "1",
    }
    assert pending_columns(data) == []


def test_pending_columns_skips_closed_tables():
    data = _unknown()
    assert [item["table"] for item in pending_columns(data)] == ["t1"]
    data["tables"][0]["excluded"] = True
    assert pending_columns(data) == []
    data["tables"][0]["excluded"] = False
    data["tables"][0]["model"] = "failed"
    assert pending_columns(data) == []
    del data["tables"][0]["model"]
    data["tables"][0]["header"] = ["x"] * 31
    assert pending_columns(data) == []
    data["tables"][0]["header"] = list(UNKNOWN_HEADER)
    apply_model_columns(data, "t1", "mapped", IDENTITY)
    assert pending_columns(data) == []


def test_pending_columns_skips_human_mapped_and_reads_plan17_shape():
    data = _unknown()
    assert "model" not in data["tables"][0] and "vision" not in data
    assert len(pending_columns(data)) == 1
    data["tables"][0]["mapped_by"] = "human"
    data["tables"][0]["kind"] = "spec"
    assert pending_columns(data) == []


def test_pending_columns_skips_table_without_rows():
    data = _unknown()
    data["tables"][0]["rows"] = []
    assert pending_columns(data) == []


def test_apply_model_columns_mapped():
    data = _unknown()
    assert [flag.code for flag in intake_flags(data)] == ["table_unknown"]
    apply_model_columns(data, "t1", "mapped", IDENTITY)
    table = data["tables"][0]
    assert table["kind"] == "spec"
    assert table["mapped_by"] == "model"
    assert table["rows"][0]["fields"] == {
        "position": "1", "profile": "Труба 140x140x5", "standard": "ГОСТ 30245-2003", "steel": "С355",
        "length": "12300", "quantity": "1", "weight": "254.49", "total": "254.49",
    }
    assert table["rows"][1]["fields"]["length"] == "1450"
    assert intake_flags(data) == [Flag("model_mapped", False, "t1", None, 1)]
    assert pending_columns(data) == []


@pytest.mark.parametrize("mapping", [
    {f: i for i, f in enumerate(FIELDS) if f != "quantity"},
    {**IDENTITY, "total": 0},
    {**IDENTITY, "total": 99},
    {**IDENTITY, "price": 5},
])
def test_apply_model_columns_bad_mapping_leaves_data(mapping):
    data = _unknown()
    before = deepcopy(data)
    with pytest.raises(ModelWorkRejected) as error:
        apply_model_columns(data, "t1", "mapped", mapping)
    assert error.value.reason == "bad_mapping" and str(error.value) == "bad_mapping"
    assert data == before


def test_apply_model_columns_not_pending():
    data = _unknown()
    apply_model_columns(data, "t1", "mapped", IDENTITY)
    before = deepcopy(data)
    with pytest.raises(ModelWorkRejected) as error:
        apply_model_columns(data, "t1", "mapped", IDENTITY)
    assert error.value.reason == "not_pending"
    with pytest.raises(ModelWorkRejected) as error:
        apply_model_columns(data, "t9", "failed", None)
    assert error.value.reason == "not_pending"
    assert data == before


def test_apply_model_columns_verdicts_and_unknown_outcome():
    for outcome in ("not_spec", "failed"):
        data = _unknown()
        apply_model_columns(data, "t1", outcome, None)
        assert data["tables"][0]["model"] == outcome
        assert data["tables"][0]["kind"] == "unknown"
        assert pending_columns(data) == []
    with pytest.raises(ValueError):
        apply_model_columns(_unknown(), "t1", "bogus", None)


def test_pending_pages():
    data = _scan()
    assert pending_pages(data) == [2]
    data["unread_pages"] = [5, 2, 3]
    data["vision"] = {"3": "failed"}
    assert pending_pages(data) == [2, 5]


def test_apply_vision_rows_two_tables():
    data = _scan()
    apply_vision(data, 2, "rows", [
        _vision_table([_vision_row(PLATE)], mark="Ф3"),
        _vision_table([_vision_row(CHANNEL)], mark="Ф4"),
    ])
    first, second = data["tables"][1:]
    assert (first["id"], second["id"]) == ("t2", "t3")
    for table in (first, second):
        assert table["page"] == 2 and table["mapped_by"] == "vision" and table["kind"] == "spec"
        assert table["header"] == list(VISION_HEADER) and table["mapping"] == IDENTITY
        assert table["title"] == "" and table["declared_total"] is None and table["excluded"] is False
        assert table["mark_count"] is None
        for row in table["rows"]:
            assert row["origin"] == "vision" and row["confirmed"] is False
            assert row["page"] == 2 and row["edited"] is False and row["excluded"] is False
    assert (first["mark"], second["mark"]) == ("Ф3", "Ф4")
    assert first["rows"][0]["id"] == "t2r1"
    assert first["rows"][0]["fields"]["length"] == "300"
    assert data["vision"] == {"2": "read"}
    flags = intake_flags(data)
    assert [f for f in flags if f.code == "vision_row"] == [
        Flag("vision_row", True, "t2", "t2r1", 2), Flag("vision_row", True, "t3", "t3r1", 2),
    ]
    assert not [f for f in flags if f.code == "page_unread"]
    assert pending_pages(data) == []


def test_apply_vision_missing_is_not_zero():
    data = _scan()
    row = _vision_row(PLATE)
    del row["weight"], row["total"]
    no_length = _vision_row(CHANNEL)
    del no_length["length"]
    apply_vision(data, 2, "rows", [_vision_table([row, no_length])])
    table = data["tables"][1]
    table["mark_count"] = 1
    assert table["rows"][0]["fields"]["weight"] == "" and table["rows"][0]["fields"]["total"] == ""
    assert table["rows"][1]["fields"]["length"] == ""
    codes = {(f.code, f.row) for f in intake_flags(data)}
    assert ("weight_missing", "t2r1") in codes
    assert ("bad_length", "t2r2") in codes
    assert "0" not in [c for r in table["rows"] for c in r["cells"]]
    assert "0" not in [v for r in table["rows"] for v in r["fields"].values()]


def test_apply_vision_normalizes_numbers():
    data = _scan()
    row = _vision_row(PLATE)
    row.update(length="1 450", weight="254,49")
    apply_vision(data, 2, "rows", [_vision_table([row])])
    fields = data["tables"][1]["rows"][0]["fields"]
    assert fields["length"] == "1450" and fields["weight"] == "254.49"


def test_apply_vision_mark_rules():
    data = _scan()
    apply_vision(data, 2, "rows", [_vision_table([_vision_row(PLATE)], mark="Ф3")])
    assert data["tables"][1]["mark"] == "Ф3"
    data = _scan()
    apply_vision(data, 2, "rows", [_vision_table([_vision_row(PLATE)], mark="Ф" * 256)])
    assert data["tables"][1]["mark"] is None
    assert "mark_missing" in {f.code for f in intake_flags(data)}
    data = _scan()
    apply_vision(data, 2, "rows", [_vision_table([_vision_row(PLATE)], mark=None)])
    assert data["tables"][1]["mark"] is None


def test_apply_vision_units_not_ok_marks_table():
    data = _scan()
    apply_vision(data, 2, "rows", [_vision_table([_vision_row(PLATE)], units_ok=False)])
    table = data["tables"][1]
    table["mark_count"] = 1
    assert table["unit_suspect"] is True
    assert Flag("unit_suspect", True, "t2", None, 2) in intake_flags(data)


@pytest.mark.parametrize("tables", [
    [_vision_table([_vision_row(PLATE)]) for _ in range(11)],
    [_vision_table([_vision_row(PLATE)] * 201)],
    [],
    [_vision_table([])],
    [_vision_table([{**_vision_row(PLATE), "price": "5"}])],
    [_vision_table([{**_vision_row(PLATE), "length": 300}])],
    [_vision_table([{**_vision_row(PLATE), "profile": "А" * 256}])],
    [{"mark": "Ф3", "units_ok": True}],
])
def test_apply_vision_bad_rows_leaves_data(tables):
    data = _scan()
    before = deepcopy(data)
    with pytest.raises(ModelWorkRejected) as error:
        apply_vision(data, 2, "rows", tables)
    assert error.value.reason == "bad_rows"
    assert data == before


def test_apply_vision_cell_limit_is_255():
    data = _scan()
    apply_vision(data, 2, "rows", [_vision_table([{**_vision_row(PLATE), "profile": "А" * 255}])])
    assert len(data["tables"][1]["rows"][0]["cells"][1]) == 255


@pytest.mark.parametrize("outcome", ["empty", "failed"])
def test_apply_vision_verdict_only(outcome):
    data = _scan()
    apply_vision(data, 2, outcome, [])
    assert data["vision"] == {"2": outcome}
    assert len(data["tables"]) == 1
    assert Flag("page_unread", False, None, None, 2) in intake_flags(data)
    assert pending_pages(data) == []


def test_apply_vision_not_pending():
    data = _scan()
    apply_vision(data, 2, "failed", [])
    before = deepcopy(data)
    with pytest.raises(ModelWorkRejected) as error:
        apply_vision(data, 2, "rows", [_vision_table([_vision_row(PLATE)])])
    assert error.value.reason == "not_pending"
    with pytest.raises(ModelWorkRejected) as error:
        apply_vision(data, 1, "empty", [])
    assert error.value.reason == "not_pending"
    assert data == before


def test_apply_vision_unknown_outcome():
    with pytest.raises(ValueError):
        apply_vision(_scan(), 2, "bogus", [])
