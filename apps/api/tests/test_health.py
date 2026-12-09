import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings

TEST_DATABASE_URL = "postgresql://test-host/test-db"


@pytest.fixture
def client():
    main.app.dependency_overrides[get_settings] = lambda: Settings(
        database_url=TEST_DATABASE_URL,
        session_secret="unused",
        turnstile_secret="unused",
        visitor_token_ttl_hours=24,
    )
    yield TestClient(main.app)
    main.app.dependency_overrides.clear()


def test_health_reports_ok_when_database_answers(client, monkeypatch):
    seen_urls = []
    monkeypatch.setattr(main, "ping", seen_urls.append)

    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok", "database": "ok"}
    assert seen_urls == [TEST_DATABASE_URL]


def test_health_reports_error_when_database_is_down(client, monkeypatch):
    def failing_ping(database_url):
        raise psycopg.OperationalError("connection refused: secret-detail")

    monkeypatch.setattr(main, "ping", failing_ping)

    response = client.get("/health")

    assert response.status_code == 503
    assert response.json() == {"status": "error", "database": "unavailable"}
    assert "secret-detail" not in response.text
