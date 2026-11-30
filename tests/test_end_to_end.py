from pathlib import Path

import pytest

from app.checks import missing_binaries
from app.transcode import transcode_to_mp3

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


class ImmediateThread:
    def __init__(self, target, args, daemon):
        self.target = target
        self.args = args

    def start(self):
        self.target(*self.args)


@pytest.fixture
def immediate_thread(monkeypatch):
    monkeypatch.setattr("app.web.routes.Thread", ImmediateThread)


def test_scan_import_dedupe_and_export_flow(
    client, settings, db, make_audio, immediate_thread
):
    inbox = settings.music_root / "inbox"
    make_audio(inbox / "one.mp3", "One", "Artist A", track="1", frequency=440)
    make_audio(inbox / "two.mp3", "Two", "Artist B", track="1", frequency=880, duration=7)
    transcode_to_mp3(inbox / "two.mp3", inbox / "two2.mp3")

    scan = client.post("/scan", data={"root": str(inbox)}, follow_redirects=False)
    assert scan.status_code == 303
    assert db.files.count_documents({}) == 3
    assert db.files.count_documents({"status": "pending"}) == 3

    by_filename = {document["filename"]: document for document in db.files.find()}
    file_ids = [
        str(by_filename[name]["_id"])
        for name in ("one.mp3", "two.mp3", "two2.mp3")
    ]
    imported = client.post(
        "/import",
        data={
            "file_ids": file_ids,
            "original_policy": "keep",
        },
        follow_redirects=False,
    )
    assert imported.status_code == 303
    job_location = imported.headers["location"]
    assert job_location.startswith("/import/")

    results = client.get(f"{job_location}/results")
    assert results.status_code == 200
    assert "3 file(s) processed" in results.text
    assert "imported" in results.text
    assert "duplicate" in results.text

    assert db.tracks.count_documents({}) == 2
    assert db.files.count_documents({"status": "imported"}) == 2
    assert db.files.count_documents({"status": "duplicate"}) == 1
    assert (inbox / "one.mp3").exists()
    assert (inbox / "two.mp3").exists()
    assert (inbox / "two2.mp3").exists()

    duplicate_page = client.get("/duplicates")
    assert duplicate_page.status_code == 200
    assert "two2.mp3" in duplicate_page.text

    duplicate = db.files.find_one({"status": "duplicate"})
    resolved = client.post(
        "/duplicates/resolve",
        data={"fingerprint": duplicate["fingerprint"], "action": "trash"},
    )
    assert resolved.status_code == 200
    assert not (inbox / "two2.mp3").exists()
    assert (settings.trash_dir / "inbox" / "two2.mp3").exists()
    assert db.tracks.count_documents({}) == 2
    assert client.get("/duplicates").text.count("two2.mp3") == 0

    by_title = {track["title"]: track for track in db.tracks.find()}
    playlist = client.post("/playlists", data={"name": "E2E Mix"}, follow_redirects=False)
    assert playlist.status_code == 303
    playlist_location = playlist.headers["location"]

    added = client.post(
        f"{playlist_location}/tracks",
        data={
            "track_ids": [
                str(by_title["Two"]["_id"]),
                str(by_title["One"]["_id"]),
            ]
        },
        follow_redirects=False,
    )
    assert added.status_code == 303
    detail = client.get(playlist_location)
    assert "E2E Mix" in detail.text
    assert detail.text.index("Two") < detail.text.index("One")
    assert "Artist B" in detail.text
    assert "Artist A" in detail.text

    exported = client.post(f"{playlist_location}/export", data={"target": "e2e-mix"})
    assert exported.status_code == 200
    assert "Artist B - Two.mp3" in exported.text
    assert "Artist A - One.mp3" in exported.text

    target = settings.exports_dir / "e2e-mix"
    assert (target / "Artist B - Two.mp3").read_bytes() == Path(
        by_title["Two"]["path"]
    ).read_bytes()
    assert (target / "Artist A - One.mp3").read_bytes() == Path(
        by_title["One"]["path"]
    ).read_bytes()
    lines = (target / "E2E Mix.m3u8").read_text(encoding="utf-8").splitlines()
    assert lines == [
        "#EXTM3U",
        "#EXTINF:7,Artist B - Two",
        "Artist B - Two.mp3",
        "#EXTINF:5,Artist A - One",
        "Artist A - One.mp3",
    ]

    library = client.get("/library", params={"q": "Artist B"})
    assert library.status_code == 200
    assert "Two" in library.text
    assert "One" not in library.text
