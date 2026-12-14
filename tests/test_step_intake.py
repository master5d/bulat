"""Тесты разбора STEP, защищённого запуска и загрузки STEP через API."""

from __future__ import annotations

from decimal import ROUND_HALF_UP, Decimal

import pytest

from bulat.intake.consolidate import consolidate
from bulat.intake.flags import Flag, intake_flags
from bulat.intake.guarded import read_step_guarded
from bulat.intake.step_build import build_step_intake
from bulat.intake.step_read import StepBody, StepRead, read_step
from conftest_step import (  # noqa: F401
    step_fixtures_dir,
    step_huge_model,
    step_named_assembly,
    step_plate,
    step_plate_with_holes,
    step_unknown_units,
)
from factories import make_shop
from test_inquiries import create, state
from test_inquiry_intake import project_pdf


def _upload_file(client, path: str, name: str, content: bytes, content_type: str = "application/octet-stream"):
    return client.post(
        f"{path}/project-files",
        files={"file": (name, content, content_type)},
    )


@pytest.fixture
def inquiry(client, session):
    make_shop(session)
    return create(client)


def test_build_groups_identical_bodies():
    angle_vol = 864_000.0
    plate_vol = 240_000.0
    read = StepRead(
        bodies=[
            StepBody(name="Уголок 75x75x6 С255 ГОСТ 8509-93", material=None, volume_mm3=angle_vol, size_mm=(1000.0, 75.0, 75.0)),
            StepBody(name="Уголок 75x75x6 С255 ГОСТ 8509-93", material=None, volume_mm3=angle_vol + 0.02, size_mm=(1000.01, 75.0, 75.0)),
            StepBody(name="Уголок 75x75x6 С255 ГОСТ 8509-93", material=None, volume_mm3=angle_vol - 0.02, size_mm=(999.99, 75.0, 75.0)),
            StepBody(name="Опора 1", material="Бетон М300", volume_mm3=plate_vol, size_mm=(200.0, 120.0, 100.0)),
        ],
        skipped_no_volume=2,
        unit="mm",
    )

    data = build_step_intake(read)

    assert data["pages"] == 1
    assert data["unread_pages"] == []
    assert data["result"] is None
    assert data["source"] == "step"
    assert data["skipped_no_volume"] == 2
    assert len(data["tables"]) == 1

    table = data["tables"][0]
    assert table["id"] == "t1"
    assert table["page"] == 1
    assert table["title"] == "STEP"
    assert table["kind"] == "spec"
    assert len(table["header"]) == 8
    assert table["mapping"] == {
        "position": 0,
        "profile": 1,
        "standard": 2,
        "steel": 3,
        "length": 4,
        "quantity": 5,
        "weight": 6,
        "total": 7,
    }
    assert table["mapped_by"] == "step"
    assert table["mark"] is None
    assert table["mark_count"] is None
    assert table["no_mark"] is True
    assert table["excluded"] is False
    assert table["declared_total"] is None

    rows = table["rows"]
    assert len(rows) == 2

    w1 = (Decimal(str(angle_vol)) * Decimal("7850") / Decimal("1000000000")).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    t1 = (w1 * 3).quantize(Decimal("0.001"), rounding=ROUND_HALF_UP)
    assert rows[0]["id"] == "t1r1"
    assert rows[0]["page"] == 1
    assert rows[0]["origin"] == "step"
    assert rows[0]["edited"] is False
    assert rows[0]["confirmed"] is False
    assert rows[0]["excluded"] is False
    assert rows[0]["note"] == "Уголок 75x75x6 С255 ГОСТ 8509-93"
    assert rows[0]["material"] is None
    assert rows[0]["fields"] == {
        "position": "1",
        "profile": "Уголок 75x75x6",
        "standard": "ГОСТ 8509-93",
        "steel": "С255",
        "length": "1000",
        "quantity": "3",
        "weight": format(w1, "f"),
        "total": format(t1, "f"),
    }

    w2 = (Decimal(str(plate_vol)) * Decimal("7850") / Decimal("1000000000")).quantize(
        Decimal("0.001"), rounding=ROUND_HALF_UP
    )
    assert rows[1]["id"] == "t1r2"
    assert rows[1]["origin"] == "step"
    assert rows[1]["note"] == "Опора 1"
    assert rows[1]["material"] == "Бетон М300"
    assert rows[1]["material_hint"] == "not_steel"
    assert rows[1]["fields"]["position"] == "2"
    assert rows[1]["fields"]["quantity"] == "1"
    assert rows[1]["fields"]["weight"] == format(w2, "f")
    assert rows[1]["fields"]["total"] == format(w2, "f")


def test_sheet_profile():
    read = StepRead(
        bodies=[
            StepBody(name="Пластина", material=None, volume_mm3=300.0 * 300.0 * 12.0, size_mm=(300.0, 300.0, 12.0)),
            StepBody(name="Косынка", material=None, volume_mm3=450.0 * 200.0 * 10.0, size_mm=(450.0, 200.0, 10.0)),
            StepBody(name="Брусок", material=None, volume_mm3=500.0 * 100.0 * 80.0, size_mm=(500.0, 100.0, 80.0)),
        ],
        skipped_no_volume=0,
        unit="mm",
    )

    data = build_step_intake(read)
    rows = data["tables"][0]["rows"]

    assert rows[0]["fields"]["profile"] == "-12x300"
    assert rows[0]["fields"]["length"] == "300"

    assert rows[1]["fields"]["profile"] == "-10x200"
    assert rows[1]["fields"]["length"] == "450"

    assert rows[2]["fields"]["profile"] == ""
    assert rows[2]["fields"]["length"] == "500"


def test_missing_fields_block():
    read = StepRead(
        bodies=[
            StepBody(name="Деталь_без_имени", material=None, volume_mm3=500_000.0, size_mm=(500.0, 100.0, 100.0)),
        ],
        skipped_no_volume=0,
        unit="mm",
    )

    data = build_step_intake(read)
    flags = intake_flags(data)
    blocking_codes = {flag.code for flag in flags if flag.blocking}

    assert "profile_missing" in blocking_codes
    assert "steel_missing" in blocking_codes
    assert Flag("step_mass_from_geometry", False, "t1", "t1r1", 1) in flags
    with pytest.raises(ValueError, match="intake_blocked"):
        consolidate(data)


def test_no_mark_path():
    read = StepRead(
        bodies=[
            StepBody(name="Деталь 1", material=None, volume_mm3=500_000.0, size_mm=(500.0, 100.0, 100.0)),
        ],
        skipped_no_volume=0,
        unit="mm",
    )

    data = build_step_intake(read)
    codes = {flag.code for flag in intake_flags(data)}
    assert "mark_missing" not in codes

    row = data["tables"][0]["rows"][0]
    row["fields"]["profile"] = "Труба 100x100x5"
    row["fields"]["steel"] = "С255"

    flags = intake_flags(data)
    assert [flag for flag in flags if flag.blocking] == []
    assert flags == [Flag("step_mass_from_geometry", False, "t1", "t1r1", 1)]

    parts, result = consolidate(data)
    assert len(parts) == 1
    assert parts[0].profile == "Труба 100x100x5"
    assert parts[0].steel == "С255"
    assert parts[0].length_mm == 500
    assert parts[0].quantity == 1
    assert parts[0].weight_kg == Decimal("3.925")
    assert parts[0].marks == ()
    assert result == [{"position": 1, "rows": ["t1r1"], "pages": [1]}]


def test_read_step_guarded_matches_direct(step_named_assembly):
    raw = step_named_assembly.path.read_bytes()
    direct = build_step_intake(read_step(raw, budget_s=15.0))
    guarded = read_step_guarded(raw, seconds=15.0)
    assert guarded == direct


def test_upload_step_creates_intake(client, inquiry, step_named_assembly):
    content = step_named_assembly.path.read_bytes()
    response = _upload_file(client, inquiry, "frame.step", content)
    assert response.status_code == 201, response.text
    ids = response.json()
    assert set(ids) == {"file_id", "intake_id"}

    intake = state(client, f"{inquiry}/intake")
    assert intake["id"] == ids["intake_id"]
    assert intake["status"] == "open"
    assert intake["file"]["name"] == "frame.step"
    assert intake["file"]["pages"] == 1
    assert intake["summary"]["pages"] == 1
    assert intake["summary"]["tables"] == 1
    assert intake["summary"]["rows"] == 2
    assert intake["tables"][0]["mapped_by"] == "step"
    assert intake["tables"][0]["no_mark"] is True
    assert all(row["origin"] == "step" for row in intake["tables"][0]["rows"])
    assert any(flag["code"] == "step_mass_from_geometry" and not flag["blocking"] for flag in intake["flags"])


def test_upload_rejects_garbage_named_step(client, inquiry):
    response = _upload_file(client, inquiry, "broken.step", b"not a real step file at all")
    assert (response.status_code, response.json()) == (
        422,
        {"error": "project_file_invalid", "detail": {"reason": "not_step"}},
    )


def test_step_size_limit_separate(client, inquiry, monkeypatch, step_plate):
    step_bytes = step_plate.path.read_bytes()
    pdf_bytes = project_pdf()
    small_pdf_limit = min(len(step_bytes), len(pdf_bytes)) - 1
    assert small_pdf_limit > 0

    monkeypatch.setenv("BULAT_PROJECT_MAX_BYTES", str(small_pdf_limit))
    monkeypatch.setenv("BULAT_STEP_MAX_BYTES", str(len(step_bytes) + 1024))

    pdf_resp = _upload_file(client, inquiry, "project.pdf", pdf_bytes, "application/pdf")
    assert (pdf_resp.status_code, pdf_resp.json()) == (
        413,
        {"error": "file_too_large", "detail": {"max_bytes": small_pdf_limit}},
    )

    step_resp = _upload_file(client, inquiry, "plate.stp", step_bytes)
    assert step_resp.status_code == 201, step_resp.text


def test_download_media_type(client, inquiry, step_plate):
    content = step_plate.path.read_bytes()
    uploaded = _upload_file(client, inquiry, "plate.step", content)
    assert uploaded.status_code == 201, uploaded.text
    file_id = uploaded.json()["file_id"]

    downloaded = client.get(f"{inquiry}/project-files/{file_id}")
    assert downloaded.status_code == 200
    assert downloaded.headers["content-type"] == "application/octet-stream"
    assert downloaded.content == content
