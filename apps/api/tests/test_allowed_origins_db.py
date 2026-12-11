"""Acceptance tests for T-031: `GET /v1/assistants/{key}/allowed-origins` (R-WID-04, D-035).

The route needs no visitor token and returns only the tenant's `allowed_origins`, as stored.
The two-tenant test connects as the superuser of the test database, which row-level security
does not bind, so it fails unless the read names the id that `resolve_tenant` returned (T-026b).
"""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings

SECRET = "t031-session-secret-0123456789abcdef"


def _settings(database_url: str) -> Settings:
    return Settings(
        database_url=database_url,
        session_secret=SECRET,
        turnstile_secret="1x0000000000000000000000000000000AA",
        visitor_token_ttl_hours=24,
        retrieval_top_k=8,
        retrieval_candidates=30,
        retrieval_rrf_k=60,
        question_max_chars=500,
        retrieval_min_similarity=None,
    )


@pytest.fixture
def make_tenant(db):
    """make_tenant(origins, expires_at=None) -> public key. Rows are removed after the test."""
    made: list[uuid.UUID] = []

    def make(origins: list[str] | None, expires_at: datetime | None = None) -> str:
        tenant_id = uuid.uuid4()
        key = f"pk_{tenant_id.hex}"
        with psycopg.connect(db.admin) as connection:
            if origins is None:  # column default; a sandbox must have an expiry (tenant_check)
                expires_at = expires_at or datetime.now(UTC) + timedelta(hours=1)
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                    "expires_at) VALUES (%s, %s, 'Test', 'sandbox', 'en', %s, %s)",
                    (tenant_id, f"x-{tenant_id.hex[:12]}", key, expires_at),
                )
            else:
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                    "allowed_origins, expires_at) "
                    "VALUES (%s, %s, 'Test', 'showcase', 'en', %s, %s, %s)",
                    (tenant_id, f"x-{tenant_id.hex[:12]}", key, origins, expires_at),
                )
        made.append(tenant_id)
        return key

    yield make
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made,))


@pytest.fixture
def client(db):
    def make(database_url: str | None = None) -> TestClient:
        settings = _settings(database_url or db.app)
        main.app.dependency_overrides[get_settings] = lambda: settings
        return TestClient(main.app)

    yield make
    main.app.dependency_overrides.clear()


def test_returns_only_the_stored_list_without_a_visitor_token(client, make_tenant):
    key = make_tenant(["https://a.example", "http://localhost:3000"])

    response = client().get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 200
    assert response.json() == {"allowed_origins": ["https://a.example", "http://localhost:3000"]}


def test_showcase_star_is_returned_as_stored(client, make_tenant):
    key = make_tenant(["*"])

    response = client().get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 200
    assert response.json() == {"allowed_origins": ["*"]}


def test_column_default_gives_an_empty_list(client, make_tenant):
    key = make_tenant(None)

    response = client().get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 200
    assert response.json() == {"allowed_origins": []}


def test_unknown_key_is_404(client):
    response = client().get("/v1/assistants/pk_does_not_exist/allowed-origins")

    assert response.status_code == 404


def test_expired_sandbox_is_404(client, make_tenant):
    key = make_tenant(None, expires_at=datetime.now(UTC) - timedelta(minutes=1))

    response = client().get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 404


def test_each_key_reads_its_own_tenant_even_without_row_level_security(db, client, make_tenant):
    first = make_tenant(["https://first.example"])
    second = make_tenant(["https://second.example"])
    api = client(db.admin)

    assert api.get(f"/v1/assistants/{first}/allowed-origins").json() == {
        "allowed_origins": ["https://first.example"]
    }
    assert api.get(f"/v1/assistants/{second}/allowed-origins").json() == {
        "allowed_origins": ["https://second.example"]
    }
