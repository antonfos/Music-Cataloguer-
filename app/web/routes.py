import logging
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pymongo.errors import PyMongoError

from app.catalog import (
    TrackInPlaylistError,
    delete_track,
    filter_options,
    get_track,
    search_tracks,
)
from app.checks import missing_binaries
from app.config import Settings, get_settings
from app.db import create_client, ensure_indexes, ping
from app.dedupe import RESOLUTION_ACTIONS, find_duplicate_groups, resolve_group
from app.library import ORIGINAL_POLICIES, import_files
from app.scan import create_scan, scan_folder, validate_scan_root
from app.web.streaming import file_chunks, parse_range

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def _format_bytes(value: int | None) -> str:
    size = float(value or 0)
    for unit in ("B", "KB", "MB", "GB", "TB"):
        if size < 1024 or unit == "TB":
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


def _format_duration(value: float | None) -> str:
    seconds = int(value or 0)
    return f"{seconds // 60}:{seconds % 60:02d}"


templates.env.filters["filesize"] = _format_bytes
templates.env.filters["duration"] = _format_duration


def _object_id(value: str) -> ObjectId:
    try:
        return ObjectId(value)
    except (InvalidId, TypeError):
        raise HTTPException(status_code=404)


def _queue(tracks: list[dict]) -> list[dict]:
    return [
        {
            "id": str(track["_id"]),
            "title": track.get("title") or "Unknown Title",
            "artist": track.get("artist") or "Unknown Artist",
            "url": f"/tracks/{track['_id']}/stream",
        }
        for track in tracks
    ]


def _track_page(request: Request, track: dict, error: str | None = None, status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "track.html",
        {
            "track": track,
            "exists": Path(track["path"]).is_file(),
            "queue": _queue([track]),
            "error": error,
        },
        status_code=status_code,
    )


def _run_scan(settings: Settings, db, root: Path, scan_id: ObjectId) -> None:
    try:
        scan_folder(settings, db, root, scan_id=scan_id)
    except Exception:
        log.exception("scan failed for %s", root)


def _recent_scans(db):
    return list(db.scans.find().sort("started_at", -1).limit(10))


def _pending_files(db):
    files = list(db.files.find({"status": "pending"}).sort("path", 1).limit(200))
    return files, db.files.count_documents({"status": "pending"})


@asynccontextmanager
async def lifespan(app: FastAPI):
    settings: Settings = app.state.settings

    if app.state.verify_binaries:
        missing = missing_binaries()
        if missing:
            raise RuntimeError(f"missing required binaries: {', '.join(missing)}")

    client = None
    if app.state.db is None:
        client = create_client(settings.mongodb_uri)
        app.state.client = client
        app.state.db = client[settings.db_name]

    try:
        ping(app.state.db)
        ensure_indexes(app.state.db)
    except PyMongoError as exc:
        if client is not None:
            client.close()
        raise RuntimeError(f"cannot reach MongoDB at {settings.mongodb_uri}: {exc}") from exc

    log.info("connected to MongoDB database %s", settings.db_name)
    try:
        yield
    finally:
        if client is not None:
            client.close()


def create_app(
    settings: Settings | None = None,
    db=None,
    verify_binaries: bool = True,
) -> FastAPI:
    settings = settings or get_settings()
    app = FastAPI(title="Music Catalog", lifespan=lifespan)
    app.state.settings = settings
    app.state.db = db
    app.state.client = None
    app.state.verify_binaries = verify_binaries

    app.mount("/static", StaticFiles(directory=str(WEB_DIR / "static")), name="static")

    @app.get("/")
    def index():
        return RedirectResponse("/library", status_code=303)

    @app.get("/health")
    def health(request: Request):
        try:
            ping(request.app.state.db)
        except PyMongoError:
            return JSONResponse({"status": "error", "mongo": "unreachable"}, status_code=503)
        return {"status": "ok", "mongo": "ok"}

    @app.get("/scan")
    def scan_page(request: Request):
        settings = request.app.state.settings
        return templates.TemplateResponse(
            request,
            "scan.html",
            {
                "scans": _recent_scans(request.app.state.db),
                "music_root": str(settings.music_root),
                "root": None,
                "error": None,
            },
        )

    @app.post("/scan")
    def start_scan(request: Request, root: str = Form(...)):
        settings = request.app.state.settings
        db = request.app.state.db
        try:
            folder = validate_scan_root(root, settings)
        except ValueError as exc:
            return templates.TemplateResponse(
                request,
                "scan.html",
                {
                    "scans": _recent_scans(db),
                    "music_root": str(settings.music_root),
                    "root": root,
                    "error": str(exc),
                },
                status_code=400,
            )

        scan_id = create_scan(db, folder)
        Thread(
            target=_run_scan,
            args=(settings, db, folder, scan_id),
            daemon=True,
        ).start()
        return RedirectResponse(f"/scan/{scan_id}", status_code=303)

    @app.get("/scan/{scan_id}")
    def scan_detail(request: Request, scan_id: str):
        db = request.app.state.db
        try:
            oid = ObjectId(scan_id)
        except (InvalidId, TypeError):
            raise HTTPException(status_code=404)

        scan = db.scans.find_one({"_id": oid})
        if scan is None:
            raise HTTPException(status_code=404)

        files = list(db.files.find({"scan_id": oid}).sort("filename", 1).limit(100))
        return templates.TemplateResponse(
            request,
            "scan_detail.html",
            {"scan": scan, "files": files},
        )

    @app.get("/import")
    def import_page(request: Request):
        files, total = _pending_files(request.app.state.db)
        return templates.TemplateResponse(
            request,
            "import.html",
            {"files": files, "total": total, "error": None},
        )

    @app.post("/import")
    def run_import(
        request: Request,
        file_ids: list[str] = Form(default_factory=list),
        original_policy: str = Form("trash"),
        dry_run: bool = Form(False),
    ):
        db = request.app.state.db
        settings = request.app.state.settings
        files, total = _pending_files(db)

        if original_policy not in ORIGINAL_POLICIES:
            return templates.TemplateResponse(
                request,
                "import.html",
                {"files": files, "total": total, "error": "unknown original policy"},
                status_code=400,
            )

        ids = []
        for raw in file_ids:
            try:
                ids.append(ObjectId(raw))
            except (InvalidId, TypeError):
                continue

        if not ids:
            return templates.TemplateResponse(
                request,
                "import.html",
                {"files": files, "total": total, "error": "select at least one file"},
                status_code=400,
            )

        results = import_files(
            settings,
            db,
            file_ids=ids,
            original_policy=original_policy,
            dry_run=dry_run,
        )
        return templates.TemplateResponse(
            request,
            "import_results.html",
            {"results": results, "dry_run": dry_run},
        )

    @app.get("/duplicates")
    def duplicates_page(request: Request):
        groups = find_duplicate_groups(request.app.state.db)
        return templates.TemplateResponse(
            request,
            "duplicates.html",
            {
                "groups": groups,
                "total_bytes": sum(group.wasted_bytes for group in groups),
                "error": None,
            },
        )

    @app.post("/duplicates/resolve")
    def resolve_duplicates(
        request: Request,
        fingerprint: str = Form(...),
        action: str = Form(...),
        dry_run: bool = Form(False),
    ):
        db = request.app.state.db
        settings = request.app.state.settings

        if action not in RESOLUTION_ACTIONS:
            groups = find_duplicate_groups(db)
            return templates.TemplateResponse(
                request,
                "duplicates.html",
                {
                    "groups": groups,
                    "total_bytes": sum(group.wasted_bytes for group in groups),
                    "error": "unknown duplicate action",
                },
                status_code=400,
            )

        try:
            result = resolve_group(settings, db, fingerprint, action, dry_run)
        except LookupError:
            raise HTTPException(status_code=404)

        return templates.TemplateResponse(
            request,
            "duplicate_results.html",
            {"result": result},
        )

    @app.get("/library")
    def library_page(
        request: Request,
        q: str = "",
        artist: str = "",
        album: str = "",
        genre: str = "",
        year: int | None = None,
        page: int = 1,
    ):
        db = request.app.state.db
        result = search_tracks(
            db,
            q=q,
            artist=artist,
            album=album,
            genre=genre,
            year=year,
            page=page,
        )
        return templates.TemplateResponse(
            request,
            "library.html",
            {
                "result": result,
                "options": filter_options(db),
                "filters": {
                    "q": q,
                    "artist": artist,
                    "album": album,
                    "genre": genre,
                    "year": year,
                },
                "queue": _queue(result.tracks),
                "removed": request.query_params.get("removed") == "1",
            },
        )

    @app.get("/tracks/{track_id}")
    def track_detail(request: Request, track_id: str):
        track = get_track(request.app.state.db, _object_id(track_id))
        if track is None:
            raise HTTPException(status_code=404)
        return _track_page(request, track)

    @app.post("/tracks/{track_id}/delete")
    def remove_track(request: Request, track_id: str):
        db = request.app.state.db
        oid = _object_id(track_id)
        try:
            delete_track(db, oid)
        except LookupError:
            raise HTTPException(status_code=404)
        except TrackInPlaylistError as exc:
            track = get_track(db, oid)
            return _track_page(
                request,
                track,
                error=f"Track is used by playlist(s): {', '.join(exc.playlists)}",
                status_code=409,
            )
        return RedirectResponse("/library?removed=1", status_code=303)

    @app.get("/tracks/{track_id}/stream")
    def stream_track(request: Request, track_id: str):
        track = get_track(request.app.state.db, _object_id(track_id))
        if track is None:
            raise HTTPException(status_code=404)

        path = Path(track["path"])
        if not path.is_file():
            raise HTTPException(status_code=404)

        size = path.stat().st_size
        try:
            byte_range = parse_range(request.headers.get("range"), size)
        except ValueError:
            return Response(
                status_code=416,
                headers={"Accept-Ranges": "bytes", "Content-Range": f"bytes */{size}"},
            )

        if byte_range is None:
            return StreamingResponse(
                file_chunks(path, 0, size - 1),
                media_type="audio/mpeg",
                headers={"Accept-Ranges": "bytes", "Content-Length": str(size)},
            )

        start, end = byte_range
        return StreamingResponse(
            file_chunks(path, start, end),
            status_code=206,
            media_type="audio/mpeg",
            headers={
                "Accept-Ranges": "bytes",
                "Content-Range": f"bytes {start}-{end}/{size}",
                "Content-Length": str(end - start + 1),
            },
        )

    return app


app = create_app()
