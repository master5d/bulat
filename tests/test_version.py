"""Версия сборки (план 42, задача 3): файл VERSION пакета поставки, env, иначе unknown."""

import pytest

from bulat import version


@pytest.fixture
def fresh(monkeypatch, tmp_path):
    """Чистый кэш, без env и без настоящих файлов VERSION: каждый тест задаёт свои."""
    monkeypatch.delenv("BULAT_VERSION", raising=False)
    monkeypatch.setattr(version, "VERSION_FILES", (tmp_path / "app" / "VERSION", tmp_path / "VERSION"))
    version.build_version.cache_clear()
    yield tmp_path
    version.build_version.cache_clear()


def test_build_version_from_file(fresh):
    (fresh / "VERSION").write_text("a1b2c3d\n", encoding="utf-8")
    assert version.build_version() == "a1b2c3d"


def test_build_version_first_file_wins(fresh):
    (fresh / "app").mkdir()
    (fresh / "app" / "VERSION").write_text("1111111", encoding="utf-8")
    (fresh / "VERSION").write_text("2222222", encoding="utf-8")
    assert version.build_version() == "1111111"


def test_build_version_env_wins_over_file(fresh, monkeypatch):
    (fresh / "VERSION").write_text("a1b2c3d", encoding="utf-8")
    monkeypatch.setenv("BULAT_VERSION", " e4f5a6b ")
    assert version.build_version() == "e4f5a6b"


def test_build_version_unknown(fresh):
    assert version.build_version() == "unknown"


@pytest.mark.parametrize("content", [b"", b"  \n\t\n", b"\xff\xfe\x00bad"])
def test_build_version_empty_or_broken_file_is_unknown(fresh, content):
    (fresh / "VERSION").write_bytes(content)
    assert version.build_version() == "unknown"


def test_build_version_directory_instead_of_file_is_unknown(fresh):
    (fresh / "VERSION").mkdir()
    assert version.build_version() == "unknown"


def test_build_version_takes_first_line_and_caps_length(fresh):
    (fresh / "VERSION").write_text("x" * 100 + "\nsecond line\n", encoding="utf-8")
    assert version.build_version() == "x" * 64


def test_build_version_is_cached(fresh):
    (fresh / "VERSION").write_text("a1b2c3d", encoding="utf-8")
    assert version.build_version() == "a1b2c3d"
    (fresh / "VERSION").write_text("changed", encoding="utf-8")
    assert version.build_version() == "a1b2c3d"


def test_health_reports_version(fresh, anon_client, monkeypatch):
    monkeypatch.delenv("BULAT_DEMO", raising=False)
    (fresh / "VERSION").write_text("a1b2c3d", encoding="utf-8")
    response = anon_client.get("/api/v1/health")
    assert (response.status_code, response.json()) == (200, {"status": "ok", "version": "a1b2c3d", "demo": False})


def test_feedback_service_uses_build_version():
    from bulat.services import feedback

    assert feedback.build_version is version.build_version
