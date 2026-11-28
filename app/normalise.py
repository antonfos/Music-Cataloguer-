from dataclasses import dataclass
from pathlib import Path

from app.tags import TrackTags

INVALID_CHARS = set('<>:"/\\|?*')


@dataclass(frozen=True)
class NormalisedTags:
    title: str
    artist: str
    album: str | None
    year: int | None
    genre: str | None
    track: int | None


def clean(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = " ".join(value.split())
    return cleaned or None


def sanitise_component(value: str) -> str:
    cleaned = "".join(
        "_" if char in INVALID_CHARS or ord(char) < 32 else char for char in value
    )
    cleaned = " ".join(cleaned.split()).strip(" .")
    return cleaned or "Unknown"


def normalise_tags(tags: TrackTags | None, filename: str) -> NormalisedTags:
    title = clean(tags.title if tags else None)
    title = title or clean(Path(filename).stem) or "Unknown Title"
    artist = clean(tags.artist if tags else None) or "Unknown Artist"

    return NormalisedTags(
        title=title,
        artist=artist,
        album=clean(tags.album) if tags else None,
        year=tags.year if tags else None,
        genre=clean(tags.genre) if tags else None,
        track=tags.track if tags else None,
    )


def artist_folder(tags: NormalisedTags) -> str:
    return sanitise_component(tags.artist)[:100]


def track_filename(tags: NormalisedTags) -> str:
    artist = sanitise_component(tags.artist)
    title = sanitise_component(tags.title)
    name = f"{artist} - {title}"[:180].strip()
    return f"{name}.mp3"
