import pytest

from app.db import ensure_indexes


def test_track_indexes(db):
    ensure_indexes(db)

    indexes = db.tracks.index_information()

    assert indexes["fingerprint_1"]["key"] == [("fingerprint", 1)]
    assert indexes["fingerprint_1"]["unique"] is True
    assert indexes["path_1"]["unique"] is True
    assert "track_search" in indexes
    assert ("artist", 1) in indexes["artist_1_album_1"]["key"]


def test_file_and_playlist_indexes(db):
    ensure_indexes(db)

    assert db.files.index_information()["path_1"]["unique"] is True
    assert "fingerprint_1" in db.files.index_information()
    assert "status_1" in db.files.index_information()
    assert "scan_id_1" in db.files.index_information()
    assert "started_at_-1" in db.scans.index_information()
    assert db.playlists.index_information()["name_1"]["unique"] is True
    assert "updated_at_-1" in db.playlists.index_information()


def test_ensure_indexes_upgrades_a_non_unique_playlist_name_index(db):
    db.playlists.create_index("name")

    ensure_indexes(db)

    assert db.playlists.index_information()["name_1"]["unique"] is True


def test_ensure_indexes_refuses_duplicate_playlist_names(db):
    db.playlists.create_index("name")
    db.playlists.insert_many([{"name": "Same"}, {"name": "Same"}])

    with pytest.raises(RuntimeError, match="duplicate names"):
        ensure_indexes(db)


def test_ensure_indexes_is_idempotent(db):
    ensure_indexes(db)
    before = db.tracks.index_information()

    ensure_indexes(db)

    assert db.tracks.index_information() == before
