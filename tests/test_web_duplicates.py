from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from fastapi.testclient import TestClient

from app.web.routes import DEDUPE_INTERRUPTED_MESSAGE, create_app


def add_track(settings, db, size=100, fingerprint="fp", title="Song"):
    path = settings.repo_dir / "Artist" / f"Artist - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": fingerprint,
            "title": title,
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


def add_duplicate(settings, db, name="copy.flac", size=50, path=None, fingerprint="fp"):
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
            "fingerprint": fingerprint,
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


def add_run(
    db,
    status="running",
    total=3,
    processed=1,
    current_label=None,
    current_fingerprint=None,
):
    now = datetime.now(UTC)
    return db.dedupe_runs.insert_one(
        {
            "status": status,
            "action": "trash",
            "dry_run": False,
            "total": total,
            "processed": processed,
            "skipped": 0,
            "duplicates": 0,
            "bytes": 0,
            "errors": 0,
            "messages": [],
            "current_fingerprint": current_fingerprint,
            "current_label": current_label,
            "started_at": now,
            "updated_at": now,
            "finished_at": None,
            "error": None,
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


def test_duplicates_page_offers_a_bulk_action(client, settings, db):
    add_track(settings, db)
    add_duplicate(settings, db)

    response = client.get("/duplicates")

    assert response.status_code == 200
    assert "Process all duplicate groups" in response.text
    assert 'action="/duplicates/resolve-all"' in response.text
    assert "Process all duplicates" in response.text


def test_process_all_duplicates_trashes_every_group(
    client, settings, db, immediate_thread
):
    add_track(settings, db)
    add_duplicate(settings, db)
    add_track(settings, db, fingerprint="fp2", title="Other")
    add_duplicate(settings, db, name="copy2.flac", fingerprint="fp2")

    response = client.post(
        "/duplicates/resolve-all",
        data={"action": "trash"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/duplicates/runs/")

    run = db.dedupe_runs.find_one()
    assert run["status"] == "complete"
    assert run["action"] == "trash"
    assert run["total"] == 2
    assert run["processed"] == 2
    assert run["duplicates"] == 2
    assert run["errors"] == 0
    assert run["skipped"] == 0
    assert run["current_label"] is None
    assert not (settings.music_root / "inbox" / "copy.flac").exists()
    assert not (settings.music_root / "inbox" / "copy2.flac").exists()
    assert (settings.trash_dir / "inbox" / "copy.flac").exists()
    assert (settings.trash_dir / "inbox" / "copy2.flac").exists()

    page = client.get(location)
    assert page.status_code == 200
    assert "2 of 2 groups processed" in page.text
    assert "Complete" in page.text
    assert "Summary" in page.text
    assert "Back to duplicate groups" in page.text


def test_process_all_duplicates_dry_run_changes_nothing(
    client, settings, db, immediate_thread
):
    add_track(settings, db)
    file_id = add_duplicate(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    response = client.post(
        "/duplicates/resolve-all",
        data={"action": "delete", "dry_run": "on"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    run = db.dedupe_runs.find_one()
    assert run["status"] == "complete"
    assert run["dry_run"] is True
    assert run["duplicates"] == 1
    assert source.exists()
    assert "resolution" not in db.files.find_one({"_id": file_id})

    page = client.get(response.headers["location"])
    assert "dry run" in page.text
    assert "Dry run: no files or records were changed." in page.text


def test_process_all_rejects_an_unknown_action(client, settings, db):
    add_track(settings, db)
    add_duplicate(settings, db)

    response = client.post("/duplicates/resolve-all", data={"action": "bogus"})

    assert response.status_code == 400
    assert "choose a duplicate action" in response.text
    assert db.dedupe_runs.count_documents({}) == 0


def test_process_all_without_groups_is_rejected(client, db):
    response = client.post("/duplicates/resolve-all", data={"action": "keep"})

    assert response.status_code == 400
    assert "no duplicate groups to process" in response.text
    assert db.dedupe_runs.count_documents({}) == 0


def test_running_bulk_cleanup_redirects_to_its_progress_page(
    client, settings, db
):
    add_track(settings, db)
    add_duplicate(settings, db)
    run_id = add_run(db)

    response = client.post(
        "/duplicates/resolve-all",
        data={"action": "trash"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == f"/duplicates/runs/{run_id}"
    assert db.dedupe_runs.count_documents({}) == 1

    listing = client.get("/duplicates")
    assert "A bulk cleanup is running." in listing.text
    assert f"/duplicates/runs/{run_id}" in listing.text


def test_bulk_progress_page_shows_the_current_group(client, db):
    run_id = add_run(
        db,
        total=3,
        processed=1,
        current_label="Artist - Song",
        current_fingerprint="fp",
    )

    response = client.get(f"/duplicates/runs/{run_id}")

    assert response.status_code == 200
    assert "1 of 3 groups processed" in response.text
    assert "Artist - Song" in response.text
    assert "fp" in response.text
    assert 'role="progressbar"' in response.text
    assert 'http-equiv="refresh"' in response.text
    assert "Running" in response.text


def test_startup_marks_running_bulk_cleanup_interrupted(settings, db):
    run_id = add_run(db)

    app = create_app(settings=settings, db=db, verify_binaries=False)
    with TestClient(app) as client:
        response = client.get(f"/duplicates/runs/{run_id}")

    assert response.status_code == 200
    assert DEDUPE_INTERRUPTED_MESSAGE in response.text
    assert "Interrupted" in response.text
    assert db.dedupe_runs.find_one({"_id": run_id})["status"] == "interrupted"
