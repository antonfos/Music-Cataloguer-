import pytest

from app.scan import scan_folder
from app.tags import TrackTags


def fake_read_tags(path):
    return (
        TrackTags(
            title=path.stem,
            artist="Artist",
            album="Album",
            year=2000,
            genre="Rock",
            track=1,
        ),
        42.0,
    )


def test_scan_catalogs_supported_files(settings, db, monkeypatch):
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "one.mp3").write_bytes(b"x")
    (inbox / "two.flac").write_bytes(b"x")
    (inbox / "notes.txt").write_text("ignore")
    repo = settings.music_root / "repo" / "Artist"
    repo.mkdir(parents=True)
    (repo / "old.mp3").write_bytes(b"x")

    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: f"fp-{path.stem}")

    result = scan_folder(settings, db, settings.music_root)

    assert (result.added, result.skipped, result.errors, result.unsupported) == (2, 0, 0, 1)

    files = list(db.files.find().sort("filename", 1))
    assert [item["filename"] for item in files] == ["one.mp3", "two.flac"]
    assert all(item["status"] == "pending" for item in files)
    assert files[0]["tags"]["artist"] == "Artist"
    assert files[0]["duration"] == 42.0
    assert files[0]["fingerprint"] == "fp-one"

    scan = db.scans.find_one({"_id": result.scan_id})
    assert scan["status"] == "completed"
    assert scan["total"] == 2
    assert scan["processed"] == 2
    assert scan["unsupported"] == 1
    assert scan["finished_at"] is not None


def test_rescan_is_idempotent(settings, db, monkeypatch):
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "one.mp3").write_bytes(b"x")

    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp")

    first = scan_folder(settings, db, inbox)
    second = scan_folder(settings, db, inbox)

    assert (first.added, first.skipped) == (1, 0)
    assert (second.added, second.skipped) == (0, 1)
    assert db.files.count_documents({}) == 1
    assert db.scans.count_documents({}) == 2


def test_unreadable_file_is_recorded_as_error(settings, db, monkeypatch):
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "broken.mp3").write_bytes(b"x")

    def broken(path):
        raise ValueError("bad tags")

    monkeypatch.setattr("app.scan.read_tags", broken)

    result = scan_folder(settings, db, inbox)

    assert (result.added, result.errors) == (1, 1)
    document = db.files.find_one()
    assert document["status"] == "error"
    assert document["error"] == "bad tags"
    assert document["fingerprint"] is None


def test_scan_allows_a_folder_outside_music_root(settings, db, tmp_path, monkeypatch):
    outside = tmp_path / "outside"
    outside.mkdir()
    (outside / "one.mp3").write_bytes(b"x")

    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp-outside")

    result = scan_folder(settings, db, outside)

    assert result.added == 1
    assert db.files.find_one()["path"] == str((outside / "one.mp3").resolve())


def test_output_folder_cannot_be_scanned(settings, db):
    settings.repo_dir.mkdir(parents=True)

    with pytest.raises(ValueError, match="output folder"):
        scan_folder(settings, db, settings.repo_dir)


def test_output_subfolder_cannot_be_scanned(settings, db):
    folder = settings.repo_dir / "Artist" / "Album"
    folder.mkdir(parents=True)

    with pytest.raises(ValueError, match="output folder"):
        scan_folder(settings, db, folder)
