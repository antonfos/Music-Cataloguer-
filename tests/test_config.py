from pathlib import Path

from app.config import Settings


def test_defaults(monkeypatch):
    for name in ("MONGODB_URI", "DB_NAME", "MUSIC_ROOT"):
        monkeypatch.delenv(name, raising=False)

    settings = Settings(_env_file=None)

    assert settings.mongodb_uri == "mongodb://localhost:27017"
    assert settings.db_name == "music_catalog"
    assert settings.music_root == Path("/music")


def test_environment_overrides(monkeypatch):
    monkeypatch.setenv("MONGODB_URI", "mongodb://db.example:27017")
    monkeypatch.setenv("DB_NAME", "catalog_test")
    monkeypatch.setenv("MUSIC_ROOT", "/srv/music")

    settings = Settings(_env_file=None)

    assert settings.mongodb_uri == "mongodb://db.example:27017"
    assert settings.db_name == "catalog_test"
    assert settings.music_root == Path("/srv/music")


def test_media_directories(settings):
    assert settings.repo_dir == settings.music_root / "repo"
    assert settings.trash_dir == settings.music_root / "trash"
    assert settings.duplicates_dir == settings.music_root / "duplicates"
    assert settings.exports_dir == settings.music_root / "exports"
