from app.normalise import (
    NormalisedTags,
    artist_folder,
    clean,
    normalise_tags,
    sanitise_component,
    track_filename,
)
from app.tags import TrackTags


def test_clean_collapses_whitespace():
    assert clean("  A   B  ") == "A B"
    assert clean("   ") is None
    assert clean(None) is None


def test_sanitise_component_replaces_invalid_characters():
    value = sanitise_component('A/B:C*?"<>|')

    assert "/" not in value
    assert ":" not in value
    assert value.startswith("A_B")


def test_sanitise_component_removes_control_and_trailing_dots():
    assert sanitise_component("Name\x00.") == "Name_"


def test_normalise_tags_falls_back_to_filename_and_unknown_artist():
    tags = normalise_tags(None, "my song.mp3")

    assert tags.title == "my song"
    assert tags.artist == "Unknown Artist"
    assert tags.album is None
    assert tags.year is None
    assert tags.genre is None
    assert tags.track is None


def test_normalise_tags_trims_and_keeps_values():
    tags = normalise_tags(
        TrackTags(
            title="  ",
            artist=" ",
            album=" A  B ",
            year=1999,
            genre=" Rock ",
            track=3,
        ),
        "fallback.mp3",
    )

    assert tags.title == "fallback"
    assert tags.artist == "Unknown Artist"
    assert tags.album == "A B"
    assert tags.genre == "Rock"
    assert tags.year == 1999
    assert tags.track == 3


def test_filename_and_artist_folder_are_sanitised():
    tags = NormalisedTags(
        title="A/B",
        artist="C:D",
        album=None,
        year=None,
        genre=None,
        track=None,
    )

    assert artist_folder(tags) == "C_D"
    assert track_filename(tags) == "C_D - A_B.mp3"
