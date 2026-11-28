from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.catalog import (
    TrackInPlaylistError,
    delete_track,
    filter_options,
    get_track,
    search_tracks,
)


def add_track(
    settings,
    db,
    title="Song",
    artist="Artist",
    album="Album",
    genre="Rock",
    year=2000,
    track=1,
    path=None,
):
    path = path or settings.repo_dir / artist / f"{artist} - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 100)
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": f"fp-{title}-{artist}",
            "title": title,
            "artist": artist,
            "album": album,
            "year": year,
            "genre": genre,
            "track": track,
            "duration": 65.0,
            "bitrate": 192,
            "format": "mp3",
            "path": str(path),
            "size": 100,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_search_matches_title_artist_and_album(settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "So What", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    assert [track["title"] for track in search_tracks(db, q="green").tracks] == [
        "Blue in Green"
    ]
    assert len(search_tracks(db, q="miles").tracks) == 2
    assert [track["title"] for track in search_tracks(db, q="kind of").tracks] == [
        "Blue in Green",
        "So What",
    ]


def test_search_escapes_regex_characters(settings, db):
    add_track(settings, db, "A.B", "Artist")
    add_track(settings, db, "AXB", "Artist")

    assert [track["title"] for track in search_tracks(db, q="A.B").tracks] == ["A.B"]


def test_filters_narrow_results(settings, db):
    add_track(settings, db, "One", "Artist A", "Album A", "Jazz", 1999)
    add_track(settings, db, "Two", "Artist B", "Album B", "Rock", 2001)

    assert [track["title"] for track in search_tracks(db, artist="Artist A").tracks] == ["One"]
    assert [track["title"] for track in search_tracks(db, album="Album B").tracks] == ["Two"]
    assert [track["title"] for track in search_tracks(db, genre="Jazz").tracks] == ["One"]
    assert [track["title"] for track in search_tracks(db, year=2001).tracks] == ["Two"]
    assert search_tracks(db, artist="Artist A", genre="Rock").total == 0


def test_search_is_sorted_and_paginated(settings, db):
    for index in range(5):
        add_track(settings, db, f"Song {index}", "Artist", track=index)

    first = search_tracks(db, page=1, page_size=2)
    second = search_tracks(db, page=2, page_size=2)
    last = search_tracks(db, page=3, page_size=2)

    assert (first.total, first.pages, first.page) == (5, 3, 1)
    assert [track["title"] for track in first.tracks] == ["Song 0", "Song 1"]
    assert [track["title"] for track in second.tracks] == ["Song 2", "Song 3"]
    assert [track["title"] for track in last.tracks] == ["Song 4"]


def test_page_is_clamped_to_the_last_page(settings, db):
    add_track(settings, db, "Only", "Artist")

    result = search_tracks(db, page=99, page_size=2)

    assert result.page == 1
    assert result.total == 1


def test_filter_options_are_sorted(settings, db):
    add_track(settings, db, "One", "Artist B", "Album B", "Rock", 2001)
    add_track(settings, db, "Two", "Artist A", "Album A", "Jazz", 1999)

    options = filter_options(db)

    assert options["artists"] == ["Artist A", "Artist B"]
    assert options["albums"] == ["Album A", "Album B"]
    assert options["genres"] == ["Jazz", "Rock"]
    assert options["years"] == [2001, 1999]


def test_get_track(settings, db):
    track_id = add_track(settings, db)

    assert get_track(db, track_id)["title"] == "Song"
    assert get_track(db, ObjectId()) is None


def test_delete_track_keeps_the_file(settings, db):
    track_id = add_track(settings, db)
    track = db.tracks.find_one({"_id": track_id})

    delete_track(db, track_id)

    assert db.tracks.find_one({"_id": track_id}) is None
    assert (settings.repo_dir / "Artist" / "Artist - Song.mp3").is_file()
    assert track["path"].endswith("Artist - Song.mp3")


def test_delete_track_clears_file_references(settings, db):
    track_id = add_track(settings, db)
    file_id = db.files.insert_one(
        {"track_id": track_id, "duplicate_of": track_id, "path": "/tmp/x"}
    ).inserted_id

    delete_track(db, track_id)

    document = db.files.find_one({"_id": file_id})
    assert document["track_id"] is None
    assert document["duplicate_of"] is None


def test_delete_track_is_blocked_by_a_playlist(settings, db):
    track_id = add_track(settings, db)
    db.playlists.insert_one({"name": "Late Night", "track_ids": [track_id]})

    with pytest.raises(TrackInPlaylistError) as error:
        delete_track(db, track_id)

    assert error.value.playlists == ["Late Night"]
    assert db.tracks.find_one({"_id": track_id}) is not None


def test_delete_unknown_track_raises(settings, db):
    with pytest.raises(LookupError):
        delete_track(db, ObjectId())
