from pathlib import Path

import pytest

from app.checks import missing_binaries
from app.library import import_files
from app.playlists import add_tracks, create_playlist, export_playlist
from app.scan import scan_folder

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def test_real_tracks_export_in_playlist_order(client, settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(inbox / "one.mp3", "One", "Artist A", track="1", frequency=440)
    make_audio(inbox / "two.mp3", "Two", "Artist B", track="1", frequency=880, duration=7)

    scan = scan_folder(settings, db, inbox)
    assert scan.added == 2

    file_ids = [document["_id"] for document in db.files.find()]
    results = import_files(settings, db, file_ids, original_policy="keep")
    assert [result.status for result in results] == ["imported", "imported"]

    by_title = {track["title"]: track for track in db.tracks.find()}
    one = by_title["One"]
    two = by_title["Two"]

    playlist_id = create_playlist(db, "Real Mix")
    assert add_tracks(db, playlist_id, [two["_id"], one["_id"]]) == 2

    result = export_playlist(settings, db, playlist_id, "real-mix")

    assert result.copied == ("Artist B - Two.mp3", "Artist A - One.mp3")
    assert result.missing == ()
    assert (result.target / "Artist B - Two.mp3").read_bytes() == Path(two["path"]).read_bytes()
    assert (result.target / "Artist A - One.mp3").read_bytes() == Path(one["path"]).read_bytes()

    lines = result.m3u8.read_text(encoding="utf-8").splitlines()
    assert lines[0] == "#EXTM3U"
    assert lines[2] == "Artist B - Two.mp3"
    assert lines[4] == "Artist A - One.mp3"

    detail = client.get(f"/playlists/{playlist_id}")
    assert detail.status_code == 200
    assert "Play playlist" in detail.text


def test_real_export_reports_a_missing_source_file(settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(inbox / "one.mp3", "One", "Artist A", frequency=440)
    make_audio(inbox / "two.mp3", "Two", "Artist B", frequency=880, duration=7)

    scan_folder(settings, db, inbox)
    import_files(settings, db, [document["_id"] for document in db.files.find()], original_policy="keep")

    by_title = {track["title"]: track for track in db.tracks.find()}
    playlist_id = create_playlist(db, "Broken Mix")
    add_tracks(db, playlist_id, [by_title["One"]["_id"], by_title["Two"]["_id"]])

    Path(by_title["Two"]["path"]).unlink()
    result = export_playlist(settings, db, playlist_id, "broken-mix")

    assert result.copied == ("Artist A - One.mp3",)
    assert result.missing == ("Artist B - Two (file missing)",)
    assert "Two" not in result.m3u8.read_text(encoding="utf-8")
