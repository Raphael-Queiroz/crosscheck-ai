"""Implementer tests for T-027b changed behaviors and helper edge cases (real Postgres)."""

import json
import logging
import uuid

import psycopg
import pytest

from app import golden_check, ingest
from app.ingest import DocumentMeta, Ingestor, add_document, reembed_tenant
from app.providers import ProviderError
from app.redact import redact_text

from .pdf_fixtures import write_pdf

PAGES = [
    "Torque the castellated nut to 25 inch-pounds before installing the safety wire.",
    "Inspect the control cables for fraying.",
]


def _make_tenant(db) -> tuple[uuid.UUID, str]:
    tenant_id = uuid.uuid4()
    slug = f"t-{tenant_id.hex[:8]}"
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'Shared Helper Test', 'showcase', 'en', %s)",
            (tenant_id, slug, f"pk_{tenant_id.hex}"),
        )
    return tenant_id, slug


def _clear_pending_documents(db) -> None:
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'test_reset' "
            "WHERE status IN ('pending', 'processing')"
        )


def test_redact_text_handles_malformed_url_quoted_conninfo_and_passwordless_url():
    malformed_url = "postgresql://user:rawpw@[invalid/db"
    quoted_conninfo = "host=127.0.0.1 dbname=crosscheck user=app password='my secret pw'"
    plain_url = "https://example.test/manual.pdf"
    text = f"bad={malformed_url} kv=my secret pw url={plain_url}"

    redacted = redact_text(text, malformed_url, quoted_conninfo, plain_url)

    assert redacted == "bad=*** kv=*** url=***"


@pytest.mark.parametrize("bad_slug", [" manual", "manual ", "\tmanual", "manual\n"])
def test_golden_check_rejects_document_slug_with_surrounding_spaces(tmp_path, capsys, bad_slug):
    pdf_dir = tmp_path / "pdfs"
    pdf_dir.mkdir()
    write_pdf(pdf_dir / "manual.pdf", PAGES)
    item = {
        "id": "q-space",
        "question": "What torque applies?",
        "language": "en",
        "type": "direct",
        "answerable": True,
        "reference_answer": "25 inch-pounds.",
        "sources": [
            {
                "document_slug": bad_slug,
                "page": 1,
                "supporting_quote": "25 inch-pounds",
            }
        ],
    }
    golden = tmp_path / "golden.jsonl"
    golden.write_text(json.dumps(item) + "\n", encoding="utf-8")

    items_count, sources_checked, problems = golden_check.check_golden_file(golden, pdf_dir)

    assert (items_count, sources_checked) == (1, 0)
    assert len(problems) == 1
    assert "q-space" in problems[0]
    assert "'document_slug' must be a valid non-empty string" in problems[0]

    code = golden_check.main([str(golden), "--pdf-dir", str(pdf_dir)])
    captured = capsys.readouterr()
    assert code == 1
    assert "q-space" in captured.out


def test_ingestor_rejects_all_zero_embedding_vector_on_postgres(db, tmp_path, caplog):
    _clear_pending_documents(db)
    tenant_id, _ = _make_tenant(db)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    pdf = write_pdf(tmp_path / "manual.pdf", PAGES)
    doc_id = add_document(db.maintenance, data_dir, tenant_id, pdf, DocumentMeta(title="Manual"))

    worker = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=lambda texts: [[0.0] * db.embed_dim for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    )

    with caplog.at_level(logging.ERROR, logger="app.ingest"):
        assert worker.run_once() is True

    with psycopg.connect(db.admin) as connection:
        doc_row = connection.execute(
            "SELECT status, failure_reason FROM document WHERE id = %s",
            (doc_id,),
        ).fetchone()
        chunk_count = connection.execute(
            "SELECT count(*) FROM chunk WHERE document_id = %s",
            (doc_id,),
        ).fetchone()

    assert doc_row == ("failed", "internal_error")
    assert chunk_count == (0,)
    assert "query_vector must not be all zeros" in caplog.text


def test_reembed_tenant_rejects_all_zero_vector_and_keeps_old_chunks(db, tmp_path):
    _clear_pending_documents(db)
    tenant_id, _ = _make_tenant(db)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    pdf = write_pdf(tmp_path / "manual.pdf", PAGES)
    doc_id = add_document(db.maintenance, data_dir, tenant_id, pdf, DocumentMeta(title="Manual"))

    worker = Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=lambda texts: [[0.25] * db.embed_dim for _ in texts],
        embedding_model="old-model",
        chunk_chars=200,
        chunk_overlap=50,
    )
    assert worker.run_once() is True

    with pytest.raises(ValueError, match="query_vector must not be all zeros"):
        reembed_tenant(
            db.app,
            tenant_id,
            lambda texts: [[0.0] * db.embed_dim for _ in texts],
            "new-model",
        )

    with psycopg.connect(db.admin) as connection:
        models = {
            row[0]
            for row in connection.execute(
                "SELECT embedding_model FROM chunk WHERE document_id = %s",
                (doc_id,),
            ).fetchall()
        }
    assert models == {"old-model"}


def test_ingest_cli_reembed_redacts_key_value_passwords_on_reembed_error(
    db, tmp_path, monkeypatch, capsys
):
    _clear_pending_documents(db)
    assert "password=" in db.app and "password=" in db.maintenance
    tenant_id, slug = _make_tenant(db)
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    pdf = write_pdf(tmp_path / "manual.pdf", PAGES)
    add_document(db.maintenance, data_dir, tenant_id, pdf, DocumentMeta(title="Manual"))

    Ingestor(
        db.maintenance,
        db.app,
        data_dir=data_dir,
        embed=lambda texts: [[0.25] * db.embed_dim for _ in texts],
        embedding_model="embed-v1",
        chunk_chars=200,
        chunk_overlap=50,
    ).run_once()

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
    monkeypatch.setenv("DATABASE_URL", db.app)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", db.maintenance)
    monkeypatch.setenv("LLM_SLOTS", json.dumps(slots))
    monkeypatch.setenv("LLM_SLOT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("LLM_REQUEST_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("EMBED_BASE_URL", "https://embed.example/v1")
    monkeypatch.setenv("EMBED_MODEL", "embed-v2")
    monkeypatch.setenv("EMBED_DIM", str(db.embed_dim))
    monkeypatch.setenv("EMBED_BATCH_SIZE", "50")
    monkeypatch.setenv("EMBED_PAID_PRICE_IN", "0.15")
    monkeypatch.setenv("EMBED_PAID_API_KEY", "paid-secret")

    class FailingProviderLayer:
        def __init__(self, _settings, _store):
            pass

        def embed_documents(self, _texts):
            raise ProviderError(
                f"upstream echoed app={db.app_password} maint={db.maintenance_password}"
            )

    monkeypatch.setattr(ingest, "ProviderLayer", FailingProviderLayer)

    code = ingest.main(["reembed", slug])

    captured = capsys.readouterr()
    assert code == 1
    assert captured.out == ""
    assert captured.err.startswith("Re-embedding failed: ProviderError:")
    assert "***" in captured.err
    for leaked in (db.app, db.maintenance, db.app_password, db.maintenance_password):
        assert leaked not in captured.err
