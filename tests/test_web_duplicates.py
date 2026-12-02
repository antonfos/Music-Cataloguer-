from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId


def add_track(settings, db, size=100):
    path = settings.repo_dir / "Artist" / "Artist - Song.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": "fp",
            "title": "Song",
            "artist": "Artist",
            "album": "Album",
            "year": 2000,
            "genre": "Rock",
            "track": 1,
            "duration": 5.0,
            "bitrate": 192,
            "format": "mp3",
            "path": str(path),
            "size": size,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def add_duplicate(settings, db, name="copy.flac", size=50, path=None):
    path = path or settings.music_root / "inbox" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"y" * size)
    now = datetime.now(UTC)
    return db.files.insert_one(
        {
            "scan_id": ObjectId(),
            "path": str(path),
            "filename": path.name,
            "format": path.suffix.lstrip("."),
            "size": size,
            "duration": 5.0,
            "fingerprint": "fp",
            "tags": {
                "title": "Song",
                "artist": "Artist",
                "album": "Album",
                "year": 2000,
                "genre": "Rock",
                "track": 1,
            },
            "status": "duplicate",
            "track_id": None,
            "duplicate_of": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_duplicates_page_lists_group(client, settings, db):
    add_track(settings, db)
    add_duplicate(settings, db)

    response = client.get("/duplicates")

    assert response.status_code == 200
    assert "Artist - Song" in response.text
    assert "copy.flac" in response.text
    assert "50 B" in response.text


def test_duplicates_page_is_empty_without_groups(client):
    response = client.get("/duplicates")

    assert response.status_code == 200
    assert "No duplicate groups" in response.text


def test_unknown_action_is_rejected(client, settings, db):
    add_track(settings, db)
    add_duplicate(settings, db)

    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "fp", "action": "bogus"},
    )

    assert response.status_code == 400
    assert "unknown duplicate action" in response.text


def test_unknown_fingerprint_returns_404(client):
    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "missing", "action": "keep"},
    )

    assert response.status_code == 404


def test_dry_run_shows_planned_and_changes_nothing(client, settings, db):
    add_track(settings, db)
    file_id = add_duplicate(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "fp", "action": "trash", "dry_run": "on"},
    )

    assert response.status_code == 200
    assert "dry run" in response.text
    assert "planned" in response.text
    assert source.exists()
    assert "resolution" not in db.files.find_one({"_id": file_id})


def test_trash_action_moves_the_duplicate(client, settings, db):
    add_track(settings, db)
    file_id = add_duplicate(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"
    target = settings.trash_dir / "inbox" / "copy.flac"

    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "fp", "action": "trash"},
    )

    assert response.status_code == 200
    assert "Back to duplicate groups" in response.text
    assert not source.exists()
    assert target.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "trashed"
    assert document["status"] == "skipped"


def test_keep_action_leaves_the_file(client, settings, db):
    add_track(settings, db)
    file_id = add_duplicate(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "fp", "action": "keep"},
    )

    assert response.status_code == 200
    assert source.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "kept"
    assert Path(document["path"]).exists()


def test_repository_copy_is_not_offered_as_a_duplicate(client, settings, db):
    add_track(settings, db)
    repo_copy = settings.repo_dir / "Artist" / "Artist - Song copy.mp3"
    add_duplicate(settings, db, path=repo_copy)

    page = client.get("/duplicates")

    assert page.status_code == 200
    assert "No duplicate groups" in page.text

    response = client.post(
        "/duplicates/resolve",
        data={"fingerprint": "fp", "action": "delete"},
    )

    assert response.status_code == 404
    assert repo_copy.exists()
