import argparse
import logging
import sys

from app.checks import missing_binaries
from app.config import get_settings
from app.db import create_client, ensure_indexes, ping
from app.scan import scan_folder


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="python -m app")
    commands = parser.add_subparsers(dest="command", required=True)

    scan = commands.add_parser("scan", help="scan a folder and add new tracks to the catalog")
    scan.add_argument("folder", help="folder under the music root")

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
        result = scan_folder(settings, db, args.folder)
    except Exception as exc:  # noqa: BLE001 - CLI reports any startup or scan failure
        print(f"error: {exc}", file=sys.stderr)
        return 1
    finally:
        client.close()

    print(
        f"scan {result.scan_id}: {result.added} added, {result.skipped} skipped, "
        f"{result.errors} errors, {result.unsupported} unsupported"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
