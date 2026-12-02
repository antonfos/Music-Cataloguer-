from datetime import UTC, datetime
from pathlib import Path

import pytest
from bson import ObjectId

from app.dedupe import find_duplicate_group, find_duplicate_groups, resolve_group


def add_track(
    settings,
    db,
    fingerprint="fp",
    title="Song",
    artist="Artist",
    album="Album",
    year=2000,
    size=100,
    playlist=False,
):
    path = settings.repo_dir / artist / f"{artist} - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * size)
    now = datetime.now(UTC)
    track_id = db.tracks.insert_one(
        {
            "fingerprint": fingerprint,
            "title": title,
            "artist": artist,
            "album": album,
            "year": year,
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
    if playlist:
        db.playlists.insert_one(
            {
                "name": "List",
                "track_ids": [track_id],
                "created_at": now,
                "updated_at": now,
            }
        )
    return track_id


def add_file(
    settings,
    db,
    name="copy.flac",
    fingerprint="fp",
    size=50,
    status="duplicate",
    tags=None,
    resolution=None,
    path=None,
):
    path = path or settings.music_root / "inbox" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"y" * size)
    now = datetime.now(UTC)
    document = {
        "scan_id": ObjectId(),
        "path": str(path),
        "filename": path.name,
        "format": path.suffix.lstrip("."),
        "size": size,
        "duration": 5.0,
        "fingerprint": fingerprint,
        "tags": tags
        or {
            "title": "Song",
            "artist": "Artist",
            "album": "Album",
            "year": 2000,
            "genre": "Rock",
            "track": 1,
        },
        "status": status,
        "track_id": None,
        "duplicate_of": None,
        "error": None,
        "created_at": now,
        "updated_at": now,
    }
    if resolution is not None:
        document["resolution"] = resolution
        document["resolved_at"] = now
    return db.files.insert_one(document).inserted_id


def test_groups_track_with_mp3_and_flac_copies(settings, db):
    track_id = add_track(settings, db, size=100)
    add_file(settings, db, "copy.flac", size=50)
    add_file(settings, db, "copy.mp3", size=40, status="pending")

    groups = find_duplicate_groups(db)

    assert len(groups) == 1
    group = groups[0]
    assert group.keeper.kind == "track"
    assert group.keeper.id == track_id
    assert {copy.filename for copy in group.duplicates} == {"copy.flac", "copy.mp3"}
    assert group.wasted_bytes == 90
    assert (group.title, group.artist, group.album, group.year) == (
        "Song",
        "Artist",
        "Album",
        2000,
    )


def test_group_without_track_uses_first_file_as_keeper(settings, db):
    add_file(settings, db, "a.flac", size=10, status="pending")
    add_file(settings, db, "b.mp3", size=20, status="pending")

    group = find_duplicate_groups(db)[0]

    assert group.keeper.filename == "a.flac"
    assert group.duplicates[0].filename == "b.mp3"
    assert group.wasted_bytes == 20
    assert group.title == "Song"


def test_single_and_resolved_files_are_not_groups(settings, db):
    add_track(settings, db)
    add_file(settings, db, "resolved.flac", resolution="kept")
    add_file(settings, db, "single.flac", fingerprint="other")

    assert find_duplicate_groups(db) == []


def test_error_files_are_not_grouped(settings, db):
    add_track(settings, db)
    add_file(settings, db, "broken.flac", status="error")

    assert find_duplicate_groups(db) == []


def test_missing_source_is_not_grouped(settings, db):
    add_track(settings, db)
    add_file(settings, db, "gone.flac")
    (settings.music_root / "inbox" / "gone.flac").unlink()

    assert find_duplicate_groups(db) == []
    assert find_duplicate_group(db, "fp") is None


def test_repository_file_is_not_a_duplicate(settings, db):
    add_track(settings, db)
    repo_copy = settings.repo_dir / "Artist" / "Artist - Song copy.mp3"
    add_file(settings, db, size=50, status="pending", path=repo_copy)

    assert find_duplicate_groups(db, settings.repo_dir) == []

    with pytest.raises(LookupError):
        resolve_group(settings, db, "fp", "delete")

    assert repo_copy.exists()


def test_file_at_a_track_path_is_not_a_duplicate(settings, db):
    track_id = add_track(settings, db)
    track = db.tracks.find_one({"_id": track_id})
    add_file(settings, db, path=Path(track["path"]))

    assert find_duplicate_groups(db) == []


def test_keep_marks_copies_resolved_without_moving(settings, db):
    track_id = add_track(settings, db)
    file_id = add_file(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    result = resolve_group(settings, db, "fp", "keep")

    assert result.size_bytes == 50
    assert result.duplicates[0].filename == "copy.flac"
    assert source.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "kept"
    assert document["status"] == "duplicate"
    assert document["duplicate_of"] == track_id
    assert find_duplicate_groups(db) == []


def test_move_duplicates_to_folder(settings, db):
    track_id = add_track(settings, db)
    file_id = add_file(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"
    target = settings.duplicates_dir / "inbox" / "copy.flac"

    result = resolve_group(settings, db, "fp", "move")

    assert result.size_bytes == 50
    assert not source.exists()
    assert target.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "moved"
    assert document["status"] == "skipped"
    assert document["duplicate_of"] == track_id
    assert db.tracks.count_documents({}) == 1


def test_move_uses_a_unique_name(settings, db):
    add_track(settings, db)
    add_file(settings, db)
    existing = settings.duplicates_dir / "inbox" / "copy.flac"
    existing.parent.mkdir(parents=True)
    existing.write_bytes(b"existing")

    resolve_group(settings, db, "fp", "move")

    assert existing.exists()
    assert (settings.duplicates_dir / "inbox" / "copy (2).flac").exists()


def test_move_duplicates_from_outside_music_root(settings, db):
    add_track(settings, db)
    outside = settings.music_root.parent / "elsewhere" / "copy.flac"
    add_file(settings, db, path=outside)

    resolve_group(settings, db, "fp", "move")

    assert not outside.exists()
    assert (settings.duplicates_dir / "external" / "copy.flac").exists()


def test_trash_moves_duplicates_to_trash(settings, db):
    add_track(settings, db)
    file_id = add_file(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"
    target = settings.trash_dir / "inbox" / "copy.flac"

    resolve_group(settings, db, "fp", "trash")

    assert not source.exists()
    assert target.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "trashed"
    assert document["status"] == "skipped"


def test_delete_removes_duplicates(settings, db):
    add_track(settings, db)
    file_id = add_file(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    resolve_group(settings, db, "fp", "delete")

    assert not source.exists()
    document = db.files.find_one({"_id": file_id})
    assert document["resolution"] == "deleted"
    assert document["status"] == "skipped"
    assert db.tracks.count_documents({}) == 1


def test_dry_run_changes_nothing(settings, db):
    add_track(settings, db)
    file_id = add_file(settings, db)
    source = settings.music_root / "inbox" / "copy.flac"

    result = resolve_group(settings, db, "fp", "delete", dry_run=True)

    assert result.dry_run is True
    assert result.size_bytes == 50
    assert source.exists()
    document = db.files.find_one({"_id": file_id})
    assert "resolution" not in document
    assert document["status"] == "duplicate"
    assert len(find_duplicate_groups(db)) == 1


def test_track_referenced_by_a_playlist_is_kept(settings, db):
    track_id = add_track(settings, db, playlist=True)
    add_file(settings, db)

    resolve_group(settings, db, "fp", "delete")

    assert db.tracks.find_one({"_id": track_id}) is not None
    playlist = db.playlists.find_one({"name": "List"})
    assert playlist["track_ids"] == [track_id]


def test_resolution_is_applied_once(settings, db):
    add_track(settings, db)
    add_file(settings, db)

    resolve_group(settings, db, "fp", "trash")

    with pytest.raises(LookupError, match="no duplicate group"):
        resolve_group(settings, db, "fp", "trash")


def test_unknown_action_is_rejected(settings, db):
    with pytest.raises(ValueError, match="unknown duplicate action"):
        resolve_group(settings, db, "fp", "bogus")


def test_duplicate_group_finds_one_fingerprint(settings, db):
    add_track(settings, db)
    add_file(settings, db)

    group = find_duplicate_group(db, "fp")

    assert group is not None
    assert group.keeper.kind == "track"
    assert Path(group.duplicates[0].path).exists()
