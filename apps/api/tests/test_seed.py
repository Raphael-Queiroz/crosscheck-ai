"""Acceptance tests for T-027: the seed command (R-ING-06, R-ING-03, D-020, D-027)."""

import hashlib
import json
import logging
import shutil
from pathlib import Path

import psycopg
import pytest

from app.golden_check import check_golden_file
from app.pdf import extract_pages
from app.seed import SeedError, build_clinic_pdfs, estimate_seed, run_seed
from tests.pdf_fixtures import write_pdf

REPO = Path(__file__).parents[3]
MODEL = "embed-seed-test"

HANDBOOK_PAGES = [
    "Chapter 1. Maintenance records\nEach person who maintains an aircraft shall make an entry\n"
    "in the maintenance record describing the work performed.",
    "Chapter 2. Return to service\nThe entry includes the date of completion and the name\n"
    "of the person approving the aircraft for return to service.",
]
CIRCULAR_PAGES = [
    "Advisory circular. Corrosion inspection\nInspect the wheel wells for corrosion at each "
    "annual inspection.",
]


# --- Inputs: a seed folder with the real clinic sources and a small aviation manifest ----------


@pytest.fixture
def tree(tmp_path):
    seed_dir, golden_dir = tmp_path / "seed", tmp_path / "golden"
    shutil.copytree(REPO / "seed" / "clinic", seed_dir / "clinic")
    shutil.copy(REPO / "seed" / "tenants.yaml", seed_dir / "tenants.yaml")
    golden_dir.mkdir()
    (tmp_path / "src").mkdir()
    shutil.copy(REPO / "eval" / "golden" / "clinic.jsonl", golden_dir / "clinic.jsonl")

    served = {}
    entries = []
    for slug, title, pages in (
        ("faa-handbook", "Maintenance Handbook", HANDBOOK_PAGES),
        ("ac-corrosion", "Corrosion Circular", CIRCULAR_PAGES),
    ):
        data = write_pdf(tmp_path / "src" / f"{slug}.pdf", pages).read_bytes()
        url = f"https://faa.example.test/{slug}.pdf"
        served[url] = data
        entries.append(
            f"  - slug: {slug}\n    title: {title}\n    source_type: pdf\n    url: {url}\n"
            f'    revision: Rev A\n    effective_date: "2024-01-15"\n    language: en\n'
            f"    pages: {len(pages)}\n    bytes: {len(data)}\n"
            f"    sha256: {hashlib.sha256(data).hexdigest()}\n"
        )
    (seed_dir / "manifest.yaml").write_text("documents:\n" + "\n".join(entries), "utf-8")
    items = [
        {
            "id": "av-1",
            "question": "What must the maintenance record entry describe?",
            "language": "en",
            "type": "direct",
            "answerable": True,
            "reference_answer": "The work performed.",
            "sources": [
                {
                    "document_slug": "faa-handbook",
                    "page": 1,
                    "supporting_quote": "describing the work performed",
                }
            ],
        },
        {
            "id": "av-2",
            "question": "What is the holdover time of Type IV de-icing fluid?",
            "language": "en",
            "type": "unanswerable",
            "answerable": False,
            "reference_answer": "The documents do not say.",
            "sources": [],
        },
    ]
    (golden_dir / "aviation.jsonl").write_text(
        "".join(json.dumps(item) + "\n" for item in items), "utf-8"
    )
    return {
        "seed_dir": seed_dir,
        "golden_dir": golden_dir,
        "cache_dir": tmp_path / "cache",
        "data_dir": tmp_path / "data",
        "served": served,
    }


class Fetch:
    def __init__(self, served):
        self.served = served
        self.urls: list[str] = []

    def __call__(self, url, destination):
        self.urls.append(url)
        Path(destination).write_bytes(self.served[url])


class Embed:
    def __init__(self, dim):
        self.dim = dim
        self.texts = 0

    def __call__(self, texts):
        self.texts += len(texts)
        return [[1.0] + [0.0] * (self.dim - 1) for _ in texts]


@pytest.fixture
def seed(db, tree):
    """seed(fetch=None) -> (report, fetch, embed); removes the showcase tenants afterwards."""
    fetch, embed = Fetch(tree["served"]), Embed(db.embed_dim)

    def run(fetch=fetch, retry_failed=False):
        report = run_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            data_dir=tree["data_dir"],
            maintenance_url=db.maintenance,
            app_url=db.app,
            embed=embed,
            embedding_model=MODEL,
            chunk_chars=1000,
            chunk_overlap=150,
            fetch=fetch,
            retry_failed=retry_failed,
        )
        return report, fetch, embed

    yield run
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM tenant WHERE slug IN ('clinic', 'aviation')")


def counts(db):
    with psycopg.connect(db.admin) as connection:
        return {
            table: connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("tenant", "document", "chunk")
        }


def rows(db, sql, *args):
    with psycopg.connect(db.admin) as connection:
        return connection.execute(sql, args).fetchall()


# --- D-020 and D-027 point 3: the clinic PDFs ------------------------------------------------


def test_the_clinic_pdfs_have_the_listed_pages_and_pass_the_golden_check(tmp_path):
    built = build_clinic_pdfs(REPO / "seed" / "clinic", tmp_path / "clinic")

    pages = {path.stem: len(extract_pages(path)) for path in built}
    assert pages == {
        "guia-do-paciente": 8,
        "convenios-e-valores": 6,
        "preparo-de-exames": 8,
        "teleconsulta": 5,
        "privacidade-e-prontuario": 6,
    }
    items, checked, problems = check_golden_file(
        REPO / "eval" / "golden" / "clinic.jsonl", tmp_path / "clinic"
    )
    assert (items, problems) == (50, [])
    assert checked > 0


def test_clinic_pages_carry_no_markdown_marks(tmp_path):
    built = build_clinic_pdfs(REPO / "seed" / "clinic", tmp_path / "clinic")

    for path in built:
        for number, text in enumerate(extract_pages(path), start=1):
            for line in text.splitlines():
                assert not line.lstrip().startswith(("#", "- ")), (path.stem, number, line)
            assert "<!-- page -->" not in text


def test_the_same_sources_build_the_same_bytes(tmp_path):
    first = build_clinic_pdfs(REPO / "seed" / "clinic", tmp_path / "one")
    second = build_clinic_pdfs(REPO / "seed" / "clinic", tmp_path / "two")

    assert [p.name for p in first] == [p.name for p in second]
    for a, b in zip(first, second, strict=True):
        assert a.read_bytes() == b.read_bytes(), a.name


def test_a_source_page_too_long_for_one_pdf_page_is_an_error(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n  - {slug: longo, title: Longo, source_type: pdf, revision: '1', "
        "effective_date: '2026-11-01', language: pt, pages: 2}\n",
        "utf-8",
    )
    paragraph = "A clínica funciona de segunda a sexta-feira, das sete às dezenove horas. "
    (clinic / "longo.md").write_text(
        "# Primeira\n\nTexto curto.\n<!-- page -->\n# Segunda\n\n" + paragraph * 120, "utf-8"
    )

    with pytest.raises(SeedError, match=r"longo.*page 2"):
        build_clinic_pdfs(clinic, tmp_path / "out")


# --- R-ING-06: build both showcases; twice changes nothing ------------------------------------


def test_seed_builds_both_showcase_tenants(seed, db, tree):
    report, fetch, embed = seed()

    tenants = rows(
        db,
        "SELECT slug, name, kind, default_locale, public_key, allowed_origins, modules "
        "FROM tenant WHERE slug IN ('clinic', 'aviation') ORDER BY slug",
    )
    assert [t[:5] for t in tenants] == [
        ("aviation", "Ridgeline Aero Maintenance", "showcase", "en", "pk_aviation_demo"),
        ("clinic", "Clínica Serra Clara", "showcase", "pt", "pk_clinic_demo"),
    ]
    for tenant in tenants:
        assert tenant[5] == ["*"]
        assert len(tenant[6]["suggested_questions"]) == 4
        assert tenant[6]["notices"]
    documents = rows(
        db,
        "SELECT t.slug, d.status, count(c.id) FROM document d JOIN tenant t ON t.id = d.tenant_id "
        "LEFT JOIN chunk c ON c.document_id = d.id WHERE t.slug IN ('clinic', 'aviation') "
        "GROUP BY t.slug, d.id, d.status",
    )
    assert sorted(d[0] for d in documents) == ["aviation"] * 2 + ["clinic"] * 5
    assert {d[1] for d in documents} == {"ready"}
    assert all(d[2] > 0 for d in documents)
    assert sorted(fetch.urls) == sorted(tree["served"])
    assert embed.texts == sum(d[2] for d in documents)
    assert report.added == 7 and report.skipped == 0


def test_seeded_documents_record_their_metadata(seed, db, tree):
    seed()

    handbook = rows(
        db,
        "SELECT title, source_type, source_url, revision, effective_date::text, sha256, "
        "page_count, language, file_path, tenant_id FROM document WHERE title = %s",
        "Maintenance Handbook",
    )
    assert len(handbook) == 1
    title, source_type, url, revision, date, sha, pages, language, file_path, tenant = handbook[0]
    data = tree["served"]["https://faa.example.test/faa-handbook.pdf"]
    assert (title, source_type, url, revision, date, language, pages) == (
        "Maintenance Handbook",
        "pdf",
        "https://faa.example.test/faa-handbook.pdf",
        "Rev A",
        "2024-01-15",
        "en",
        2,
    )
    assert sha == hashlib.sha256(data).hexdigest()
    assert file_path.startswith(f"{tenant}/")
    assert (tree["data_dir"] / file_path).read_bytes() == data

    guide = rows(
        db,
        "SELECT revision, effective_date::text, language, page_count, source_url "
        "FROM document WHERE title = 'Guia do Paciente'",
    )
    assert guide == [("2026-11", "2026-11-01", "pt", 8, None)]


def test_running_seed_twice_changes_nothing(seed, db):
    seed()
    before = counts(db)
    snapshot = rows(db, "SELECT id, sha256, status, file_path FROM document ORDER BY id")

    report, fetch, embed = seed(fetch=Fetch({}))  # nothing may be downloaded again

    assert counts(db) == before
    assert rows(db, "SELECT id, sha256, status, file_path FROM document ORDER BY id") == snapshot
    assert fetch.urls == []
    assert report.added == 0 and report.skipped == 7


def test_seed_brings_an_edited_tenant_back_to_the_file(seed, db):
    seed()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE tenant SET name = 'Edited', modules = '{}' WHERE slug = 'clinic'"
        )

    seed()

    name, modules = rows(db, "SELECT name, modules FROM tenant WHERE slug = 'clinic'")[0]
    assert name == "Clínica Serra Clara"
    assert len(modules["suggested_questions"]) == 4


# --- D-027 point 2: bad inputs abort before the database ---------------------------------------


def test_a_wrong_hash_aborts_with_an_error_and_writes_nothing(seed, db, tree):
    before = counts(db)
    url = "https://faa.example.test/ac-corrosion.pdf"
    tampered = Fetch({**tree["served"], url: tree["served"][url] + b"\n% changed\n"})

    with pytest.raises(SeedError, match="ac-corrosion"):
        seed(fetch=tampered)

    assert counts(db) == before


def test_a_cached_file_with_a_wrong_hash_is_downloaded_again(seed, db, tree):
    cached = tree["cache_dir"] / "aviation" / "faa-handbook.pdf"
    cached.parent.mkdir(parents=True)
    cached.write_bytes(b"%PDF-1.4 stale partial download")

    _, fetch, _ = seed()

    assert "https://faa.example.test/faa-handbook.pdf" in fetch.urls
    assert cached.read_bytes() == tree["served"]["https://faa.example.test/faa-handbook.pdf"]


def test_a_golden_quote_missing_from_the_pdfs_aborts_before_the_database(seed, db, tree):
    golden = tree["golden_dir"] / "aviation.jsonl"
    golden.write_text(golden.read_text("utf-8").replace("describing the work", "omitting the work"))
    before = counts(db)

    with pytest.raises(SeedError, match="golden"):
        seed()

    assert counts(db) == before


def test_a_failed_seed_document_stops_a_rerun(seed, db):
    seed()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = 'failed', failure_reason = 'embedding_failed' "
            "WHERE title = 'Corrosion Circular'"
        )
    before = counts(db)

    with pytest.raises(SeedError, match="Corrosion Circular") as refused:
        seed()

    assert "--retry-failed" in str(refused.value)
    assert counts(db) == before


def chunk_count(db, title):
    return rows(
        db,
        "SELECT count(*) FROM chunk c JOIN document d ON d.id = c.document_id WHERE d.title = %s",
        title,
    )[0][0]


@pytest.mark.parametrize("left_as", ["failed", "processing"])
def test_only_the_retry_flag_processes_a_stopped_document_again(seed, db, left_as):
    _, _, embed = seed()
    expected = chunk_count(db, "Corrosion Circular")
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "UPDATE document SET status = %s WHERE title = 'Corrosion Circular'", (left_as,)
        )
        connection.execute(
            "DELETE FROM chunk WHERE document_id = "
            "(SELECT id FROM document WHERE title = 'Corrosion Circular')"
        )

    with pytest.raises(SeedError, match="--retry-failed"):
        seed()
    before = embed.texts
    report, _, _ = seed(retry_failed=True)

    status = rows(db, "SELECT status FROM document WHERE title = 'Corrosion Circular'")
    assert status == [("ready",)]
    assert chunk_count(db, "Corrosion Circular") == expected
    # Only the stopped document is embedded again; the six ready ones are skipped.
    assert embed.texts - before == expected
    assert report.ready == 7


# --- D-027 point 6: estimate before any paid call ---------------------------------------------


def test_the_estimate_writes_nothing_and_calls_no_provider(db, tree):
    before = counts(db)
    fetch = Fetch(tree["served"])

    estimate = estimate_seed(
        seed_dir=tree["seed_dir"],
        golden_dir=tree["golden_dir"],
        cache_dir=tree["cache_dir"],
        fetch=fetch,
        chunk_chars=1000,
        chunk_overlap=150,
        price_in=0.15,
    )

    assert counts(db) == before
    assert estimate.documents == 7
    assert estimate.pages == 33 + 3
    assert estimate.chunks > 0
    assert estimate.tokens == estimate.characters // 4
    assert estimate.cost_usd == pytest.approx(estimate.tokens * 0.15 / 1_000_000)
    assert len(estimate.by_document) == 7
    assert "faa-handbook" in estimate.by_document
    assert sum(estimate.by_document.values()) == pytest.approx(estimate.cost_usd)


# --- D-027 point 8: one definition of the indexing settings ------------------------------------


def test_the_seed_reads_the_api_setting_definitions(monkeypatch):
    from pydantic import ValidationError

    from app.config import IndexingSettings, Settings

    assert issubclass(Settings, IndexingSettings)
    for name in ("chunk_chars", "chunk_overlap", "data_dir"):
        assert name in IndexingSettings.model_fields
    for name in ("database_url", "session_secret", "turnstile_secret"):
        assert name not in IndexingSettings.model_fields
    monkeypatch.setenv("CHUNK_CHARS", "200")
    monkeypatch.setenv("CHUNK_OVERLAP", "200")
    with pytest.raises(ValidationError):
        IndexingSettings()


# --- T-027a: an embedding failure shows its reason ---------------------------------------------


def test_an_embedding_failure_shows_its_reason(db, tree, caplog):
    from app.providers import ProviderError

    def overloaded(texts):
        raise ProviderError("paid embedding request failed: HTTP 503 (The model is overloaded.)")

    try:
        with caplog.at_level(logging.WARNING), pytest.raises(SeedError):
            run_seed(
                seed_dir=tree["seed_dir"],
                golden_dir=tree["golden_dir"],
                cache_dir=tree["cache_dir"],
                data_dir=tree["data_dir"],
                maintenance_url=db.maintenance,
                app_url=db.app,
                embed=overloaded,
                embedding_model=MODEL,
                chunk_chars=1000,
                chunk_overlap=150,
                fetch=Fetch(tree["served"]),
            )
        statuses = rows(
            db,
            "SELECT d.status, count(*) FROM document d JOIN tenant t ON t.id = d.tenant_id "
            "WHERE t.slug IN ('clinic', 'aviation') GROUP BY d.status ORDER BY d.status",
        )
    finally:
        with psycopg.connect(db.admin) as connection:
            connection.execute("DELETE FROM tenant WHERE slug IN ('clinic', 'aviation')")

    logged = [record.getMessage() for record in caplog.records]
    assert any("HTTP 503" in line and "overloaded" in line for line in logged)
    # The seed stops at the first document that fails; the others stay pending (owner).
    assert statuses == [("failed", 1), ("pending", 6)]
