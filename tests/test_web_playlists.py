from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId

from app.playlists import create_playlist


def add_track(settings, db, title="Song", artist="Artist", data=None):
    path = settings.repo_dir / artist / f"{artist} - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data or f"audio-{title}".encode())
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": f"fp-{artist}-{title}",
            "title": title,
            "artist": artist,
            "album": "Album",
            "year": 2000,
            "genre": "Rock",
            "track": 1,
            "duration": 65.0,
            "bitrate": 192,
            "format": "mp3",
            "path": str(path),
            "size": path.stat().st_size,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_playlists_page_lists_empty_state(client):
    response = client.get("/playlists")

    assert response.status_code == 200
    assert "Create playlist" in response.text
    assert "No playlists yet." in response.text


def test_create_playlist_redirects_to_detail(client, db):
    response = client.post("/playlists", data={"name": "Late Night"}, follow_redirects=False)

    assert response.status_code == 303
    playlist = db.playlists.find_one({"name": "Late Night"})
    assert response.headers["location"] == f"/playlists/{playlist['_id']}"

    detail = client.get(response.headers["location"])
    assert detail.status_code == 200
    assert "Late Night" in detail.text
    assert "No tracks yet" in detail.text


def test_create_playlist_rejects_a_duplicate_name(client):
    client.post("/playlists", data={"name": "Late Night"})

    response = client.post("/playlists", data={"name": "Late Night"})

    assert response.status_code == 400
    assert "already exists" in response.text


def test_create_playlist_rejects_an_empty_name(client):
    response = client.post("/playlists", data={"name": "  "})

    assert response.status_code == 400
    assert "required" in response.text


def test_playlist_detail_returns_404_for_unknown_or_invalid_ids(client):
    assert client.get("/playlists/not-an-id").status_code == 404
    assert client.get(f"/playlists/{ObjectId()}").status_code == 404


def test_playlist_detail_shows_tracks_and_queue(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    track_id = add_track(settings, db, "Blue in Green", "Miles Davis")
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [track_id]}})

    response = client.get(f"/playlists/{playlist_id}")

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Miles Davis" in response.text
    assert "Play playlist" in response.text
    assert f"/tracks/{track_id}/stream" in response.text


def test_playlist_search_shows_addable_tracks(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    add_track(settings, db, "Blue in Green", "Miles Davis")

    response = client.get(f"/playlists/{playlist_id}", params={"q": "miles"})

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Add selected" in response.text


def test_playlist_search_marks_tracks_already_added(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    track_id = add_track(settings, db, "Blue in Green", "Miles Davis")
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [track_id]}})

    response = client.get(f"/playlists/{playlist_id}", params={"q": "miles"})

    assert "Added" in response.text
    assert f'name="track_ids" value="{track_id}"' not in response.text


def test_add_tracks_through_the_web(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")

    response = client.post(
        f"/playlists/{playlist_id}/tracks",
        data={"track_ids": [str(one), str(two)]},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == f"/playlists/{playlist_id}"
    assert db.playlists.find_one({"_id": playlist_id})["track_ids"] == [one, two]


def test_add_tracks_ignores_invalid_ids(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")

    response = client.post(
        f"/playlists/{playlist_id}/tracks",
        data={"track_ids": ["not-an-id", str(one)]},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert db.playlists.find_one({"_id": playlist_id})["track_ids"] == [one]


def test_add_tracks_to_unknown_playlist_returns_404(client, settings, db):
    one = add_track(settings, db, "One")

    response = client.post(
        f"/playlists/{ObjectId()}/tracks",
        data={"track_ids": [str(one)]},
    )

    assert response.status_code == 404


def test_remove_and_move_tracks_through_the_web(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    one = add_track(settings, db, "One")
    two = add_track(settings, db, "Two")
    three = add_track(settings, db, "Three")
    db.playlists.update_one(
        {"_id": playlist_id},
        {"$set": {"track_ids": [one, two, three]}},
    )

    move = client.post(
        f"/playlists/{playlist_id}/tracks/{three}/move",
        data={"direction": "up"},
        follow_redirects=False,
    )
    assert move.status_code == 303
    assert db.playlists.find_one({"_id": playlist_id})["track_ids"] == [one, three, two]

    remove = client.post(
        f"/playlists/{playlist_id}/tracks/{one}/remove",
        follow_redirects=False,
    )
    assert remove.status_code == 303
    assert db.playlists.find_one({"_id": playlist_id})["track_ids"] == [three, two]


def test_move_track_rejects_an_unknown_direction(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    track_id = add_track(settings, db, "One")
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [track_id]}})

    response = client.post(
        f"/playlists/{playlist_id}/tracks/{track_id}/move",
        data={"direction": "sideways"},
    )

    assert response.status_code == 400


def test_rename_playlist_through_the_web(client, db):
    playlist_id = create_playlist(db, "Old")

    response = client.post(
        f"/playlists/{playlist_id}/rename",
        data={"name": "New Name"},
        follow_redirects=False,
    )

    assert response.status_code == 303
    assert response.headers["location"] == f"/playlists/{playlist_id}"
    assert db.playlists.find_one({"_id": playlist_id})["name"] == "New Name"


def test_rename_playlist_to_a_taken_name_shows_an_error(client, db):
    create_playlist(db, "Taken")
    playlist_id = create_playlist(db, "Mine")

    response = client.post(f"/playlists/{playlist_id}/rename", data={"name": "Taken"})

    assert response.status_code == 400
    assert "already exists" in response.text
    assert db.playlists.find_one({"_id": playlist_id})["name"] == "Mine"


def test_delete_playlist_through_the_web(client, db):
    playlist_id = create_playlist(db, "Gone")

    response = client.post(f"/playlists/{playlist_id}/delete", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/playlists"
    assert db.playlists.find_one({"_id": playlist_id}) is None


def test_playlist_lists_missing_tracks(client, db):
    playlist_id = create_playlist(db, "Mix")
    missing = ObjectId()
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [missing]}})

    response = client.get(f"/playlists/{playlist_id}")

    assert response.status_code == 200
    assert "no longer in the catalog" in response.text
    assert str(missing) in response.text


def test_export_through_the_web(client, settings, db):
    playlist_id = create_playlist(db, "Late Night")
    one = add_track(settings, db, "One", "Artist A", data=b"one")
    two = add_track(settings, db, "Two", "Artist B", data=b"two")
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [two, one]}})

    response = client.post(
        f"/playlists/{playlist_id}/export",
        data={"target": "late-night"},
    )

    assert response.status_code == 200
    assert "Export complete" in response.text
    assert "late-night" in response.text
    assert "Late Night.m3u8" in response.text
    assert "Artist B - Two.mp3" in response.text

    target = settings.exports_dir / "late-night"
    assert (target / "Artist B - Two.mp3").read_bytes() == b"two"
    assert (target / "Artist A - One.mp3").read_bytes() == b"one"
    assert (target / "Late Night.m3u8").is_file()


def test_export_reports_missing_files_on_the_page(client, settings, db):
    playlist_id = create_playlist(db, "Mix")
    present = add_track(settings, db, "Present")
    gone = add_track(settings, db, "Gone")
    db.playlists.update_one({"_id": playlist_id}, {"$set": {"track_ids": [present, gone]}})
    Path(db.tracks.find_one({"_id": gone})["path"]).unlink()

    response = client.post(
        f"/playlists/{playlist_id}/export",
        data={"target": "mix"},
    )

    assert response.status_code == 200
    assert "Missing tracks" in response.text
    assert "Gone (file missing)" in response.text


def test_export_rejects_a_target_outside_exports(client, db):
    playlist_id = create_playlist(db, "Mix")

    response = client.post(
        f"/playlists/{playlist_id}/export",
        data={"target": "../escape"},
    )

    assert response.status_code == 400
    assert "must be under" in response.text


def test_export_unknown_playlist_returns_404(client):
    response = client.post(
        f"/playlists/{ObjectId()}/export",
        data={"target": "mix"},
    )

    assert response.status_code == 404
