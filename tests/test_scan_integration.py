import subprocess

import pytest
from mutagen.easyid3 import EasyID3
from mutagen.flac import FLAC

from app.checks import missing_binaries
from app.scan import scan_folder

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def make_audio(path, title, artist, album, year, genre, track):
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            "sine=frequency=440:duration=5",
            str(path),
        ],
        check=True,
    )

    if path.suffix == ".mp3":
        tags = EasyID3()
    else:
        tags = FLAC(path)

    tags["title"] = title
    tags["artist"] = artist
    tags["album"] = album
    tags["date"] = year
    tags["genre"] = genre
    tags["tracknumber"] = track
    if path.suffix == ".mp3":
        tags.save(path)
    else:
        tags.save()


def test_scan_reads_tags_and_fingerprints(settings, db):
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    make_audio(inbox / "alpha.mp3", "Alpha", "Artist A", "Album A", "1999", "Rock", "3")
    make_audio(inbox / "beta.flac", "Beta", "Artist B", "Album B", "2001", "Jazz", "1")
    (inbox / "notes.txt").write_text("ignore")

    repo = settings.music_root / "repo" / "Artist A"
    repo.mkdir(parents=True)
    (repo / "old.mp3").write_bytes(b"not audio")

    result = scan_folder(settings, db, settings.music_root)

    assert (result.added, result.skipped, result.errors, result.unsupported) == (2, 0, 0, 1)

    files = {item["filename"]: item for item in db.files.find()}
    assert set(files) == {"alpha.mp3", "beta.flac"}

    mp3 = files["alpha.mp3"]
    assert mp3["status"] == "pending"
    assert mp3["format"] == "mp3"
    assert mp3["size"] > 0
    assert mp3["fingerprint"]
    assert 4.5 < mp3["duration"] < 5.5
    assert mp3["tags"] == {
        "title": "Alpha",
        "artist": "Artist A",
        "album": "Album A",
        "year": 1999,
        "genre": "Rock",
        "track": 3,
    }

    flac = files["beta.flac"]
    assert flac["status"] == "pending"
    assert flac["format"] == "flac"
    assert flac["tags"]["artist"] == "Artist B"
    assert flac["tags"]["year"] == 2001
    assert flac["fingerprint"]

    again = scan_folder(settings, db, settings.music_root)

    assert (again.added, again.skipped) == (0, 2)
    assert db.files.count_documents({}) == 2
