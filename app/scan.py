import logging
import os
from dataclasses import asdict, dataclass
from datetime import UTC, datetime
from pathlib import Path

from bson import ObjectId
from pymongo.database import Database

from app.config import Settings
from app.fingerprint import fingerprint
from app.tags import read_tags

log = logging.getLogger(__name__)

SUPPORTED_EXTENSIONS = {".mp3", ".flac"}


@dataclass(frozen=True)
class ScanResult:
    scan_id: ObjectId
    added: int
    skipped: int
    errors: int
    unsupported: int


def utcnow() -> datetime:
    return datetime.now(UTC)


def excluded_dirs(settings: Settings) -> set[Path]:
    return {
        settings.repo_dir.resolve(),
        settings.trash_dir.resolve(),
        settings.duplicates_dir.resolve(),
        settings.exports_dir.resolve(),
    }


def validate_scan_root(root: str | Path, settings: Settings) -> Path:
    folder = Path(root).expanduser().resolve()
    music_root = settings.music_root.expanduser().resolve()

    if not folder.is_dir():
        raise ValueError(f"not a directory: {folder}")
    if not folder.is_relative_to(music_root):
        raise ValueError(f"folder must be under {music_root}")
    if folder in excluded_dirs(settings):
        raise ValueError(f"cannot scan an output folder: {folder}")
    return folder


def iter_files(root: Path, excluded: set[Path]):
    for dirpath, dirnames, filenames in os.walk(root):
        current = Path(dirpath)
        dirnames[:] = sorted(
            name for name in dirnames if (current / name).resolve() not in excluded
        )
        for name in sorted(filenames):
            yield current / name


def create_scan(db: Database, root: Path) -> ObjectId:
    return db.scans.insert_one(
        {
            "root": str(root),
            "status": "running",
            "total": 0,
            "processed": 0,
            "added": 0,
            "skipped": 0,
            "errors": 0,
            "unsupported": 0,
            "started_at": utcnow(),
            "finished_at": None,
            "error": None,
        }
    ).inserted_id


def scan_folder(
    settings: Settings,
    db: Database,
    root: str | Path,
    scan_id: ObjectId | None = None,
) -> ScanResult:
    folder = validate_scan_root(root, settings)
    if scan_id is None:
        scan_id = create_scan(db, folder)

    supported: list[Path] = []
    unsupported = 0
    for path in iter_files(folder, excluded_dirs(settings)):
        if path.suffix.lower() in SUPPORTED_EXTENSIONS:
            supported.append(path)
        else:
            unsupported += 1

    db.scans.update_one(
        {"_id": scan_id},
        {"$set": {"total": len(supported), "unsupported": unsupported}},
    )

    added = skipped = errors = 0
    try:
        for processed, path in enumerate(supported, start=1):
            if db.files.find_one({"path": str(path)}, {"_id": 1}):
                skipped += 1
            else:
                now = utcnow()
                document = {
                    "scan_id": scan_id,
                    "path": str(path),
                    "filename": path.name,
                    "format": path.suffix.lower().lstrip("."),
                    "size": None,
                    "duration": None,
                    "fingerprint": None,
                    "tags": None,
                    "status": "pending",
                    "track_id": None,
                    "duplicate_of": None,
                    "error": None,
                    "created_at": now,
                    "updated_at": now,
                }
                try:
                    document["size"] = path.stat().st_size
                    tags, duration = read_tags(path)
                    document["tags"] = asdict(tags)
                    document["duration"] = round(duration, 2)
                    document["fingerprint"] = fingerprint(path)
                except Exception as exc:  # noqa: BLE001 - record any per-file failure
                    document["status"] = "error"
                    document["error"] = str(exc)
                    errors += 1
                db.files.insert_one(document)
                added += 1

            db.scans.update_one(
                {"_id": scan_id},
                {
                    "$set": {
                        "processed": processed,
                        "added": added,
                        "skipped": skipped,
                        "errors": errors,
                    }
                },
            )
    except Exception as exc:
        db.scans.update_one(
            {"_id": scan_id},
            {
                "$set": {
                    "status": "failed",
                    "error": str(exc),
                    "finished_at": utcnow(),
                }
            },
        )
        raise

    db.scans.update_one(
        {"_id": scan_id},
        {"$set": {"status": "completed", "finished_at": utcnow()}},
    )
    log.info("scan %s finished: %s added, %s skipped, %s errors", scan_id, added, skipped, errors)
    return ScanResult(scan_id, added, skipped, errors, unsupported)
