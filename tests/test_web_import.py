from dataclasses import asdict
from datetime import UTC, datetime

from bson import ObjectId

from app.tags import TrackTags


def add_pending(settings, db, name="song.mp3"):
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
            "duration": 5.0,
            "fingerprint": "fp",
            "tags": asdict(
                TrackTags(
                    title="Song",
                    artist="Artist",
                    album="Album",
                    year=2000,
                    genre="Rock",
                    track=1,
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


def test_import_page_lists_pending_files(client, settings, db):
    add_pending(settings, db)

    response = client.get("/import")

    assert response.status_code == 200
    assert "song.mp3" in response.text
    assert "Import selected" in response.text


def test_import_requires_a_selection(client):
    response = client.post("/import", data={"original_policy": "trash"})

    assert response.status_code == 400
    assert "select at least one file" in response.text


def test_import_rejects_unknown_policy(client, settings, db):
    file_id = add_pending(settings, db)

    response = client.post(
        "/import",
        data={"file_ids": str(file_id), "original_policy": "bogus"},
    )

    assert response.status_code == 400
    assert "unknown original policy" in response.text


def test_dry_run_import_shows_planned_destination(client, settings, db):
    file_id = add_pending(settings, db)

    response = client.post(
        "/import",
        data={
            "file_ids": str(file_id),
            "original_policy": "trash",
            "dry_run": "on",
        },
    )

    assert response.status_code == 200
    assert "planned" in response.text
    assert "Artist - Song.mp3" in response.text
    assert not settings.repo_dir.exists()
    assert db.files.find_one({"_id": file_id})["status"] == "pending"
