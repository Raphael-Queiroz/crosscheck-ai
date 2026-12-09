"""Postgres-backed implementer tests for app.seed (T-027, uses the real `db` fixture)."""

import hashlib
import json
import shutil
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from app import seed as seed_mod
from app.providers import ProviderError, ProviderLayer
from app.seed import SeedError, main, run_seed
from tests.pdf_fixtures import write_pdf

REPO = Path(__file__).parents[3]
MODEL = "embed-seed-db-test"


class _FakeFetch:
    def __init__(self, served: dict[str, bytes]):
        self.served = served
        self.urls: list[str] = []

    def __call__(self, url: str, destination: Path) -> None:
        self.urls.append(url)
        Path(destination).write_bytes(self.served[url])


class _FakeEmbed:
    def __init__(self, dim: int, fail_when_contains: str | None = None):
        self.dim = dim
        self.fail_when_contains = fail_when_contains
        self.texts = 0

    def __call__(self, texts: list[str]) -> list[list[float]]:
        if self.fail_when_contains and any(self.fail_when_contains in t for t in texts):
            raise ProviderError("simulated embedding failure")
        self.texts += len(texts)
        return [[1.0] + [0.0] * (self.dim - 1) for _ in texts]


@pytest.fixture
def seed_tree(tmp_path: Path):
    seed_dir = tmp_path / "seed"
    golden_dir = tmp_path / "eval" / "golden"
    shutil.copytree(REPO / "seed" / "clinic", seed_dir / "clinic")
    shutil.copy(REPO / "seed" / "tenants.yaml", seed_dir / "tenants.yaml")
    golden_dir.mkdir(parents=True)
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
        "root": tmp_path,
        "seed_dir": seed_dir,
        "golden_dir": golden_dir,
        "cache_dir": tmp_path / "cache",
        "data_dir": tmp_path / "data",
        "served": served,
    }


@pytest.fixture
def clean_showcases(db):
    yield
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE slug IN ('clinic', 'aviation')")


def test_seed_report_ready_is_7_on_both_runs_and_handles_existing_pending_document(
    db, seed_tree, clean_showcases
):
    fetch = _FakeFetch(seed_tree["served"])
    embed = _FakeEmbed(db.embed_dim)

    first = run_seed(
        seed_dir=seed_tree["seed_dir"],
        golden_dir=seed_tree["golden_dir"],
        cache_dir=seed_tree["cache_dir"],
        data_dir=seed_tree["data_dir"],
        maintenance_url=db.maintenance,
        app_url=db.app,
        embed=embed,
        embedding_model=MODEL,
        chunk_chars=1000,
        chunk_overlap=150,
        fetch=fetch,
    )
    second = run_seed(
        seed_dir=seed_tree["seed_dir"],
        golden_dir=seed_tree["golden_dir"],
        cache_dir=seed_tree["cache_dir"],
        data_dir=seed_tree["data_dir"],
        maintenance_url=db.maintenance,
        app_url=db.app,
        embed=embed,
        embedding_model=MODEL,
        chunk_chars=1000,
        chunk_overlap=150,
        fetch=_FakeFetch({}),
    )

    assert (first.added, first.skipped, first.ready, first.retried) == (7, 0, 7, 0)
    assert (second.added, second.skipped, second.ready, second.retried) == (0, 7, 7, 0)

    # A seed document left `pending` (e.g. crash right after add_document) is processed without
    # registering a duplicate row.
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'pending' WHERE title = 'Corrosion Circular'"
        )
    third = run_seed(
        seed_dir=seed_tree["seed_dir"],
        golden_dir=seed_tree["golden_dir"],
        cache_dir=seed_tree["cache_dir"],
        data_dir=seed_tree["data_dir"],
        maintenance_url=db.maintenance,
        app_url=db.app,
        embed=embed,
        embedding_model=MODEL,
        chunk_chars=1000,
        chunk_overlap=150,
        fetch=_FakeFetch({}),
    )
    with psycopg.connect(db.admin) as connection:
        doc_count = connection.execute(
            "SELECT count(*) FROM document WHERE title = 'Corrosion Circular'"
        ).fetchone()[0]
    assert (third.added, third.skipped, third.ready) == (0, 7, 7)
    assert doc_count == 1


def test_ingestion_failure_raises_seed_error_and_retry_recovers_only_failed_document(
    db, seed_tree, clean_showcases
):
    fetch = _FakeFetch(seed_tree["served"])
    failing_embed = _FakeEmbed(db.embed_dim, fail_when_contains="wheel wells")

    with pytest.raises(SeedError, match=r"Corrosion Circular.*embedding_failed"):
        run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=failing_embed,
            embedding_model=MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=fetch,
        )

    # Without --retry-failed, the rerun stops before modifying anything.
    with pytest.raises(SeedError, match=r"Corrosion Circular.*--retry-failed"):
        run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=_FakeEmbed(db.embed_dim),
            embedding_model=MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_FakeFetch({}),
        )

    # With retry_failed=True, only the failed document is embedded and becomes ready.
    recovery_embed = _FakeEmbed(db.embed_dim)
    report = run_seed(
        seed_dir=seed_tree["seed_dir"],
        golden_dir=seed_tree["golden_dir"],
        cache_dir=seed_tree["cache_dir"],
        data_dir=seed_tree["data_dir"],
        maintenance_url=db.maintenance,
        app_url=db.app,
        embed=recovery_embed,
        embedding_model=MODEL,
        chunk_chars=1000,
        chunk_overlap=150,
        fetch=_FakeFetch({}),
        retry_failed=True,
    )

    assert (report.added, report.skipped, report.retried, report.ready) == (0, 6, 1, 7)
    assert recovery_embed.texts == 1


def test_retry_failed_leaves_unrelated_sandbox_documents_untouched(db, seed_tree, clean_showcases):
    fetch = _FakeFetch(seed_tree["served"])
    embed = _FakeEmbed(db.embed_dim)
    run_seed(
        seed_dir=seed_tree["seed_dir"],
        golden_dir=seed_tree["golden_dir"],
        cache_dir=seed_tree["cache_dir"],
        data_dir=seed_tree["data_dir"],
        maintenance_url=db.maintenance,
        app_url=db.app,
        embed=embed,
        embedding_model=MODEL,
        chunk_chars=1000,
        chunk_overlap=150,
        fetch=fetch,
    )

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
                INSERT INTO document (tenant_id, title, source_type, sha256, status, failure_reason)
                VALUES
                    (%s, 'Sandbox Failed', 'pdf', 'deadbeef1', 'failed', 'no_text'),
                    (%s, 'Sandbox Processing', 'pdf', 'deadbeef2', 'processing', NULL)
                """,
                (sandbox_id, sandbox_id),
            )
            connection.execute(
                "UPDATE document SET status = 'failed', failure_reason = 'embedding_failed' "
                "WHERE title = 'Corrosion Circular'"
            )

        report = run_seed(
            seed_dir=seed_tree["seed_dir"],
            golden_dir=seed_tree["golden_dir"],
            cache_dir=seed_tree["cache_dir"],
            data_dir=seed_tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=embed,
            embedding_model=MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=_FakeFetch({}),
            retry_failed=True,
        )
        assert report.ready == 7

        with psycopg.connect(db.admin) as connection:
            sandbox_statuses = connection.execute(
                "SELECT title, status, failure_reason FROM document "
                "WHERE tenant_id = %s ORDER BY title",
                (sandbox_id,),
            ).fetchall()
        assert sandbox_statuses == [
            ("Sandbox Failed", "failed", "no_text"),
            ("Sandbox Processing", "processing", None),
        ]
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE id = %s", (sandbox_id,))


def test_cli_full_run_seeds_postgres_and_prints_no_credentials(
    db, seed_tree, clean_showcases, monkeypatch, capsys
):
    fetch = _FakeFetch(seed_tree["served"])
    embed = _FakeEmbed(db.embed_dim)

    monkeypatch.setattr(seed_mod, "REPO_ROOT", seed_tree["root"])
    monkeypatch.setattr(seed_mod, "fetch_file", fetch)
    monkeypatch.setattr(
        ProviderLayer,
        "embed_documents",
        lambda _self, texts: embed(texts),
    )

    monkeypatch.setenv("DATABASE_URL", db.app)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", db.maintenance)
    monkeypatch.delenv("LLM_PIN_SLOT", raising=False)
    monkeypatch.setenv(
        "LLM_SLOTS",
        json.dumps(
            [
                {
                    "name": "free-test",
                    "base_url": "https://example.test",
                    "model": "test-model",
                    "api_key_env": "TEST_SLOT_KEY",
                    "paid": False,
                    "price_in": 0,
                    "price_out": 0,
                }
            ]
        ),
    )
    monkeypatch.setenv("LLM_SLOT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("LLM_REQUEST_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("EMBED_BASE_URL", "https://embed.example.test")
    monkeypatch.setenv("EMBED_MODEL", MODEL)
    monkeypatch.setenv("EMBED_DIM", str(db.embed_dim))
    monkeypatch.setenv("EMBED_PAID_PRICE_IN", "0.15")
    monkeypatch.setenv("EMBED_PAID_API_KEY", "paid-secret")
    monkeypatch.delenv("CHUNK_CHARS", raising=False)
    monkeypatch.delenv("CHUNK_OVERLAP", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)

    code = main(
        [
            "--data-dir",
            str(seed_tree["data_dir"]),
            "--cache-dir",
            str(seed_tree["cache_dir"]),
        ]
    )
    captured = capsys.readouterr()

    assert code == 0, captured.err
    assert "added=7" in captured.out and "ready=7" in captured.out
    combined = captured.out + captured.err
    for secret in (
        db.app,
        db.maintenance,
        db.app_password,
        db.maintenance_password,
        "paid-secret",
    ):
        assert secret not in combined
