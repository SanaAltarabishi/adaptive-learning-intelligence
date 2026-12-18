from types import SimpleNamespace

import psycopg
from fastapi.testclient import TestClient

from app.db import pool
from app.main import app


def test_get_pool_uses_connection_health_and_lifetime_settings(monkeypatch):
    captured = {}

    class FakeConnectionPool:
        def __new__(cls, *args, **kwargs):
            captured.update(kwargs)
            return object()

    monkeypatch.setattr(
        pool, "get_settings", lambda: SimpleNamespace(database_url="postgresql://test")
    )
    monkeypatch.setattr(pool, "ConnectionPool", FakeConnectionPool)
    pool.get_pool.cache_clear()
    try:
        pool.get_pool()
    finally:
        pool.get_pool.cache_clear()

    assert "check" not in captured
    assert captured["min_size"] == 2
    assert captured["max_size"] == 15
    assert captured["max_idle"] == 300
    assert captured["max_lifetime"] == 600
    assert captured["timeout"] == 15


def test_operational_error_on_route_returns_service_unavailable():
    async def unavailable_route():
        raise psycopg.OperationalError("connection lost")

    app.add_api_route("/_test/database-unavailable", unavailable_route, methods=["GET"])
    route = app.router.routes[-1]
    try:
        response = TestClient(app).get("/_test/database-unavailable")
    finally:
        app.router.routes.remove(route)

    assert response.status_code == 503
    assert response.json() == {"detail": "Database temporarily unavailable, please retry"}
    assert response.headers["Retry-After"] == "2"
