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


def test_scan_page_has_a_folder_picker(client):
    response = client.get("/scan")

    assert 'id="browse-folders"' in response.text
    assert 'id="folder-picker"' in response.text
    assert "/static/scan.js" in response.text


def test_scan_page_defaults_to_the_music_library(client, settings):
    library = settings.music_root.parent / "Music"
    library.mkdir()
    settings.music_library = library

    response = client.get("/scan")

    assert response.status_code == 200
    assert f'value="{library}"' in response.text
    assert f'data-library="{library}"' in response.text
    assert 'id="picker-library"' in response.text


def test_scan_page_omits_the_library_shortcut_without_a_library(client):
    response = client.get("/scan")

    assert 'id="picker-library"' not in response.text
    assert "data-library" not in response.text


def test_browse_defaults_to_music_root(client, settings):
    root = settings.music_root
    (root / "inbox").mkdir(parents=True)
    (root / "notes.txt").write_text("x")

    response = client.get("/scan/browse")

    assert response.status_code == 200
    data = response.json()
    assert data["path"] == str(root.resolve())
    assert data["root"] == str(root.resolve())
    assert data["library"] is None
    assert data["parent"] == str(root.parent.resolve())
    assert data["directories"] == [
        {"name": "inbox", "path": str((root / "inbox").resolve())}
    ]


def test_browse_defaults_to_the_music_library(client, settings):
    library = settings.music_root.parent / "Music"
    (library / "album").mkdir(parents=True)
    settings.music_library = library

    response = client.get("/scan/browse")

    assert response.status_code == 200
    data = response.json()
    assert data["path"] == str(library.resolve())
    assert data["library"] == str(library.resolve())
    assert [item["name"] for item in data["directories"]] == ["album"]


def test_browse_navigates_and_hides_output_folders(client, settings):
    root = settings.music_root
    for name in ("repo", "trash", "duplicates", "exports", "inbox", "other"):
        (root / name).mkdir(parents=True)
    (root / "other" / "nested").mkdir()

    top = client.get("/scan/browse").json()
    nested = client.get("/scan/browse", params={"path": str(root / "other")}).json()

    assert [item["name"] for item in top["directories"]] == ["inbox", "other"]
    assert nested["path"] == str((root / "other").resolve())
    assert nested["parent"] == str(root.resolve())
    assert [item["name"] for item in nested["directories"]] == ["nested"]


def test_browse_rejects_a_file(client, settings):
    root = settings.music_root
    root.mkdir(parents=True)
    file = root / "song.mp3"
    file.write_text("x")

    response = client.get("/scan/browse", params={"path": str(file)})

    assert response.status_code == 400
    assert "not a directory" in response.json()["error"]


def test_browse_allows_a_folder_outside_music_root(client, settings):
    outside = settings.music_root.parent / "outside"
    (outside / "album").mkdir(parents=True)

    response = client.get("/scan/browse", params={"path": str(outside)})

    assert response.status_code == 200
    data = response.json()
    assert data["path"] == str(outside.resolve())
    assert [item["name"] for item in data["directories"]] == ["album"]


def test_scan_accepts_folder_outside_music_root(client, settings, db, monkeypatch):
    outside = settings.music_root.parent / "elsewhere"
    outside.mkdir()
    (outside / "song.mp3").write_bytes(b"x")

    monkeypatch.setattr("app.scan.read_tags", fake_read_tags)
    monkeypatch.setattr("app.scan.fingerprint", lambda path: "fp")

    class ImmediateThread:
        def __init__(self, target, args, daemon):
            self.target = target
            self.args = args

        def start(self):
            self.target(*self.args)

    monkeypatch.setattr("app.web.routes.Thread", ImmediateThread)

    response = client.post("/scan", data={"root": str(outside)}, follow_redirects=False)

    assert response.status_code == 303
    scan = db.scans.find_one()
    assert scan["added"] == 1
    assert scan["root"] == str(outside.resolve())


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
