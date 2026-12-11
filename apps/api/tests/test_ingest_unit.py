"""Unit tests for app.ingest covering branches, role separation, and CLI without Postgres."""

import hashlib
import json
import logging
import subprocess
import sys
import urllib.request
import uuid
from dataclasses import FrozenInstanceError
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from app import ingest
from app.ingest import DocumentMeta, Ingestor, _vector_literal, add_document, main, reembed_tenant
from app.pdf import extract_pages
from app.providers import LimitReached, PgUsageStore, ProviderError, ProviderLayer

from .pdf_fixtures import write_image_pdf, write_pdf

MAINT_URL = "postgresql://maintenance:maint_secret@localhost/crosscheck"
APP_URL = "postgresql://app:app_secret@localhost/crosscheck"
ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"
PAGES = [
    "Page one has torque values for the castellated nut and safety wire inspection.",
    "Page two is short.",
]


@pytest.fixture(autouse=True)
def forbid_real_network(monkeypatch):
    def blocked(*_args, **_kwargs):
        raise AssertionError("unit tests must never make real network calls")

    monkeypatch.setattr(urllib.request, "urlopen", blocked)


class _FakeCursor:
    def __init__(self, rows=None, rowcount: int = 0):
        self._rows = list(rows) if rows is not None else []
        self.rowcount = rowcount

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def fetchone(self):
        return self._rows[0] if self._rows else None

    def fetchall(self):
        return list(self._rows)


class _FakeDb:
    """In-memory stand-in for Postgres that enforces maintenance vs app RLS boundaries."""

    def __init__(self):
        self.tenants: dict[str, uuid.UUID] = {}
        self.documents: dict[uuid.UUID, dict] = {}
        self.chunks: dict[uuid.UUID, dict] = {}
        self.open_connections = 0
        self.connections_opened: list[str] = []
        self.fail_next_insert = False
        self._clock = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)

    def add_tenant(self, slug: str) -> uuid.UUID:
        tenant_id = uuid.uuid4()
        self.tenants[slug] = tenant_id
        return tenant_id

    def next_timestamp(self) -> datetime:
        ts = self._clock
        self._clock += timedelta(seconds=1)
        return ts

    def connect(self, conninfo: str, **_kwargs):
        if conninfo not in (MAINT_URL, APP_URL):
            raise AssertionError(f"unexpected conninfo: {conninfo}")
        self.connections_opened.append(conninfo)
        return _FakeConnection(self, conninfo)


class _FakeConnection:
    def __init__(self, db: _FakeDb, conninfo: str):
        self._db = db
        self.conninfo = conninfo
        self.autocommit = False
        self._tenant_id: uuid.UUID | None = None
        self._pending_docs: dict[uuid.UUID, dict] = {}
        self._pending_chunks: dict[uuid.UUID, dict] = {}
        self._staged = False

    def __enter__(self):
        self._db.open_connections += 1
        self._pending_docs = {k: dict(v) for k, v in self._db.documents.items()}
        self._pending_chunks = {k: dict(v) for k, v in self._db.chunks.items()}
        self._staged = True
        return self

    def __exit__(self, exc_type, _exc, _tb):
        self._db.open_connections -= 1
        if exc_type is None and self._staged:
            self._db.documents = self._pending_docs
            self._db.chunks = self._pending_chunks
        self._tenant_id = None
        return False

    def _require_app_tenant(self) -> uuid.UUID | None:
        if self.conninfo == APP_URL:
            return self._tenant_id
        return None

    def cursor(self):
        return _FakeBoundCursor(self)

    def execute(self, query: str, params=()):
        sql = " ".join(query.split())
        if sql.startswith("SELECT set_config('app.tenant_id',"):
            self._tenant_id = uuid.UUID(params[0])
            return _FakeCursor([(params[0],)], rowcount=1)

        if sql.startswith("SELECT id FROM tenant WHERE slug = %s"):
            assert self.conninfo == MAINT_URL
            tid = self._db.tenants.get(params[0])
            return _FakeCursor([(tid,)] if tid else [], rowcount=1 if tid else 0)

        if sql.startswith("INSERT INTO document"):
            if self._db.fail_next_insert:
                self._db.fail_next_insert = False
                raise RuntimeError("simulated DB insert failure")
            (
                doc_id,
                tenant_id,
                title,
                source_url,
                revision,
                effective_date,
                sha256,
                language,
                file_path,
            ) = params
            if self.conninfo == APP_URL and self._tenant_id != tenant_id:
                raise PermissionError("RLS violation on INSERT document")
            self._pending_docs[doc_id] = {
                "id": doc_id,
                "tenant_id": tenant_id,
                "title": title,
                "source_type": "pdf",
                "source_url": source_url,
                "revision": revision,
                "effective_date": effective_date,
                "sha256": sha256,
                "page_count": None,
                "char_count": None,
                "language": language,
                "status": "pending",
                "failure_reason": None,
                "file_path": file_path,
                "created_at": self._db.next_timestamp(),
            }
            return _FakeCursor([], rowcount=1)

        if "FOR UPDATE SKIP LOCKED" in sql:
            assert self.conninfo == MAINT_URL
            pending = sorted(
                (doc for doc in self._pending_docs.values() if doc["status"] == "pending"),
                key=lambda d: (d["created_at"], str(d["id"])),
            )
            if not pending:
                return _FakeCursor([], rowcount=0)
            chosen = pending[0]
            chosen["status"] = "processing"
            return _FakeCursor([(chosen["id"], chosen["tenant_id"])], rowcount=1)

        if sql == "UPDATE document SET status = 'pending' WHERE status = 'processing'":
            assert self.conninfo == MAINT_URL
            count = 0
            for doc in self._pending_docs.values():
                if doc["status"] == "processing":
                    doc["status"] = "pending"
                    count += 1
            return _FakeCursor([], rowcount=count)

        if sql.startswith("SELECT file_path FROM document WHERE id = %s"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            doc_id = params[0]
            doc = self._pending_docs.get(doc_id)
            if doc is None or doc["tenant_id"] != self._tenant_id:
                return _FakeCursor([], rowcount=0)
            return _FakeCursor([(doc["file_path"],)], rowcount=1)

        if sql.startswith("DELETE FROM chunk WHERE document_id = %s"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            doc_id = params[0]
            to_delete = [
                cid
                for cid, chunk in self._pending_chunks.items()
                if chunk["document_id"] == doc_id and chunk["tenant_id"] == self._tenant_id
            ]
            for cid in to_delete:
                del self._pending_chunks[cid]
            return _FakeCursor([], rowcount=len(to_delete))

        if sql.startswith("INSERT INTO chunk"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            tenant_id, doc_id, page, ordinal, text, vector_sql, model = params
            if tenant_id != self._tenant_id:
                raise PermissionError("RLS violation on INSERT chunk")
            cid = uuid.uuid4()
            self._pending_chunks[cid] = {
                "id": cid,
                "tenant_id": tenant_id,
                "document_id": doc_id,
                "page": page,
                "ordinal": ordinal,
                "text": text,
                "embedding": vector_sql,
                "embedding_model": model,
            }
            return _FakeCursor([], rowcount=1)

        if sql.startswith("UPDATE document SET status = 'ready'"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            page_count, char_count, doc_id, tenant_id = params
            assert tenant_id == self._tenant_id
            doc = self._pending_docs.get(doc_id)
            if doc and doc["tenant_id"] == self._tenant_id:
                doc["status"] = "ready"
                doc["page_count"] = page_count
                doc["char_count"] = char_count
                doc["failure_reason"] = None
                return _FakeCursor([], rowcount=1)
            return _FakeCursor([], rowcount=0)

        if sql.startswith("UPDATE document SET status = 'failed'"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            reason, doc_id, tenant_id = params
            assert tenant_id == self._tenant_id
            doc = self._pending_docs.get(doc_id)
            if doc and doc["tenant_id"] == self._tenant_id:
                doc["status"] = "failed"
                doc["failure_reason"] = reason
                return _FakeCursor([], rowcount=1)
            return _FakeCursor([], rowcount=0)

        if sql.startswith("SELECT id, text FROM chunk"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            matching = sorted(
                (c for c in self._pending_chunks.values() if c["tenant_id"] == self._tenant_id),
                key=lambda c: (str(c["document_id"]), c["ordinal"], str(c["id"])),
            )
            return _FakeCursor([(c["id"], c["text"]) for c in matching], rowcount=len(matching))

        if sql.startswith("UPDATE chunk AS c SET embedding = v.embedding::vector"):
            assert self.conninfo == APP_URL
            assert self._tenant_id is not None, "app query without set_tenant"
            model, chunk_ids, vectors, tenant_id = params
            assert tenant_id == self._tenant_id
            updated = 0
            for cid, vec in zip(chunk_ids, vectors, strict=True):
                chunk = self._pending_chunks.get(cid)
                if chunk and chunk["tenant_id"] == self._tenant_id:
                    chunk["embedding"] = vec
                    chunk["embedding_model"] = model
                    updated += 1
            return _FakeCursor([], rowcount=updated)

        raise AssertionError(f"unexpected SQL: {sql}")


class _FakeBoundCursor:
    def __init__(self, conn: _FakeConnection):
        self._conn = conn

    def __enter__(self):
        return self

    def __exit__(self, *_exc):
        return False

    def executemany(self, query: str, params_seq):
        for params in params_seq:
            self._conn.execute(query, params)


@pytest.fixture
def fake_db(monkeypatch) -> _FakeDb:
    db = _FakeDb()
    monkeypatch.setattr(psycopg, "connect", db.connect)
    return db


def _provider_env(monkeypatch, *, embed_model="embed-v2"):
    slots = [
        {
            "name": "free-a",
            "base_url": "https://a.example/v1",
            "model": "m-a",
            "api_key_env": "KEY_A",
            "paid": False,
            "price_in": 0.0,
            "price_out": 0.0,
        }
    ]
    monkeypatch.setenv("LLM_SLOTS", json.dumps(slots))
    monkeypatch.setenv("LLM_SLOT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("LLM_REQUEST_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("EMBED_BASE_URL", "https://embed.example/v1")
    monkeypatch.setenv("EMBED_MODEL", embed_model)
    monkeypatch.setenv("EMBED_DIM", "4")
    monkeypatch.setenv("EMBED_BATCH_SIZE", "50")
    monkeypatch.setenv("EMBED_PAID_PRICE_IN", "0.15")
    monkeypatch.setenv("EMBED_PAID_API_KEY", "paid-secret")


# --- DocumentMeta & vector formatting --------------------------------------------------------


def test_document_meta_defaults_and_frozen():
    meta = DocumentMeta(title="Handbook")
    assert (meta.source_url, meta.revision, meta.effective_date, meta.language) == (
        None,
        None,
        None,
        None,
    )
    assert meta == DocumentMeta(title="Handbook")
    with pytest.raises(FrozenInstanceError):
        meta.title = "Other"  # type: ignore[misc]


def test_vector_literal_formats_numbers_and_rejects_bad_values():
    assert _vector_literal([1, 0.25, -0.5]) == "[1.0,0.25,-0.5]"
    for bad in ([], [float("nan")], [float("inf")], [float("-inf")], [True]):
        with pytest.raises(ValueError):
            _vector_literal(bad)


# --- add_document ----------------------------------------------------------------------------


@pytest.mark.parametrize("conninfo", [MAINT_URL, APP_URL])
def test_add_document_works_with_maintenance_and_app_roles(fake_db, tmp_path, conninfo):
    tenant_id = fake_db.add_tenant("aviation")
    pdf = write_pdf(tmp_path / "source.pdf", PAGES)
    data_dir = tmp_path / "data"
    meta = DocumentMeta(
        title="AC 43.9D",
        source_url="https://faa.gov/ac.pdf",
        revision="D",
        effective_date=date(2024, 1, 15),
        language="en",
    )

    doc_id = add_document(conninfo, data_dir, tenant_id, pdf, meta)

    doc = fake_db.documents[doc_id]
    assert doc["tenant_id"] == tenant_id
    assert doc["status"] == "pending"
    assert doc["source_type"] == "pdf"
    assert doc["sha256"] == hashlib.sha256(pdf.read_bytes()).hexdigest()
    assert doc["file_path"] == f"{tenant_id}/{doc_id}.pdf"
    assert "\\" not in doc["file_path"]
    stored = data_dir / doc["file_path"]
    assert stored.is_file()
    assert stored.read_bytes() == pdf.read_bytes()


def test_add_document_does_not_commit_row_when_copy_fails(fake_db, tmp_path):
    tenant_id = fake_db.add_tenant("clinic")
    pdf = write_pdf(tmp_path / "source.pdf", PAGES)
    not_a_dir = tmp_path / "file_as_dir"
    not_a_dir.write_text("x", encoding="utf-8")

    with pytest.raises(OSError):
        add_document(MAINT_URL, not_a_dir, tenant_id, pdf, DocumentMeta(title="Doc"))

    assert fake_db.documents == {}
    assert fake_db.connections_opened == []


def test_add_document_cleans_up_copied_file_when_db_insert_fails(fake_db, tmp_path):
    tenant_id = fake_db.add_tenant("clinic")
    pdf = write_pdf(tmp_path / "source.pdf", PAGES)
    data_dir = tmp_path / "data"
    fake_db.fail_next_insert = True

    with pytest.raises(RuntimeError, match="simulated DB insert failure"):
        add_document(MAINT_URL, data_dir, tenant_id, pdf, DocumentMeta(title="Doc"))

    assert fake_db.documents == {}
    assert list(data_dir.rglob("*.pdf")) == []


def test_add_document_cleans_up_partial_file_if_copy_fails_mid_read(fake_db, tmp_path, monkeypatch):
    tenant_id = fake_db.add_tenant("clinic")
    pdf = write_pdf(tmp_path / "source.pdf", PAGES)
    data_dir = tmp_path / "data"
    original_open = Path.open

    class FailingReader:
        def __init__(self, inner):
            self._inner = inner
            self._reads = 0

        def __enter__(self):
            return self

        def __exit__(self, *_exc):
            self._inner.close()
            return False

        def read(self, _size=-1):
            self._reads += 1
            if self._reads == 1:
                return self._inner.read(16)
            raise OSError("disk read failure")

    def patched_open(self, mode="r", *args, **kwargs):
        handle = original_open(self, mode, *args, **kwargs)
        if self == pdf and mode == "rb":
            return FailingReader(handle)
        return handle

    monkeypatch.setattr(Path, "open", patched_open)

    with pytest.raises(OSError, match="disk read failure"):
        add_document(MAINT_URL, data_dir, tenant_id, pdf, DocumentMeta(title="Doc"))

    assert fake_db.documents == {}
    assert fake_db.connections_opened == []
    assert list(data_dir.rglob("*.pdf")) == []


def test_add_document_rejects_invalid_tenant_id(fake_db, tmp_path):
    pdf = write_pdf(tmp_path / "source.pdf", PAGES)
    data_dir = tmp_path / "data"

    with pytest.raises(ValueError):
        add_document(MAINT_URL, data_dir, "../escape", pdf, DocumentMeta(title="Doc"))

    assert not data_dir.exists()
    assert fake_db.connections_opened == []


# --- Ingestor --------------------------------------------------------------------------------


def test_ingestor_validates_constructor_parameters(tmp_path):
    with pytest.raises(ValueError):
        Ingestor(
            MAINT_URL,
            APP_URL,
            data_dir=tmp_path,
            embed=lambda texts: [[0.1] for _ in texts],
            embedding_model="embed-v1",
            chunk_chars=0,
            chunk_overlap=0,
        )
    with pytest.raises(ValueError):
        Ingestor(
            MAINT_URL,
            APP_URL,
            data_dir=tmp_path,
            embed=lambda texts: [[0.1] for _ in texts],
            embedding_model="   ",
            chunk_chars=200,
            chunk_overlap=50,
        )


def test_ingestor_uses_maintenance_only_to_claim_and_app_to_process(fake_db, tmp_path, monkeypatch):
    tenant_id = fake_db.add_tenant("aviation")
    pages = ["Page one text here.", "Page two text.", "   "]
    pdf = write_pdf(tmp_path / "manual.pdf", pages)
    data_dir = tmp_path / "data"
    doc_id = add_document(MAINT_URL, data_dir, tenant_id, pdf, DocumentMeta(title="Manual"))
    fake_db.connections_opened.clear()

    extract_calls = []
    real_extract = extract_pages

    def counting_extract(path):
        extract_calls.append(path)
        return real_extract(path)

    monkeypatch.setattr(ingest, "extract_pages", counting_extract)

    open_during_embed = []

    def fake_embed(texts):
        open_during_embed.append(fake_db.open_connections)
        return [[0.5, 0.25] for _ in texts]

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=fake_embed,
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )

    assert worker.run_once() is True
    assert fake_db.connections_opened == [MAINT_URL, APP_URL, APP_URL]
    assert len(extract_calls) == 1
    assert open_during_embed == [0]

    doc = fake_db.documents[doc_id]
    assert doc["status"] == "ready"
    assert doc["failure_reason"] is None
    assert doc["page_count"] == 3
    extracted = real_extract(data_dir / doc["file_path"])
    assert doc["char_count"] == sum(len(text) for text in extracted)
    chunks = sorted(fake_db.chunks.values(), key=lambda c: c["ordinal"])
    assert len(chunks) == 2
    assert [(c["page"], c["ordinal"], c["embedding_model"]) for c in chunks] == [
        (1, 0, "embed-v1"),
        (2, 1, "embed-v1"),
    ]


def test_ingestor_claim_and_recover_use_maintenance_only(fake_db, tmp_path):
    tenant_id = fake_db.add_tenant("clinic")
    data_dir = tmp_path / "data"
    first = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    second = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "b.pdf", PAGES), DocumentMeta("B")
    )
    fake_db.connections_opened.clear()

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )

    assert worker.claim_next() == first
    assert worker.claim_next() == second
    assert worker.claim_next() is None
    assert worker.recover_interrupted() == 2
    assert worker.recover_interrupted() == 0
    assert set(fake_db.connections_opened) == {MAINT_URL}


def test_ingestor_failure_reasons_and_logging(fake_db, tmp_path, caplog):
    tenant_id = fake_db.add_tenant("aviation")
    data_dir = tmp_path / "data"

    # 1. Image-only PDF -> no_text, no embed call
    scan_id = add_document(
        MAINT_URL,
        data_dir,
        tenant_id,
        write_image_pdf(tmp_path / "scan.pdf", 1),
        DocumentMeta("Scan"),
    )
    embed_calls = []
    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: embed_calls.append(texts) or [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True
    assert fake_db.documents[scan_id]["status"] == "failed"
    assert fake_db.documents[scan_id]["failure_reason"] == "no_text"
    assert embed_calls == []

    # 2. Wrong vector count -> embedding_failed
    bad_count_id = add_document(
        MAINT_URL,
        data_dir,
        tenant_id,
        write_pdf(tmp_path / "ok.pdf", PAGES),
        DocumentMeta("Ok"),
    )
    worker_bad_count = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda _texts: [],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker_bad_count.run_once() is True
    assert fake_db.documents[bad_count_id]["failure_reason"] == "embedding_failed"

    # 3. Path traversal in file_path -> internal_error, logged with document id
    escape_id = add_document(
        MAINT_URL,
        data_dir,
        tenant_id,
        write_pdf(tmp_path / "ok2.pdf", PAGES),
        DocumentMeta("Escape"),
    )
    fake_db.documents[escape_id]["file_path"] = "../outside.pdf"
    with caplog.at_level(logging.ERROR, logger="app.ingest"):
        assert worker.run_once() is True
    assert fake_db.documents[escape_id]["failure_reason"] == "internal_error"
    assert str(escape_id) in caplog.text

    # 4. NULL file_path -> file_missing
    null_path_id = add_document(
        MAINT_URL,
        data_dir,
        tenant_id,
        write_pdf(tmp_path / "ok3.pdf", PAGES),
        DocumentMeta("NullPath"),
    )
    fake_db.documents[null_path_id]["file_path"] = None
    assert worker.run_once() is True
    assert fake_db.documents[null_path_id]["failure_reason"] == "file_missing"

    # 5. LimitReached and ProviderError
    for exc, expected in (
        (LimitReached("cap"), "limit_reached"),
        (ProviderError("down"), "embedding_failed"),
    ):
        doc_id = add_document(
            MAINT_URL,
            data_dir,
            tenant_id,
            write_pdf(tmp_path / f"{expected}.pdf", PAGES),
            DocumentMeta(expected),
        )
        failing_worker = Ingestor(
            MAINT_URL,
            APP_URL,
            data_dir=data_dir,
            embed=lambda _texts, e=exc: (_ for _ in ()).throw(e),
            embedding_model="embed-v1",
            chunk_chars=200,
            chunk_overlap=50,
        )
        assert failing_worker.run_once() is True
        assert fake_db.documents[doc_id]["status"] == "failed"
        assert fake_db.documents[doc_id]["failure_reason"] == expected


def test_ingestor_handles_document_deleted_after_claim(fake_db, tmp_path, caplog):
    tenant_id = fake_db.add_tenant("sandbox")
    data_dir = tmp_path / "data"
    doc_id = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "m.pdf", PAGES), DocumentMeta("M")
    )

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    original_claim = worker._claim_next_with_tenant

    def claim_then_delete():
        claimed = original_claim()
        fake_db.documents.pop(doc_id)
        return claimed

    worker._claim_next_with_tenant = claim_then_delete
    with caplog.at_level(logging.WARNING, logger="app.ingest"):
        assert worker.run_once() is True
    assert str(doc_id) in caplog.text


def test_ingestor_reprocessing_replaces_stale_chunks_and_clears_failure_reason(fake_db, tmp_path):
    tenant_id = fake_db.add_tenant("aviation")
    data_dir = tmp_path / "data"
    doc_id = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "m.pdf", PAGES), DocumentMeta("M")
    )
    stale_id = uuid.uuid4()
    fake_db.chunks[stale_id] = {
        "id": stale_id,
        "tenant_id": tenant_id,
        "document_id": doc_id,
        "page": 1,
        "ordinal": 99,
        "text": "stale chunk",
        "embedding": "[0.0,0.0]",
        "embedding_model": "old",
    }
    fake_db.documents[doc_id]["failure_reason"] = "embedding_failed"

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.5, 0.5] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True

    assert fake_db.documents[doc_id]["status"] == "ready"
    assert fake_db.documents[doc_id]["failure_reason"] is None
    assert stale_id not in fake_db.chunks
    assert len(fake_db.chunks) == 2


def test_ingestor_file_unlinked_during_extract_fails_with_file_missing(
    fake_db, tmp_path, monkeypatch
):
    tenant_id = fake_db.add_tenant("aviation")
    data_dir = tmp_path / "data"
    doc_id = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "m.pdf", PAGES), DocumentMeta("M")
    )

    def missing_on_read(_path):
        raise FileNotFoundError("vanished")

    monkeypatch.setattr(ingest, "extract_pages", missing_on_read)

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True
    assert fake_db.documents[doc_id]["status"] == "failed"
    assert fake_db.documents[doc_id]["failure_reason"] == "file_missing"


@pytest.mark.parametrize("bad_path", ["/etc/passwd", r"C:\Windows\win.ini", "../escape.pdf"])
def test_ingestor_rejects_absolute_or_escaping_file_paths(fake_db, tmp_path, bad_path):
    tenant_id = fake_db.add_tenant("aviation")
    other_tenant = fake_db.add_tenant("clinic")
    data_dir = tmp_path / "data"
    doc_id = add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "m.pdf", PAGES), DocumentMeta("M")
    )
    other_doc = add_document(
        MAINT_URL, data_dir, other_tenant, write_pdf(tmp_path / "o.pdf", PAGES), DocumentMeta("O")
    )
    fake_db.documents[other_doc]["status"] = "ready"
    fake_db.documents[doc_id]["file_path"] = bad_path

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True
    assert fake_db.documents[doc_id]["status"] == "failed"
    assert fake_db.documents[doc_id]["failure_reason"] == "internal_error"


def test_ingestor_rejects_file_path_pointing_to_another_tenant(fake_db, tmp_path):
    tenant_a = fake_db.add_tenant("aviation")
    tenant_b = fake_db.add_tenant("clinic")
    data_dir = tmp_path / "data"
    doc_a = add_document(
        MAINT_URL, data_dir, tenant_a, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    doc_b = add_document(
        MAINT_URL, data_dir, tenant_b, write_pdf(tmp_path / "b.pdf", PAGES), DocumentMeta("B")
    )
    fake_db.documents[doc_b]["status"] = "ready"
    fake_db.documents[doc_a]["file_path"] = fake_db.documents[doc_b]["file_path"]

    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True
    assert fake_db.documents[doc_a]["status"] == "failed"
    assert fake_db.documents[doc_a]["failure_reason"] == "internal_error"


# --- reembed_tenant --------------------------------------------------------------------------


def test_reembed_tenant_returns_zero_without_calling_embed_when_empty(fake_db):
    tenant_id = fake_db.add_tenant("empty")
    called = []

    count = reembed_tenant(APP_URL, tenant_id, lambda texts: called.append(texts) or [], "embed-v2")

    assert count == 0
    assert called == []


def test_reembed_tenant_validates_tenant_id_and_model_name(fake_db):
    tenant_id = fake_db.add_tenant("a")
    with pytest.raises(ValueError):
        reembed_tenant(APP_URL, "not-a-uuid", lambda texts: [], "embed-v2")
    with pytest.raises(ValueError):
        reembed_tenant(APP_URL, tenant_id, lambda texts: [], "   ")


def test_reembed_tenant_embeds_outside_transaction_and_isolates_tenants(fake_db, tmp_path):
    tenant_a = fake_db.add_tenant("a")
    tenant_b = fake_db.add_tenant("b")
    data_dir = tmp_path / "data"
    add_document(
        MAINT_URL, data_dir, tenant_a, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    add_document(
        MAINT_URL, data_dir, tenant_b, write_pdf(tmp_path / "b.pdf", PAGES), DocumentMeta("B")
    )
    worker = Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1, 0.2] for _ in texts],
        embedding_model="old-model",
        chunk_chars=200,
        chunk_overlap=50,
    )
    while worker.run_once():
        pass
    fake_db.connections_opened.clear()

    open_during_embed = []
    seen_texts = []

    def new_embed(texts):
        open_during_embed.append(fake_db.open_connections)
        seen_texts.extend(texts)
        return [[0.9, 0.8] for _ in texts]

    count = reembed_tenant(APP_URL, tenant_a, new_embed, "new-model")

    assert count == len(seen_texts) > 0
    assert open_during_embed == [0]
    assert fake_db.connections_opened == [APP_URL, APP_URL]
    a_chunks = [c for c in fake_db.chunks.values() if c["tenant_id"] == tenant_a]
    b_chunks = [c for c in fake_db.chunks.values() if c["tenant_id"] == tenant_b]
    assert {c["embedding_model"] for c in a_chunks} == {"new-model"}
    assert {c["embedding"] for c in a_chunks} == {"[0.9,0.8]"}
    assert {c["embedding_model"] for c in b_chunks} == {"old-model"}


def test_reembed_tenant_keeps_old_vectors_on_wrong_count_or_error(fake_db, tmp_path):
    tenant_id = fake_db.add_tenant("a")
    data_dir = tmp_path / "data"
    add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1, 0.2] for _ in texts],
        embedding_model="old-model",
        chunk_chars=200,
        chunk_overlap=50,
    ).run_once()
    fake_db.connections_opened.clear()

    with pytest.raises(ProviderError):
        reembed_tenant(APP_URL, tenant_id, lambda _texts: [], "new-model")

    # Only the read transaction opened; no write transaction ran.
    assert fake_db.connections_opened == [APP_URL]
    assert {c["embedding_model"] for c in fake_db.chunks.values()} == {"old-model"}


# --- CLI: python -m app.ingest reembed <tenant-slug> -----------------------------------------


def test_cli_unknown_slug_exits_nonzero_with_message_and_no_provider_call(
    fake_db, monkeypatch, capsys
):
    _provider_env(monkeypatch)
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINT_URL)
    provider_constructed = []

    def fail_if_called(*_args, **_kwargs):
        provider_constructed.append(True)
        raise AssertionError("provider must not be constructed or called for unknown slug")

    monkeypatch.setattr(ingest, "ProviderLayer", fail_if_called)

    code = main(["reembed", "no-such-tenant"])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "no-such-tenant" in captured.err
    assert provider_constructed == []


@pytest.mark.parametrize("missing_key", ["DATABASE_URL", "DATABASE_URL_MAINTENANCE"])
def test_cli_missing_database_env_exits_nonzero_without_provider_call(
    monkeypatch, capsys, missing_key
):
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINT_URL)
    monkeypatch.delenv(missing_key)

    code = main(["reembed", "aviation"])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert missing_key in captured.err


def test_cli_bad_arguments_exit_nonzero():
    with pytest.raises(SystemExit) as caught:
        main([])
    assert caught.value.code != 0

    with pytest.raises(SystemExit) as caught:
        main(["reembed"])
    assert caught.value.code != 0

    with pytest.raises(SystemExit) as caught:
        main(["unknown", "aviation"])
    assert caught.value.code != 0


def test_cli_reembed_loads_provider_settings_only_and_prints_count_only(
    fake_db, tmp_path, monkeypatch, capsys
):
    # Remove API Settings keys to prove reembed loads ProviderSettings only, not Settings.
    for api_key in ("SESSION_SECRET", "TURNSTILE_SECRET", "VISITOR_TOKEN_TTL_HOURS"):
        monkeypatch.delenv(api_key, raising=False)
    _provider_env(monkeypatch, embed_model="embed-v2")
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINT_URL)

    tenant_id = fake_db.add_tenant("aviation")
    data_dir = tmp_path / "data"
    add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1, 0.2, 0.3, 0.4] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    ).run_once()
    expected_count = len(fake_db.chunks)

    captured_layer = {}

    class StubProviderLayer:
        def __init__(self, settings, store):
            assert isinstance(store, PgUsageStore)
            captured_layer["settings"] = settings
            captured_layer["store"] = store

        def embed_documents(self, texts: list[str]) -> list[list[float]]:
            captured_layer["texts"] = list(texts)
            return [[0.5, 0.5, 0.5, 0.5] for _ in texts]

    monkeypatch.setattr(ingest, "ProviderLayer", StubProviderLayer)

    code = main(["reembed", "aviation"])

    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert captured.out == f"{expected_count}\n"
    assert captured_layer["settings"].embed_model == "embed-v2"
    assert len(captured_layer["texts"]) == expected_count
    assert {c["embedding_model"] for c in fake_db.chunks.values()} == {"embed-v2"}
    # PgUsageStore must connect using the app role, not maintenance.
    fake_db.connections_opened.clear()
    with captured_layer["store"]._connect():
        pass
    assert fake_db.connections_opened == [APP_URL]


def test_cli_blank_slug_and_invalid_provider_settings_and_reembed_failure(
    fake_db, tmp_path, monkeypatch, capsys
):
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINT_URL)

    assert main(["reembed", "   "]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert captured.err

    tenant_id = fake_db.add_tenant("aviation")
    # Missing provider settings (LLM_SLOTS / EMBED_MODEL) -> clean non-zero exit
    for key in ("LLM_SLOTS", "EMBED_MODEL", "EMBED_BASE_URL"):
        monkeypatch.delenv(key, raising=False)
    assert main(["reembed", "aviation"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "Invalid provider configuration" in captured.err

    # ProviderError during reembed -> non-zero exit, nothing on stdout
    _provider_env(monkeypatch, embed_model="embed-v2")
    data_dir = tmp_path / "data"
    add_document(
        MAINT_URL, data_dir, tenant_id, write_pdf(tmp_path / "a.pdf", PAGES), DocumentMeta("A")
    )
    Ingestor(
        MAINT_URL,
        APP_URL,
        data_dir=data_dir,
        embed=lambda texts: [[0.1, 0.2, 0.3, 0.4] for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    ).run_once()

    class FailingProviderLayer:
        def __init__(self, _settings, _store):
            pass

        def embed_documents(self, _texts):
            raise ProviderError("provider down")

    monkeypatch.setattr(ingest, "ProviderLayer", FailingProviderLayer)

    assert main(["reembed", "aviation"]) == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "provider down" in captured.err
    assert {c["embedding_model"] for c in fake_db.chunks.values()} == {"embed-v1"}


def test_cli_redacts_database_password_on_error(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", APP_URL)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", MAINT_URL)

    def boom(url):
        raise RuntimeError(f"could not connect to {url}")

    monkeypatch.setattr(psycopg, "connect", boom)

    code = main(["reembed", "aviation"])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert "maint_secret" not in captured.err
    assert "***" in captured.err


def test_cli_module_entrypoint_exits_nonzero_without_args():
    result = subprocess.run(
        [sys.executable, "-m", "app.ingest"],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode != 0


def test_env_example_lists_database_url_maintenance_without_value():
    entries = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            entries[key.strip()] = value.strip()

    assert "DATABASE_URL_MAINTENANCE" in entries
    assert entries["DATABASE_URL_MAINTENANCE"] == ""


def test_ingest_module_does_not_import_api_settings():
    source = Path(ingest.__file__).read_text(encoding="utf-8")
    assert "app.config" not in source
    assert ProviderLayer is not None
