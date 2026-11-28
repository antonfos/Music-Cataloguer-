import mongomock
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.web.routes import create_app


@pytest.fixture
def settings(tmp_path):
    return Settings(
        _env_file=None,
        mongodb_uri="mongodb://localhost:27017",
        db_name="music_catalog_test",
        music_root=tmp_path / "music",
    )


@pytest.fixture
def db():
    return mongomock.MongoClient().music_catalog_test


@pytest.fixture
def client(settings, db):
    app = create_app(settings=settings, db=db, verify_binaries=False)
    with TestClient(app) as test_client:
        yield test_client
