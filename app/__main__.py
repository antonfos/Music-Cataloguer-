import argparse
import logging
import sys
from collections import Counter
from pathlib import Path

from app.checks import missing_binaries
from app.config import get_settings
from app.db import create_client, ensure_indexes, ping
from app.library import ORIGINAL_POLICIES, import_files
from app.scan import scan_folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="scan a folder and add new tracks to the catalog")
    scan.add_argument("folder", help="folder to scan (any path the app can read)")

    importer = commands.add_parser("import", help="import pending files into the repository")
    importer.add_argument("paths", nargs="*", help="specific file paths (default: all pending)")
    importer.add_argument("--dry-run", action="store_true", help="show planned imports only")
    importer.add_argument(
        "--originals",
        choices=ORIGINAL_POLICIES,
        default="trash",
        help="what to do with source files after import (default: trash)",
    )
    importer.add_argument("--limit", type=int, help="maximum number of files to import")

    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    missing = missing_binaries()
    if missing:
        print(f"error: missing required binaries: {', '.join(missing)}", file=sys.stderr)
        return 1

    settings = get_settings()
    client = create_client(settings.mongodb_uri)
    try:
        db = client[settings.db_name]
        ping(db)
        ensure_indexes(db)

        if args.command == "scan":
            result = scan_folder(settings, db, args.folder)
            print(
                f"scan {result.scan_id}: {result.added} added, {result.skipped} skipped, "
                f"{result.errors} errors, {result.unsupported} unsupported"
            )
            return 0

        file_ids = None
        missing_paths = False
        if args.paths:
            resolved = [str(Path(path).expanduser().resolve()) for path in args.paths]
            documents = list(db.files.find({"path": {"$in": resolved}}, {"path": 1}))
            found = {document["path"] for document in documents}
            for path in resolved:
                if path not in found:
                    print(f"error: no catalog entry for {path}", file=sys.stderr)
                    missing_paths = True
            file_ids = [document["_id"] for document in documents]

        results = import_files(
            settings,
            db,
            file_ids=file_ids,
            original_policy=args.originals,
            dry_run=args.dry_run,
            limit=args.limit,
        )
        for result in results:
            detail = result.path or result.message or ""
            print(f"{result.status:9} {result.filename} {detail}".rstrip())

        counts = Counter(result.status for result in results)
        print(
            f"{counts['imported']} imported, {counts['duplicate']} duplicate, "
            f"{counts['error']} error, {counts['planned']} planned"
        )
        return 1 if counts["error"] or missing_paths else 0
    except Exception as exc:  # noqa: BLE001 - CLI reports any startup or import failure
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()


if __name__ == "__main__":
    raise SystemExit(main())
