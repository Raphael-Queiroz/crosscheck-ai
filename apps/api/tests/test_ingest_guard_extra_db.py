"""Postgres-backed implementer tests for T-033a ingestor guards, tenant filter, and seed."""

# Imported pytest fixtures are test arguments, which ruff reads as redefinitions.
# ruff: noqa: F811

import json
import logging
import threading
import uuid

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from app.ingest import Ingestor
from app.logs import JsonFormatter
from app.providers import LimitReached, PaidEmbedResting
from app.seed import SeedError, run_seed

from .pdf_fixtures import write_image_pdf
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
from .test_ingest_guard_db import insert_chunk, pdf
from .test_seed_db import MODEL as SEED_MODEL
from .test_seed_db import (  # noqa: F401  (fixtures)
    _FakeFetch,
    clean_showcases,
    seed_tree,
)


def test_tenant_ids_validation_and_immutability(db, data_dir):
    tid = uuid.uuid4()
    caller_list = [str(tid)]
    worker = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=FakeEmbedder(db.embed_dim),
        embedding_model="embed-v1",
        chunk_chars=CHUNK_CHARS,
        chunk_overlap=CHUNK_OVERLAP,
        tenant_ids=caller_list,
    )
    caller_list.append(str(uuid.uuid4()))
    assert worker.tenant_ids == (tid,)

    for bad in (str(tid), b"1234", ["not-a-uuid"], [123]):
        with pytest.raises(ValueError):
            Ingestor(
                db.maintenance,
                db.app,
                data_dir=data_dir,
                embed=FakeEmbedder(db.embed_dim),
                embedding_model="embed-v1",
                chunk_chars=CHUNK_CHARS,
                chunk_overlap=CHUNK_OVERLAP,
                tenant_ids=bad,
            )


def test_empty_tenant_ids_claims_and_recovers_nothing_without_connecting(
    db, data_dir, tenant, tmp_path, monkeypatch
):
    pending_doc = add(db, data_dir, tenant, pdf(tmp_path, "pending.pdf"))
    processing_doc = add(db, data_dir, tenant, pdf(tmp_path, "processing.pdf"))
    set_status(db, processing_doc, "processing")

    limited = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=FakeEmbedder(db.embed_dim),
        embedding_model="embed-v1",
        chunk_chars=CHUNK_CHARS,
        chunk_overlap=CHUNK_OVERLAP,
        tenant_ids=[],
    )

    real_connect = psycopg.connect
    connects: list[str] = []

    def spy(conninfo="", *args, **kwargs):
        connects.append(conninfo)
        return real_connect(conninfo, *args, **kwargs)

    monkeypatch.setattr(psycopg, "connect", spy)

    assert limited.claim_next() is None
    assert limited.run_once() is False
    assert limited.recover_interrupted() == 0
    assert connects == []

    monkeypatch.setattr(psycopg, "connect", real_connect)
    assert document_row(db, pending_doc)[0] == "pending"
    assert document_row(db, processing_doc)[0] == "processing"


def test_tenant_ids_recover_interrupted_touches_only_selected_tenants(db, data_dir, tmp_path):
    mine, other = make_tenant(db), make_tenant(db)
    my_doc = add(db, data_dir, mine, pdf(tmp_path, "mine.pdf"))
    other_doc = add(db, data_dir, other, pdf(tmp_path, "other.pdf"))
    set_status(db, my_doc, "processing")
    set_status(db, other_doc, "processing")

    limited = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=FakeEmbedder(db.embed_dim),
        embedding_model="embed-v1",
        chunk_chars=CHUNK_CHARS,
        chunk_overlap=CHUNK_OVERLAP,
        tenant_ids=[mine],
    )

    assert limited.recover_interrupted() == 1
    assert document_row(db, my_doc)[0] == "pending"
    assert document_row(db, other_doc)[0] == "processing"


def test_process_document_warns_with_ids_and_tenant_scope_when_row_left_processing(
    db, data_dir, tenant, tmp_path, caplog
):
    doc_id = add(db, data_dir, tenant, pdf(tmp_path))
    embedder = FakeEmbedder(db.embed_dim, on_call=lambda: set_status(db, doc_id, "pending"))

    with caplog.at_level(logging.WARNING, logger="app.ingest"):
        ingestor(db, data_dir, embedder).run_once()

    matching = [
        record
        for record in caplog.records
        if str(doc_id) in record.getMessage() and str(tenant) in record.getMessage()
    ]
    assert matching
    payload = json.loads(JsonFormatter().format(matching[0]))
    assert payload["tenant_id"] == str(tenant)
    assert document_row(db, doc_id)[0] == "pending"
    assert chunk_rows(db, doc_id) == []


def test_concurrent_process_document_and_mark_failed_on_existing_chunks_no_deadlock(
    db, data_dir, tenant, tmp_path
):
    doc_id = add(db, data_dir, tenant, pdf(tmp_path))
    # First ingest so the document already holds chunks that both writers will touch.
    assert ingestor(db, data_dir, FakeEmbedder(db.embed_dim)).run_once() is True
    assert chunk_rows(db, doc_id)
    set_status(db, doc_id, "processing")

    barrier = threading.Barrier(2, timeout=5)
    errors: list[BaseException] = []

    def barrier_embed(texts: list[str]) -> list[list[float]]:
        barrier.wait()
        return [[0.25] * db.embed_dim for _ in texts]

    worker = ingestor(db, data_dir, barrier_embed)

    def run_ready():
        try:
            worker._process_document(tenant, doc_id)
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    def run_failed():
        try:
            barrier.wait()
            worker._mark_failed(tenant, doc_id, "embedding_failed")
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    t1 = threading.Thread(target=run_ready)
    t2 = threading.Thread(target=run_failed)
    t1.start()
    t2.start()
    t1.join(timeout=10)
    t2.join(timeout=10)

    assert not t1.is_alive() and not t2.is_alive()
    assert errors == []
    status, reason, *_ = document_row(db, doc_id)
    chunks = chunk_rows(db, doc_id)
    assert (status == "ready" and reason is None and len(chunks) > 0) or (
        status == "failed" and reason == "embedding_failed" and chunks == []
    )


def test_mark_failed_never_overwrites_or_deletes_chunks_across_failure_paths(
    db, data_dir, tenant, tmp_path
):
    # (a) LimitReached after leaving processing
    doc_limit = add(db, data_dir, tenant, pdf(tmp_path, "limit.pdf"))

    def move_doc(doc_id):
        set_status(db, doc_id, "ready")
        insert_chunk(db, tenant, doc_id, text="kept chunk")

    ingestor(
        db,
        data_dir,
        FakeEmbedder(
            db.embed_dim,
            error=LimitReached("paid spending cap"),
            on_call=lambda: move_doc(doc_limit),
        ),
    ).run_once()
    assert document_row(db, doc_limit)[:2] == ("ready", None)
    assert [row[2] for row in chunk_rows(db, doc_limit)] == ["kept chunk"]

    # (b) NoTextError after leaving processing
    scanned = write_image_pdf(tmp_path / "scanned.pdf", 1)
    doc_notext = add(db, data_dir, tenant, scanned)
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim))
    claimed = worker.claim_next()
    assert claimed == doc_notext
    move_doc(doc_notext)
    worker._mark_failed(tenant, doc_notext, "no_text")
    assert document_row(db, doc_notext)[:2] == ("ready", None)
    assert [row[2] for row in chunk_rows(db, doc_notext)] == ["kept chunk"]

    # (c) file_missing after leaving processing
    doc_missing = add(db, data_dir, tenant, pdf(tmp_path, "missing.pdf"))
    claimed_missing = worker.claim_next()
    assert claimed_missing == doc_missing
    move_doc(doc_missing)
    worker._mark_failed(tenant, doc_missing, "file_missing")
    assert document_row(db, doc_missing)[:2] == ("ready", None)
    assert [row[2] for row in chunk_rows(db, doc_missing)] == ["kept chunk"]


def test_requeue_on_paid_embed_resting_uses_app_role_and_returns_false_even_if_moved(
    db, data_dir, tenant, tmp_path, monkeypatch
):
    doc_id = add(db, data_dir, tenant, pdf(tmp_path))
    users: list[str | None] = []
    real_connect = psycopg.connect

    def spy(conninfo="", *args, **kwargs):
        users.append(kwargs.get("user") or conninfo_to_dict(conninfo).get("user"))
        return real_connect(conninfo, *args, **kwargs)

    def move_to_ready():
        # Use real_connect directly so spy records only Ingestor connections.
        with real_connect(db.admin) as connection:
            connection.execute(
                "UPDATE document SET status = 'ready', failure_reason = NULL WHERE id = %s",
                (doc_id,),
            )
        vector = "[" + ",".join(["0.1"] * db.embed_dim) + "]"
        with real_connect(db.admin) as connection:
            connection.execute(
                "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
                "embedding_model) VALUES (%s, %s, 1, 0, 'other writer', %s::vector, 'other')",
                (tenant, doc_id, vector),
            )

    monkeypatch.setattr(psycopg, "connect", spy)
    embedder = FakeEmbedder(db.embed_dim, error=PaidEmbedResting("resting"), on_call=move_to_ready)

    processed = ingestor(db, data_dir, embedder).run_once()

    monkeypatch.setattr(psycopg, "connect", real_connect)
    assert processed is False
    # Claim uses maintenance; reading file_path and requeuing both use app only.
    assert users == ["maintenance", "app", "app"]
    assert document_row(db, doc_id)[:2] == ("ready", None)
    assert [row[2] for row in chunk_rows(db, doc_id)] == ["other writer"]


@pytest.mark.parametrize(
    ("chunk_chars", "chunk_overlap", "embedding_model"),
    [(0, 0, SEED_MODEL), (100, 100, SEED_MODEL), (1000, 150, "   ")],
    ids=["zero_chunk_chars", "overlap_ge_chars", "blank_model"],
)
def test_run_seed_validates_chunk_and_model_before_prepare(
    db, seed_tree, chunk_chars, chunk_overlap, embedding_model
):
    def forbidden_fetch(_url, _dest):
        raise AssertionError("fetch must not run when arguments are invalid")

    with pytest.raises(ValueError):
        run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=FakeEmbedder(db.embed_dim),
            embedding_model=embedding_model,
            chunk_chars=chunk_chars,
            chunk_overlap=chunk_overlap,
            fetch=forbidden_fetch,
        )


def test_run_seed_with_resting_paid_key_raises_seed_error_and_leaves_documents_pending(
    db, seed_tree, clean_showcases
):
    def resting_embed(_texts):
        raise PaidEmbedResting("paid embedding key resting")

    with pytest.raises(SeedError, match="pending"):
        run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=resting_embed,
            embedding_model=SEED_MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_FakeFetch(seed_tree["served"]),
        )

    with psycopg.connect(db.admin) as connection:
        rows = connection.execute(
            "SELECT d.status, d.failure_reason FROM document d "
            "JOIN tenant t ON t.id = d.tenant_id "
            "WHERE t.slug IN ('clinic', 'aviation')"
        ).fetchall()
    assert len(rows) == 7
    assert all(row == ("pending", None) for row in rows)
