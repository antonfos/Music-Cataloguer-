import pytest
from fastapi.testclient import TestClient
from pymongo.errors import PyMongoError

from app.web.routes import create_app


def test_health_ok(client):
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "mongo": "ok"}


def test_health_reports_unreachable_mongo(client, monkeypatch):
    def unreachable(db):
        raise PyMongoError("connection lost")

    monkeypatch.setattr("app.web.routes.ping", unreachable)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "mongo": "unreachable"}


def test_startup_fails_without_binaries(settings, db, monkeypatch):
    monkeypatch.setattr("app.web.routes.missing_binaries", lambda: ["fpcalc"])
    app = create_app(settings=settings, db=db, verify_binaries=True)

    with pytest.raises(RuntimeError, match="fpcalc"), TestClient(app):
        pass


def test_startup_fails_when_mongo_is_unreachable(settings, monkeypatch):
    def unreachable(db):
        raise PyMongoError("connection refused")

    monkeypatch.setattr("app.web.routes.ping", unreachable)
    app = create_app(settings=settings, db=object(), verify_binaries=False)

    with pytest.raises(RuntimeError, match="cannot reach MongoDB"), TestClient(app):
        pass
