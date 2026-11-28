import logging
from contextlib import asynccontextmanager
from pathlib import Path
from threading import Thread

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import FastAPI, Form, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pymongo.errors import PyMongoError

from app.checks import missing_binaries
from app.config import Settings, get_settings
from app.db import create_client, ensure_indexes, ping
from app.scan import create_scan, scan_folder, validate_scan_root

log = logging.getLogger(__name__)

WEB_DIR = Path(__file__).parent
templates = Jinja2Templates(directory=str(WEB_DIR / "templates"))


def _run_scan(settings: Settings, db, root: Path, scan_id: ObjectId) -> None:
    try:
        scan_folder(settings, db, root, scan_id=scan_id)
    except Exception:
        log.exception("scan failed for %s", root)


def _recent_scans(db):
    return list(db.scans.find().sort("started_at", -1).limit(10))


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
        return RedirectResponse("/scan", status_code=303)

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

    return app


app = create_app()
