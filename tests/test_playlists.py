from datetime import UTC, datetime
from pathlib import Path

import pytest
from bson import ObjectId

from app.playlists import (
    PlaylistNameError,
    add_tracks,
    create_playlist,
    delete_playlist,
    export_playlist,
    get_playlist,
    list_playlists,
    move_track,
    playlist_tracks,
    remove_track,
    rename_playlist,
)


def add_track(settings, db, title="Song", artist="Artist", filename=None, data=None):
    path = settings.repo_dir / artist / (filename or f"{artist} - {title}.mp3")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data or f"audio-{title}".encode())
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": f"fp-{artist}-{title}",
            "title": title,
            "artist": artist,
            "album": "Album",
            "year": 2000,
            "genre": "Rock",
            "track": 1,
            "duration": 65.0,
            "bitrate": 192,
            "format": "mp3",
            "path": str(path),
            "size": path.stat().st_size,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_create_playlist_normalises_the_name(db):
    playlist_id = create_playlist(db, "  Late   Night  ")

    playlist = get_playlist(db, playlist_id)
    assert playlist["name"] == "Late Night"
    assert playlist["track_ids"] == []
    assert playlist["created_at"] == playlist["updated_at"]


@pytest.mark.parametrize("name", ["", "   ", "x" * 121])
def test_create_playlist_rejects_invalid_names(db, name):
    with pytest.raises(PlaylistNameError):
        create_playlist(db, name)


def test_create_playlist_rejects_duplicate_names(db):
    create_playlist(db, "Late Night")

    with pytest.raises(PlaylistNameError, match="already exists"):
        create_playlist(db, "Late Night")


def test_list_playlists_counts_tracks_and_sorts_by_update(settings, db):
    first = create_playlist(db, "First")
    second = create_playlist(db, "Second")
    add_tracks(db, second, [add_track(settings, db, "One"), add_track(settings, db, "Two")])
    db.playlists.update_one(
        {"_id": first},
        {"$set": {"updated_at": datetime(2020, 1, 1, tzinfo=UTC)}},
    )
    db.playlists.update_one(
        {"_id": second},
        {"$set": {"updated_at": datetime(2021, 1, 1, tzinfo=UTC)}},
    )

    playlists = list_playlists(db)

    assert [playlist["name"] for playlist in playlists] == ["Second", "First"]
    assert [playlist["track_count"] for playlist in playlists] == [2, 0]
    assert first != second


def test_rename_playlist(db):
    playlist_id = create_playlist(db, "Old")

    rename_playlist(db, playlist_id, "New Name")

    assert get_playlist(db, playlist_id)["name"] == "New Name"


def test_rename_playlist_rejects_duplicates_and_unknown_ids(db):
    create_playlist(db, "Taken")
    playlist_id = create_playlist(db, "Mine")

    with pytest.raises(PlaylistNameError):
        rename_playlist(db, playlist_id, "Taken")
    with pytest.raises(LookupError):
        rename_playlist(db, ObjectId(), "Missing")


def test_rename_playlist_to_its_own_name_is_allowed(db):
    playlist_id = create_playlist(db, "Same")

    rename_playlist(db, playlist_id, "Same")

    assert get_playlist(db, playlist_id)["name"] == "Same"


def test_delete_playlist(db):
    playlist_id = create_playlist(db, "Gone")

    delete_playlist(db, playlist_id)

    assert get_playlist(db, playlist_id) is None
    with pytest.raises(LookupError):
        delete_playlist(db, playlist_id)


def test_add_tracks_preserves_order_and_ignores_duplicates(settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")
    unknown = ObjectId()

    assert add_tracks(db, playlist_id, [one, two, one, unknown]) == 2
    assert add_tracks(db, playlist_id, [two]) == 0
    assert get_playlist(db, playlist_id)["track_ids"] == [one, two]


def test_add_tracks_to_unknown_playlist_raises(settings, db):
    with pytest.raises(LookupError):
        add_tracks(db, ObjectId(), [add_track(settings, db)])


def test_remove_track(settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")
    add_tracks(db, playlist_id, [one, two])

    assert remove_track(db, playlist_id, one) is True
    assert remove_track(db, playlist_id, one) is False
    assert get_playlist(db, playlist_id)["track_ids"] == [two]

    with pytest.raises(LookupError):
        remove_track(db, ObjectId(), two)


def test_remove_absent_track_is_false_even_when_updated_at_changes(
    settings, db, monkeypatch
):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    add_tracks(db, playlist_id, [one])
    assert remove_track(db, playlist_id, one) is True

    later = datetime(2030, 1, 1, tzinfo=UTC)
    monkeypatch.setattr("app.playlists.utcnow", lambda: later)

    assert remove_track(db, playlist_id, one) is False
    assert get_playlist(db, playlist_id)["track_ids"] == []


def test_move_track_up_and_down(settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")
    three = add_track(settings, db, "Three")
    add_tracks(db, playlist_id, [one, two, three])

    assert move_track(db, playlist_id, three, "up") is True
    assert get_playlist(db, playlist_id)["track_ids"] == [one, three, two]

    assert move_track(db, playlist_id, one, "down") is True
    assert get_playlist(db, playlist_id)["track_ids"] == [three, one, two]

    assert move_track(db, playlist_id, three, "up") is False
    assert move_track(db, playlist_id, two, "down") is False
    assert move_track(db, playlist_id, ObjectId(), "up") is False

    with pytest.raises(ValueError):
        move_track(db, playlist_id, one, "sideways")
    with pytest.raises(LookupError):
        move_track(db, ObjectId(), one, "up")


def test_playlist_tracks_keeps_order_and_reports_missing(settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")
    missing = ObjectId()
    add_tracks(db, playlist_id, [two, one])
    db.playlists.update_one({"_id": playlist_id}, {"$push": {"track_ids": missing}})

    tracks, missing_ids = playlist_tracks(db, get_playlist(db, playlist_id))

    assert [track["title"] for track in tracks] == ["Two", "One"]
    assert missing_ids == [missing]


def test_export_copies_tracks_and_writes_m3u8_in_order(settings, db):
    playlist_id = create_playlist(db, "Late Night")
    one = add_track(settings, db, "One", "Artist A", data=b"one")
    two = add_track(settings, db, "Two", "Artist B", data=b"two")
    add_tracks(db, playlist_id, [two, one])

    result = export_playlist(settings, db, playlist_id, "late-night")

    assert result.playlist_id == playlist_id
    assert result.playlist_name == "Late Night"
    assert result.target == (settings.exports_dir / "late-night").resolve()
    assert result.copied == ("Artist B - Two.mp3", "Artist A - One.mp3")
    assert result.missing == ()
    assert (result.target / "Artist B - Two.mp3").read_bytes() == b"two"
    assert (result.target / "Artist A - One.mp3").read_bytes() == b"one"

    lines = result.m3u8.read_text(encoding="utf-8").splitlines()
    assert result.m3u8 == result.target / "Late Night.m3u8"
    assert lines == [
        "#EXTM3U",
        "#EXTINF:65,Artist B - Two",
        "Artist B - Two.mp3",
        "#EXTINF:65,Artist A - One",
        "Artist A - One.mp3",
    ]


def test_export_uses_collision_safe_names(settings, db):
    playlist_id = create_playlist(db, "Mix")
    add_tracks(db, playlist_id, [add_track(settings, db, "One", "Artist")])
    target = settings.exports_dir / "mix"
    target.mkdir(parents=True)
    (target / "Artist - One.mp3").write_bytes(b"existing")

    result = export_playlist(settings, db, playlist_id, "mix")

    assert result.copied == ("Artist - One (2).mp3",)
    assert (target / "Artist - One.mp3").read_bytes() == b"existing"
    assert (target / "Artist - One (2).mp3").read_bytes() == b"audio-One"
    assert "Artist - One (2).mp3" in result.m3u8.read_text(encoding="utf-8")


def test_export_reports_missing_files_and_removed_tracks(settings, db):
    playlist_id = create_playlist(db, "Mix")
    present = add_track(settings, db, "Present")
    missing_file = add_track(settings, db, "Gone")
    add_tracks(db, playlist_id, [present, missing_file])
    Path(db.tracks.find_one({"_id": missing_file})["path"]).unlink()
    removed = ObjectId()
    db.playlists.update_one({"_id": playlist_id}, {"$push": {"track_ids": removed}})

    result = export_playlist(settings, db, playlist_id, "mix")

    assert result.copied == ("Artist - Present.mp3",)
    assert any("Artist - Gone (file missing)" in item for item in result.missing)
    assert any(str(removed) in item and "removed from catalog" in item for item in result.missing)
    assert "Gone" not in result.m3u8.read_text(encoding="utf-8")


def test_export_accepts_an_absolute_target_under_exports(settings, db):
    playlist_id = create_playlist(db, "Mix")
    add_tracks(db, playlist_id, [add_track(settings, db, "One")])
    target = settings.exports_dir / "absolute"

    result = export_playlist(settings, db, playlist_id, str(target))

    assert result.target == target.resolve()
    assert (target / "Artist - One.mp3").is_file()


@pytest.mark.parametrize("target", ["", "   "])
def test_export_requires_a_folder(settings, db, target):
    playlist_id = create_playlist(db, "Mix")

    with pytest.raises(ValueError, match="required"):
        export_playlist(settings, db, playlist_id, target)


def test_export_rejects_targets_outside_exports(settings, db):
    playlist_id = create_playlist(db, "Mix")

    with pytest.raises(ValueError, match="must be under"):
        export_playlist(settings, db, playlist_id, "../escape")
    with pytest.raises(ValueError, match="must be under"):
        export_playlist(settings, db, playlist_id, "/tmp/elsewhere")


def test_export_rejects_a_file_as_target(settings, db):
    playlist_id = create_playlist(db, "Mix")
    settings.exports_dir.mkdir(parents=True)
    target = settings.exports_dir / "not-a-folder"
    target.write_text("x")

    with pytest.raises(ValueError, match="not a directory"):
        export_playlist(settings, db, playlist_id, "not-a-folder")


def test_export_unknown_playlist_raises(settings, db):
    with pytest.raises(LookupError):
        export_playlist(settings, db, ObjectId(), "mix")
