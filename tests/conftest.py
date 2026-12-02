import subprocess

import mongomock
import pytest
from fastapi.testclient import TestClient
from mutagen.easyid3 import EasyID3
from mutagen.flac import FLAC
from mutagen.id3 import COMM
from mutagen.mp3 import MP3

from app.config import Settings
from app.web.routes import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost:27017",
        db_name="music_catalog_test",
        music_root=tmp_path / "music",
        music_library=None,
    )


@pytest.fixture
def db():
    return mongomock.MongoClient().music_catalog_test


class ImmediateThread:
    def __init__(self, target, args, daemon):
        self.target = target
        self.args = args
        self.daemon = daemon

    def start(self):
        self.target(*self.args)


@pytest.fixture
def immediate_thread(monkeypatch):
    monkeypatch.setattr("app.web.routes.Thread", ImmediateThread)


@pytest.fixture
def client(settings, db):
    app = create_app(settings=settings, db=db, verify_binaries=False)
    with TestClient(app) as test_client:
        yield test_client


@pytest.fixture
def make_audio():
    def _make(
        path,
        title,
        artist,
        album="Album",
        year="2000",
        genre="Rock",
        track="1",
        comment=None,
        bitrate=None,
        frequency=440,
        duration=5,
    ):
        path.parent.mkdir(parents=True, exist_ok=True)
        command = [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={frequency}:duration={duration}",
        ]
        if path.suffix == ".mp3" and bitrate:
            command += ["-b:a", bitrate]
        command.append(str(path))
        subprocess.run(command, check=True)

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
            if comment is not None:
                audio = MP3(path)
                audio.tags.add(COMM(encoding=3, lang="eng", desc="", text=comment))
                audio.save()
        else:
            if comment is not None:
                tags["comment"] = comment
            tags.save()

    return _make
