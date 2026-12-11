"""Postgres-backed implementer tests for T-031 (`GET /v1/assistants/{key}/allowed-origins`)."""

import uuid
from datetime import UTC, datetime, timedelta

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import Settings, get_settings
from app.logs import _tenant_id
from app.tenancy import set_tenant as real_set_tenant

SECRET = "t031-extra-session-secret-0123456789"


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
    made: list[uuid.UUID] = []

    def make(
        origins: list[str] | None,
        *,
        kind: str = "showcase",
        expires_at: datetime | None = None,
    ) -> tuple[uuid.UUID, str]:
        tenant_id = uuid.uuid4()
        key = f"pk_{tenant_id.hex}"
        with psycopg.connect(db.admin) as connection:
            if origins is None:
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                    "expires_at) VALUES (%s, %s, 'Test', %s, 'en', %s, %s)",
                    (tenant_id, f"t31-{tenant_id.hex[:12]}", kind, key, expires_at),
                )
            else:
                connection.execute(
                    "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
                    "allowed_origins, expires_at) "
                    "VALUES (%s, %s, 'Test', %s, 'en', %s, %s, %s)",
                    (tenant_id, f"t31-{tenant_id.hex[:12]}", kind, key, origins, expires_at),
                )
        made.append(tenant_id)
        return tenant_id, key

    yield make
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = ANY(%s)", (made,))


@pytest.fixture
def api_client(db):
    settings = _settings(db.app)
    main.app.dependency_overrides[get_settings] = lambda: settings
    try:
        yield TestClient(main.app)
    finally:
        main.app.dependency_overrides.clear()


def test_deleted_between_resolve_and_read_returns_404(db, api_client, make_tenant, monkeypatch):
    tenant_id, key = make_tenant(["https://a.example"])

    def delete_then_set_tenant(connection, resolved_id):
        assert resolved_id == tenant_id
        with psycopg.connect(db.admin) as admin_conn:
            admin_conn.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))
        real_set_tenant(connection, resolved_id)

    monkeypatch.setattr(main, "set_tenant", delete_then_set_tenant)

    response = api_client.get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 404


def test_binds_tenant_scope_preserves_order_and_does_not_check_visitor_token(
    api_client, make_tenant, monkeypatch
):
    origins = ["https://second.example:8443", "http://first.example"]
    tenant_id, key = make_tenant(origins)
    observed_scopes: list[str | None] = []

    def record_scope_and_set_tenant(connection, resolved_id):
        observed_scopes.append(_tenant_id.get())
        real_set_tenant(connection, resolved_id)

    monkeypatch.setattr(main, "set_tenant", record_scope_and_set_tenant)

    response = api_client.get(
        f"/v1/assistants/{key}/allowed-origins",
        headers={"Authorization": "Bearer forged.not-a-valid-token"},
    )

    assert response.status_code == 200
    assert response.json() == {"allowed_origins": origins}
    assert observed_scopes == [str(tenant_id)]
    assert _tenant_id.get() is None


def test_active_sandbox_returns_its_allowed_origins(api_client, make_tenant):
    _, key = make_tenant(
        None,
        kind="sandbox",
        expires_at=datetime.now(UTC) + timedelta(hours=1),
    )

    response = api_client.get(f"/v1/assistants/{key}/allowed-origins")

    assert response.status_code == 200
    assert response.json() == {"allowed_origins": []}
