"""Acceptance tests for T-022: document registration, ingestion worker, states, re-embedding."""

import hashlib
import threading
import uuid
from datetime import date

import psycopg
import pytest

from app.ingest import DocumentMeta, Ingestor, add_document, reembed_tenant
from app.pdf import extract_pages
from app.providers import LimitReached, ProviderError

from .pdf_fixtures import write_image_pdf, write_pdf

CHUNK_CHARS = 200
CHUNK_OVERLAP = 50
PAGES = [
    "\n".join(f"page one line {n} torque the castellated nut to the value" for n in range(8)),
    "Page two is short.",
]


class FakeEmbedder:
    """Stands in for ProviderLayer.embed_documents; records every batch it gets."""

    def __init__(self, dim: int, error: Exception | None = None, on_call=None):
        self.dim = dim
        self.error = error
        self.on_call = on_call
        self.batches: list[list[str]] = []

    def __call__(self, texts: list[str]) -> list[list[float]]:
        self.batches.append(list(texts))
        if self.on_call:
            self.on_call()
        if self.error:
            raise self.error
        return [[0.25] * self.dim for _ in texts]


@pytest.fixture(autouse=True)
def no_other_work(db):
    """Documents left pending by other tests (in other data folders) must not be picked up."""
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'test_reset' "
            "WHERE status IN ('pending', 'processing')"
        )


@pytest.fixture
def tenant(db):
    return make_tenant(db)


def make_tenant(db) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'Test', 'showcase', 'en', %s)",
            (tenant_id, f"t-{tenant_id.hex[:8]}", f"pk_{tenant_id.hex}"),
        )
    return tenant_id


@pytest.fixture
def data_dir(tmp_path):
    path = tmp_path / "data"
    path.mkdir()
    return path


def ingestor(db, data_dir, embedder, model="embed-v1"):
    return Ingestor(
        db.maintenance,
        data_dir=data_dir,
        embed=embedder,
        embedding_model=model,
        chunk_chars=CHUNK_CHARS,
        chunk_overlap=CHUNK_OVERLAP,
    )


def document_row(db, document_id):
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "SELECT status, failure_reason, page_count, char_count, file_path, sha256, title, "
            "source_type, source_url, revision, effective_date, language "
            "FROM document WHERE id = %s",
            (document_id,),
        ).fetchone()


def chunk_rows(db, document_id):
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "SELECT page, ordinal, text, vector_dims(embedding), embedding_model "
            "FROM chunk WHERE document_id = %s ORDER BY ordinal",
            (document_id,),
        ).fetchall()


def add(db, data_dir, tenant, pdf, **meta):
    meta = {"title": "Manual", **meta}
    return add_document(db.maintenance, data_dir, tenant, pdf, DocumentMeta(**meta))


def set_status(db, document_id, status):
    with psycopg.connect(db.admin) as connection:
        connection.execute("UPDATE document SET status = %s WHERE id = %s", (status, document_id))


# --- R-ING-03: registering a document ---------------------------------------------------------


def test_add_document_copies_the_file_and_records_metadata_and_hash(db, data_dir, tenant, tmp_path):
    pdf = write_pdf(tmp_path / "manual.pdf", PAGES)

    document_id = add(
        db,
        data_dir,
        tenant,
        pdf,
        source_url="https://example.org/manual.pdf",
        revision="B",
        effective_date=date(2023, 6, 1),
        language="en",
    )

    row = document_row(db, document_id)
    status, reason, pages, chars, file_path, sha256, title, kind, url, revision, day, lang = row
    assert (status, reason, pages, chars) == ("pending", None, None, None)
    assert sha256 == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert (title, kind, url, revision, day, lang) == (
        "Manual",
        "pdf",
        "https://example.org/manual.pdf",
        "B",
        date(2023, 6, 1),
        "en",
    )
    stored = data_dir / file_path
    assert stored.read_bytes() == pdf.read_bytes()
    assert stored.is_relative_to(data_dir / str(tenant))


def test_file_path_is_relative_to_the_data_directory(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))

    file_path = document_row(db, document_id)[4]

    assert not file_path.startswith(("/", "\\")) and ":" not in file_path
    assert file_path.startswith(str(tenant))


# --- R-ING-04: background ingestion and document states --------------------------------------


def test_worker_turns_a_pending_document_into_ready_chunks(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    embedder = FakeEmbedder(db.embed_dim)

    assert ingestor(db, data_dir, embedder).run_once() is True

    status, reason, pages, chars = document_row(db, document_id)[:4]
    assert (status, reason, pages) == ("ready", None, 2)
    assert chars == sum(
        len(text) for text in extract_pages(data_dir / document_row(db, document_id)[4])
    )
    chunks = chunk_rows(db, document_id)
    assert chunks, "no chunks stored"
    assert [c[1] for c in chunks] == list(range(len(chunks)))
    assert {c[0] for c in chunks} == {1, 2}
    assert all(c[3] == db.embed_dim and c[4] == "embed-v1" for c in chunks)
    assert [text for batch in embedder.batches for text in batch] == [c[2] for c in chunks]


def test_chunks_belong_to_the_documents_tenant(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    ingestor(db, data_dir, FakeEmbedder(db.embed_dim)).run_once()

    with psycopg.connect(db.admin) as connection:
        tenants = connection.execute(
            "SELECT DISTINCT tenant_id FROM chunk WHERE document_id = %s", (document_id,)
        ).fetchall()

    assert tenants == [(tenant,)]


def test_document_is_processing_while_it_is_embedded(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    seen = []
    embedder = FakeEmbedder(
        db.embed_dim, on_call=lambda: seen.append(document_row(db, document_id)[0])
    )

    ingestor(db, data_dir, embedder).run_once()

    assert seen and set(seen) == {"processing"}
    assert document_row(db, document_id)[0] == "ready"


def test_run_once_returns_false_when_nothing_is_pending(db, data_dir, tenant):
    assert ingestor(db, data_dir, FakeEmbedder(db.embed_dim)).run_once() is False


def test_documents_are_taken_oldest_first_one_at_a_time(db, data_dir, tenant, tmp_path):
    first = add(db, data_dir, tenant, write_pdf(tmp_path / "a.pdf", PAGES))
    second = add(db, data_dir, tenant, write_pdf(tmp_path / "b.pdf", PAGES))
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim))

    worker.run_once()

    assert (document_row(db, first)[0], document_row(db, second)[0]) == ("ready", "pending")


def test_concurrent_claims_never_take_the_same_document(db, data_dir, tenant, tmp_path):
    ids = {add(db, data_dir, tenant, write_pdf(tmp_path / f"{n}.pdf", PAGES)) for n in range(4)}
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim))
    claimed = []

    threads = [
        threading.Thread(target=lambda: claimed.append(worker.claim_next())) for _ in range(6)
    ]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    taken = [doc for doc in claimed if doc is not None]
    assert sorted(map(str, taken)) == sorted(map(str, ids))
    assert all(document_row(db, doc)[0] == "processing" for doc in taken)


def test_document_left_processing_by_a_killed_worker_is_picked_up_again(
    db, data_dir, tenant, tmp_path
):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    set_status(db, document_id, "processing")  # a worker died after claiming it
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim))

    worker.recover_interrupted()
    while worker.run_once():
        pass

    assert document_row(db, document_id)[0] == "ready"


def test_reprocessing_replaces_partial_chunks(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim))
    worker.run_once()
    count = len(chunk_rows(db, document_id))
    set_status(db, document_id, "processing")

    worker.recover_interrupted()
    while worker.run_once():
        pass

    assert len(chunk_rows(db, document_id)) == count


def test_document_without_text_fails_with_reason_no_text(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_image_pdf(tmp_path / "scan.pdf", 2))
    embedder = FakeEmbedder(db.embed_dim)

    ingestor(db, data_dir, embedder).run_once()

    assert document_row(db, document_id)[:2] == ("failed", "no_text")
    assert chunk_rows(db, document_id) == []
    assert embedder.batches == []


@pytest.mark.parametrize(
    "error, reason",
    [(LimitReached("cap"), "limit_reached"), (ProviderError("down"), "embedding_failed")],
)
def test_embedding_failure_fails_the_document_and_stores_no_chunk(
    db, data_dir, tenant, tmp_path, error, reason
):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))

    ingestor(db, data_dir, FakeEmbedder(db.embed_dim, error=error)).run_once()

    assert document_row(db, document_id)[:2] == ("failed", reason)
    assert chunk_rows(db, document_id) == []


def test_missing_file_fails_the_document(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    (data_dir / document_row(db, document_id)[4]).unlink()

    ingestor(db, data_dir, FakeEmbedder(db.embed_dim)).run_once()

    assert document_row(db, document_id)[:2] == ("failed", "file_missing")


def test_unexpected_error_fails_the_document_and_the_worker_goes_on(db, data_dir, tenant, tmp_path):
    broken = add(db, data_dir, tenant, write_pdf(tmp_path / "a.pdf", PAGES))
    healthy = add(db, data_dir, tenant, write_pdf(tmp_path / "b.pdf", PAGES))
    calls = []

    def embed(texts):
        calls.append(texts)
        if len(calls) == 1:
            raise RuntimeError("bug")
        return [[0.25] * db.embed_dim for _ in texts]

    worker = ingestor(db, data_dir, embed)
    while worker.run_once():
        pass

    assert document_row(db, broken)[:2] == ("failed", "internal_error")
    assert document_row(db, healthy)[0] == "ready"


# --- R-ING-05: embedding model name and re-embedding ------------------------------------------


def test_reembedding_a_tenant_leaves_no_chunk_with_the_old_model(db, data_dir, tmp_path):
    tenant_a, tenant_b = make_tenant(db), make_tenant(db)
    doc_a = add(db, data_dir, tenant_a, write_pdf(tmp_path / "a.pdf", PAGES))
    doc_b = add(db, data_dir, tenant_b, write_pdf(tmp_path / "b.pdf", PAGES))
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim), model="old-model")
    while worker.run_once():
        pass
    new_embedder = FakeEmbedder(db.embed_dim)

    count = reembed_tenant(db.maintenance, tenant_a, new_embedder, "new-model")

    a_models = {c[4] for c in chunk_rows(db, doc_a)}
    b_models = {c[4] for c in chunk_rows(db, doc_b)}
    assert a_models == {"new-model"}
    assert b_models == {"old-model"}
    assert count == len(chunk_rows(db, doc_a))
    assert sorted(t for batch in new_embedder.batches for t in batch) == sorted(
        c[2] for c in chunk_rows(db, doc_a)
    )


def test_failed_reembedding_keeps_every_old_vector(db, data_dir, tenant, tmp_path):
    document_id = add(db, data_dir, tenant, write_pdf(tmp_path / "m.pdf", PAGES))
    worker = ingestor(db, data_dir, FakeEmbedder(db.embed_dim), model="old-model")
    worker.run_once()

    with pytest.raises(ProviderError):
        reembed_tenant(
            db.maintenance, tenant, FakeEmbedder(db.embed_dim, error=ProviderError("x")), "new"
        )

    assert {c[4] for c in chunk_rows(db, document_id)} == {"old-model"}
