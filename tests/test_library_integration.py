import pytest

from app.checks import missing_binaries
from app.library import import_files
from app.scan import scan_folder

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def test_real_mp3_is_searchable_and_streams_ranges(client, settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(
        inbox / "song.mp3",
        "Blue in Green",
        "Miles Davis",
        "Kind of Blue",
        "1959",
        "Jazz",
        "1",
    )

    scan = scan_folder(settings, db, inbox)
    assert scan.added == 1

    document = db.files.find_one()
    result = import_files(settings, db, [document["_id"]], original_policy="trash")[0]
    assert result.status == "imported"

    library = client.get("/library", params={"q": "miles"})
    assert "Blue in Green" in library.text
    assert "Miles Davis" in library.text

    track = db.tracks.find_one()
    stream = client.get(
        f"/tracks/{track['_id']}/stream",
        headers={"Range": "bytes=0-1023"},
    )

    assert stream.status_code == 206
    assert len(stream.content) == 1024
    assert stream.headers["content-range"].startswith("bytes 0-1023/")
