from dataclasses import asdict
from datetime import UTC, datetime

import mongomock
from bson import ObjectId

from app import __main__ as cli
from app.config import Settings
from app.tags import TrackTags


def fake_read_tags(path):
    return (
        TrackTags(
            title=path.stem,
            artist="Artist",
            album=None,
            year=None,
            genre=None,
            track=None,
        ),
        10.0,
    )


def make_settings(tmp_path):
    return Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost:27017",
        db_name="cli_test",
        music_root=tmp_path / "music",
        music_library=None,
    )


def patch_cli(monkeypatch, settings, client):
    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "create_client", lambda uri: client)
    monkeypatch.setattr(cli, "missing_binaries", list)


def insert_pending(settings, db, name="song.flac"):
    source = settings.music_root / "inbox" / name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"x")
    now = datetime.now(UTC)
    return db.files.insert_one(
        {
            "scan_id": ObjectId(),
            "path": str(source),
            "filename": source.name,
            "format": source.suffix.lstrip("."),
            "size": 1,
            "duration": 10.0,
            "fingerprint": "fp",
            "tags": asdict(
                TrackTags(
                    title="Song",
                    artist="Artist",
                    album=None,
                    year=None,
                    genre=None,
                    track=None,
                )
            ),
            "status": "pending",
            "track_id": None,
            "duplicate_of": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_cli_scan_adds_files(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "song.mp3").write_bytes(b"x")
    client = mongomock.MongoClient()

    patch_cli(monkeypatch, settings, client)
    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp")

    assert cli.main(["scan", str(inbox)]) == 0
    assert client["cli_test"].files.count_documents({}) == 1


def test_cli_import_dry_run_changes_nothing(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    client = mongomock.MongoClient()
    db = client["cli_test"]
    insert_pending(settings, db)

    patch_cli(monkeypatch, settings, client)

    assert cli.main(["import", "--dry-run"]) == 0
    assert db.tracks.count_documents({}) == 0
    assert db.files.find_one()["status"] == "pending"
    assert not settings.repo_dir.exists()


def test_cli_import_reports_unknown_path(tmp_path, monkeypatch):
    settings = make_settings(tmp_path)
    client = mongomock.MongoClient()

    patch_cli(monkeypatch, settings, client)

    assert cli.main(["import", str(tmp_path / "missing.mp3")]) == 1


def test_cli_reports_missing_binaries(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "missing_binaries", lambda: ["fpcalc"])

    assert cli.main(["scan", str(tmp_path)]) == 1
