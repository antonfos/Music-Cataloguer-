import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from pymongo.errors import PyMongoError

from app.checks import missing_binaries
from app.config import Settings, get_settings
from app.db import create_client, ensure_indexes, ping

log = logging.getLogger(__name__)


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

    @app.get("/health")
    def health(request: Request):
        try:
            ping(request.app.state.db)
        except PyMongoError:
            return JSONResponse({"status": "error", "mongo": "unreachable"}, status_code=503)
        return {"status": "ok", "mongo": "ok"}

    return app


app = create_app()
