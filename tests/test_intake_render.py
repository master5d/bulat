from io import BytesIO

import pytest
from PIL import Image


def _pdf(name="scan-spec.pdf") -> bytes:
    from test_inquiry_intake import project_pdf

    return project_pdf(name)


def _open(png: bytes) -> Image.Image:
    image = Image.open(BytesIO(png))
    image.load()
    return image


def test_scan_page_renders_to_a_bounded_grayscale_png(monkeypatch):
    from bulat.intake.render import render_page_guarded

    monkeypatch.delenv("BULAT_VISION_MAX_SIDE", raising=False)
    png = render_page_guarded(_pdf(), 2, seconds=20)
    assert png.startswith(b"\x89PNG")
    image = _open(png)
    assert image.mode == "L"
    assert 0 < max(image.size) <= 2000


def test_side_limit_comes_from_environment_at_call_time(monkeypatch):
    from bulat.intake.render import render_page_guarded

    monkeypatch.setenv("BULAT_VISION_MAX_SIDE", "500")
    assert max(_open(render_page_guarded(_pdf(), 2, seconds=20)).size) <= 500


@pytest.mark.parametrize("value", ["100", "4001", "499"])
def test_side_limit_outside_the_range_is_rejected(monkeypatch, value):
    from bulat.intake.render import render_page_guarded

    monkeypatch.setenv("BULAT_VISION_MAX_SIDE", value)
    with pytest.raises(ValueError):
        render_page_guarded(_pdf(), 2, seconds=20)


@pytest.mark.parametrize("page", [9, 0, -1])
def test_missing_page_is_damaged(page):
    from bulat.errors import ProjectFileInvalid
    from bulat.intake.render import render_page_guarded

    with pytest.raises(ProjectFileInvalid) as failure:
        render_page_guarded(_pdf(), page, seconds=20)
    assert failure.value.detail == {"reason": "damaged"}


def test_not_a_pdf_is_damaged():
    from bulat.errors import ProjectFileInvalid
    from bulat.intake.render import render_page_guarded

    with pytest.raises(ProjectFileInvalid) as failure:
        render_page_guarded(b"not a pdf", 1, seconds=20)
    assert failure.value.detail == {"reason": "damaged"}


def test_encrypted_pdf_is_damaged():
    from bulat.errors import ProjectFileInvalid
    from bulat.intake.render import render_page_guarded

    with pytest.raises(ProjectFileInvalid) as failure:
        render_page_guarded(_pdf("encrypted.pdf"), 1, seconds=20)
    assert failure.value.detail == {"reason": "damaged"}


def test_expired_deadline_is_a_timeout_before_the_child_starts():
    from bulat.errors import ProjectFileInvalid
    from bulat.intake.render import render_page_guarded

    with pytest.raises(ProjectFileInvalid) as failure:
        render_page_guarded(_pdf(), 2, seconds=0.001)
    assert failure.value.detail == {"reason": "timeout"}


@pytest.mark.parametrize("seconds", [0, -1, float("inf"), float("nan")])
def test_nonpositive_or_infinite_seconds_are_rejected(seconds):
    from bulat.intake.render import render_page_guarded

    with pytest.raises(ValueError):
        render_page_guarded(_pdf(), 2, seconds=seconds)


def test_image_over_the_byte_limit_is_too_large(monkeypatch):
    from bulat.errors import ProjectFileInvalid
    from bulat.intake import render

    monkeypatch.setattr(render, "MAX_IMAGE_BYTES", 100)
    with pytest.raises(ProjectFileInvalid) as failure:
        render.render_page_guarded(_pdf(), 2, seconds=20)
    assert failure.value.detail == {"reason": "too_large"}


def test_defaults_match_the_contract():
    from bulat.intake import render

    assert render.DEFAULT_MAX_SIDE == 2000
    assert render.MAX_IMAGE_BYTES == 6 * 1024 * 1024
    assert render.DEFAULT_RENDER_SECONDS == 8.0
