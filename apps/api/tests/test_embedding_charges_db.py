"""Postgres-backed implementer tests for T-027a (uses the real `db` fixture)."""

import hashlib
import json
import logging
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from app import seed as seed_mod
from app.ingest import DocumentMeta, Ingestor, add_document
from app.logs import JsonFormatter
from app.providers import (
    POSTGRES_INT_MAX,
    PgUsageStore,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
    Slot,
)
from app.seed import SeedError, run_seed
from app.seed import main as seed_main
from tests.pdf_fixtures import write_pdf
from tests.provider_fakes import Clock, StubTransport, respond

REPO = Path(__file__).parents[3]
T0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)


def _settings(embed_dim: int) -> ProviderSettings:
    return ProviderSettings(
        _env_file=None,
        llm_slots=[
            Slot(
                name="free-a",
                base_url="https://a.example/v1",
                model="model-a",
                api_key_env="KEY_A",
                paid=False,
                price_in=0.0,
                price_out=0.0,
            )
        ],
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model="embed-test",
        embed_dim=embed_dim,
        embed_paid_price_in=0.15,
    )


def test_pg_usage_store_keeps_200_unreadable_charge_and_saturates_at_int4_max(db):
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM usage_counter")
    store = PgUsageStore(lambda: psycopg.connect(db.app))
    clock = Clock(T0)
    transport = StubTransport(
        lambda *_: respond(200, {"data": [], "usage": {"prompt_tokens": 20_000}})
    )
    providers = ProviderLayer(
        _settings(db.embed_dim),
        store=store,
        transport=transport,
        now=clock,
        environ={"EMBED_PAID_API_KEY": "paid-secret-key"},
    )

    try:
        providers.embed_documents(["Some document chunk text."])
    except ProviderError as exc:
        assert "HTTP 200" in str(exc)
        assert "paid-secret-key" not in str(exc)
    else:
        raise AssertionError("expected ProviderError")

    # 20,000 tokens * $0.15 / 1M = 3,000 micro-USD persisted in Postgres usage_counter.
    assert store.paid_spent_micro_usd(T0) == 3000

    # A huge adjustment past Postgres int4 max saturates cleanly without raising.
    store.adjust_paid(POSTGRES_INT_MAX, T0)
    assert store.paid_spent_micro_usd(T0) == POSTGRES_INT_MAX


def test_ingestor_run_once_sets_tenant_scope_and_logs_provider_error_with_ids(db, tmp_path):
    tenant_id = uuid.uuid4()
    data_dir = tmp_path / "data"
    data_dir.mkdir()
    pdf = write_pdf(tmp_path / "manual.pdf", ["Torque the castellated nut to spec."])

    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'test_reset' "
            "WHERE status IN ('pending', 'processing')"
        )
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'T027a', 'showcase', 'en', %s)",
            (tenant_id, f"t027a-{tenant_id.hex[:8]}", f"pk_{tenant_id.hex}"),
        )

    try:
        document_id = add_document(db.app, data_dir, tenant_id, pdf, DocumentMeta(title="Manual"))
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM usage_counter")
        store = PgUsageStore(lambda: psycopg.connect(db.app))
        transport = StubTransport(
            lambda *_: respond(503, {"error": {"message": "The model is overloaded."}})
        )
        providers = ProviderLayer(
            _settings(db.embed_dim),
            store=store,
            transport=transport,
            environ={"EMBED_PAID_API_KEY": "secret-ingest-key"},
        )
        worker = Ingestor(
            db.maintenance,
            db.app,
            data_dir=data_dir,
            embed=providers.embed_documents,
            embedding_model="embed-test",
            chunk_chars=200,
            chunk_overlap=50,
        )

        formatted_lines: list[dict] = []
        formatter = JsonFormatter()

        class _Capture(logging.Handler):
            def emit(self, record: logging.LogRecord) -> None:
                formatted_lines.append(json.loads(formatter.format(record)))

        handler = _Capture(level=logging.WARNING)
        root = logging.getLogger()
        root.addHandler(handler)
        try:
            assert worker.run_once() is True
            # Emit a log after run_once to confirm tenant_scope was reset.
            logging.getLogger("app.ingest").warning("after run_once")
        finally:
            root.removeHandler(handler)

        with psycopg.connect(db.admin) as connection:
            row = connection.execute(
                "SELECT status, failure_reason FROM document WHERE id = %s", (document_id,)
            ).fetchone()
        assert row == ("failed", "embedding_failed")

        provider_logs = [entry for entry in formatted_lines if entry["logger"] == "app.providers"]
        ingest_logs = [
            entry
            for entry in formatted_lines
            if entry["logger"] == "app.ingest" and entry["message"] != "after run_once"
        ]
        after_logs = [entry for entry in formatted_lines if entry["message"] == "after run_once"]

        assert len(provider_logs) == 1
        assert provider_logs[0].get("tenant_id") == str(tenant_id)
        assert "HTTP 503" in provider_logs[0]["message"]
        assert "overloaded" in provider_logs[0]["message"]
        assert "secret-ingest-key" not in provider_logs[0]["message"]

        assert len(ingest_logs) == 1
        assert ingest_logs[0].get("tenant_id") == str(tenant_id)
        assert str(document_id) in ingest_logs[0]["message"]
        assert str(tenant_id) in ingest_logs[0]["message"]
        assert "HTTP 503" in ingest_logs[0]["message"]
        assert "overloaded" in ingest_logs[0]["message"]

        assert len(after_logs) == 1
        assert "tenant_id" not in after_logs[0]
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = %s", (tenant_id,))


def _make_seed_tree(tmp_path: Path) -> dict:
    seed_dir, golden_dir = tmp_path / "seed", tmp_path / "golden"
    shutil.copytree(REPO / "seed" / "clinic", seed_dir / "clinic")
    shutil.copy(REPO / "seed" / "tenants.yaml", seed_dir / "tenants.yaml")
    golden_dir.mkdir()
    (tmp_path / "src").mkdir()
    shutil.copy(REPO / "eval" / "golden" / "clinic.jsonl", golden_dir / "clinic.jsonl")

    served: dict[str, bytes] = {}
    entries: list[str] = []
    for slug, title, pages in (
        (
            "faa-handbook",
            "Maintenance Handbook",
            [
                "Chapter 1. Maintenance records\nDescribe the work performed in the entry.",
                "Chapter 2. Return to service\nInclude completion date and approval name.",
            ],
        ),
        (
            "ac-corrosion",
            "Corrosion Circular",
            ["Advisory circular.\nInspect wheel wells for corrosion annually."],
        ),
    ):
        pdf_bytes = write_pdf(tmp_path / "src" / f"{slug}.pdf", pages).read_bytes()
        url = f"https://faa.example.test/{slug}.pdf"
        served[url] = pdf_bytes
        entries.append(
            f"  - slug: {slug}\n    title: {title}\n    source_type: pdf\n    url: {url}\n"
            f'    revision: Rev A\n    effective_date: "2024-01-15"\n    language: en\n'
            f"    pages: {len(pages)}\n    bytes: {len(pdf_bytes)}\n"
            f"    sha256: {hashlib.sha256(pdf_bytes).hexdigest()}\n"
        )
    (seed_dir / "manifest.yaml").write_text("documents:\n" + "\n".join(entries), "utf-8")
    (golden_dir / "aviation.jsonl").write_text(
        json.dumps(
            {
                "id": "av-1",
                "question": "What goes in the entry?",
                "language": "en",
                "type": "direct",
                "answerable": True,
                "reference_answer": "The work performed.",
                "sources": [
                    {
                        "document_slug": "faa-handbook",
                        "page": 1,
                        "supporting_quote": "work performed in the entry",
                    }
                ],
            }
        )
        + "\n",
        "utf-8",
    )
    return {
        "seed_dir": seed_dir,
        "golden_dir": golden_dir,
        "cache_dir": tmp_path / "cache",
        "data_dir": tmp_path / "data",
        "served": served,
    }


def _fetch_from(served: dict[str, bytes]):
    def fetch(url: str, destination: Path) -> None:
        Path(destination).write_bytes(served[url])

    return fetch


def test_seed_stops_at_first_failure_names_document_and_recovers_with_retry_failed(db, tmp_path):
    tree = _make_seed_tree(tmp_path)
    calls = 0

    def fail_on_second(texts: list[str]) -> list[list[float]]:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise ProviderError("embedding request failed: HTTP 503 (The model is overloaded.)")
        return [[1.0] + [0.0] * (db.embed_dim - 1) for _ in texts]

    try:
        with pytest.raises(SeedError, match=r"--retry-failed") as caught:
            run_seed(
                seed_dir=tree["seed_dir"],
                golden_dir=tree["golden_dir"],
                cache_dir=tree["cache_dir"],
                data_dir=tree["data_dir"],
                maintenance_url=db.maintenance,
                app_url=db.app,
                embed=fail_on_second,
                embedding_model="embed-test",
                chunk_chars=1000,
                chunk_overlap=150,
                fetch=_fetch_from(tree["served"]),
            )

        assert "embedding_failed" in str(caught.value)
        assert calls == 2
        with psycopg.connect(db.admin) as connection:
            statuses = connection.execute(
                "SELECT d.status, count(*) FROM document d JOIN tenant t ON t.id = d.tenant_id "
                "WHERE t.slug IN ('clinic', 'aviation') GROUP BY d.status ORDER BY d.status"
            ).fetchall()
        assert statuses == [("failed", 1), ("pending", 5), ("ready", 1)]

        # Retry recovers the failed doc and processes the 5 pending ones without duplicates.
        report = run_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            data_dir=tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=lambda texts: [[1.0] + [0.0] * (db.embed_dim - 1) for _ in texts],
            embedding_model="embed-test",
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_fetch_from({}),
            retry_failed=True,
        )
        with psycopg.connect(db.admin) as connection:
            total_docs = connection.execute(
                "SELECT count(*) FROM document d JOIN tenant t ON t.id = d.tenant_id "
                "WHERE t.slug IN ('clinic', 'aviation')"
            ).fetchone()[0]
        assert (report.added, report.retried, report.ready) == (0, 1, 7)
        assert total_docs == 7
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE slug IN ('clinic', 'aviation')")


def test_unrelated_failed_sandbox_document_does_not_stop_seed(db, tmp_path):
    tree = _make_seed_tree(tmp_path)
    sandbox_id = uuid.uuid4()
    try:
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                """
                INSERT INTO tenant (id, slug, name, kind, default_locale, public_key, expires_at)
                VALUES (%s, %s, 'Trial', 'sandbox', 'en', %s, %s)
                """,
                (
                    sandbox_id,
                    f"sbx-{sandbox_id.hex[:8]}",
                    f"pk_{sandbox_id.hex}",
                    datetime.now(UTC) + timedelta(hours=1),
                ),
            )
            connection.execute(
                """
                INSERT INTO document (tenant_id, title, source_type, sha256, status, file_path)
                VALUES (%s, 'Missing Sandbox Doc', 'pdf', 'deadbeef3', 'pending', NULL)
                """,
                (sandbox_id,),
            )

        report = run_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            data_dir=tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=lambda texts: [[1.0] + [0.0] * (db.embed_dim - 1) for _ in texts],
            embedding_model="embed-test",
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_fetch_from(tree["served"]),
        )
        assert report.ready == 7
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute(
                "DELETE FROM tenant WHERE id = %s OR slug IN ('clinic', 'aviation')",
                (sandbox_id,),
            )


def test_seed_cli_configures_logging_only_on_full_run_not_estimate(tmp_path, monkeypatch):
    calls: list[int] = []
    monkeypatch.setattr(seed_mod, "configure_logging", lambda: calls.append(1))

    monkeypatch.delenv("EMBED_PAID_PRICE_IN", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)
    assert seed_main(["--estimate", "--cache-dir", str(tmp_path / "cache")]) == 1
    assert calls == []

    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_MAINTENANCE", raising=False)
    assert seed_main(["--data-dir", str(tmp_path / "data")]) == 1
    assert calls == [1]
