from pymongo import ASCENDING, DESCENDING, TEXT, MongoClient
from pymongo.database import Database


def create_client(uri: str) -> MongoClient:
    return MongoClient(uri, serverSelectionTimeoutMS=3000)


def ping(db: Database) -> None:
    db.command("ping")


def ensure_indexes(db: Database) -> None:
    db.tracks.create_index("fingerprint", unique=True)
    db.tracks.create_index([("artist", ASCENDING), ("album", ASCENDING)])
    db.tracks.create_index(
        [("title", TEXT), ("artist", TEXT), ("album", TEXT)],
        name="track_search",
    )
    db.tracks.create_index("path", unique=True)

    db.files.create_index("path", unique=True)
    db.files.create_index("fingerprint")
    db.files.create_index("status")
    db.files.create_index("scan_id")

    db.scans.create_index([("started_at", DESCENDING)])
    db.dedupe_runs.create_index("status")
    db.dedupe_runs.create_index([("started_at", DESCENDING)])

    name_index = db.playlists.index_information().get("name_1")
    if name_index is not None and not name_index.get("unique"):
        if db.playlists.count_documents({}) != len(db.playlists.distinct("name")):
            raise RuntimeError("cannot make playlist names unique: duplicate names exist")
        db.playlists.drop_index("name_1")
    db.playlists.create_index("name", unique=True)
    db.playlists.create_index([("updated_at", DESCENDING)])
