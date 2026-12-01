from dataclasses import asdict
from datetime import UTC, datetime

import pytest
from bson import ObjectId
from fastapi.testclient import TestClient

from app.library import import_files as real_import_files
from app.tags import TrackTags
from app.web.routes import (
    INTERRUPTED_MESSAGE,
    _recover_interrupted_imports,
    _run_import,
    create_app,
)


class ImmediateThread:
    def __init__(self, target, args, daemon):
        self.target = target
        self.args = args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def immediate_thread(monkeypatch):
    monkeypatch.setattr("app.web.routes.Thread", ImmediateThread)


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
    assert 'name="all_pending"' not in response.text


def test_import_page_offers_all_pending_above_the_display_limit(client, settings, db):
    for index in range(201):
        add_pending(settings, db, f"song-{index:03}.mp3")

    response = client.get("/import")

    assert response.status_code == 200
    assert "Showing the first 200." in response.text
    assert "Import all 201 pending" in response.text
    assert 'name="all_pending" value="1"' in response.text


def test_import_all_pending_processes_every_pending_file(
    client, settings, db, immediate_thread
):
    for index in range(205):
        add_pending(settings, db, f"song-{index:03}.mp3")

    response = client.post(
        "/import",
        data={
            "all_pending": "1",
            "original_policy": "keep",
            "dry_run": "on",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    job_id = ObjectId(response.headers["location"].rsplit("/", 1)[-1])
    job = db.imports.find_one({"_id": job_id})
    assert job["total"] == 205
    assert len(job["file_ids"]) == 205
    assert job["processed"] == 205
    assert {result["status"] for result in job["results"]} == {"planned"}


def test_import_page_shows_previous_errors(client, settings, db):
    file_id = add_pending(settings, db)
    db.files.update_one(
        {"_id": file_id},
        {"$set": {"error": "fingerprint does not match the source"}},
    )

    response = client.get("/import")

    assert response.status_code == 200
    assert "failed a previous import" in response.text
    assert "fingerprint does not match the source" in response.text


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


def test_dry_run_import_shows_planned_destination(
    client, settings, db, immediate_thread
):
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


def test_import_starts_a_job_and_redirects_to_progress(
    client, settings, db, immediate_thread
):
    file_id = add_pending(settings, db)

    response = client.post(
        "/import",
        data={
            "file_ids": str(file_id),
            "original_policy": "trash",
            "dry_run": "on",
        },
        follow_redirects=False,
    )

    assert response.status_code == 303
    location = response.headers["location"]
    assert location.startswith("/import/")
    job = db.imports.find_one({"_id": ObjectId(location.rsplit("/", 1)[-1])})
    assert job["status"] == "complete"
    assert job["processed"] == 1
    assert job["total"] == 1
    assert job["results"][0]["status"] == "planned"


def add_job(
    db,
    status="running",
    total=4,
    processed=1,
    error=None,
    current_file=None,
    results=None,
):
    return db.imports.insert_one(
        {
            "status": status,
            "file_ids": [],
            "original_policy": "trash",
            "dry_run": False,
            "total": total,
            "processed": processed,
            "results": results or [],
            "error": error,
            "cancel_requested": False,
            "current_file": current_file,
            "started_at": datetime.now(UTC),
            "finished_at": None,
        }
    ).inserted_id


def test_import_progress_page_shows_counts_and_refresh(client, db):
    job_id = add_job(db)

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "1 of 4 files processed" in response.text
    assert 'role="progressbar"' in response.text
    assert 'http-equiv="refresh"' in response.text
    assert "25%" in response.text


def test_import_progress_shows_the_current_file(client, db):
    job_id = add_job(db, current_file="Artist - Song.flac")

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "Current file" in response.text
    assert "Artist - Song.flac" in response.text


def test_import_progress_shows_per_file_errors(client, db):
    job_id = add_job(
        db,
        processed=2,
        results=[
            {
                "file_id": ObjectId(),
                "filename": "good.mp3",
                "status": "imported",
                "path": "/repo/good.mp3",
                "message": None,
            },
            {
                "file_id": ObjectId(),
                "filename": "bad.flac",
                "status": "error",
                "path": None,
                "message": "transcode failed",
            },
        ],
    )

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "1 file(s) failed in this run and stay pending" in response.text
    assert "bad.flac" in response.text
    assert "transcode failed" in response.text
    assert "good.mp3" not in response.text


def test_import_progress_shows_an_interrupted_job(client, db):
    job_id = add_job(db, status="interrupted", processed=2, error=INTERRUPTED_MESSAGE)

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert INTERRUPTED_MESSAGE in response.text
    assert 'http-equiv="refresh"' not in response.text
    assert "Back to pending files" in response.text


def test_recover_interrupted_imports_marks_jobs_and_removes_partials(settings, db):
    job_id = add_job(db, current_file="Artist - Song.mp3")
    pending_id = add_pending(settings, db)
    partial = settings.repo_dir / "Artist" / "Artist - Song.mp3.part"
    partial.parent.mkdir(parents=True)
    partial.write_bytes(b"partial")

    recovered = _recover_interrupted_imports(db, settings.repo_dir)

    job = db.imports.find_one({"_id": job_id})
    assert recovered == 1
    assert job["status"] == "interrupted"
    assert job["current_file"] is None
    assert job["error"] == INTERRUPTED_MESSAGE
    assert job["finished_at"] is not None
    assert not partial.exists()
    assert db.files.find_one({"_id": pending_id})["status"] == "pending"


def test_startup_marks_running_imports_as_interrupted(settings, db):
    job_id = add_job(db)

    app = create_app(settings=settings, db=db, verify_binaries=False)
    with TestClient(app) as client:
        response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert INTERRUPTED_MESSAGE in response.text
    assert db.imports.find_one({"_id": job_id})["status"] == "interrupted"


def test_import_progress_redirects_to_results_when_complete(client, db):
    job_id = add_job(db, status="complete", processed=4)

    response = client.get(f"/import/{job_id}", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/import/{job_id}/results"


def test_import_progress_shows_a_job_error_without_refresh(client, db):
    job_id = add_job(db, status="error", processed=2, error="transcode failed")

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "transcode failed" in response.text
    assert 'http-equiv="refresh"' not in response.text


def test_import_unknown_job_returns_404(client):
    response = client.get(f"/import/{ObjectId()}/results")

    assert response.status_code == 404


def test_import_progress_page_offers_stop(client, db):
    job_id = add_job(db)

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "Stop after current file" in response.text
    assert f'action="/import/{job_id}/cancel"' in response.text


def test_cancel_import_requests_stop(client, db):
    job_id = add_job(db)

    response = client.post(f"/import/{job_id}/cancel", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == f"/import/{job_id}"
    assert db.imports.find_one({"_id": job_id})["cancel_requested"] is True


def test_cancelling_import_shows_stopping_state(client, db):
    job_id = add_job(db)
    db.imports.update_one({"_id": job_id}, {"$set": {"cancel_requested": True}})

    response = client.get(f"/import/{job_id}")

    assert response.status_code == 200
    assert "Stopping after the current file." in response.text
    assert "Stop after current file" not in response.text
    assert 'http-equiv="refresh"' in response.text


def test_cancelled_import_returns_to_pending_list(client, db):
    job_id = add_job(db, status="cancelled", processed=2)

    response = client.get(f"/import/{job_id}", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/import?cancelled=1"

    listing = client.get("/import?cancelled=1")
    assert "Import stopped after the current file." in listing.text


def test_run_import_marks_a_cancelled_job(settings, db):
    ids = [add_pending(settings, db, f"song-{index}.mp3") for index in range(2)]
    job_id = db.imports.insert_one(
        {
            "status": "running",
            "file_ids": ids,
            "original_policy": "keep",
            "dry_run": True,
            "total": len(ids),
            "processed": 0,
            "results": [],
            "error": None,
            "cancel_requested": True,
            "started_at": datetime.now(UTC),
            "finished_at": None,
        }
    ).inserted_id

    _run_import(settings, db, job_id, ids, "keep", True)

    job = db.imports.find_one({"_id": job_id})
    assert job["status"] == "cancelled"
    assert job["processed"] == 0
    assert job["finished_at"] is not None


def test_run_import_finishes_the_current_file_then_cancels(settings, db, monkeypatch):
    ids = [add_pending(settings, db, f"song-{index}.mp3") for index in range(2)]
    job_id = db.imports.insert_one(
        {
            "status": "running",
            "file_ids": ids,
            "original_policy": "keep",
            "dry_run": True,
            "total": len(ids),
            "processed": 0,
            "results": [],
            "error": None,
            "cancel_requested": False,
            "started_at": datetime.now(UTC),
            "finished_at": None,
        }
    ).inserted_id

    def wrapped(*args, **kwargs):
        progress = kwargs["on_progress"]

        def stop_after(recorded):
            progress(recorded)
            db.imports.update_one(
                {"_id": job_id},
                {"$set": {"cancel_requested": True}},
            )

        kwargs["on_progress"] = stop_after
        return real_import_files(*args, **kwargs)

    monkeypatch.setattr("app.web.routes.import_files", wrapped)

    _run_import(settings, db, job_id, ids, "keep", True)

    job = db.imports.find_one({"_id": job_id})
    assert job["status"] == "cancelled"
    assert job["processed"] == 1
    assert [result["filename"] for result in job["results"]] == ["song-0.mp3"]


def test_run_import_records_the_current_file(settings, db, monkeypatch):
    ids = [add_pending(settings, db)]
    job_id = db.imports.insert_one(
        {
            "status": "running",
            "file_ids": ids,
            "original_policy": "keep",
            "dry_run": True,
            "total": len(ids),
            "processed": 0,
            "results": [],
            "error": None,
            "cancel_requested": False,
            "current_file": None,
            "started_at": datetime.now(UTC),
            "finished_at": None,
        }
    ).inserted_id
    seen = []

    def wrapped(*args, **kwargs):
        on_file_start = kwargs["on_file_start"]

        def capture(document):
            on_file_start(document)
            seen.append(db.imports.find_one({"_id": job_id})["current_file"])

        kwargs["on_file_start"] = capture
        return real_import_files(*args, **kwargs)

    monkeypatch.setattr("app.web.routes.import_files", wrapped)

    _run_import(settings, db, job_id, ids, "keep", True)

    job = db.imports.find_one({"_id": job_id})
    assert seen == ["song.mp3"]
    assert job["current_file"] is None
    assert job["processed"] == 1
