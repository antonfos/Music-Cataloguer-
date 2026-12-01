from pathlib import Path

import pytest
from mutagen.flac import FLAC, Picture
from mutagen.mp3 import MP3

from app.checks import missing_binaries
from app.library import import_files
from app.scan import scan_folder
from app.transcode import probe_audio

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(bool(missing_binaries()), reason="ffmpeg and fpcalc are required"),
]


def add_broken_cover(path):
    audio = FLAC(path)
    picture = Picture()
    picture.type = 3
    picture.mime = "image/jpeg"
    picture.desc = ""
    picture.data = b"not a jpeg"
    audio.add_picture(picture)
    audio.save()


def test_flac_with_broken_cover_art_is_imported(settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    source = inbox / "cover.flac"
    make_audio(source, "Song", "Artist")
    add_broken_cover(source)

    scan_folder(settings, db, inbox)
    document = db.files.find_one()
    result = import_files(settings, db, [document["_id"]], original_policy="keep")[0]

    destination = settings.repo_dir / "Artist" / "Artist - Song.mp3"
    assert result.status == "imported", result.message
    assert Path(result.path) == destination
    assert destination.exists()
    assert source.exists()

    codec, bitrate = probe_audio(destination)
    assert codec == "mp3"
    assert 180 <= bitrate <= 200


def test_flac_is_transcoded_with_clean_tags(settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(
        inbox / "song.flac",
        "  Song  ",
        "Artist",
        "Album",
        "1999",
        "Rock",
        "3",
        comment="remove me",
    )
    scan_folder(settings, db, inbox)
    document = db.files.find_one()

    result = import_files(settings, db, [document["_id"]], original_policy="trash")[0]

    destination = settings.repo_dir / "Artist" / "Artist - Song.mp3"
    assert result.status == "imported", result.message
    assert Path(result.path) == destination
    assert destination.exists()
    assert not (inbox / "song.flac").exists()
    assert (settings.trash_dir / "inbox" / "song.flac").exists()

    codec, bitrate = probe_audio(destination)
    assert codec == "mp3"
    assert 180 <= bitrate <= 200

    audio = MP3(destination)
    assert audio.tags["TIT2"].text == ["Song"]
    assert audio.tags["TPE1"].text == ["Artist"]
    assert audio.tags["TALB"].text == ["Album"]
    assert str(audio.tags["TDRC"].text[0]) == "1999"
    assert audio.tags["TCON"].text == ["Rock"]
    assert audio.tags["TRCK"].text == ["3"]
    assert not audio.tags.getall("COMM")

    track = db.tracks.find_one()
    assert track["fingerprint"] == document["fingerprint"]
    assert track["path"] == str(destination)
    assert track["bitrate"] == bitrate
    assert track["duration"] == document["duration"]


def test_mp3_is_copied_without_reencoding(settings, db, make_audio):
    inbox = settings.music_root / "inbox"
    make_audio(
        inbox / "copy.mp3",
        "Copy",
        "Artist",
        "Album",
        "2000",
        "Pop",
        "1",
        comment="remove me",
        bitrate="128k",
    )
    scan_folder(settings, db, inbox)
    document = db.files.find_one()

    result = import_files(settings, db, [document["_id"]], original_policy="delete")[0]

    destination = settings.repo_dir / "Artist" / "Artist - Copy.mp3"
    assert result.status == "imported", result.message
    assert Path(result.path) == destination
    assert not (inbox / "copy.mp3").exists()

    codec, bitrate = probe_audio(destination)
    assert codec == "mp3"
    assert bitrate == 128

    audio = MP3(destination)
    assert audio.tags["TIT2"].text == ["Copy"]
    assert not audio.tags.getall("COMM")
