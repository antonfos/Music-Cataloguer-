import logging
from contextlib import asynccontextmanager
from datetime import UTC, datetime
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
from app.normalise import sanitise_component
from app.playlists import (
    PlaylistNameError,
    add_tracks,
    create_playlist,
    delete_playlist,
    export_playlist,
    get_playlist,
    list_playlists,
    playlist_tracks,
    rename_playlist,
)
from app.playlists import (
    move_track as move_playlist_track,
)
from app.playlists import (
    remove_track as remove_playlist_track,
)
from app.scan import create_scan, excluded_dirs, scan_folder, validate_scan_root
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


def _playlist_page(
    request: Request,
    db,
    playlist: dict,
    q: str = "",
    error: str | None = None,
    status_code: int = 200,
):
    tracks, missing = playlist_tracks(db, playlist)
    results = search_tracks(db, q=q, page_size=25) if q.strip() else None
    return templates.TemplateResponse(
        request,
        "playlist.html",
        {
            "playlist": playlist,
            "tracks": tracks,
            "missing": missing,
            "queue": _queue(tracks),
            "q": q,
            "results": results,
            "error": error,
            "default_target": sanitise_component(playlist["name"]),
            "exports_root": request.app.state.settings.exports_dir,
        },
        status_code=status_code,
    )


def _run_scan(settings: Settings, db, root: Path, scan_id: ObjectId) -> None:
    try:
        scan_folder(settings, db, root, scan_id=scan_id)
    except Exception:
        log.exception("scan failed for %s", root)


def _result_document(result) -> dict:
    return {
        "file_id": result.file_id,
        "filename": result.filename,
        "status": result.status,
        "path": result.path,
        "message": result.message,
    }


def _run_import(
    settings: Settings,
    db,
    import_id: ObjectId,
    file_ids: list[ObjectId],
    original_policy: str,
    dry_run: bool,
) -> None:
    def starting(document: dict) -> None:
        db.imports.update_one(
            {"_id": import_id},
            {
                "$set": {
                    "current_file": document["filename"],
                    "current_path": document["path"],
                    "updated_at": datetime.now(UTC),
                }
            },
        )

    def record(result) -> None:
        db.imports.update_one(
            {"_id": import_id},
            {
                "$inc": {"processed": 1},
                "$push": {"results": _result_document(result)},
                "$set": {"updated_at": datetime.now(UTC)},
            },
        )

    def should_stop() -> bool:
        job = db.imports.find_one({"_id": import_id}, {"cancel_requested": 1})
        return bool(job and job.get("cancel_requested"))

    try:
        import_files(
            settings,
            db,
            file_ids=file_ids,
            original_policy=original_policy,
            dry_run=dry_run,
            on_progress=record,
            should_stop=should_stop,
            on_file_start=starting,
        )
    except Exception as exc:
        log.exception("import %s failed", import_id)
        db.imports.update_one(
            {"_id": import_id},
            {
                "$set": {
                    "status": "error",
                    "error": str(exc),
                    "current_file": None,
                    "current_path": None,
                    "finished_at": datetime.now(UTC),
                    "updated_at": datetime.now(UTC),
                }
            },
        )
        return

    job = db.imports.find_one(
        {"_id": import_id},
        {"cancel_requested": 1, "processed": 1, "total": 1},
    )
    stopped = bool(job and job.get("cancel_requested") and job["processed"] < job["total"])
    db.imports.update_one(
        {"_id": import_id},
        {
            "$set": {
                "status": "cancelled" if stopped else "complete",
                "current_file": None,
                "current_path": None,
                "finished_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            }
        },
    )


def _import_job(db, import_id: str) -> dict:
    job = db.imports.find_one({"_id": _object_id(import_id)})
    if job is None:
        raise HTTPException(status_code=404)
    return job


def _run_dedupe(
    settings: Settings,
    db,
    run_id: ObjectId,
    groups: list[tuple[str, str]],
    action: str,
    dry_run: bool,
) -> None:
    try:
        for fingerprint, label in groups:
            db.dedupe_runs.update_one(
                {"_id": run_id},
                {
                    "$set": {
                        "current_fingerprint": fingerprint,
                        "current_label": label,
                        "updated_at": datetime.now(UTC),
                    }
                },
            )
            try:
                result = resolve_group(settings, db, fingerprint, action, dry_run)
            except LookupError:
                db.dedupe_runs.update_one(
                    {"_id": run_id},
                    {
                        "$inc": {"processed": 1, "skipped": 1},
                        "$set": {"updated_at": datetime.now(UTC)},
                    },
                )
                continue

            update: dict = {
                "$inc": {
                    "processed": 1,
                    "duplicates": len(result.duplicates),
                    "bytes": result.size_bytes,
                    "errors": len(result.messages),
                },
                "$set": {"updated_at": datetime.now(UTC)},
            }
            if result.messages:
                update["$push"] = {
                    "messages": {
                        "$each": [f"{label}: {message}" for message in result.messages],
                        "$slice": -50,
                    }
                }
            db.dedupe_runs.update_one({"_id": run_id}, update)
    except Exception as exc:
        log.exception("duplicate cleanup %s failed", run_id)
        db.dedupe_runs.update_one(
            {"_id": run_id},
            {
                "$set": {
                    "status": "error",
                    "error": str(exc),
                    "current_fingerprint": None,
                    "current_label": None,
                    "finished_at": datetime.now(UTC),
                    "updated_at": datetime.now(UTC),
                }
            },
        )
        return

    db.dedupe_runs.update_one(
        {"_id": run_id},
        {
            "$set": {
                "status": "complete",
                "current_fingerprint": None,
                "current_label": None,
                "finished_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
            }
        },
    )


INTERRUPTED_MESSAGE = (
    "The import stopped because the server restarted while it was running. "
    "Files that finished importing were kept; the rest are still pending."
)


def _recover_interrupted_imports(db, repo_dir: Path) -> int:
    now = datetime.now(UTC)
    result = db.imports.update_many(
        {"status": "running"},
        {
            "$set": {
                "status": "interrupted",
                "current_file": None,
                "current_path": None,
                "error": INTERRUPTED_MESSAGE,
                "finished_at": now,
                "updated_at": now,
            }
        },
    )
    if not result.modified_count:
        return 0

    if repo_dir.is_dir():
        for partial in repo_dir.rglob("*.part"):
            partial.unlink(missing_ok=True)
    return result.modified_count


DEDUPE_INTERRUPTED_MESSAGE = (
    "The duplicate cleanup stopped because the server restarted while it was running. "
    "Groups already handled were kept; the rest are still listed."
)


def _recover_interrupted_dedupe_runs(db) -> int:
    now = datetime.now(UTC)
    result = db.dedupe_runs.update_many(
        {"status": "running"},
        {
            "$set": {
                "status": "interrupted",
                "current_fingerprint": None,
                "current_label": None,
                "error": DEDUPE_INTERRUPTED_MESSAGE,
                "finished_at": now,
                "updated_at": now,
            }
        },
    )
    return result.modified_count


def _duplicates_context(db, settings: Settings, error: str | None = None) -> dict:
    groups = find_duplicate_groups(db, settings.repo_dir)
    running = db.dedupe_runs.find_one({"status": "running"}, sort=[("started_at", -1)])
    return {
        "groups": groups,
        "total_bytes": sum(group.wasted_bytes for group in groups),
        "error": error,
        "running_run": running,
    }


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

    recovered = _recover_interrupted_imports(app.state.db, settings.repo_dir)
    if recovered:
        log.warning("marked %d running import(s) as interrupted", recovered)

    recovered_runs = _recover_interrupted_dedupe_runs(app.state.db)
    if recovered_runs:
        log.warning("marked %d running duplicate cleanup(s) as interrupted", recovered_runs)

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
                "default_root": str(settings.default_scan_root.expanduser()),
                "library_dir": (
                    str(settings.music_library.expanduser()) if settings.music_library else None
                ),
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
                    "default_root": str(settings.default_scan_root.expanduser()),
                    "library_dir": (
                        str(settings.music_library.expanduser())
                        if settings.music_library
                        else None
                    ),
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

    @app.get("/scan/browse")
    def browse_folders(request: Request, path: str = ""):
        settings = request.app.state.settings
        root = Path(path).expanduser() if path.strip() else settings.default_scan_root
        root = root.resolve()

        if not root.is_dir():
            return JSONResponse({"error": f"not a directory: {root}"}, status_code=400)

        try:
            entries = sorted(root.iterdir(), key=lambda entry: entry.name.lower())
        except OSError as exc:
            return JSONResponse({"error": str(exc)}, status_code=400)

        excluded = excluded_dirs(settings)
        directories = []
        for entry in entries:
            try:
                if not entry.is_dir():
                    continue
                resolved = entry.resolve()
            except OSError:
                continue
            if resolved in excluded:
                continue
            directories.append({"name": entry.name, "path": str(resolved)})

        parent = root.parent
        library = settings.music_library
        return JSONResponse(
            {
                "path": str(root),
                "parent": str(parent) if parent != root else None,
                "root": str(settings.music_root.expanduser().resolve()),
                "library": str(library.expanduser().resolve()) if library else None,
                "directories": directories,
            }
        )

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
    def import_page(request: Request, cancelled: str = ""):
        files, total = _pending_files(request.app.state.db)
        return templates.TemplateResponse(
            request,
            "import.html",
            {
                "files": files,
                "total": total,
                "error": None,
                "cancelled": cancelled == "1",
            },
        )

    @app.post("/import")
    def run_import(
        request: Request,
        file_ids: list[str] = Form(default_factory=list),
        original_policy: str = Form("trash"),
        dry_run: bool = Form(False),
        all_pending: bool = Form(False),
    ):
        db = request.app.state.db
        settings = request.app.state.settings
        files, total = _pending_files(db)

        if original_policy not in ORIGINAL_POLICIES:
            return templates.TemplateResponse(
                request,
                "import.html",
                {
                    "files": files,
                    "total": total,
                    "error": "unknown original policy",
                    "cancelled": False,
                },
                status_code=400,            )

        if all_pending:
            ids = [
                document["_id"]
                for document in db.files.find({"status": "pending"}, {"_id": 1})
            ]
        else:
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
                {
                    "files": files,
                    "total": total,
                    "error": "select at least one file",
                    "cancelled": False,
                },
                status_code=400,
            )

        job_id = db.imports.insert_one(
            {
                "status": "running",
                "file_ids": ids,
                "original_policy": original_policy,
                "dry_run": dry_run,
                "total": db.files.count_documents(
                    {"_id": {"$in": ids}, "status": "pending"}
                ),
                "processed": 0,
                "results": [],
                "error": None,
                "cancel_requested": False,
                "current_file": None,
                "current_path": None,
                "started_at": datetime.now(UTC),
                "updated_at": datetime.now(UTC),
                "finished_at": None,
            }
        ).inserted_id

        Thread(
            target=_run_import,
            args=(settings, db, job_id, ids, original_policy, dry_run),
            daemon=True,
        ).start()
        return RedirectResponse(f"/import/{job_id}", status_code=303)

    @app.get("/import/{import_id}")
    def import_progress(request: Request, import_id: str):
        job = _import_job(request.app.state.db, import_id)
        if job["status"] == "complete":
            return RedirectResponse(f"/import/{import_id}/results", status_code=303)
        if job["status"] == "cancelled":
            return RedirectResponse("/import?cancelled=1", status_code=303)

        percent = round(job["processed"] / job["total"] * 100) if job["total"] else 0
        return templates.TemplateResponse(
            request,
            "import_progress.html",
            {"job": job, "percent": percent},
        )

    @app.post("/import/{import_id}/cancel")
    def cancel_import(request: Request, import_id: str):
        job = _import_job(request.app.state.db, import_id)
        if job["status"] == "running":
            request.app.state.db.imports.update_one(
                {"_id": job["_id"], "status": "running"},
                {"$set": {"cancel_requested": True}},
            )
        return RedirectResponse(f"/import/{import_id}", status_code=303)

    @app.get("/import/{import_id}/results")
    def import_results(request: Request, import_id: str):
        job = _import_job(request.app.state.db, import_id)
        return templates.TemplateResponse(
            request,
            "import_results.html",
            {
                "job": job,
                "results": job["results"],
                "dry_run": job["dry_run"],
            },
        )

    @app.get("/duplicates")
    def duplicates_page(request: Request):
        context = _duplicates_context(
            request.app.state.db, request.app.state.settings
        )
        return templates.TemplateResponse(request, "duplicates.html", context)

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
            context = _duplicates_context(db, settings, "unknown duplicate action")
            return templates.TemplateResponse(
                request,
                "duplicates.html",
                context,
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

    @app.post("/duplicates/resolve-all")
    def resolve_all_duplicates(
        request: Request,
        action: str = Form(""),
        dry_run: bool = Form(False),
    ):
        db = request.app.state.db
        settings = request.app.state.settings

        if action not in RESOLUTION_ACTIONS:
            context = _duplicates_context(db, settings, "choose a duplicate action")
            return templates.TemplateResponse(
                request,
                "duplicates.html",
                context,
                status_code=400,
            )

        running = db.dedupe_runs.find_one(
            {"status": "running"}, sort=[("started_at", -1)]
        )
        if running is not None:
            return RedirectResponse(
                f"/duplicates/runs/{running['_id']}", status_code=303
            )

        groups = find_duplicate_groups(db, settings.repo_dir)
        if not groups:
            context = _duplicates_context(
                db, settings, "no duplicate groups to process"
            )
            return templates.TemplateResponse(
                request,
                "duplicates.html",
                context,
                status_code=400,
            )

        now = datetime.now(UTC)
        run_id = db.dedupe_runs.insert_one(
            {
                "status": "running",
                "action": action,
                "dry_run": dry_run,
                "total": len(groups),
                "processed": 0,
                "skipped": 0,
                "duplicates": 0,
                "bytes": 0,
                "errors": 0,
                "messages": [],
                "current_fingerprint": None,
                "current_label": None,
                "started_at": now,
                "updated_at": now,
                "finished_at": None,
                "error": None,
            }
        ).inserted_id

        Thread(
            target=_run_dedupe,
            args=(
                settings,
                db,
                run_id,
                [(group.fingerprint, f"{group.artist} - {group.title}") for group in groups],
                action,
                dry_run,
            ),
            daemon=True,
        ).start()
        return RedirectResponse(f"/duplicates/runs/{run_id}", status_code=303)

    @app.get("/duplicates/runs/{run_id}")
    def dedupe_run_page(request: Request, run_id: str):
        run = request.app.state.db.dedupe_runs.find_one(
            {"_id": _object_id(run_id)}
        )
        if run is None:
            raise HTTPException(status_code=404)

        percent = round(run["processed"] / run["total"] * 100) if run["total"] else 0
        return templates.TemplateResponse(
            request,
            "dedupe_run.html",
            {"run": run, "percent": percent},
        )

    @app.get("/library")
    def library_page(
        request: Request,
        q: str = "",
        artist: str = "",
        album: str = "",
        genre: str = "",
        year: str = "",
        page: str = "1",
    ):
        db = request.app.state.db
        error = None
        year_value = None
        if year.strip():
            try:
                year_value = int(year)
            except ValueError:
                error = "Year must be a whole number."

        try:
            page_value = max(1, int(page))
        except ValueError:
            page_value = 1

        result = search_tracks(
            db,
            q=q,
            artist=artist,
            album=album,
            genre=genre,
            year=year_value,
            page=page_value,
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
                    "year": year_value if year_value is not None else "",
                },
                "queue": _queue(result.tracks),
                "removed": request.query_params.get("removed") == "1",
                "error": error,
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

    @app.get("/playlists")
    def playlists_page(request: Request, error: str | None = None):
        playlists = list_playlists(request.app.state.db)
        return templates.TemplateResponse(
            request,
            "playlists.html",
            {"playlists": playlists, "error": error},
        )

    @app.post("/playlists")
    def create_playlist_route(request: Request, name: str = Form("")):
        db = request.app.state.db
        try:
            playlist_id = create_playlist(db, name)
        except PlaylistNameError as exc:
            return templates.TemplateResponse(
                request,
                "playlists.html",
                {"playlists": list_playlists(db), "error": str(exc)},
                status_code=400,
            )
        return RedirectResponse(f"/playlists/{playlist_id}", status_code=303)

    @app.get("/playlists/{playlist_id}")
    def playlist_detail(request: Request, playlist_id: str, q: str = ""):
        db = request.app.state.db
        playlist = get_playlist(db, _object_id(playlist_id))
        if playlist is None:
            raise HTTPException(status_code=404)
        return _playlist_page(request, db, playlist, q=q)

    @app.post("/playlists/{playlist_id}/rename")
    def rename_playlist_route(request: Request, playlist_id: str, name: str = Form("")):
        db = request.app.state.db
        oid = _object_id(playlist_id)
        try:
            rename_playlist(db, oid, name)
        except LookupError:
            raise HTTPException(status_code=404)
        except PlaylistNameError as exc:
            playlist = get_playlist(db, oid)
            return _playlist_page(request, db, playlist, error=str(exc), status_code=400)
        return RedirectResponse(f"/playlists/{oid}", status_code=303)

    @app.post("/playlists/{playlist_id}/delete")
    def delete_playlist_route(request: Request, playlist_id: str):
        try:
            delete_playlist(request.app.state.db, _object_id(playlist_id))
        except LookupError:
            raise HTTPException(status_code=404)
        return RedirectResponse("/playlists", status_code=303)

    @app.post("/playlists/{playlist_id}/tracks")
    def add_playlist_tracks(
        request: Request,
        playlist_id: str,
        track_ids: list[str] = Form(default_factory=list),
    ):
        db = request.app.state.db
        oid = _object_id(playlist_id)
        if get_playlist(db, oid) is None:
            raise HTTPException(status_code=404)

        ids = []
        for raw in track_ids:
            try:
                ids.append(ObjectId(raw))
            except (InvalidId, TypeError):
                continue
        add_tracks(db, oid, ids)
        return RedirectResponse(f"/playlists/{oid}", status_code=303)

    @app.post("/playlists/{playlist_id}/tracks/{track_id}/remove")
    def remove_playlist_track_route(request: Request, playlist_id: str, track_id: str):
        db = request.app.state.db
        oid = _object_id(playlist_id)
        try:
            remove_playlist_track(db, oid, _object_id(track_id))
        except LookupError:
            raise HTTPException(status_code=404)
        return RedirectResponse(f"/playlists/{oid}", status_code=303)

    @app.post("/playlists/{playlist_id}/tracks/{track_id}/move")
    def move_playlist_track_route(
        request: Request,
        playlist_id: str,
        track_id: str,
        direction: str = Form(""),
    ):
        db = request.app.state.db
        oid = _object_id(playlist_id)
        try:
            move_playlist_track(db, oid, _object_id(track_id), direction)
        except LookupError:
            raise HTTPException(status_code=404)
        except ValueError:
            raise HTTPException(status_code=400)
        return RedirectResponse(f"/playlists/{oid}", status_code=303)

    @app.post("/playlists/{playlist_id}/export")
    def export_playlist_route(
        request: Request,
        playlist_id: str,
        target: str = Form(""),
    ):
        db = request.app.state.db
        oid = _object_id(playlist_id)
        playlist = get_playlist(db, oid)
        if playlist is None:
            raise HTTPException(status_code=404)

        try:
            result = export_playlist(request.app.state.settings, db, oid, target)
        except ValueError as exc:
            return _playlist_page(request, db, playlist, error=str(exc), status_code=400)

        return templates.TemplateResponse(
            request,
            "export_results.html",
            {"result": result},
        )

    return app


app = create_app()
