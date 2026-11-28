import re
from dataclasses import dataclass
from pathlib import Path

import mutagen


@dataclass(frozen=True)
class TrackTags:
    title: str | None
    artist: str | None
    album: str | None
    year: int | None
    genre: str | None
    track: int | None


def parse_year(value: str | None) -> int | None:
    if not value:
        return None
    match = re.search(r"\b(1[89]\d{2}|20\d{2})\b", value)
    return int(match.group(1)) if match else None


def parse_track(value: str | None) -> int | None:
    if not value:
        return None
    match = re.match(r"\s*(\d+)", value)
    return int(match.group(1)) if match else None


def read_tags(path: Path) -> tuple[TrackTags, float]:
    audio = mutagen.File(path, easy=True)
    if audio is None or audio.info is None:
        raise ValueError(f"unreadable audio file: {path}")

    def first(*keys: str) -> str | None:
        for key in keys:
            values = audio.get(key)
            if values:
                value = str(values[0]).strip()
                if value:
                    return value
        return None

    tags = TrackTags(
        title=first("title"),
        artist=first("artist"),
        album=first("album"),
        year=parse_year(first("date", "year")),
        genre=first("genre"),
        track=parse_track(first("tracknumber", "track")),
    )
    return tags, float(audio.info.length)
