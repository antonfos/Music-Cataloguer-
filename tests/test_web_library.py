from datetime import UTC, datetime

from bson import ObjectId


def add_track(
    settings,
    db,
    title="Song",
    artist="Artist",
    album="Album",
    genre="Rock",
    year=2000,
    track=1,
):
    path = settings.repo_dir / artist / f"{artist} - {title}.mp3"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x" * 100)
    now = datetime.now(UTC)
    return db.tracks.insert_one(
        {
            "fingerprint": f"fp-{title}-{artist}",
            "title": title,
            "artist": artist,
            "album": album,
            "year": year,
            "genre": genre,
            "track": track,
            "duration": 65.0,
            "bitrate": 192,
            "format": "mp3",
            "path": str(path),
            "size": 100,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id


def test_library_lists_tracks_and_filter_options(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "So What", "Miles Davis", "Kind of Blue", "Jazz", 1959)

    response = client.get("/library")

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "So What" in response.text
    assert "2 track(s)" in response.text
    assert "Miles Davis" in response.text
    assert "Kind of Blue" in response.text
    assert "Jazz" in response.text
    assert "1959" in response.text
    assert "1:05" in response.text


def test_library_searches_and_filters(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    search = client.get("/library", params={"q": "miles"})
    filtered = client.get("/library", params={"genre": "Pop", "year": 2001})
    empty = client.get("/library", params={"q": "nothing"})

    assert "Blue in Green" in search.text
    assert "Other" not in search.text
    assert "Other" in filtered.text
    assert "Blue in Green" not in filtered.text
    assert "No tracks match" in empty.text


def test_library_accepts_empty_filter_values(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)

    response = client.get(
        "/library",
        params={
            "q": "",
            "artist": "",
            "album": "",
            "genre": "",
            "year": "",
            "page": "",
        },
    )

    assert response.status_code == 200
    assert "Blue in Green" in response.text


def test_library_filters_by_artist(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    response = client.get("/library", params={"artist": "Miles Davis"})

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Other" not in response.text
    assert 'value="Miles Davis" selected' in response.text


def test_library_filters_by_album(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    response = client.get("/library", params={"album": "Kind of Blue"})

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Other" not in response.text
    assert 'value="Kind of Blue" selected' in response.text


def test_library_filters_by_genre(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    response = client.get("/library", params={"genre": "Jazz"})

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Other" not in response.text
    assert 'value="Jazz" selected' in response.text


def test_library_filters_by_year(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    response = client.get("/library", params={"year": "1959"})

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "Other" not in response.text
    assert 'value="1959" selected' in response.text


def test_library_combines_search_and_filters(client, settings, db):
    add_track(settings, db, "Blue in Green", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "So What", "Miles Davis", "Kind of Blue", "Jazz", 1959)
    add_track(settings, db, "Other", "Someone Else", "Different", "Pop", 2001)

    response = client.get(
        "/library",
        params={
            "q": "green",
            "artist": "Miles Davis",
            "album": "Kind of Blue",
            "genre": "Jazz",
            "year": "1959",
        },
    )

    assert response.status_code == 200
    assert "Blue in Green" in response.text
    assert "So What" not in response.text
    assert "Other" not in response.text


def test_library_rejects_an_invalid_year_without_json(client, settings, db):
    add_track(settings, db)

    response = client.get("/library", params={"year": "not-a-year"})

    assert response.status_code == 200
    assert "Year must be a whole number." in response.text
    assert "Song" in response.text


def test_library_filter_selects_submit_the_form(client):
    response = client.get("/library")

    for field in ("artist", "album", "genre", "year"):
        assert (
            f'name="{field}" class="field" onchange="this.form.submit()"'
            in response.text
        )


def test_library_paginates(client, settings, db):
    for index in range(51):
        add_track(settings, db, f"Song {index:02d}", "Artist", track=index)

    first = client.get("/library")
    second = client.get("/library", params={"page": 2})

    assert "51 track(s). Page 1 of 2." in first.text
    assert "Song 00" in first.text
    assert "Song 50" not in first.text
    assert "51 track(s). Page 2 of 2." in second.text
    assert "Song 50" in second.text


def test_track_detail_shows_metadata_and_player(client, settings, db):
    track_id = add_track(settings, db)

    response = client.get(f"/tracks/{track_id}")

    assert response.status_code == 200
    assert "Song" in response.text
    assert "Artist" in response.text
    assert "192 kbps" in response.text
    assert "Play" in response.text
    assert "Remove from catalog" in response.text
    assert f"/tracks/{track_id}/stream" in response.text


def test_track_detail_returns_404_for_unknown_track(client):
    assert client.get("/tracks/not-an-id").status_code == 404
    assert client.get(f"/tracks/{ObjectId()}").status_code == 404


def test_track_detail_reports_a_missing_file(client, settings, db):
    track_id = add_track(settings, db)
    (settings.repo_dir / "Artist" / "Artist - Song.mp3").unlink()

    response = client.get(f"/tracks/{track_id}")

    assert response.status_code == 200
    assert "missing from the repository" in response.text
    assert 'data-track-index="0"' not in response.text


def test_delete_track_keeps_the_file_and_redirects(client, settings, db):
    track_id = add_track(settings, db)

    response = client.post(f"/tracks/{track_id}/delete", follow_redirects=False)

    assert response.status_code == 303
    assert response.headers["location"] == "/library?removed=1"
    assert db.tracks.find_one({"_id": track_id}) is None
    assert (settings.repo_dir / "Artist" / "Artist - Song.mp3").is_file()


def test_library_shows_the_removed_message(client):
    response = client.get("/library?removed=1")

    assert response.status_code == 200
    assert "Track removed from the catalog" in response.text


def test_delete_track_is_blocked_by_a_playlist(client, settings, db):
    track_id = add_track(settings, db)
    db.playlists.insert_one({"name": "Late Night", "track_ids": [track_id]})

    response = client.post(f"/tracks/{track_id}/delete")

    assert response.status_code == 409
    assert "Late Night" in response.text
    assert db.tracks.find_one({"_id": track_id}) is not None
