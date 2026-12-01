import logging
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.config import Settings
from app.fingerprint import fingerprint, fingerprints_match, raw_fingerprint
from app.normalise import artist_folder, normalise_tags, track_filename
from app.tags import TrackTags, write_tags
from app.transcode import TranscodeError, probe_audio, transcode_to_mp3

log = logging.getLogger(__name__)

ORIGINAL_POLICIES = ("keep", "trash", "delete")


@dataclass(frozen=True)
class ImportResult:
    file_id: ObjectId
    filename: str
    status: str
    path: str | None = None
    message: str | None = None


def utcnow() -> datetime:
    return datetime.now(UTC)


def relative_source_path(settings: Settings, source: Path) -> Path:
    resolved = source.resolve()
    music_root = settings.music_root.resolve()
    if resolved.is_relative_to(music_root):
        return resolved.relative_to(music_root)
    return Path("external") / resolved.name


def unique_destination(directory: Path, filename: str) -> Path:
    candidate = directory / filename
    stem = candidate.stem
    suffix = candidate.suffix
    counter = 2
    while candidate.exists():
        candidate = directory / f"{stem} ({counter}){suffix}"
        counter += 1
    return candidate


def import_files(
    settings: Settings,
    db: Database,
    file_ids: list[ObjectId] | None = None,
    original_policy: str = "trash",
    dry_run: bool = False,
    limit: int | None = None,
    on_progress: Callable[[ImportResult], None] | None = None,
    should_stop: Callable[[], bool] | None = None,
    on_file_start: Callable[[dict], None] | None = None,
) -> list[ImportResult]:
    if original_policy not in ORIGINAL_POLICIES:
        raise ValueError(f"unknown original policy: {original_policy}")

    query = {"status": "pending"}
    if file_ids is not None:
        query["_id"] = {"$in": list(file_ids)}

    cursor = db.files.find(query).sort("path", 1)
    if limit is not None:
        cursor = cursor.limit(limit)

    results = []
    for document in cursor:
        if should_stop is not None and should_stop():
            break
        if on_file_start is not None:
            on_file_start(document)
        result = import_file(settings, db, document, original_policy, dry_run)
        results.append(result)
        if on_progress is not None:
            on_progress(result)
    return results


def import_file(
    settings: Settings,
    db: Database,
    document: dict,
    original_policy: str = "trash",
    dry_run: bool = False,
) -> ImportResult:
    file_id = document["_id"]
    filename = document["filename"]

    if document.get("status") != "pending":
        return ImportResult(file_id, filename, "skipped", message="file is not pending")

    source = Path(document["path"])
    if not source.is_file():
        return fail(db, document, "source file is missing", dry_run)
    if not document.get("fingerprint"):
        return fail(db, document, "file has no fingerprint", dry_run)

    existing = db.tracks.find_one({"fingerprint": document["fingerprint"]}, {"_id": 1})
    if existing:
        if not dry_run:
            db.files.update_one(
                {"_id": file_id},
                {
                    "$set": {
                        "status": "duplicate",
                        "duplicate_of": existing["_id"],
                        "updated_at": utcnow(),
                    }
                },
            )
        return ImportResult(file_id, filename, "duplicate", message="already in the catalog")

    raw_tags = TrackTags(**document["tags"]) if document.get("tags") else None
    tags = normalise_tags(raw_tags, filename)
    directory = settings.repo_dir / artist_folder(tags)
    destination = unique_destination(directory, track_filename(tags))

    if dry_run:
        return ImportResult(file_id, filename, "planned", path=str(destination))

    temporary = destination.with_name(destination.name + ".part")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        if source.suffix.lower() == ".mp3":
            shutil.copy2(source, temporary)
        else:
            transcode_to_mp3(source, temporary)

        write_tags(temporary, tags)
        codec, bitrate = probe_audio(temporary)
        if codec != "mp3":
            raise TranscodeError(f"unexpected codec: {codec}")
        if source.suffix.lower() != ".mp3" and not 180 <= bitrate <= 200:
            raise TranscodeError(f"unexpected bitrate: {bitrate} kbps")
        if fingerprint(temporary) != document["fingerprint"]:
            if fingerprint(source) != document["fingerprint"]:
                raise TranscodeError("source fingerprint no longer matches the scan")
            if not fingerprints_match(raw_fingerprint(source), raw_fingerprint(temporary)):
                raise TranscodeError("fingerprint does not match the source")

        temporary.replace(destination)
    except Exception as exc:  # noqa: BLE001 - keep the file retryable
        temporary.unlink(missing_ok=True)
        return fail(db, document, str(exc), dry_run)

    now = utcnow()
    track_id = db.tracks.insert_one(
        {
            "fingerprint": document["fingerprint"],
            "title": tags.title,
            "artist": tags.artist,
            "album": tags.album,
            "year": tags.year,
            "genre": tags.genre,
            "track": tags.track,
            "duration": document.get("duration"),
            "bitrate": bitrate,
            "format": "mp3",
            "path": str(destination),
            "size": destination.stat().st_size,
            "added_at": now,
            "updated_at": now,
        }
    ).inserted_id

    db.files.update_one(
        {"_id": file_id},
        {
            "$set": {
                "status": "imported",
                "track_id": track_id,
                "error": None,
                "updated_at": now,
            }
        },
    )

    message = None
    try:
        apply_original_policy(settings, source, original_policy)
    except OSError as exc:
        message = f"original not removed: {exc}"
        log.warning("import %s: %s", file_id, message)

    return ImportResult(file_id, filename, "imported", path=str(destination), message=message)


def fail(db: Database, document: dict, message: str, dry_run: bool) -> ImportResult:
    if not dry_run:
        db.files.update_one(
            {"_id": document["_id"]},
            {
                "$set": {
                    "status": "pending",
                    "error": message,
                    "updated_at": utcnow(),
                }
            },
        )
    return ImportResult(document["_id"], document["filename"], "error", message=message)


def apply_original_policy(settings: Settings, source: Path, policy: str) -> None:
    if policy == "keep":
        return
    if policy == "delete":
        source.unlink()
        return

    target = settings.trash_dir / relative_source_path(settings, source)
    target = unique_destination(target.parent, target.name)
    target.parent.mkdir(parents=True, exist_ok=True)
    shutil.move(str(source), str(target))
