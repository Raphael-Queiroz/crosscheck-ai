"""Document registration, background ingestion worker, and tenant re-embedding (R-ING-03..05)."""

import argparse
import hashlib
import logging
import math
import os
import shutil
import sys
import threading
import uuid
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date
from pathlib import Path

import psycopg
from pydantic import ValidationError

from app.chunking import NoTextError, chunk_pages
from app.db import CONNECT_TIMEOUT_SECONDS
from app.files import tenant_file
from app.logs import tenant_scope
from app.pdf import extract_pages
from app.providers import (
    LimitReached,
    PaidEmbedResting,
    PgUsageStore,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
)
from app.redact import redact_text
from app.search import _vector_literal
from app.tenancy import set_tenant

logger = logging.getLogger(__name__)

Embedder = Callable[[list[str]], list[list[float]]]


@dataclass(frozen=True)
class DocumentMeta:
    """Metadata recorded when registering a source document (R-ING-03)."""

    title: str
    source_url: str | None = None
    revision: str | None = None
    effective_date: date | None = None
    language: str | None = None


class _FileMissingError(Exception):
    """Raised when the document's stored PDF file cannot be found."""


def _require_model_name(embedding_model: str) -> str:
    if not isinstance(embedding_model, str) or not embedding_model.strip():
        raise ValueError("embedding_model must not be blank")
    return embedding_model


def _normalize_tenant_ids(
    tenant_ids: Collection[uuid.UUID | str] | None,
) -> tuple[uuid.UUID, ...] | None:
    if tenant_ids is None:
        return None
    if isinstance(tenant_ids, str | bytes):
        raise ValueError("tenant_ids must be a collection of UUIDs, not str or bytes")
    normalized: list[uuid.UUID] = []
    for item in tenant_ids:
        if isinstance(item, uuid.UUID):
            normalized.append(item)
        elif isinstance(item, str):
            normalized.append(uuid.UUID(item))
        else:
            raise ValueError(f"invalid tenant id: {item!r}")
    return tuple(normalized)


def add_document(
    conninfo: str,
    data_dir: Path | str,
    tenant_id: uuid.UUID | str,
    pdf_path: Path | str,
    meta: DocumentMeta,
) -> uuid.UUID:
    """Register a PDF as pending and copy it under `<data_dir>/<tenant_id>/<document_id>.pdf`."""
    tenant_uuid = uuid.UUID(str(tenant_id))
    source = Path(pdf_path)
    document_id = uuid.uuid4()
    relative_path = f"{tenant_uuid}/{document_id}.pdf"
    destination = Path(data_dir) / str(tenant_uuid) / f"{document_id}.pdf"

    digest = hashlib.sha256()
    created = False
    try:
        with source.open("rb") as reader:
            destination.parent.mkdir(parents=True, exist_ok=True)
            with destination.open("xb") as writer:
                created = True
                while block := reader.read(shutil.COPY_BUFSIZE):
                    digest.update(block)
                    writer.write(block)
        with psycopg.connect(conninfo) as connection:
            set_tenant(connection, tenant_uuid)
            connection.execute(
                """
                INSERT INTO document (
                    id, tenant_id, title, source_type, source_url, revision,
                    effective_date, sha256, language, status, file_path
                )
                VALUES (%s, %s, %s, 'pdf', %s, %s, %s, %s, %s, 'pending', %s)
                """,
                (
                    document_id,
                    tenant_uuid,
                    meta.title,
                    meta.source_url,
                    meta.revision,
                    meta.effective_date,
                    digest.hexdigest(),
                    meta.language,
                    relative_path,
                ),
            )
    except BaseException:
        if created:
            destination.unlink(missing_ok=True)
        raise
    return document_id


class Ingestor:
    """Claims pending documents via maintenance and processes each under the app role."""

    def __init__(
        self,
        maintenance_conninfo: str,
        app_conninfo: str,
        *,
        data_dir: Path | str,
        embed: Embedder,
        embedding_model: str,
        chunk_chars: int,
        chunk_overlap: int,
        tenant_ids: Collection[uuid.UUID | str] | None = None,
    ) -> None:
        chunk_pages([], chunk_chars, chunk_overlap)
        _require_model_name(embedding_model)
        self.maintenance_conninfo = maintenance_conninfo
        self.app_conninfo = app_conninfo
        self.data_dir = Path(data_dir)
        self.embed = embed
        self.embedding_model = embedding_model
        self.chunk_chars = chunk_chars
        self.chunk_overlap = chunk_overlap
        self.tenant_ids = _normalize_tenant_ids(tenant_ids)

    def _claim_next_with_tenant(self) -> tuple[uuid.UUID, uuid.UUID] | None:
        if self.tenant_ids is not None and not self.tenant_ids:
            return None
        with psycopg.connect(
            self.maintenance_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            if self.tenant_ids is None:
                row = connection.execute(
                    """
                    WITH next_doc AS (
                        SELECT id
                        FROM document
                        WHERE status = 'pending'
                        ORDER BY created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE document
                    SET status = 'processing'
                    FROM next_doc
                    WHERE document.id = next_doc.id
                    RETURNING document.id, document.tenant_id
                    """
                ).fetchone()
            else:
                row = connection.execute(
                    """
                    WITH next_doc AS (
                        SELECT id
                        FROM document
                        WHERE status = 'pending' AND tenant_id = ANY(%s::uuid[])
                        ORDER BY created_at, id
                        FOR UPDATE SKIP LOCKED
                        LIMIT 1
                    )
                    UPDATE document
                    SET status = 'processing'
                    FROM next_doc
                    WHERE document.id = next_doc.id
                    RETURNING document.id, document.tenant_id
                    """,
                    (list(self.tenant_ids),),
                ).fetchone()
        if row is None:
            return None
        return row[0], row[1]

    def claim_next(self) -> uuid.UUID | None:
        """Claim the oldest pending document across tenants and mark it processing."""
        claimed = self._claim_next_with_tenant()
        return claimed[0] if claimed is not None else None

    def recover_interrupted(self) -> int:
        """Return every document left in `processing` back to `pending` (R-ING-04)."""
        if self.tenant_ids is not None and not self.tenant_ids:
            return 0
        with psycopg.connect(
            self.maintenance_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            if self.tenant_ids is None:
                cursor = connection.execute(
                    "UPDATE document SET status = 'pending' WHERE status = 'processing'"
                )
            else:
                cursor = connection.execute(
                    "UPDATE document SET status = 'pending' "
                    "WHERE status = 'processing' AND tenant_id = ANY(%s::uuid[])",
                    (list(self.tenant_ids),),
                )
            return cursor.rowcount

    def run_once(self) -> bool:
        """Claim and process one pending document; return False when nothing was processed."""
        claimed = self._claim_next_with_tenant()
        if claimed is None:
            return False
        document_id, tenant_id = claimed
        with tenant_scope(tenant_id):
            try:
                self._process_document(tenant_id, document_id)
            except NoTextError:
                self._mark_failed(tenant_id, document_id, "no_text")
            except PaidEmbedResting:
                self._requeue_pending(tenant_id, document_id)
                return False
            except LimitReached:
                self._mark_failed(tenant_id, document_id, "limit_reached")
            except ProviderError as exc:
                logger.warning(
                    "Embedding failed for document %s (tenant_id=%s): %s",
                    document_id,
                    tenant_id,
                    exc,
                    extra={"tenant_id": str(tenant_id), "document_id": str(document_id)},
                )
                self._mark_failed(tenant_id, document_id, "embedding_failed")
            except _FileMissingError:
                self._mark_failed(tenant_id, document_id, "file_missing")
            except Exception:
                logger.exception(
                    "Ingestion failed for document %s (tenant_id=%s)",
                    document_id,
                    tenant_id,
                    extra={"tenant_id": str(tenant_id), "document_id": str(document_id)},
                )
                self._mark_failed(tenant_id, document_id, "internal_error")
        return True

    def _resolve_document_path(self, tenant_id: uuid.UUID, file_path: str) -> Path:
        return tenant_file(self.data_dir, tenant_id, file_path)

    def _process_document(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
        with psycopg.connect(
            self.app_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            set_tenant(connection, tenant_id)
            row = connection.execute(
                "SELECT file_path FROM document WHERE id = %s AND tenant_id = %s",
                (document_id, tenant_id),
            ).fetchone()
        if row is None:
            logger.warning(
                "Claimed document %s no longer exists (tenant_id=%s)",
                document_id,
                tenant_id,
                extra={"tenant_id": str(tenant_id), "document_id": str(document_id)},
            )
            return

        file_path = row[0]
        if not file_path:
            raise _FileMissingError(f"document {document_id} has no file_path")
        pdf_path = self._resolve_document_path(tenant_id, file_path)
        if not pdf_path.is_file():
            raise _FileMissingError(str(pdf_path))

        try:
            pages = extract_pages(pdf_path)
        except FileNotFoundError as exc:
            raise _FileMissingError(str(pdf_path)) from exc

        if not any(page.strip() for page in pages):
            raise NoTextError("PDF has no extractable text")

        page_count = len(pages)
        char_count = sum(len(page) for page in pages)
        chunks = chunk_pages(pages, self.chunk_chars, self.chunk_overlap)

        vectors = self.embed([chunk.text for chunk in chunks])
        if len(vectors) != len(chunks):
            raise ProviderError(f"embed returned {len(vectors)} vectors for {len(chunks)} chunks")
        encoded_vectors = [_vector_literal(vector) for vector in vectors]

        with psycopg.connect(
            self.app_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            set_tenant(connection, tenant_id)
            # Lock the document row before chunk rows (same order as _mark_failed).
            cursor = connection.execute(
                """
                UPDATE document
                SET status = 'ready',
                    page_count = %s,
                    char_count = %s,
                    failure_reason = NULL
                WHERE id = %s AND tenant_id = %s AND status = 'processing'
                """,
                (page_count, char_count, document_id, tenant_id),
            )
            if cursor.rowcount == 0:
                connection.rollback()
                logger.warning(
                    "Skipping ready write for document %s (tenant_id=%s): no longer processing",
                    document_id,
                    tenant_id,
                    extra={"tenant_id": str(tenant_id), "document_id": str(document_id)},
                )
                return
            connection.execute(
                "DELETE FROM chunk WHERE document_id = %s AND tenant_id = %s",
                (document_id, tenant_id),
            )
            with connection.cursor() as chunk_cursor:
                chunk_cursor.executemany(
                    """
                    INSERT INTO chunk (
                        tenant_id, document_id, page, ordinal, text, embedding, embedding_model
                    )
                    VALUES (%s, %s, %s, %s, %s, %s::vector, %s)
                    """,
                    [
                        (
                            tenant_id,
                            document_id,
                            chunk.page,
                            chunk.ordinal,
                            chunk.text,
                            vector_sql,
                            self.embedding_model,
                        )
                        for chunk, vector_sql in zip(chunks, encoded_vectors, strict=True)
                    ],
                )

    def _mark_failed(self, tenant_id: uuid.UUID, document_id: uuid.UUID, reason: str) -> None:
        with psycopg.connect(
            self.app_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            set_tenant(connection, tenant_id)
            cursor = connection.execute(
                "UPDATE document SET status = 'failed', failure_reason = %s "
                "WHERE id = %s AND tenant_id = %s AND status = 'processing'",
                (reason, document_id, tenant_id),
            )
            if cursor.rowcount == 0:
                connection.rollback()
                return
            connection.execute(
                "DELETE FROM chunk WHERE document_id = %s AND tenant_id = %s",
                (document_id, tenant_id),
            )

    def _requeue_pending(self, tenant_id: uuid.UUID, document_id: uuid.UUID) -> None:
        with psycopg.connect(
            self.app_conninfo, connect_timeout=CONNECT_TIMEOUT_SECONDS
        ) as connection:
            set_tenant(connection, tenant_id)
            cursor = connection.execute(
                "UPDATE document SET status = 'pending' "
                "WHERE id = %s AND tenant_id = %s AND status = 'processing'",
                (document_id, tenant_id),
            )
            if cursor.rowcount == 0:
                connection.rollback()


def _worker_error_detail(ingestor: Ingestor, exc: Exception) -> str:
    secrets = tuple(
        value
        for attr in ("maintenance_conninfo", "app_conninfo")
        if isinstance(value := getattr(ingestor, attr, None), str) and value
    )
    return redact_text(f"{type(exc).__name__}: {exc}", *secrets)


def run_worker(
    ingestor: Ingestor,
    stop: threading.Event,
    poll_seconds: float,
) -> None:
    """Recover interrupted documents once, then run `ingestor.run_once` until stopped (D-025)."""
    if (
        isinstance(poll_seconds, bool)
        or not math.isfinite(poll_seconds)
        or poll_seconds <= 0
        or poll_seconds > threading.TIMEOUT_MAX
    ):
        raise ValueError("poll_seconds must be a positive finite number")
    if stop.is_set():
        return
    try:
        ingestor.recover_interrupted()
    except Exception as exc:
        logger.error(
            "Ingestion worker failed to recover interrupted documents: %s",
            _worker_error_detail(ingestor, exc),
        )
        stop.wait(poll_seconds)
    while not stop.is_set():
        try:
            processed = ingestor.run_once()
        except Exception as exc:
            logger.error(
                "Ingestion worker iteration failed: %s",
                _worker_error_detail(ingestor, exc),
            )
            stop.wait(poll_seconds)
            continue
        if not processed:
            stop.wait(poll_seconds)


def reembed_tenant(
    app_conninfo: str,
    tenant_id: uuid.UUID | str,
    embed: Embedder,
    embedding_model: str,
) -> int:
    """Re-embed every chunk of one tenant with `embedding_model` under the app role (R-ING-05)."""
    tenant_uuid = uuid.UUID(str(tenant_id))
    _require_model_name(embedding_model)

    with psycopg.connect(app_conninfo) as connection:
        set_tenant(connection, tenant_uuid)
        rows = connection.execute(
            "SELECT id, text FROM chunk WHERE tenant_id = %s ORDER BY document_id, ordinal, id",
            (tenant_uuid,),
        ).fetchall()

    if not rows:
        return 0

    chunk_ids = [row[0] for row in rows]
    texts = [row[1] for row in rows]
    vectors = embed(texts)
    if len(vectors) != len(chunk_ids):
        raise ProviderError(f"embed returned {len(vectors)} vectors for {len(chunk_ids)} chunks")
    encoded_vectors = [_vector_literal(vector) for vector in vectors]

    with psycopg.connect(app_conninfo) as connection:
        set_tenant(connection, tenant_uuid)
        cursor = connection.execute(
            """
            UPDATE chunk AS c
            SET embedding = v.embedding::vector,
                embedding_model = %s
            FROM unnest(%s::uuid[], %s::text[]) AS v(id, embedding)
            WHERE c.id = v.id AND c.tenant_id = %s
            """,
            (embedding_model, chunk_ids, encoded_vectors, tenant_uuid),
        )
        return cursor.rowcount


def _resolve_tenant_by_slug(maintenance_conninfo: str, slug: str) -> uuid.UUID | None:
    with psycopg.connect(maintenance_conninfo) as connection:
        row = connection.execute("SELECT id FROM tenant WHERE slug = %s", (slug,)).fetchone()
    return row[0] if row is not None else None


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.ingest",
        description="Document ingestion utilities.",
    )
    subparsers = parser.add_subparsers(dest="command", required=True)
    reembed_parser = subparsers.add_parser(
        "reembed",
        help="Re-embed all chunks of a tenant with the configured EMBED_MODEL (R-ING-05).",
    )
    reembed_parser.add_argument("tenant_slug", help="Slug of the tenant to re-embed.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)
    if args.command != "reembed":
        print(f"Unknown command: {args.command}", file=sys.stderr)
        return 2

    slug = args.tenant_slug
    if not slug.strip():
        print("Tenant slug must not be empty", file=sys.stderr)
        return 1

    app_url = (os.environ.get("DATABASE_URL") or "").strip()
    maintenance_url = (os.environ.get("DATABASE_URL_MAINTENANCE") or "").strip()
    missing = [
        name
        for name, value in (
            ("DATABASE_URL", app_url),
            ("DATABASE_URL_MAINTENANCE", maintenance_url),
        )
        if not value
    ]
    if missing:
        print(
            f"Missing required environment variables: {', '.join(missing)}",
            file=sys.stderr,
        )
        return 1

    try:
        tenant_id = _resolve_tenant_by_slug(maintenance_url, slug)
    except Exception as exc:
        detail = redact_text(f"{type(exc).__name__}: {exc}", maintenance_url, app_url)
        print(f"Failed to resolve tenant: {detail}", file=sys.stderr)
        return 1

    if tenant_id is None:
        print(f"Unknown tenant slug: {slug}", file=sys.stderr)
        return 1

    try:
        provider_settings = ProviderSettings()
    except ValidationError as exc:
        print(f"Invalid provider configuration: {exc}", file=sys.stderr)
        return 1

    store = PgUsageStore(lambda: psycopg.connect(app_url))
    providers = ProviderLayer(provider_settings, store)
    try:
        count = reembed_tenant(
            app_url,
            tenant_id,
            providers.embed_documents,
            provider_settings.embed_model,
        )
    except Exception as exc:
        detail = redact_text(f"{type(exc).__name__}: {exc}", maintenance_url, app_url)
        print(f"Re-embedding failed: {detail}", file=sys.stderr)
        return 1

    print(count)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
