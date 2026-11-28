from app.tags import TrackTags


def fake_read_tags(path):
    return (
        TrackTags(
            title=path.stem,
            artist="Artist",
            album="Album",
            year=2000,
            genre="Rock",
            track=1,
        ),
        42.0,
    )


def test_root_redirects_to_library(client):
    response = client.get("/", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/library"


def test_scan_page_shows_form(client):
    response = client.get("/scan")

    assert response.status_code == 200
    assert "Start scan" in response.text


def test_scan_rejects_folder_outside_music_root(client, settings):
    outside = settings.music_root.parent / "elsewhere"
    outside.mkdir()

    response = client.post("/scan", data={"root": str(outside)})

    assert response.status_code == 400
    assert "must be under" in response.text


def test_scan_runs_and_redirects_to_detail(client, settings, db, monkeypatch):
    inbox = settings.music_root / "inbox"
    inbox.mkdir(parents=True)
    (inbox / "song.mp3").write_bytes(b"x")

    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp")

    class ImmediateThread:
        def __init__(self, target, args, daemon):
            self.target = target
            self.args = args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr("app.web.routes.Thread", ImmediateThread)

    response = client.post("/scan", data={"root": str(inbox)}, follow_redirects=False)

    assert response.status_code == 303
    scan = db.scans.find_one()
    assert scan["status"] == "completed"
    assert scan["added"] == 1

    detail = client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "song.mp3" in detail.text


def test_scan_detail_returns_404_for_unknown_scan(client):
    assert client.get("/scan/not-an-id").status_code == 404
    assert client.get("/scan/66f000000000000000000000").status_code == 404
