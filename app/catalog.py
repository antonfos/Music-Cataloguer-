import math
import re
from dataclasses import dataclass
from datetime import UTC, datetime

from bson import ObjectId
from pymongo.database import Database

PAGE_SIZE = 50


class TrackInPlaylistError(Exception):
    def __init__(self, playlists: list[str]):
        super().__init__(f"track is used by playlists: {', '.join(playlists)}")
        self.playlists = playlists


@dataclass(frozen=True)
class SearchResult:
    tracks: list[dict]
    total: int
    page: int
    pages: int
    page_size: int


def utcnow() -> datetime:
    return datetime.now(UTC)


def search_tracks(
    db: Database,
    q: str = "",
    artist: str = "",
    album: str = "",
    genre: str = "",
    year: int | None = None,
    page: int = 1,
    page_size: int = PAGE_SIZE,
) -> SearchResult:
    query: dict = {}

    text = q.strip()
    if text:
        pattern = re.escape(text)
        query["$or"] = [
            {"title": {"$regex": pattern, "$options": "i"}},
            {"artist": {"$regex": pattern, "$options": "i"}},
            {"album": {"$regex": pattern, "$options": "i"}},
        ]

    for field, value in (("artist", artist), ("album", album), ("genre", genre)):
        if value.strip():
            query[field] = value.strip()
    if year is not None:
        query["year"] = year

    total = db.tracks.count_documents(query)
    pages = max(1, math.ceil(total / page_size))
    page = min(max(page, 1), pages)

    tracks = list(
        db.tracks.find(query)
        .sort([("artist", 1), ("album", 1), ("track", 1), ("title", 1)])
        .skip((page - 1) * page_size)
        .limit(page_size)
    )

    return SearchResult(tracks=tracks, total=total, page=page, pages=pages, page_size=page_size)


def filter_options(db: Database) -> dict:
    def values(field: str) -> list:
        return sorted(value for value in db.tracks.distinct(field) if value)

    years = sorted(
        (value for value in db.tracks.distinct("year") if value is not None),
        reverse=True,
    )
    return {
        "artists": values("artist"),
        "albums": values("album"),
        "genres": values("genre"),
        "years": years,
    }


def get_track(db: Database, track_id: ObjectId) -> dict | None:
    return db.tracks.find_one({"_id": track_id})


def delete_track(db: Database, track_id: ObjectId) -> dict:
    track = db.tracks.find_one({"_id": track_id})
    if track is None:
        raise LookupError(f"no track {track_id}")

    playlists = [
        document["name"]
        for document in db.playlists.find({"track_ids": track_id}, {"name": 1})
    ]
    if playlists:
        raise TrackInPlaylistError(playlists)

    db.tracks.delete_one({"_id": track_id})
    now = utcnow()
    db.files.update_many(
        {"track_id": track_id},
        {"$set": {"track_id": None, "updated_at": now}},
    )
    db.files.update_many(
        {"duplicate_of": track_id},
        {"$set": {"duplicate_of": None, "updated_at": now}},
    )
    return track
