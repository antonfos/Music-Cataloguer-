import mongomock

from app import __main__ as cli
from app.config import Settings
from app.tags import TrackTags


def fake_read_tags(path):
    return (
        TrackTags(
            title=path.stem,
            artist="Artist",
            album=None,
            year=None,
            genre=None,
            track=None,
        ),
        10.0,
    )


def test_cli_scan_adds_files(tmp_path, monkeypatch):
    music_root = tmp_path / "music"
    inbox = music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "song.mp3").write_bytes(b"x")

    settings = Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost:27017",
        db_name="cli_test",
        music_root=music_root,
    )
    client = mongomock.MongoClient()

    monkeypatch.setattr(cli, "get_settings", lambda: settings)
    monkeypatch.setattr(cli, "create_client", lambda uri: client)
    monkeypatch.setattr(cli, "missing_binaries", list)
    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp")

    assert cli.main(["scan", str(inbox)]) == 0
    assert client["cli_test"].files.count_documents({}) == 1


def test_cli_reports_missing_binaries(tmp_path, monkeypatch):
    monkeypatch.setattr(cli, "missing_binaries", lambda: ["fpcalc"])

    assert cli.main(["scan", str(tmp_path)]) == 1
