import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.config import Settings
from app.library import unique_destination
from app.normalise import sanitise_component


class PlaylistNameError(ValueError):
    pass


@dataclass(frozen=True)
class ExportResult:
    playlist_id: ObjectId
    playlist_name: str
    target: Path
    m3u8: Path
    copied: tuple[str, ...]
    missing: tuple[str, ...]


def utcnow() -> datetime:
    return datetime.now(UTC)


def _validate_name(value: str) -> str:
    name = " ".join(value.split())
    if not name:
        raise PlaylistNameError("playlist name is required")
    if len(name) > 120:
        raise PlaylistNameError("playlist name is too long")
    return name


def create_playlist(db: Database, name: str) -> ObjectId:
    name = _validate_name(name)
    if db.playlists.find_one({"name": name}, {"_id": 1}):
        raise PlaylistNameError("a playlist with this name already exists")

    now = utcnow()
    return db.playlists.insert_one(
        {
            "name": name,
            "track_ids": [],
            "created_at": now,
            "updated_at": now,
        }
    ).inserted_id


def list_playlists(db: Database) -> list[dict]:
    playlists = list(db.playlists.find().sort("updated_at", -1))
    for playlist in playlists:
        playlist["track_count"] = len(playlist.get("track_ids", []))
    return playlists


def get_playlist(db: Database, playlist_id: ObjectId) -> dict | None:
    return db.playlists.find_one({"_id": playlist_id})


def rename_playlist(db: Database, playlist_id: ObjectId, name: str) -> None:
    name = _validate_name(name)
    existing = db.playlists.find_one(
        {"name": name, "_id": {"$ne": playlist_id}},
        {"_id": 1},
    )
    if existing:
        raise PlaylistNameError("a playlist with this name already exists")

    result = db.playlists.update_one(
        {"_id": playlist_id},
        {"$set": {"name": name, "updated_at": utcnow()}},
    )
    if result.matched_count == 0:
        raise LookupError(f"no playlist {playlist_id}")


def delete_playlist(db: Database, playlist_id: ObjectId) -> None:
    result = db.playlists.delete_one({"_id": playlist_id})
    if result.deleted_count == 0:
        raise LookupError(f"no playlist {playlist_id}")


def playlist_tracks(db: Database, playlist: dict) -> tuple[list[dict], list[ObjectId]]:
    track_ids = list(playlist.get("track_ids", []))
    tracks = list(db.tracks.find({"_id": {"$in": track_ids}}))
    by_id = {track["_id"]: track for track in tracks}
    ordered = [by_id[track_id] for track_id in track_ids if track_id in by_id]
    missing = [track_id for track_id in track_ids if track_id not in by_id]
    return ordered, missing


def add_tracks(db: Database, playlist_id: ObjectId, track_ids: list[ObjectId]) -> int:
    playlist = get_playlist(db, playlist_id)
    if playlist is None:
        raise LookupError(f"no playlist {playlist_id}")

    existing = set(playlist.get("track_ids", []))
    new_ids: list[ObjectId] = []
    for track_id in track_ids:
        if track_id in existing or track_id in new_ids:
            continue
        if db.tracks.find_one({"_id": track_id}, {"_id": 1}):
            new_ids.append(track_id)

    if not new_ids:
        return 0

    db.playlists.update_one(
        {"_id": playlist_id},
        {
            "$push": {"track_ids": {"$each": new_ids}},
            "$set": {"updated_at": utcnow()},
        },
    )
    return len(new_ids)


def remove_track(db: Database, playlist_id: ObjectId, track_id: ObjectId) -> bool:
    playlist = get_playlist(db, playlist_id)
    if playlist is None:
        raise LookupError(f"no playlist {playlist_id}")

    track_ids = list(playlist.get("track_ids", []))
    if track_id not in track_ids:
        return False

    track_ids.remove(track_id)
    db.playlists.update_one(
        {"_id": playlist_id},
        {"$set": {"track_ids": track_ids, "updated_at": utcnow()}},
    )
    return True


def move_track(
    db: Database, playlist_id: ObjectId, track_id: ObjectId, direction: str
) -> bool:
    if direction not in ("up", "down"):
        raise ValueError(f"unknown direction: {direction}")

    playlist = get_playlist(db, playlist_id)
    if playlist is None:
        raise LookupError(f"no playlist {playlist_id}")

    track_ids = list(playlist.get("track_ids", []))
    try:
        index = track_ids.index(track_id)
    except ValueError:
        return False

    target = index - 1 if direction == "up" else index + 1
    if target < 0 or target >= len(track_ids):
        return False

    track_ids[index], track_ids[target] = track_ids[target], track_ids[index]
    db.playlists.update_one(
        {"_id": playlist_id},
        {"$set": {"track_ids": track_ids, "updated_at": utcnow()}},
    )
    return True


def export_playlist(
    settings: Settings, db: Database, playlist_id: ObjectId, target: str
) -> ExportResult:
    playlist = get_playlist(db, playlist_id)
    if playlist is None:
        raise LookupError(f"no playlist {playlist_id}")

    if not target.strip():
        raise ValueError("export folder is required")

    exports_root = settings.exports_dir.resolve()
    target_path = Path(target).expanduser()
    if not target_path.is_absolute():
        target_path = exports_root / target_path
    target_path = target_path.resolve()

    if target_path != exports_root and not target_path.is_relative_to(exports_root):
        raise ValueError(f"export folder must be under {exports_root}")
    if target_path.exists() and not target_path.is_dir():
        raise ValueError("export folder is not a directory")

    target_path.mkdir(parents=True, exist_ok=True)

    tracks, missing_ids = playlist_tracks(db, playlist)
    copied: list[tuple[dict, str]] = []
    missing: list[str] = []

    for track in tracks:
        source = Path(track["path"])
        label = f"{track.get('artist') or 'Unknown Artist'} - {track.get('title') or 'Unknown Title'}"
        if not source.is_file():
            missing.append(f"{label} (file missing)")
            continue
        destination = unique_destination(target_path, source.name)
        shutil.copy2(source, destination)
        copied.append((track, destination.name))

    lines = ["#EXTM3U"]
    for track, filename in copied:
        duration = int(track.get("duration") or 0)
        label = f"{track.get('artist') or 'Unknown Artist'} - {track.get('title') or 'Unknown Title'}"
        lines.append(f"#EXTINF:{duration},{label}")
        lines.append(filename)

    m3u8 = target_path / f"{sanitise_component(playlist['name'])}.m3u8"
    m3u8.write_text("\n".join(lines) + "\n", encoding="utf-8")

    for track_id in missing_ids:
        missing.append(f"track {track_id} (removed from catalog)")

    return ExportResult(
        playlist_id=playlist_id,
        playlist_name=playlist["name"],
        target=target_path,
        m3u8=m3u8,
        copied=tuple(filename for _, filename in copied),
        missing=tuple(missing),
    )
