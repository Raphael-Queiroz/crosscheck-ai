"""Unit tests for app.seed parsers, clinic PDF builder, fetcher, estimate, and CLI (T-027)."""

import hashlib
import io
import json
import shutil
from datetime import date
from pathlib import Path
from urllib.error import HTTPError, URLError

import pytest
from pydantic import ValidationError

from app import seed as seed_mod
from app.config import IndexingSettings, Settings
from app.pdf import extract_pages
from app.providers import USER_AGENT
from app.seed import (
    MAX_LINES_PER_PAGE,
    SeedError,
    build_clinic_pdfs,
    estimate_seed,
    fetch_file,
    main,
)
from tests.pdf_fixtures import write_image_pdf, write_pdf

REPO = Path(__file__).parents[3]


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
        "root": tmp_path,
        "seed_dir": seed_dir,
        "golden_dir": golden_dir,
        "cache_dir": tmp_path / "cache",
        "served": served,
    }


def _fake_fetch(served: dict[str, bytes]):
    calls: list[str] = []

    def fetch(url: str, destination: Path) -> None:
        calls.append(url)
        Path(destination).write_bytes(served[url])

    return fetch, calls


# --- Clinic PDF builder ----------------------------------------------------------------------


def test_clinic_builder_exact_line_limit_boundary(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: limite, title: Limite, source_type: pdf, revision: '1', "
        "effective_date: 2026-11-01, language: pt, pages: 1}\n",
        "utf-8",
    )
    (clinic / "limite.md").write_text(
        "\n".join(f"Linha {i}" for i in range(1, MAX_LINES_PER_PAGE + 1)) + "\n",
        "utf-8",
    )

    built = build_clinic_pdfs(clinic, tmp_path / "ok")
    assert len(built) == 1
    assert len(extract_pages(built[0])) == 1

    (clinic / "limite.md").write_text(
        "\n".join(f"Linha {i}" for i in range(1, MAX_LINES_PER_PAGE + 2)) + "\n",
        "utf-8",
    )
    with pytest.raises(SeedError, match=r"limite\.md page 1"):
        build_clinic_pdfs(clinic, tmp_path / "overflow")


def test_clinic_builder_rejects_wrong_page_count_and_writes_nothing(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: primeiro, title: Primeiro, source_type: pdf, revision: '1', "
        "effective_date: '2026-11-01', language: pt, pages: 1}\n"
        "  - {slug: segundo, title: Segundo, source_type: pdf, revision: '1', "
        "effective_date: '2026-11-01', language: pt, pages: 3}\n",
        "utf-8",
    )
    (clinic / "primeiro.md").write_text("# Primeiro\n\nTexto.\n", "utf-8")
    (clinic / "segundo.md").write_text("# Pagina 1\n<!-- page -->\n# Pagina 2\n", "utf-8")
    out = tmp_path / "out"

    with pytest.raises(SeedError, match=r"segundo\.md.*expected 3.*found 2"):
        build_clinic_pdfs(clinic, out)

    assert not (out / "primeiro.pdf").exists()


def test_clinic_builder_replaces_bullets_strips_headings_and_escapes_pdf_chars(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: sinais, title: Sinais, source_type: pdf, revision: '1', "
        "effective_date: '2026-11-01', language: pt, pages: 1}\n",
        "utf-8",
    )
    (clinic / "sinais.md").write_text(
        "# Título (com parênteses) \\ barra\n\n"
        "## Subtítulo — revisão\n\n"
        "- primeiro item com ação\n"
        "- segundo item\n",
        "utf-8",
    )

    built = build_clinic_pdfs(clinic, tmp_path / "out")
    text = extract_pages(built[0])[0]

    assert "Título (com parênteses) \\ barra" in text
    assert "Subtítulo — revisão" in text
    assert "\u2022 primeiro item com ação" in text
    assert "\u2022 segundo item" in text
    assert "#" not in text


def test_clinic_builder_rejects_non_winansi_character(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: emoji, title: Emoji, source_type: pdf, revision: '1', "
        "effective_date: '2026-11-01', language: pt, pages: 1}\n",
        "utf-8",
    )
    (clinic / "emoji.md").write_text("Texto com símbolo fora do WinAnsi: \U0001f680\n", "utf-8")

    with pytest.raises(SeedError, match=r"emoji\.md page 1.*WinAnsi"):
        build_clinic_pdfs(clinic, tmp_path / "out")


def test_clinic_builder_rejects_missing_markdown_and_bad_yaml(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    with pytest.raises(SeedError, match="YAML file not found"):
        build_clinic_pdfs(clinic, tmp_path / "out")

    (clinic / "documents.yaml").write_text(
        "documents:\n  - {slug: ../escape, title: Bad, source_type: pdf, language: pt, pages: 1}\n",
        "utf-8",
    )
    with pytest.raises(SeedError, match="slug"):
        build_clinic_pdfs(clinic, tmp_path / "out")

    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: ausente, title: Ausente, source_type: pdf, language: pt, pages: 1}\n",
        "utf-8",
    )
    with pytest.raises(SeedError, match=r"ausente\.md"):
        build_clinic_pdfs(clinic, tmp_path / "out")


# --- YAML validation and pre-DB checks -------------------------------------------------------


@pytest.mark.parametrize(
    "bad_tenants, match",
    [
        ("tenants: []\n", "non-empty list"),
        (
            "tenants:\n"
            "  - {slug: a, name: A, kind: sandbox, default_locale: en, public_key: pk_a, "
            "allowed_origins: ['*'], documents: clinic, modules: {}}\n",
            "showcase",
        ),
        (
            "tenants:\n"
            "  - {slug: a, name: A, kind: showcase, default_locale: en, public_key: pk_a, "
            "allowed_origins: ['*'], documents: other, modules: {}}\n",
            "documents",
        ),
        (
            "tenants:\n"
            "  - {slug: a, name: A, kind: showcase, default_locale: en, public_key: pk_same, "
            "allowed_origins: ['*'], documents: clinic, modules: {}}\n"
            "  - {slug: b, name: B, kind: showcase, default_locale: en, public_key: pk_same, "
            "allowed_origins: ['*'], documents: manifest, modules: {}}\n",
            "duplicate public_key",
        ),
    ],
)
def test_invalid_tenants_yaml_raises_seed_error(tmp_path, bad_tenants, match):
    tree = _make_seed_tree(tmp_path)
    (tree["seed_dir"] / "tenants.yaml").write_text(bad_tenants, "utf-8")
    fetch, _ = _fake_fetch(tree["served"])

    with pytest.raises(SeedError, match=match):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=0.15,
        )


def test_manifest_wrong_byte_count_or_page_count_or_bad_sha_raises_seed_error(tmp_path):
    tree = _make_seed_tree(tmp_path)
    manifest = tree["seed_dir"] / "manifest.yaml"
    original = manifest.read_text("utf-8")
    fetch, _ = _fake_fetch(tree["served"])

    # Wrong byte count (even though sha256 matches the actual bytes).
    manifest.write_text(
        original.replace("pages: 1\n    bytes: ", "pages: 1\n    bytes: 999999 # "), "utf-8"
    )
    with pytest.raises(SeedError, match="ac-corrosion"):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=0.15,
        )
    # Bad download is cleaned up from cache.
    assert not (tree["cache_dir"] / "aviation" / "ac-corrosion.pdf").exists()

    # Wrong page count in manifest.
    manifest.write_text(original.replace("pages: 1", "pages: 9"), "utf-8")
    with pytest.raises(SeedError, match="ac-corrosion.*expected 9 pages"):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=0.15,
        )

    # Non-hex sha256.
    manifest.write_text(original.replace("sha256: ", "sha256: not-a-hash # "), "utf-8")
    with pytest.raises(SeedError, match="64 hex"):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=0.15,
        )


def test_manifest_pdf_without_extractable_text_raises_seed_error_in_estimate(tmp_path):
    tree = _make_seed_tree(tmp_path)
    scanned = write_image_pdf(tmp_path / "scanned.pdf", 1).read_bytes()
    url = "https://faa.example.test/ac-corrosion.pdf"
    tree["served"][url] = scanned
    manifest = tree["seed_dir"] / "manifest.yaml"
    lines = manifest.read_text("utf-8").splitlines()
    rebuilt: list[str] = []
    in_ac = False
    for line in lines:
        if "slug: ac-corrosion" in line:
            in_ac = True
        if in_ac and line.strip().startswith("bytes:"):
            rebuilt.append(f"    bytes: {len(scanned)}")
        elif in_ac and line.strip().startswith("sha256:"):
            rebuilt.append(f"    sha256: {hashlib.sha256(scanned).hexdigest()}")
        else:
            rebuilt.append(line)
    manifest.write_text("\n".join(rebuilt) + "\n", "utf-8")
    fetch, _ = _fake_fetch(tree["served"])

    with pytest.raises(SeedError, match="ac-corrosion.*no extractable text"):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=0.15,
        )


def test_unquoted_yaml_date_parses_to_date_object(tmp_path):
    clinic = tmp_path / "clinic"
    clinic.mkdir()
    (clinic / "documents.yaml").write_text(
        "documents:\n"
        "  - {slug: data-iso, title: Data, source_type: pdf, revision: '1', "
        "effective_date: 2026-11-01, language: pt, pages: 1}\n",
        "utf-8",
    )
    specs = seed_mod._load_clinic_documents(clinic / "documents.yaml")
    assert specs[0].meta.effective_date == date(2026, 11, 1)


# --- fetch_file ------------------------------------------------------------------------------


def test_fetch_file_sends_user_agent_and_writes_atomically(tmp_path, monkeypatch):
    seen: dict[str, object] = {}

    class _FakeResponse(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

        def geturl(self) -> str:
            return "https://faa.example.test/doc.pdf"

    def fake_urlopen(request):
        seen["url"] = request.full_url
        seen["ua"] = request.get_header("User-agent")
        return _FakeResponse(b"%PDF-1.4 payload")

    monkeypatch.setattr(seed_mod, "urlopen", fake_urlopen)
    dest = tmp_path / "cache" / "aviation" / "doc.pdf"

    fetch_file("https://faa.example.test/doc.pdf", dest)

    assert seen == {"url": "https://faa.example.test/doc.pdf", "ua": USER_AGENT}
    assert dest.read_bytes() == b"%PDF-1.4 payload"
    assert list(dest.parent.iterdir()) == [dest]


def test_fetch_file_rejects_bad_scheme_and_cleans_up_on_error(tmp_path, monkeypatch):
    dest = tmp_path / "doc.pdf"
    dest.write_bytes(b"original")

    with pytest.raises(SeedError, match="Unsupported download URL scheme"):
        fetch_file("file:///etc/passwd", dest)
    assert dest.read_bytes() == b"original"

    def raise_http(request):
        raise HTTPError(request.full_url, 503, "Unavailable", hdrs={}, fp=io.BytesIO(b""))

    monkeypatch.setattr(seed_mod, "urlopen", raise_http)
    with pytest.raises(SeedError, match="HTTP 503") as caught:
        fetch_file("https://user:topsecret@faa.example.test/doc.pdf?token=leak", dest)
    assert "topsecret" not in str(caught.value)
    assert "leak" not in str(caught.value)
    assert dest.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [dest]

    class _BrokenStream:
        def __enter__(self):
            return self

        def __exit__(self, *args):
            return None

        def geturl(self) -> str:
            return "https://faa.example.test/doc.pdf"

        def read(self, size: int = -1) -> bytes:
            raise URLError("connection reset")

    monkeypatch.setattr(seed_mod, "urlopen", lambda _req: _BrokenStream())
    with pytest.raises(SeedError, match="URLError"):
        fetch_file("https://faa.example.test/doc.pdf", dest)
    assert dest.read_bytes() == b"original"
    assert list(tmp_path.iterdir()) == [dest]

    class _FtpRedirect(io.BytesIO):
        def __enter__(self):
            return self

        def __exit__(self, *args):
            self.close()

        def geturl(self) -> str:
            return "ftp://faa.example.test/doc.pdf"

    monkeypatch.setattr(seed_mod, "urlopen", lambda _req: _FtpRedirect(b"data"))
    with pytest.raises(SeedError, match="Unsupported redirect URL scheme"):
        fetch_file("https://faa.example.test/doc.pdf", dest)
    assert dest.read_bytes() == b"original"


# --- IndexingSettings and Estimate edge cases ------------------------------------------------


def test_indexing_settings_defaults_and_validation(monkeypatch):
    for key in ("CHUNK_CHARS", "CHUNK_OVERLAP", "DATA_DIR", "DATABASE_URL", "SESSION_SECRET"):
        monkeypatch.delenv(key, raising=False)

    idx = IndexingSettings()
    assert (idx.chunk_chars, idx.chunk_overlap, idx.data_dir) == (1000, 150, Path("/data"))
    assert issubclass(Settings, IndexingSettings)

    for bad in (
        {"chunk_chars": 0},
        {"chunk_chars": -10, "chunk_overlap": 0},
        {"chunk_overlap": -1},
        {"chunk_chars": 100, "chunk_overlap": 100},
        {"data_dir": ""},
        {"data_dir": "   "},
        {"data_dir": "."},
    ):
        with pytest.raises(ValidationError):
            IndexingSettings(**bad)


@pytest.mark.parametrize("bad_price", [-0.01, float("nan"), float("inf"), True])
def test_estimate_seed_rejects_invalid_price(tmp_path, bad_price):
    tree = _make_seed_tree(tmp_path)
    fetch, _ = _fake_fetch(tree["served"])
    with pytest.raises(SeedError, match="price_in"):
        estimate_seed(
            seed_dir=tree["seed_dir"],
            golden_dir=tree["golden_dir"],
            cache_dir=tree["cache_dir"],
            fetch=fetch,
            chunk_chars=1000,
            chunk_overlap=150,
            price_in=bad_price,
        )


def test_estimate_seed_costs_sum_to_total_and_reuses_valid_cache(tmp_path):
    tree = _make_seed_tree(tmp_path)
    fetch, calls = _fake_fetch(tree["served"])

    est = estimate_seed(
        seed_dir=tree["seed_dir"],
        golden_dir=tree["golden_dir"],
        cache_dir=tree["cache_dir"],
        fetch=fetch,
        chunk_chars=1000,
        chunk_overlap=150,
        price_in=0.15,
    )
    assert est.documents == 7
    assert est.pages == 36
    assert est.tokens == est.characters // 4
    assert est.cost_usd == pytest.approx(est.tokens * 0.15 / 1_000_000)
    assert sum(est.by_document.values()) == pytest.approx(est.cost_usd)
    assert len(calls) == 2

    # Second call with empty server reuses the cache and supports zero price.
    zero_fetch, zero_calls = _fake_fetch({})
    zero_est = estimate_seed(
        seed_dir=tree["seed_dir"],
        golden_dir=tree["golden_dir"],
        cache_dir=tree["cache_dir"],
        fetch=zero_fetch,
        chunk_chars=1000,
        chunk_overlap=150,
        price_in=0.0,
    )
    assert zero_calls == []
    assert zero_est.cost_usd == 0.0
    assert sum(zero_est.by_document.values()) == 0.0
    assert len(zero_est.details) == 7


# --- CLI (`python -m app.seed`) non-DB paths -------------------------------------------------


def test_cli_estimate_needs_no_db_or_provider_keys_and_prints_table(tmp_path, monkeypatch, capsys):
    tree = _make_seed_tree(tmp_path)
    (tmp_path / "eval").mkdir()
    shutil.move(str(tree["golden_dir"]), str(tmp_path / "eval" / "golden"))
    fetch, _ = _fake_fetch(tree["served"])

    monkeypatch.setattr(seed_mod, "REPO_ROOT", tmp_path)
    monkeypatch.setattr(seed_mod, "fetch_file", fetch)
    for key in (
        "DATABASE_URL",
        "DATABASE_URL_MAINTENANCE",
        "SESSION_SECRET",
        "TURNSTILE_SECRET",
        "VISITOR_TOKEN_TTL_HOURS",
        "LLM_SLOTS",
        "EMBED_API_KEY",
        "EMBED_PAID_API_KEY",
        "CHUNK_CHARS",
        "CHUNK_OVERLAP",
        "DATA_DIR",
    ):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("EMBED_PAID_PRICE_IN", "0.15")

    code = main(["--estimate", "--cache-dir", str(tree["cache_dir"])])
    out = capsys.readouterr()

    assert code == 0, out.err
    assert "faa-handbook" in out.out
    assert "guia-do-paciente" in out.out
    assert "TOTAL (7 documents)" in out.out


@pytest.mark.parametrize("raw_price", [None, "", "   ", "abc", "-0.1", "nan", "inf"])
def test_cli_estimate_rejects_missing_or_bad_price(tmp_path, monkeypatch, capsys, raw_price):
    if raw_price is None:
        monkeypatch.delenv("EMBED_PAID_PRICE_IN", raising=False)
    else:
        monkeypatch.setenv("EMBED_PAID_PRICE_IN", raw_price)
    monkeypatch.delenv("DATA_DIR", raising=False)

    code = main(["--estimate", "--cache-dir", str(tmp_path / "cache")])
    err = capsys.readouterr().err

    assert code == 1
    assert "EMBED_PAID_PRICE_IN" in err


def test_cli_rejects_estimate_with_retry_failed():
    with pytest.raises(SystemExit) as caught:
        main(["--estimate", "--retry-failed"])
    assert caught.value.code == 2


def test_cli_full_run_requires_database_urls_and_redacts_secrets_on_error(
    tmp_path, monkeypatch, capsys
):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("DATABASE_URL_MAINTENANCE", raising=False)
    monkeypatch.delenv("DATA_DIR", raising=False)

    assert main(["--data-dir", str(tmp_path / "data")]) == 1
    err = capsys.readouterr().err
    assert "DATABASE_URL" in err and "DATABASE_URL_MAINTENANCE" in err

    # Redact DB URLs, libpq passwords, and API keys if an unexpected error echoes them.
    app_url = "postgresql://app:app_super_secret@localhost:5432/db"
    maint_url = "host=localhost port=5432 user=maintenance password=maint_kv_secret dbname=db"
    monkeypatch.setenv("DATABASE_URL", app_url)
    monkeypatch.setenv("DATABASE_URL_MAINTENANCE", maint_url)
    monkeypatch.delenv("LLM_PIN_SLOT", raising=False)
    monkeypatch.setenv("EMBED_PAID_API_KEY", "paid_api_secret_xyz")
    monkeypatch.setenv(
        "LLM_SLOTS",
        json.dumps(
            [
                {
                    "name": "free-a",
                    "base_url": "https://example.test",
                    "model": "m",
                    "api_key_env": "SLOT_A_KEY",
                    "paid": False,
                    "price_in": 0,
                    "price_out": 0,
                }
            ]
        ),
    )
    monkeypatch.setenv("SLOT_A_KEY", "slot_a_secret_xyz")
    monkeypatch.setenv("LLM_SLOT_COOLDOWN_SECONDS", "60")
    monkeypatch.setenv("LLM_REQUEST_TIMEOUT_SECONDS", "10")
    monkeypatch.setenv("EMBED_BASE_URL", "https://embed.example.test")
    monkeypatch.setenv("EMBED_MODEL", "embed-test")
    monkeypatch.setenv("EMBED_PAID_PRICE_IN", "0.15")

    def boom(**_kwargs):
        raise RuntimeError(
            f"failed with {app_url} / maint_kv_secret / paid_api_secret_xyz / slot_a_secret_xyz"
        )

    monkeypatch.setattr(seed_mod, "run_seed", boom)

    assert main(["--data-dir", str(tmp_path / "data")]) == 1
    err = capsys.readouterr().err
    for secret in (
        app_url,
        maint_url,
        "app_super_secret",
        "maint_kv_secret",
        "paid_api_secret_xyz",
        "slot_a_secret_xyz",
    ):
        assert secret not in err
