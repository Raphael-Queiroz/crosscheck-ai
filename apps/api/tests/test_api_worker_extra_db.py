"""Postgres-backed implementer tests for T-033a API lifespan and shared provider rest."""

# Imported pytest fixtures are test arguments, which ruff reads as redefinitions.
# ruff: noqa: F811

import threading
import time
import uuid

import psycopg
import pytest
from fastapi.testclient import TestClient

from app import main
from app.config import WorkerSettings, get_settings, get_worker_settings
from app.ingest import DocumentMeta, add_document
from app.providers import PaidEmbedResting, PgUsageStore, ProviderLayer, TransportError
from app.visitors import issue_token

from .pdf_fixtures import write_pdf
from .provider_fakes import Clock, embed_ok, respond
from .test_api_worker_db import (  # noqa: F401  (fixtures)
    MODEL,
    READY_DEADLINE_SECONDS,
    SECRET,
    FakeProviders,
    api_settings,
    no_other_work,
    statuses,
    worker_threads,
    world,
)
from .test_providers import COOLDOWN, ENV, slot
from .test_providers import settings as provider_settings

FREE_KEY = ENV["EMBED_API_KEY"]
PAID_KEY = ENV["EMBED_PAID_API_KEY"]


class ObservingProviderLayer(ProviderLayer):
    """Real ProviderLayer that signals an Event when embed_documents observes PaidEmbedResting."""

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.worker_saw_rest = threading.Event()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        try:
            return super().embed_documents(texts)
        except PaidEmbedResting:
            self.worker_saw_rest.set()
            raise


def test_shared_provider_layer_between_messages_route_and_worker_bidirectional_rest(
    db, tmp_path, no_other_work
):
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    tenant_id = uuid.uuid4()
    key = f"pk_{tenant_id.hex}"
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM usage_counter")
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, "
            "allowed_origins) VALUES (%s, %s, 'Shared Rest', 'showcase', 'en', %s, '{*}')",
            (tenant_id, f"sr-{tenant_id.hex[:12]}", key),
        )
        visitor_id = connection.execute(
            "INSERT INTO visitor (ip_hash) VALUES ('hash') RETURNING id"
        ).fetchone()[0]

    clock = Clock()
    paid_calls: list[list[str]] = []
    paid_mode = ["timeout"]

    def transport(url, headers, body, timeout):
        token = headers["Authorization"].removeprefix("Bearer ")
        if token == FREE_KEY:
            return respond(429, {"error": {"message": "free quota"}})
        paid_calls.append(list(body["input"]))
        if paid_mode[0] == "timeout":
            raise TransportError("TimeoutError")
        return embed_ok(body, db.embed_dim, prompt_tokens=10)

    store = PgUsageStore(lambda: psycopg.connect(db.app))
    shared_providers = ObservingProviderLayer(
        provider_settings([slot("a")], embed_model=MODEL, embed_dim=db.embed_dim),
        store=store,
        transport=transport,
        now=clock,
        environ=ENV,
    )
    auth = {"Authorization": f"Bearer {issue_token(visitor_id, SECRET, int(time.time()))}"}

    main.app.dependency_overrides[get_settings] = lambda: api_settings(db, data_dir)
    main.app.dependency_overrides[main.get_providers] = lambda: shared_providers
    main.app.dependency_overrides[get_worker_settings] = lambda: WorkerSettings(
        database_url_maintenance=db.maintenance, worker_poll_seconds=0.05
    )

    try:
        with TestClient(main.app) as client:
            # Direction 1 (route -> worker): question paid fallback hits TransportError and
            # starts the paid rest on the shared ProviderLayer.
            reply_error = client.post(
                f"/v1/assistants/{key}/messages",
                json={"question": "First question triggering rest"},
                headers=auth,
            )
            assert reply_error.status_code == 200
            assert reply_error.json()["outcome"] == "error"
            assert len(paid_calls) == 1

            # Register a pending document; the worker hits PaidEmbedResting with no paid call
            # and returns the document to pending.
            doc1 = add_document(
                db.app,
                data_dir,
                tenant_id,
                write_pdf(tmp_path / "doc1.pdf", ["Torque nut to specification."]),
                DocumentMeta(title="Doc 1"),
            )
            assert shared_providers.worker_saw_rest.wait(timeout=READY_DEADLINE_SECONDS)
            assert len(paid_calls) == 1

            # Once the rest ends and the provider recovers, the worker indexes doc1 to ready.
            paid_mode[0] = "ok"
            clock.advance(COOLDOWN)
            deadline = time.monotonic() + READY_DEADLINE_SECONDS
            while statuses(db, [doc1]) != ["ready"]:
                assert time.monotonic() < deadline, statuses(db, [doc1])
                time.sleep(0.05)
            assert len(paid_calls) == 2

            # Direction 2 (worker -> route): a worker paid embedding TransportError marks doc2
            # failed and rests the paid key, so a question falling to paid gets limit_reached
            # with zero extra paid calls.
            paid_mode[0] = "timeout"
            doc2 = add_document(
                db.app,
                data_dir,
                tenant_id,
                write_pdf(tmp_path / "doc2.pdf", ["Inspect cotter pin alignment."]),
                DocumentMeta(title="Doc 2"),
            )
            deadline = time.monotonic() + READY_DEADLINE_SECONDS
            while statuses(db, [doc2]) != ["failed"]:
                assert time.monotonic() < deadline, statuses(db, [doc2])
                time.sleep(0.05)
            assert len(paid_calls) == 3

            reply_limited = client.post(
                f"/v1/assistants/{key}/messages",
                json={"question": "Question during worker-triggered rest"},
                headers=auth,
            )
            assert reply_limited.status_code == 200
            assert reply_limited.json()["outcome"] == "limit_reached"
            assert len(paid_calls) == 3

        assert worker_threads() == []
    finally:
        main.app.dependency_overrides.clear()
        get_worker_settings.cache_clear()
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))
            connection.execute("DELETE FROM visitor WHERE id = %s", (visitor_id,))
            connection.execute("DELETE FROM usage_counter")


@pytest.mark.parametrize(
    "bad_poll",
    ["0", "-1", "inf", "nan", "abc", "", str(threading.TIMEOUT_MAX + 1)],
    ids=["zero", "negative", "inf", "nan", "alpha", "empty", "above_timeout_max"],
)
def test_invalid_worker_poll_seconds_prevents_startup_without_leaking_url(
    db, world, monkeypatch, bad_poll
):
    secret_pw = "maint_startup_secret_xyz"
    secret_url = f"postgresql://maintenance:{secret_pw}@localhost:5432/crosscheck"
    main.app.dependency_overrides[get_settings] = lambda: api_settings(db, world["data_dir"])
    main.app.dependency_overrides[main.get_providers] = lambda: FakeProviders(db.embed_dim)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", secret_url)
    monkeypatch.setenv("WORKER_POLL_SECONDS", bad_poll)
    get_worker_settings.cache_clear()

    with pytest.raises(Exception) as raised:
        with TestClient(main.app):
            pass

    message = str(raised.value)
    assert "worker_poll_seconds" in message.lower()
    assert secret_url not in message
    assert secret_pw not in message
    assert worker_threads() == []
    assert statuses(db, world["documents"]) == ["pending", "processing"]


def test_api_lifespan_restarts_cleanly_across_sequential_runs(db, world, tmp_path):
    fake = FakeProviders(db.embed_dim)
    main.app.dependency_overrides[get_settings] = lambda: api_settings(db, world["data_dir"])
    main.app.dependency_overrides[main.get_providers] = lambda: fake
    main.app.dependency_overrides[get_worker_settings] = lambda: WorkerSettings(
        database_url_maintenance=db.maintenance, worker_poll_seconds=0.05
    )

    with TestClient(main.app):
        assert len(worker_threads()) == 1
        deadline = time.monotonic() + READY_DEADLINE_SECONDS
        while statuses(db, world["documents"]) != ["ready", "ready"]:
            assert time.monotonic() < deadline, statuses(db, world["documents"])
            time.sleep(0.05)
    assert worker_threads() == []

    third = add_document(
        db.app,
        world["data_dir"],
        world["tenant_id"],
        write_pdf(tmp_path / "third.pdf", ["Third manual indexed after restart."]),
        DocumentMeta(title="Third manual"),
    )
    with TestClient(main.app):
        assert len(worker_threads()) == 1
        deadline = time.monotonic() + READY_DEADLINE_SECONDS
        while statuses(db, [third]) != ["ready"]:
            assert time.monotonic() < deadline, statuses(db, [third])
            time.sleep(0.05)
    assert worker_threads() == []
