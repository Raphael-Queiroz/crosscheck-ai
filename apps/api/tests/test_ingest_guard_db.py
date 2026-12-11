"""Acceptance tests for T-033a: worker writes only from `processing`, rest puts a document back,
and an Ingestor limited to some tenants (the seed's) claims nothing else (D-037, PLAN "For T-033").

Uses the real test Postgres (`db` fixture).
"""

# Imported pytest fixtures are test arguments, which ruff reads as redefinitions.
# ruff: noqa: F811

import threading
import time
import uuid
from datetime import UTC, datetime, timedelta

import psycopg

from app.ingest import DocumentMeta, Ingestor, add_document, run_worker
from app.providers import LimitReached, PaidEmbedResting, ProviderError
from app.seed import run_seed

from .pdf_fixtures import write_pdf
from .test_ingest import (  # noqa: F401  (no_other_work is an autouse fixture)
    CHUNK_CHARS,
    CHUNK_OVERLAP,
    PAGES,
    FakeEmbedder,
    add,
    chunk_rows,
    data_dir,
    document_row,
    ingestor,
    make_tenant,
    no_other_work,
    set_status,
    tenant,
)
from .test_seed_db import MODEL as SEED_MODEL
from .test_seed_db import (  # noqa: F401  (fixtures)
    _FakeEmbed,
    _FakeFetch,
    clean_showcases,
    seed_tree,
)


def pdf(tmp_path, name="manual.pdf", pages=PAGES):
    return write_pdf(tmp_path / name, pages)


def insert_chunk(db, tenant_id, document_id, text="written by another worker"):
    vector = "[" + ",".join(["0.1"] * db.embed_dim) + "]"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
            "embedding_model) VALUES (%s, %s, 1, 0, %s, %s::vector, 'other-model')",
            (tenant_id, document_id, text, vector),
        )


# --- `ready` and `failed` only from `processing` ----------------------------------------------


def test_ready_is_not_written_when_the_document_left_processing(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))
    embedder = FakeEmbedder(db.embed_dim, on_call=lambda: set_status(db, document_id, "pending"))

    ingestor(db, data_dir, embedder).run_once()

    status, reason, *_ = document_row(db, document_id)
    assert (status, reason) == ("pending", None)
    assert chunk_rows(db, document_id) == []


def test_failed_is_not_written_and_chunks_stay_when_the_document_left_processing(
    db, data_dir, tenant, tmp_path
):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))

    def finished_elsewhere():
        set_status(db, document_id, "ready")
        insert_chunk(db, tenant, document_id)

    embedder = FakeEmbedder(
        db.embed_dim, error=ProviderError("embedding request failed"), on_call=finished_elsewhere
    )

    ingestor(db, data_dir, embedder).run_once()

    status, reason, *_ = document_row(db, document_id)
    assert (status, reason) == ("ready", None)
    assert [row[2] for row in chunk_rows(db, document_id)] == ["written by another worker"]


def test_ready_is_still_written_from_processing(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))

    assert ingestor(db, data_dir, FakeEmbedder(db.embed_dim)).run_once() is True

    assert document_row(db, document_id)[0] == "ready"
    assert chunk_rows(db, document_id)


# --- Paid key resting (D-037 point 3) ---------------------------------------------------------


def test_resting_paid_key_puts_the_document_back_to_pending(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))
    embedder = FakeEmbedder(db.embed_dim, error=PaidEmbedResting("paid embedding key resting"))

    processed = ingestor(db, data_dir, embedder).run_once()

    assert processed is False  # the worker waits before claiming again
    status, reason, *_ = document_row(db, document_id)
    assert (status, reason) == ("pending", None)
    assert chunk_rows(db, document_id) == []


def test_resting_does_not_overwrite_a_document_that_left_processing(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))

    def finished_elsewhere():
        set_status(db, document_id, "ready")
        insert_chunk(db, tenant, document_id)

    embedder = FakeEmbedder(
        db.embed_dim, error=PaidEmbedResting("resting"), on_call=finished_elsewhere
    )

    ingestor(db, data_dir, embedder).run_once()

    assert document_row(db, document_id)[:2] == ("ready", None)
    assert len(chunk_rows(db, document_id)) == 1


def test_paid_daily_cap_still_marks_the_document_failed(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))
    embedder = FakeEmbedder(db.embed_dim, error=LimitReached("paid spending cap"))

    ingestor(db, data_dir, embedder).run_once()

    assert document_row(db, document_id)[:2] == ("failed", "limit_reached")


def test_worker_waits_between_claims_while_the_paid_key_rests(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, pdf(tmp_path))
    embedder = FakeEmbedder(db.embed_dim, error=PaidEmbedResting("resting"))
    stop = threading.Event()
    thread = threading.Thread(
        target=run_worker, args=(ingestor(db, data_dir, embedder), stop, 0.3), daemon=True
    )

    thread.start()
    time.sleep(1.0)
    stop.set()
    thread.join(timeout=5)

    assert not thread.is_alive()
    # One claim per wait, not a tight loop: about 4 attempts in 1 s with a 0.3 s wait.
    assert 1 <= len(embedder.batches) <= 6
    assert document_row(db, document_id)[:2] == ("pending", None)


# --- An Ingestor limited to some tenants -------------------------------------------------------


def test_ingestor_limited_to_tenants_claims_only_their_documents(db, data_dir, tmp_path):
    mine, other = make_tenant(db), make_tenant(db)
    other_doc = add(db, data_dir, other, pdf(tmp_path, "other.pdf", ["OTHER-TENANT text"]))
    my_doc = add(db, data_dir, mine, pdf(tmp_path, "mine.pdf", ["my tenant text"]))
    embedder = FakeEmbedder(db.embed_dim)
    limited = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=embedder,
        embedding_model="embed-v1",
        chunk_chars=CHUNK_CHARS,
        chunk_overlap=CHUNK_OVERLAP,
        tenant_ids=[mine],
    )

    assert limited.run_once() is True
    assert limited.run_once() is False

    assert document_row(db, my_doc)[0] == "ready"
    assert document_row(db, other_doc)[0] == "pending"
    assert not any("OTHER-TENANT" in text for batch in embedder.batches for text in batch)


def test_seed_does_not_index_another_tenants_pending_document(
    db, seed_tree, clean_showcases, tmp_path
):
    sandbox_id = uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at) "
            "VALUES (%s, %s, 'Trial', 'sandbox', 'en', %s, %s)",
            (
                sandbox_id,
                f"sbx-{sandbox_id.hex[:8]}",
                f"pk_{sandbox_id.hex}",
                datetime.now(UTC) + timedelta(hours=1),
            ),
        )
    try:
        trial_pdf = write_pdf(tmp_path / "trial.pdf", ["SANDBOX-UPLOAD text of a visitor"])
        trial_doc = add_document(
            db.app, seed_tree["data_dir"], sandbox_id, trial_pdf, DocumentMeta(title="Trial")
        )
        seen: list[str] = []
        embed = _FakeEmbed(db.embed_dim)

        def recording_embed(texts):
            seen.extend(texts)
            return embed(texts)

        report = run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=recording_embed,
            embedding_model=SEED_MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_FakeFetch(seed_tree["served"]),
        )

        assert report.ready == 7
        assert document_row(db, trial_doc)[:2] == ("pending", None)
        assert not any("SANDBOX-UPLOAD" in text for text in seen)
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = %s", (sandbox_id,))
