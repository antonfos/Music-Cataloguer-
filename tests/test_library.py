from dataclasses import asdict
from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.library import import_files
from app.tags import TrackTags


@pytest.fixture
def fake_binaries(monkeypatch):
    def fake_transcode(source, destination):
        destination.write_bytes(b"mp3")

    monkeypatch.setattr("app.library.transcode_to_mp3", fake_transcode)
    monkeypatch.setattr("app.library.probe_audio", lambda path: ("mp3", 192))
    monkeypatch.setattr("app.library.write_tags", lambda path, tags: None)
    monkeypatch.setattr("app.library.fingerprint", lambda path: "fp")


def add_file(
    settings,
    db,
    name="song.flac",
    tags=None,
    fingerprint="fp",
    status="pending",
    path=None,
):
    source = path or settings.music_root / "inbox" / name
    source.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(b"source")

    tags = tags or TrackTags(
        title="  Song  ",
        artist="Artist",
        album="Album",
        year=2000,
        genre="Rock",
        track=1,
    )
    now = datetime.now(UTC)
    return db.files.insert_one(
        {
            "scan_id": ObjectId(),
            "path": str(source),
            "filename": source.name,
            "format": source.suffix.lstrip("."),
            "size": source.stat().st_size,
            "duration": 5.0,
            "fingerprint": fingerprint,
            "tags": asdict(tags),
            "status": status,
            "track_id": None,
            "duplicate_of": None,
            "error": None,
            "created_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_import_transcodes_and_records_track(settings, db, fake_binaries):
    file_id = add_file(
        settings,
        db,
        tags=TrackTags(
            title="  My/Song  ",
            artist="Test/Artist",
            album="Album",
            year=1999,
            genre="Rock",
            track=3,
        ),
    )

    result = import_files(settings, db, [file_id], original_policy="keep")[0]

    destination = settings.repo_dir / "Test_Artist" / "Test_Artist - My_Song.mp3"
    assert result.status == "imported"
    assert result.path == str(destination)
    assert destination.exists()
    assert (settings.music_root / "inbox" / "song.flac").exists()

    track = db.tracks.find_one()
    assert track["title"] == "My/Song"
    assert track["artist"] == "Test/Artist"
    assert track["bitrate"] == 192
    assert track["path"] == str(destination)
    assert track["fingerprint"] == "fp"

    document = db.files.find_one({"_id": file_id})
    assert document["status"] == "imported"
    assert document["track_id"] == track["_id"]


def test_dry_run_changes_nothing(settings, db, fake_binaries):
    file_id = add_file(settings, db)

    result = import_files(settings, db, [file_id], dry_run=True)[0]

    assert result.status == "planned"
    assert result.path == str(settings.repo_dir / "Artist" / "Artist - Song.mp3")
    assert not settings.repo_dir.exists()
    assert db.tracks.count_documents({}) == 0
    assert db.files.find_one({"_id": file_id})["status"] == "pending"


def test_name_collision_gets_suffix(settings, db, fake_binaries):
    file_id = add_file(settings, db)
    existing = settings.repo_dir / "Artist" / "Artist - Song.mp3"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"existing")

    result = import_files(settings, db, [file_id])[0]

    assert result.status == "imported"
    assert result.path.endswith("Artist - Song (2).mp3")


def test_duplicate_is_marked_without_import(settings, db, fake_binaries):
    track_id = db.tracks.insert_one({"fingerprint": "fp"}).inserted_id
    file_id = add_file(settings, db)

    result = import_files(settings, db, [file_id])[0]

    assert result.status == "duplicate"
    assert not settings.repo_dir.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["status"] == "duplicate"
    assert document["duplicate_of"] == track_id


def test_trash_moves_original(settings, db, fake_binaries):
    file_id = add_file(settings, db)

    result = import_files(settings, db, [file_id], original_policy="trash")[0]

    assert result.status == "imported"
    assert not (settings.music_root / "inbox" / "song.flac").exists()
    assert (settings.trash_dir / "inbox" / "song.flac").exists()


def test_trash_moves_an_outside_original(settings, db, fake_binaries):
    outside = settings.music_root.parent / "elsewhere" / "song.flac"
    file_id = add_file(settings, db, path=outside)

    result = import_files(settings, db, [file_id], original_policy="trash")[0]

    assert result.status == "imported"
    assert not outside.exists()
    assert (settings.trash_dir / "external" / "song.flac").exists()


def test_delete_removes_original(settings, db, fake_binaries):
    file_id = add_file(settings, db)

    result = import_files(settings, db, [file_id], original_policy="delete")[0]

    assert result.status == "imported"
    assert not (settings.music_root / "inbox" / "song.flac").exists()


def test_fingerprint_mismatch_keeps_original(settings, db, fake_binaries, monkeypatch):
    file_id = add_file(settings, db)

    def encoded(path):
        return "fp" if path.suffix == ".flac" else "different"

    monkeypatch.setattr("app.library.fingerprint", encoded)
    monkeypatch.setattr(
        "app.library.raw_fingerprint",
        lambda path: (
            [0, 0] if path.suffix == ".flac" else [0xFFFFFFFF, 0xFFFFFFFF]
        ),
    )

    result = import_files(settings, db, [file_id], original_policy="delete")[0]

    assert result.status == "error"
    assert "fingerprint" in result.message
    assert (settings.music_root / "inbox" / "song.flac").exists()
    assert db.tracks.count_documents({}) == 0
    assert db.files.find_one({"_id": file_id})["status"] == "pending"
    assert not list(settings.repo_dir.rglob("*.mp3"))


def test_fingerprint_similarity_allows_transcode_variation(
    settings, db, fake_binaries, monkeypatch
):
    file_id = add_file(settings, db)

    def encoded(path):
        return "fp" if path.suffix == ".flac" else "different"

    monkeypatch.setattr("app.library.fingerprint", encoded)
    monkeypatch.setattr(
        "app.library.raw_fingerprint",
        lambda path: (
            [0b0000, 0b1111]
            if path.suffix == ".flac"
            else [0b0001, 0b1110]
        ),
    )

    result = import_files(settings, db, [file_id], original_policy="keep")[0]

    assert result.status == "imported"
    assert db.tracks.count_documents({}) == 1


def test_changed_source_since_scan_is_rejected(
    settings, db, fake_binaries, monkeypatch
):
    file_id = add_file(settings, db)

    def encoded(path):
        return "changed" if path.suffix == ".flac" else "different"

    monkeypatch.setattr("app.library.fingerprint", encoded)

    result = import_files(settings, db, [file_id], original_policy="delete")[0]

    assert result.status == "error"
    assert "source fingerprint" in result.message
    assert (settings.music_root / "inbox" / "song.flac").exists()
    assert db.tracks.count_documents({}) == 0


def test_unknown_policy_is_rejected(settings, db):
    with pytest.raises(ValueError, match="unknown original policy"):
        import_files(settings, db, original_policy="bogus")


def test_import_reports_progress_for_each_file(settings, db):
    first = add_file(settings, db, name="one.flac")
    second = add_file(settings, db, name="two.flac")
    seen = []

    results = import_files(
        settings,
        db,
        [first, second],
        dry_run=True,
        on_progress=seen.append,
    )

    assert [result.status for result in results] == ["planned", "planned"]
    assert [result.file_id for result in seen] == [result.file_id for result in results]
    assert [result.filename for result in seen] == ["one.flac", "two.flac"]


def test_import_reports_each_file_as_it_starts(settings, db):
    first = add_file(settings, db, name="one.flac")
    second = add_file(settings, db, name="two.flac")
    events = []

    import_files(
        settings,
        db,
        [first, second],
        dry_run=True,
        on_file_start=lambda document: events.append(("start", document["filename"])),
        on_progress=lambda result: events.append(("done", result.filename)),
    )

    assert events == [
        ("start", "one.flac"),
        ("done", "one.flac"),
        ("start", "two.flac"),
        ("done", "two.flac"),
    ]


def test_import_stops_between_files(settings, db):
    first = add_file(settings, db, name="one.flac")
    second = add_file(settings, db, name="two.flac")
    seen = []

    results = import_files(
        settings,
        db,
        [first, second],
        dry_run=True,
        on_progress=seen.append,
        should_stop=lambda: len(seen) >= 1,
    )

    assert [result.filename for result in results] == ["one.flac"]
    assert [result.file_id for result in seen] == [first]
    assert len(seen) == 1
    assert db.files.find_one({"_id": second})["status"] == "pending"
