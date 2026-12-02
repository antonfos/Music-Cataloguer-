import shutil
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.config import Settings
from app.library import relative_source_path, unique_destination

RESOLUTION_ACTIONS = ("keep", "move", "trash", "delete")

FILE_FIELDS = {
    "fingerprint": 1,
    "path": 1,
    "filename": 1,
    "format": 1,
    "size": 1,
    "bitrate": 1,
    "status": 1,
    "tags": 1,
}
TRACK_FIELDS = {
    "fingerprint": 1,
    "path": 1,
    "title": 1,
    "artist": 1,
    "album": 1,
    "year": 1,
    "size": 1,
    "bitrate": 1,
    "format": 1,
}


@dataclass(frozen=True)
class DuplicateCopy:
    kind: str
    id: ObjectId
    path: str
    filename: str
    format: str
    size: int
    bitrate: int | None
    status: str


@dataclass(frozen=True)
class DuplicateGroup:
    fingerprint: str
    title: str
    artist: str
    album: str | None
    year: int | None
    keeper: DuplicateCopy
    duplicates: tuple[DuplicateCopy, ...]
    wasted_bytes: int


@dataclass(frozen=True)
class ResolveResult:
    fingerprint: str
    action: str
    dry_run: bool
    title: str
    artist: str
    keeper: DuplicateCopy
    duplicates: tuple[DuplicateCopy, ...]
    size_bytes: int
    messages: tuple[str, ...]


def utcnow() -> datetime:
    return datetime.now(UTC)


def _track_copy(document: dict) -> DuplicateCopy:
    path = Path(document["path"])
    return DuplicateCopy(
        kind="track",
        id=document["_id"],
        path=str(path),
        filename=path.name,
        format=document.get("format") or "mp3",
        size=document.get("size") or 0,
        bitrate=document.get("bitrate"),
        status="track",
    )


def _file_copy(document: dict) -> DuplicateCopy:
    path = Path(document["path"])
    return DuplicateCopy(
        kind="file",
        id=document["_id"],
        path=str(path),
        filename=document.get("filename") or path.name,
        format=document.get("format") or path.suffix.lstrip("."),
        size=document.get("size") or 0,
        bitrate=document.get("bitrate"),
        status=document.get("status") or "",
    )


def _collect(
    db: Database,
    fingerprint: str | None = None,
    repo_dir: Path | None = None,
) -> tuple[dict[str, list[DuplicateCopy]], dict[str, dict]]:
    file_query: dict = {
        "fingerprint": {"$ne": None},
        "resolution": None,
        "status": {"$ne": "error"},
    }
    track_query: dict = {}
    if fingerprint is not None:
        file_query["fingerprint"] = fingerprint
        track_query["fingerprint"] = fingerprint

    files = list(db.files.find(file_query, FILE_FIELDS).sort("path", 1))
    tracks = list(db.tracks.find(track_query, TRACK_FIELDS))
    track_paths = {
        Path(document["path"]) for document in tracks if document.get("path")
    }
    repo_root = repo_dir.resolve() if repo_dir is not None else None

    copies: dict[str, list[DuplicateCopy]] = {}
    metadata: dict[str, dict] = {}

    for document in tracks:
        key = document.get("fingerprint")
        if not key:
            continue
        copies.setdefault(key, []).append(_track_copy(document))
        metadata[key] = document

    for document in files:
        path = Path(document["path"])
        if path in track_paths:
            continue
        if repo_root is not None and path.resolve().is_relative_to(repo_root):
            continue
        key = document["fingerprint"]
        copy = _file_copy(document)
        if not path.is_file():
            continue
        copies.setdefault(key, []).append(copy)
        metadata.setdefault(key, {"tags": document.get("tags") or {}})

    return copies, metadata


def _group(
    fingerprint: str, copies: list[DuplicateCopy], metadata: dict[str, dict]
) -> DuplicateGroup:
    meta = metadata.get(fingerprint, {})
    if "title" in meta:
        title = meta.get("title") or "Unknown Title"
        artist = meta.get("artist") or "Unknown Artist"
        album = meta.get("album")
        year = meta.get("year")
    else:
        tags = meta.get("tags") or {}
        title = tags.get("title") or Path(copies[0].path).stem
        artist = tags.get("artist") or "Unknown Artist"
        album = tags.get("album")
        year = tags.get("year")

    keeper = next((copy for copy in copies if copy.kind == "track"), copies[0])
    duplicates = tuple(copy for copy in copies if copy is not keeper)

    return DuplicateGroup(
        fingerprint=fingerprint,
        title=title,
        artist=artist,
        album=album,
        year=year,
        keeper=keeper,
        duplicates=duplicates,
        wasted_bytes=sum(copy.size for copy in duplicates),
    )


def find_duplicate_groups(
    db: Database, repo_dir: Path | None = None
) -> list[DuplicateGroup]:
    copies, metadata = _collect(db, repo_dir=repo_dir)
    groups = [
        _group(fingerprint, items, metadata)
        for fingerprint, items in copies.items()
        if len(items) > 1
    ]
    return sorted(groups, key=lambda group: (group.artist.lower(), group.title.lower()))


def find_duplicate_group(
    db: Database, fingerprint: str, repo_dir: Path | None = None
) -> DuplicateGroup | None:
    copies, metadata = _collect(db, fingerprint, repo_dir=repo_dir)
    items = copies.get(fingerprint, [])
    if len(items) < 2:
        return None
    return _group(fingerprint, items, metadata)


def _destination(settings: Settings, source: Path, root: Path) -> Path:
    target = root / relative_source_path(settings, source)
    return unique_destination(target.parent, target.name)


def _move(settings: Settings, source: Path, root: Path) -> None:
    target = _destination(settings, source, root)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))


def resolve_group(
    settings: Settings,
    db: Database,
    fingerprint: str,
    action: str,
    dry_run: bool = False,
) -> ResolveResult:
    if action not in RESOLUTION_ACTIONS:
        raise ValueError(f"unknown duplicate action: {action}")

    group = find_duplicate_group(db, fingerprint, settings.repo_dir)
    if group is None:
        raise LookupError(f"no duplicate group for {fingerprint}")

    messages: list[str] = []
    size_bytes = sum(copy.size for copy in group.duplicates)

    if not dry_run:
        for copy in group.duplicates:
            resolution = {
                "keep": "kept",
                "move": "moved",
                "trash": "trashed",
                "delete": "deleted",
            }[action]

            if action != "keep":
                try:
                    if action == "move":
                        _move(settings, Path(copy.path), settings.duplicates_dir)
                    elif action == "trash":
                        _move(settings, Path(copy.path), settings.trash_dir)
                    else:
                        Path(copy.path).unlink()
                except FileNotFoundError:
                    resolution = "missing"
                    messages.append(f"{copy.filename}: already missing")
                except OSError as exc:
                    messages.append(f"{copy.filename}: {exc}")
                    continue

            update = {
                "resolution": resolution,
                "resolved_at": utcnow(),
                "updated_at": utcnow(),
            }
            if action != "keep":
                update["status"] = "skipped"
            if group.keeper.kind == "track":
                update["duplicate_of"] = group.keeper.id
            db.files.update_one({"_id": copy.id}, {"$set": update})

    return ResolveResult(
        fingerprint=fingerprint,
        action=action,
        dry_run=dry_run,
        title=group.title,
        artist=group.artist,
        keeper=group.keeper,
        duplicates=group.duplicates,
        size_bytes=size_bytes,
        messages=tuple(messages),
    )
