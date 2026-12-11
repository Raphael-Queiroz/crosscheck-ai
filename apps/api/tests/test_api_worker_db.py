"""Acceptance tests for T-033a: the ingestion worker runs inside the API process (D-025 point 7,
D-037 point 2), and only the worker uses the maintenance role (R-TEN-05).

The API's startup (FastAPI lifespan) resolves `get_settings`, `get_worker_settings` and
`main.get_providers` through `app.dependency_overrides` when an override is set, starts
`ingest.run_worker` in a thread named `ingest-worker`, and stops it on shutdown.
Uses the real test Postgres (`db` fixture) and fake providers; no paid call.
"""

import threading
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient
from psycopg.conninfo import conninfo_to_dict

from app import main
from app.config import Settings, get_settings, get_worker_settings
from app.files import sign_file_token
from app.ingest import DocumentMeta, add_document
from app.providers import EmbedResult, Generation
from app.visitors import issue_token

from .pdf_fixtures import write_pdf
from .test_providers import settings as provider_settings
from .test_providers import slot

SECRET = "test-session-secret-worker"
MODEL = "embed-worker-test"
WORKER_THREAD = "ingest-worker"
READY_DEADLINE_SECONDS = 15


class FakeProviders:
    """Stands in for ProviderLayer in the routes and in the worker."""

    def __init__(self, dim: int):
        self.settings = provider_settings([slot("a")], embed_model=MODEL, embed_dim=dim)
        self.dim = dim
        self.indexed: list[str] = []

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        self.indexed.extend(texts)
        return [[0.5] * self.dim for _ in texts]

    def embed_query(self, text: str) -> EmbedResult:
        return EmbedResult([0.5] * self.dim, "free", 0.0)

    def generate(self, messages, schema, slots=None) -> Generation:
        return Generation(outcome="error")


def worker_threads() -> list[threading.Thread]:
    return [t for t in threading.enumerate() if t.name == WORKER_THREAD and t.is_alive()]


def api_settings(db, data_dir) -> Settings:
    return Settings(
        database_url=db.app,
        session_secret=SECRET,
        turnstile_secret="turnstile-test-secret",
        visitor_token_ttl_hours=24,
        data_dir=data_dir,
        chunk_chars=200,
        chunk_overlap=50,
    )


@pytest.fixture
def no_other_work(db):
    """Documents left pending by other tests must not be picked up by this worker."""
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'test_reset' "
            "WHERE status IN ('pending', 'processing')"
        )


@pytest.fixture
def world(db, tmp_path, no_other_work):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    tenant_id = uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
            "allowed_origins) VALUES (%s, %s, 'Worker Test', 'showcase', 'en', %s, '{*}')",
            (tenant_id, f"w-{tenant_id.hex[:12]}", f"pk_{tenant_id.hex}"),
        )
        visitor_id = connection.execute(
            "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
        ).fetchone()[0]
    pending = add_document(
        db.app,
        data_dir,
        tenant_id,
        write_pdf(tmp_path / "pending.pdf", ["Torque the castellated nut to the table value."]),
        DocumentMeta(title="Pending manual"),
    )
    interrupted = add_document(
        db.app,
        data_dir,
        tenant_id,
        write_pdf(tmp_path / "interrupted.pdf", ["Safety wire the bolt heads after torquing."]),
        DocumentMeta(title="Interrupted manual"),
    )
    with psycopg.connect(db.admin) as connection:  # left by a killed worker (R-ING-04)
        connection.execute(
            "UPDATE document SET status = 'processing' WHERE id = %s", (interrupted,)
        )
    yield {
        "data_dir": data_dir,
        "tenant_id": tenant_id,
        "key": f"pk_{tenant_id.hex}",
        "token": issue_token(visitor_id, SECRET, int(time.time())),
        "documents": [pending, interrupted],
    }
    main.app.dependency_overrides.clear()
    get_worker_settings.cache_clear()
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))
        connection.execute("DELETE FROM visitor WHERE id = %s", (visitor_id,))


def statuses(db, document_ids) -> list[str]:
    with psycopg.connect(db.admin) as connection:
        rows = connection.execute(
            "SELECT id, status FROM document WHERE id = ANY(%s)", (document_ids,)
        ).fetchall()
    found = dict(rows)
    return [found[document_id] for document_id in document_ids]


def test_worker_in_the_api_indexes_and_only_it_uses_the_maintenance_role(db, world, monkeypatch):
    from app.config import WorkerSettings

    fake = FakeProviders(db.embed_dim)
    main.app.dependency_overrides[get_settings] = lambda: api_settings(db, world["data_dir"])
    main.app.dependency_overrides[main.get_providers] = lambda: fake
    main.app.dependency_overrides[get_worker_settings] = lambda: WorkerSettings(
        database_url_maintenance=db.maintenance, worker_poll_seconds=0.05
    )
    monkeypatch.setattr(main, "verify_turnstile", lambda *args: True)

    connections: list[tuple[str | None, str]] = []
    real_connect = psycopg.connect

    def spy(conninfo="", *args, **kwargs):
        user = kwargs.get("user") or conninfo_to_dict(conninfo).get("user")
        connections.append((user, threading.current_thread().name))
        return real_connect(conninfo, *args, **kwargs)

    monkeypatch.setattr(psycopg, "connect", spy)
    auth = {"Authorization": f"Bearer {world['token']}"}
    key = world["key"]

    with TestClient(main.app) as client:
        assert len(worker_threads()) == 1
        deadline = time.monotonic() + READY_DEADLINE_SECONDS
        while statuses(db, world["documents"]) != ["ready", "ready"]:
            assert time.monotonic() < deadline, statuses(db, world["documents"])
            time.sleep(0.05)

        assert client.get("/health").status_code == 200
        assert client.post("/v1/visitors", json={"turnstile_token": "token"}).status_code == 201
        assert client.get(f"/v1/assistants/{key}", headers=auth).status_code == 200
        assert client.get(f"/v1/assistants/{key}/allowed-origins").status_code == 200
        reply = client.post(
            f"/v1/assistants/{key}/messages", json={"question": "How tight?"}, headers=auth
        )
        assert reply.status_code == 200
        document_id = world["documents"][0]
        file_token = sign_file_token(
            world["tenant_id"], document_id, SECRET, int(time.time()) + 3600
        )
        assert client.get(f"/v1/documents/{document_id}/file?t={file_token}").status_code == 200

    assert worker_threads() == []
    assert any("castellated nut" in text for text in fake.indexed)
    maintenance = [thread for user, thread in connections if user == "maintenance"]
    assert maintenance, "the worker never connected with the maintenance role"
    assert set(maintenance) == {WORKER_THREAD}
    assert any(user == "app" and thread != WORKER_THREAD for user, thread in connections)


@pytest.mark.parametrize("value", [None, "", "   "], ids=["unset", "empty", "blank"])
def test_api_does_not_start_without_a_maintenance_url(db, world, monkeypatch, value):
    main.app.dependency_overrides[get_settings] = lambda: api_settings(db, world["data_dir"])
    main.app.dependency_overrides[main.get_providers] = lambda: FakeProviders(db.embed_dim)
    if value is None:
        monkeypatch.delenv("DATABASE_URL_MAINTENANCE", raising=False)
    else:
        monkeypatch.setenv("DATABASE_URL_MAINTENANCE", value)
    get_worker_settings.cache_clear()

    with pytest.raises(Exception) as raised:
        with TestClient(main.app):
            pass

    assert "database_url_maintenance" in str(raised.value).lower()
    assert worker_threads() == []
    assert statuses(db, world["documents"]) == ["pending", "processing"]
