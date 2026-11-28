from datetime import UTC, datetime

import pytest
from bson import ObjectId

from app.web.streaming import parse_range

DATA = b"0123456789"


def add_track(settings, db, data=DATA, path=None):
    path = path or settings.repo_dir / "Artist" / "Artist - Song.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)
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
            "size": len(data),
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_parse_range_handles_common_forms():
    assert parse_range(None, 10) is None
    assert parse_range("bytes=0-3", 10) == (0, 3)
    assert parse_range("bytes=5-", 10) == (5, 9)
    assert parse_range("bytes=-3", 10) == (7, 9)
    assert parse_range("bytes=0-99", 10) == (0, 9)


@pytest.mark.parametrize(
    "value",
    ["items=0-1", "bytes=abc", "bytes=10-", "bytes=4-2", "bytes=-0"],
)
def test_parse_range_rejects_invalid_forms(value):
    with pytest.raises(ValueError):
        parse_range(value, 10)


def test_parse_range_uses_the_first_of_multiple_ranges():
    assert parse_range("bytes=0-1,3-4", 10) == (0, 1)


def test_stream_full_file(client, settings, db):
    track_id = add_track(settings, db)

    response = client.get(f"/tracks/{track_id}/stream")

    assert response.status_code == 200
    assert response.content == DATA
    assert response.headers["accept-ranges"] == "bytes"
    assert response.headers["content-length"] == "10"
    assert response.headers["content-type"] == "audio/mpeg"


def test_stream_range_returns_206(client, settings, db):
    track_id = add_track(settings, db)

    response = client.get(
        f"/tracks/{track_id}/stream",
        headers={"Range": "bytes=2-5"},
    )

    assert response.status_code == 206
    assert response.content == b"2345"
    assert response.headers["content-range"] == "bytes 2-5/10"
    assert response.headers["content-length"] == "4"
    assert response.headers["accept-ranges"] == "bytes"


def test_stream_open_ended_and_suffix_ranges(client, settings, db):
    track_id = add_track(settings, db)

    open_ended = client.get(
        f"/tracks/{track_id}/stream",
        headers={"Range": "bytes=7-"},
    )
    suffix = client.get(
        f"/tracks/{track_id}/stream",
        headers={"Range": "bytes=-3"},
    )

    assert (open_ended.status_code, open_ended.content) == (206, b"789")
    assert (suffix.status_code, suffix.content) == (206, b"789")


def test_stream_invalid_range_returns_416(client, settings, db):
    track_id = add_track(settings, db)

    response = client.get(
        f"/tracks/{track_id}/stream",
        headers={"Range": "bytes=20-30"},
    )

    assert response.status_code == 416
    assert response.headers["content-range"] == "bytes */10"


def test_stream_unknown_track_returns_404(client):
    assert client.get("/tracks/not-an-id/stream").status_code == 404
    assert client.get(f"/tracks/{ObjectId()}/stream").status_code == 404


def test_stream_missing_file_returns_404(client, settings, db):
    track_id = add_track(settings, db)
    (settings.repo_dir / "Artist" / "Artist - Song.mp3").unlink()

    assert client.get(f"/tracks/{track_id}/stream").status_code == 404
