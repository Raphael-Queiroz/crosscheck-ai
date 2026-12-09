"""Showcase tenant seeding, clinic PDF generation, and indexing cost estimate (R-ING-06, D-027)."""

import argparse
import hashlib
import http.client
import math
import os
import shutil
import sys
import tempfile
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import unquote, urlsplit, urlunsplit
from urllib.request import Request, urlopen

import psycopg
import yaml
from psycopg.conninfo import conninfo_to_dict
from psycopg.types.json import Jsonb
from pydantic import ValidationError
from pypdf import PdfReader
from pypdf._codecs.core_font_metrics import CORE_FONT_METRICS
from pypdf.errors import PyPdfError

from app.chunking import chunk_pages
from app.config import IndexingSettings
from app.golden_check import check_golden_file
from app.ingest import DocumentMeta, Embedder, Ingestor, add_document
from app.logs import configure_logging
from app.pdf import extract_pages
from app.providers import (
    CHARS_PER_TOKEN,
    MICRO_USD,
    USER_AGENT,
    PgUsageStore,
    ProviderLayer,
    ProviderSettings,
)
from app.tenancy import set_tenant

# Clinic PDF layout constants fixed by D-027 point 3.
PAGE_WIDTH = 612  # US Letter, points
PAGE_HEIGHT = 792  # US Letter, points
MARGIN = 54  # points on all sides
FONT_SIZE = 10.5  # Helvetica, points
LEADING = 13  # points
TEXT_WIDTH = PAGE_WIDTH - 2 * MARGIN
MAX_LINES_PER_PAGE = int((PAGE_HEIGHT - 2 * MARGIN) // LEADING)
FIRST_BASELINE = PAGE_HEIGHT - MARGIN - FONT_SIZE
PAGE_BREAK = "<!-- page -->"
BULLET = "\u2022 "

# Standard Adobe Type 1 Helvetica metrics (1/1000 em), shipped with pypdf.
HELVETICA_WIDTHS = CORE_FONT_METRICS["Helvetica"].character_widths
DEFAULT_CHAR_WIDTH = HELVETICA_WIDTHS["default"]

REPO_ROOT = Path(__file__).resolve().parents[3]
HEX_DIGITS = frozenset("0123456789abcdef")

Fetcher = Callable[[str, Path], None]


class SeedError(Exception):
    """Raised when seed inputs, downloads, golden checks, or document ingestion fail."""


@dataclass(frozen=True)
class DocumentEstimate:
    """Estimated indexing work and cost for one seed document."""

    tenant: str
    slug: str
    pages: int
    characters: int
    chunks: int
    tokens: int
    cost_usd: float


@dataclass(frozen=True)
class Estimate:
    """Estimated indexing work and cost across all showcase documents (D-027 point 6)."""

    documents: int
    pages: int
    characters: int
    chunks: int
    tokens: int
    cost_usd: float
    by_document: dict[str, float]
    details: tuple[DocumentEstimate, ...] = ()


@dataclass(frozen=True)
class SeedReport:
    """Outcome summary of one `run_seed` invocation."""

    added: int
    skipped: int
    ready: int
    retried: int = 0


@dataclass(frozen=True)
class _TenantSpec:
    slug: str
    name: str
    kind: str
    default_locale: str
    public_key: str
    allowed_origins: list[str]
    documents: str
    modules: dict


@dataclass(frozen=True)
class _ClinicDocSpec:
    slug: str
    meta: DocumentMeta
    pages: int


@dataclass(frozen=True)
class _ManifestDocSpec:
    slug: str
    meta: DocumentMeta
    url: str
    pages: int
    size_bytes: int
    sha256: str


@dataclass(frozen=True)
class _PreparedDocument:
    slug: str
    pdf_path: Path
    sha256: str
    meta: DocumentMeta


@dataclass(frozen=True)
class _PreparedTenant:
    spec: _TenantSpec
    documents: list[_PreparedDocument]


# --- Validation and YAML loading ------------------------------------------------------------


def _is_valid_slug(value: object) -> bool:
    return (
        isinstance(value, str)
        and bool(value.strip())
        and value == value.strip()
        and "/" not in value
        and "\\" not in value
        and ":" not in value
        and "\x00" not in value
        and value not in {".", ".."}
    )


def _require_slug(value: object, label: str) -> str:
    if not _is_valid_slug(value):
        raise SeedError(f"{label}: 'slug' must be a valid non-empty string")
    return value  # type: ignore[return-value]


def _require_non_empty_str(value: object, field: str, label: str) -> str:
    if not isinstance(value, str) or not value.strip():
        raise SeedError(f"{label}: '{field}' must be a non-empty string")
    return value


def _optional_str(value: object, field: str, label: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str) or not value.strip():
        raise SeedError(f"{label}: '{field}' must be a non-empty string when set")
    return value


def _require_positive_int(value: object, field: str, label: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise SeedError(f"{label}: '{field}' must be a positive integer")
    return value


def _parse_effective_date(value: object, label: str) -> date | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        raise SeedError(f"{label}: 'effective_date' must be a YYYY-MM-DD date")
    if isinstance(value, date):
        return value
    if isinstance(value, str) and value.strip():
        try:
            return date.fromisoformat(value.strip())
        except ValueError as exc:
            raise SeedError(f"{label}: invalid 'effective_date' {value!r}") from exc
    raise SeedError(f"{label}: 'effective_date' must be a YYYY-MM-DD date")


def _load_yaml_mapping(path: Path) -> dict:
    if not path.is_file():
        raise SeedError(f"YAML file not found: {path}")
    try:
        data = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, yaml.YAMLError) as exc:
        raise SeedError(f"Could not read {path.name}: {exc}") from exc
    if not isinstance(data, dict):
        raise SeedError(f"{path.name}: top-level value must be a mapping")
    return data


def _load_tenants(path: Path) -> list[_TenantSpec]:
    data = _load_yaml_mapping(path)
    entries = data.get("tenants")
    if not isinstance(entries, list) or not entries:
        raise SeedError(f"{path.name}: 'tenants' must be a non-empty list")

    tenants: list[_TenantSpec] = []
    seen_slugs: set[str] = set()
    seen_keys: set[str] = set()
    for idx, entry in enumerate(entries, start=1):
        label = f"{path.name} tenant #{idx}"
        if not isinstance(entry, dict):
            raise SeedError(f"{label}: must be a mapping")
        slug = _require_slug(entry.get("slug"), label)
        if slug in seen_slugs:
            raise SeedError(f"{path.name}: duplicate tenant slug '{slug}'")
        seen_slugs.add(slug)

        name = _require_non_empty_str(entry.get("name"), "name", label)
        kind = _require_non_empty_str(entry.get("kind"), "kind", label)
        if kind != "showcase":
            raise SeedError(f"{label} ({slug}): 'kind' must be 'showcase'")
        default_locale = _require_non_empty_str(
            entry.get("default_locale"), "default_locale", label
        )
        public_key = _require_non_empty_str(entry.get("public_key"), "public_key", label)
        if public_key in seen_keys:
            raise SeedError(f"{path.name}: duplicate public_key '{public_key}'")
        seen_keys.add(public_key)

        allowed_origins = entry.get("allowed_origins")
        if (
            not isinstance(allowed_origins, list)
            or not allowed_origins
            or not all(isinstance(origin, str) and origin.strip() for origin in allowed_origins)
        ):
            raise SeedError(
                f"{label} ({slug}): 'allowed_origins' must be a non-empty list of strings"
            )

        documents = entry.get("documents")
        if documents not in {"clinic", "manifest"}:
            raise SeedError(f"{label} ({slug}): 'documents' must be 'clinic' or 'manifest'")

        modules = entry.get("modules")
        if not isinstance(modules, dict):
            raise SeedError(f"{label} ({slug}): 'modules' must be a mapping")

        tenants.append(
            _TenantSpec(
                slug=slug,
                name=name,
                kind=kind,
                default_locale=default_locale,
                public_key=public_key,
                allowed_origins=list(allowed_origins),
                documents=documents,
                modules=modules,
            )
        )
    return tenants


def _load_clinic_documents(path: Path) -> list[_ClinicDocSpec]:
    data = _load_yaml_mapping(path)
    entries = data.get("documents")
    if not isinstance(entries, list) or not entries:
        raise SeedError(f"{path.name}: 'documents' must be a non-empty list")

    docs: list[_ClinicDocSpec] = []
    seen: set[str] = set()
    for idx, entry in enumerate(entries, start=1):
        label = f"{path.name} document #{idx}"
        if not isinstance(entry, dict):
            raise SeedError(f"{label}: must be a mapping")
        slug = _require_slug(entry.get("slug"), label)
        if slug in seen:
            raise SeedError(f"{path.name}: duplicate document slug '{slug}'")
        seen.add(slug)

        title = _require_non_empty_str(entry.get("title"), "title", label)
        if entry.get("source_type") != "pdf":
            raise SeedError(f"{label} ({slug}): 'source_type' must be 'pdf'")
        revision = _optional_str(entry.get("revision"), "revision", label)
        effective_date = _parse_effective_date(entry.get("effective_date"), f"{label} ({slug})")
        language = _require_non_empty_str(entry.get("language"), "language", label)
        pages = _require_positive_int(entry.get("pages"), "pages", f"{label} ({slug})")

        docs.append(
            _ClinicDocSpec(
                slug=slug,
                meta=DocumentMeta(
                    title=title,
                    source_url=None,
                    revision=revision,
                    effective_date=effective_date,
                    language=language,
                ),
                pages=pages,
            )
        )
    return docs


def _load_manifest_documents(path: Path) -> list[_ManifestDocSpec]:
    data = _load_yaml_mapping(path)
    entries = data.get("documents")
    if not isinstance(entries, list) or not entries:
        raise SeedError(f"{path.name}: 'documents' must be a non-empty list")

    docs: list[_ManifestDocSpec] = []
    seen: set[str] = set()
    for idx, entry in enumerate(entries, start=1):
        label = f"{path.name} document #{idx}"
        if not isinstance(entry, dict):
            raise SeedError(f"{label}: must be a mapping")
        slug = _require_slug(entry.get("slug"), label)
        if slug in seen:
            raise SeedError(f"{path.name}: duplicate document slug '{slug}'")
        seen.add(slug)

        title = _require_non_empty_str(entry.get("title"), "title", label)
        if entry.get("source_type") != "pdf":
            raise SeedError(f"{label} ({slug}): 'source_type' must be 'pdf'")
        url = _require_non_empty_str(entry.get("url"), "url", f"{label} ({slug})")
        scheme = urlsplit(url).scheme.lower()
        if scheme not in {"http", "https"}:
            raise SeedError(f"{label} ({slug}): 'url' must use http or https")
        revision = _optional_str(entry.get("revision"), "revision", label)
        effective_date = _parse_effective_date(entry.get("effective_date"), f"{label} ({slug})")
        language = _require_non_empty_str(entry.get("language"), "language", label)
        pages = _require_positive_int(entry.get("pages"), "pages", f"{label} ({slug})")
        size_bytes = _require_positive_int(entry.get("bytes"), "bytes", f"{label} ({slug})")

        raw_sha = _require_non_empty_str(entry.get("sha256"), "sha256", f"{label} ({slug})")
        sha256 = raw_sha.strip().lower()
        if len(sha256) != 64 or any(ch not in HEX_DIGITS for ch in sha256):
            raise SeedError(f"{label} ({slug}): 'sha256' must be 64 hex characters")

        docs.append(
            _ManifestDocSpec(
                slug=slug,
                meta=DocumentMeta(
                    title=title,
                    source_url=url,
                    revision=revision,
                    effective_date=effective_date,
                    language=language,
                ),
                url=url,
                pages=pages,
                size_bytes=size_bytes,
                sha256=sha256,
            )
        )
    return docs


# --- Clinic PDF builder (D-020, D-027 point 3) ----------------------------------------------


def _text_width_pt(text: str) -> float:
    return sum(HELVETICA_WIDTHS.get(ch, DEFAULT_CHAR_WIDTH) for ch in text) * FONT_SIZE / 1000.0


def _wrap_line(text: str) -> list[str]:
    words = text.split()
    if not words:
        return []
    lines: list[str] = []
    current = words[0]
    for word in words[1:]:
        candidate = f"{current} {word}"
        if _text_width_pt(candidate) <= TEXT_WIDTH:
            current = candidate
        else:
            lines.append(current)
            current = word
    lines.append(current)
    return lines


def _format_markdown_page(raw_lines: list[str]) -> list[str]:
    out: list[str] = []
    for raw_line in raw_lines:
        stripped = raw_line.strip()
        if not stripped:
            if out and out[-1] != "":
                out.append("")
            continue
        if stripped.startswith("#"):
            stripped = stripped.lstrip("#").lstrip()
            if not stripped:
                continue
        elif stripped.startswith("- "):
            stripped = BULLET + stripped[2:].lstrip()
        out.extend(_wrap_line(stripped))
    while out and out[-1] == "":
        out.pop()
    return out


def _pdf_literal(line: str, label: str) -> bytes:
    try:
        encoded = line.encode("cp1252")
    except UnicodeEncodeError as exc:
        raise SeedError(f"{label}: text cannot be encoded in WinAnsi ({exc})") from exc
    out = bytearray(b"(")
    for byte in encoded:
        if byte in b"()\\":
            out += b"\\" + bytes([byte])
        elif byte < 32 or byte > 126:
            out += b"\\%03o" % byte
        else:
            out.append(byte)
    out.append(ord(")"))
    return bytes(out)


def _render_pdf(pages: list[list[str]], slug: str) -> bytes:
    """Build deterministic PDF bytes with Helvetica WinAnsi and no dates or random IDs."""
    objects: list[bytes] = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"",  # page tree, filled in below
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>",
    ]
    kids: list[bytes] = []
    header = f"BT /F1 {FONT_SIZE:g} Tf {MARGIN} {FIRST_BASELINE:g} Td {LEADING} TL".encode("ascii")

    for page_number, lines in enumerate(pages, start=1):
        label = f"{slug}.md page {page_number}"
        if lines:
            ops = [_pdf_literal(line, label) + b" Tj T*" if line else b"T*" for line in lines]
            stream = header + b" " + b" ".join(ops) + b" ET"
        else:
            stream = b"BT ET"
        objects.append(b"<< /Length %d >>\nstream\n%s\nendstream" % (len(stream), stream))
        content_id = len(objects)
        objects.append(
            b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 %d %d] "
            b"/Resources << /Font << /F1 3 0 R >> >> /Contents %d 0 R >>"
            % (PAGE_WIDTH, PAGE_HEIGHT, content_id)
        )
        kids.append(b"%d 0 R" % len(objects))

    objects[1] = b"<< /Type /Pages /Kids [%s] /Count %d >>" % (b" ".join(kids), len(kids))

    data = bytearray(b"%PDF-1.4\n")
    offsets: list[int] = []
    for number, body in enumerate(objects, start=1):
        offsets.append(len(data))
        data += b"%d 0 obj\n%s\nendobj\n" % (number, body)
    xref = len(data)
    data += b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1)
    data += b"".join(b"%010d 00000 n \n" % offset for offset in offsets)
    data += b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (
        len(objects) + 1,
        xref,
    )
    return bytes(data)


def _write_bytes_atomic(destination: Path, content: bytes) -> None:
    destination.parent.mkdir(parents=True, exist_ok=True)
    tmp_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="wb",
            dir=destination.parent,
            prefix=f".{destination.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            tmp_path = Path(handle.name)
            handle.write(content)
        os.replace(tmp_path, destination)
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def build_clinic_pdfs(clinic_dir: Path, out_dir: Path) -> list[Path]:
    """Build deterministic clinic PDFs in `documents.yaml` order (D-020, D-027 point 3)."""
    clinic_path = Path(clinic_dir)
    target_dir = Path(out_dir)
    specs = _load_clinic_documents(clinic_path / "documents.yaml")

    rendered: list[tuple[Path, bytes]] = []
    for spec in specs:
        source = clinic_path / f"{spec.slug}.md"
        if not source.is_file():
            raise SeedError(f"Clinic source file not found: {source.name}")
        try:
            text = source.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise SeedError(f"Could not read {source.name}: {exc}") from exc

        raw_pages: list[list[str]] = [[]]
        for raw_line in text.splitlines():
            if raw_line.strip() == PAGE_BREAK:
                raw_pages.append([])
            else:
                raw_pages[-1].append(raw_line)

        if len(raw_pages) != spec.pages:
            raise SeedError(f"{source.name}: expected {spec.pages} pages, found {len(raw_pages)}")

        formatted_pages: list[list[str]] = []
        for page_number, raw_page in enumerate(raw_pages, start=1):
            lines = _format_markdown_page(raw_page)
            if len(lines) > MAX_LINES_PER_PAGE:
                raise SeedError(
                    f"{source.name} page {page_number}: {len(lines)} lines do not fit "
                    f"one PDF page (max {MAX_LINES_PER_PAGE})"
                )
            formatted_pages.append(lines)

        pdf_bytes = _render_pdf(formatted_pages, spec.slug)
        rendered.append((target_dir / f"{spec.slug}.pdf", pdf_bytes))

    target_dir.mkdir(parents=True, exist_ok=True)
    written: list[Path] = []
    for dest, pdf_bytes in rendered:
        _write_bytes_atomic(dest, pdf_bytes)
        written.append(dest)
    return written


# --- Downloading, hashing and pre-DB verification (D-027 point 2) ---------------------------


def _strip_url_credentials(url: str) -> str:
    try:
        parsed = urlsplit(url)
    except ValueError:
        return "<invalid-url>"
    host = parsed.hostname or ""
    if ":" in host:
        host = f"[{host}]"
    netloc = f"{host}:{parsed.port}" if parsed.port is not None else host
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", ""))


def fetch_file(url: str, destination: Path) -> None:
    """Download one file via urllib with Crosscheck's User-Agent, writing atomically."""
    dest = Path(destination)
    scheme = urlsplit(url).scheme.lower()
    if scheme not in {"http", "https"}:
        raise SeedError(f"Unsupported download URL scheme for {dest.name}: {scheme!r}")

    dest.parent.mkdir(parents=True, exist_ok=True)
    request = Request(url, headers={"User-Agent": USER_AGENT})
    tmp_path: Path | None = None
    try:
        with urlopen(request) as response:
            final_scheme = urlsplit(response.geturl()).scheme.lower()
            if final_scheme not in {"http", "https"}:
                raise SeedError(
                    f"Unsupported redirect URL scheme for {dest.name}: {final_scheme!r}"
                )
            with tempfile.NamedTemporaryFile(
                mode="wb",
                dir=dest.parent,
                prefix=f".{dest.name}.",
                suffix=".part",
                delete=False,
            ) as handle:
                tmp_path = Path(handle.name)
                shutil.copyfileobj(response, handle)
        os.replace(tmp_path, dest)
    except HTTPError as exc:
        exc.close()
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise SeedError(
            f"Download failed for {dest.name} ({_strip_url_credentials(url)}): HTTP {exc.code}"
        ) from None
    except (URLError, http.client.HTTPException, OSError) as exc:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise SeedError(
            f"Download failed for {dest.name} ({_strip_url_credentials(url)}): {type(exc).__name__}"
        ) from None
    except BaseException:
        if tmp_path is not None:
            tmp_path.unlink(missing_ok=True)
        raise


def _sha256_file(path: Path) -> tuple[int, str]:
    digest = hashlib.sha256()
    size = 0
    with path.open("rb") as handle:
        while block := handle.read(shutil.COPY_BUFSIZE):
            size += len(block)
            digest.update(block)
    return size, digest.hexdigest()


def _check_pdf_page_count(path: Path, expected_pages: int, slug: str) -> None:
    try:
        with PdfReader(path) as reader:
            actual_pages = len(reader.pages)
    except (PyPdfError, OSError) as exc:
        raise SeedError(f"{slug}: could not read PDF ({type(exc).__name__}: {exc})") from exc
    if actual_pages != expected_pages:
        raise SeedError(f"{slug}: expected {expected_pages} pages in PDF, found {actual_pages}")


def _prepare_seed(
    seed_dir: Path,
    golden_dir: Path,
    cache_dir: Path,
    fetch: Fetcher,
) -> list[_PreparedTenant]:
    """Run all pre-database checks in D-027 point 2 order: download/hash, clinic build, golden."""
    tenants = _load_tenants(seed_dir / "tenants.yaml")

    # Validate YAML inputs and golden-file presence up front before any network download.
    clinic_specs_by_tenant: dict[str, list[_ClinicDocSpec]] = {}
    manifest_specs_by_tenant: dict[str, list[_ManifestDocSpec]] = {}
    seen_doc_slugs: set[str] = set()

    for tenant in tenants:
        golden_path = golden_dir / f"{tenant.slug}.jsonl"
        if not golden_path.is_file():
            raise SeedError(f"Golden file not found for tenant '{tenant.slug}': {golden_path}")

        if tenant.documents == "manifest":
            specs = _load_manifest_documents(seed_dir / "manifest.yaml")
            manifest_specs_by_tenant[tenant.slug] = specs
            doc_slugs = [spec.slug for spec in specs]
        else:
            specs = _load_clinic_documents(seed_dir / "clinic" / "documents.yaml")
            clinic_specs_by_tenant[tenant.slug] = specs
            doc_slugs = [spec.slug for spec in specs]

        for slug in doc_slugs:
            if slug in seen_doc_slugs:
                raise SeedError(f"Duplicate document slug across tenants: '{slug}'")
            seen_doc_slugs.add(slug)

    prepared_docs: dict[str, list[_PreparedDocument]] = {}

    # 1. Download manifest files (keeping valid cache hits) and verify every SHA-256 and size.
    for tenant in tenants:
        if tenant.documents != "manifest":
            continue
        pdf_dir = cache_dir / tenant.slug
        pdf_dir.mkdir(parents=True, exist_ok=True)
        docs: list[_PreparedDocument] = []
        for spec in manifest_specs_by_tenant[tenant.slug]:
            dest = pdf_dir / f"{spec.slug}.pdf"
            valid_cached = False
            if dest.is_file():
                cached_size, cached_sha = _sha256_file(dest)
                valid_cached = cached_size == spec.size_bytes and cached_sha == spec.sha256

            if not valid_cached:
                try:
                    fetch(spec.url, dest)
                except SeedError:
                    raise
                except Exception as exc:
                    raise SeedError(
                        f"{spec.slug}: download failed ({type(exc).__name__}: "
                        f"{_redact_text(str(exc), spec.url)})"
                    ) from exc

                if not dest.is_file():
                    raise SeedError(f"{spec.slug}: download did not create {dest.name}")
                actual_size, actual_sha = _sha256_file(dest)
                if actual_size != spec.size_bytes or actual_sha != spec.sha256:
                    dest.unlink(missing_ok=True)
                    raise SeedError(
                        f"{spec.slug}: hash or byte-count mismatch "
                        f"(expected {spec.size_bytes} bytes / {spec.sha256}, "
                        f"got {actual_size} bytes / {actual_sha})"
                    )

            _check_pdf_page_count(dest, spec.pages, spec.slug)
            docs.append(
                _PreparedDocument(
                    slug=spec.slug,
                    pdf_path=dest,
                    sha256=spec.sha256,
                    meta=spec.meta,
                )
            )
        prepared_docs[tenant.slug] = docs

    # 2. Build the clinic PDFs into `<cache_dir>/<tenant.slug>/<slug>.pdf`.
    for tenant in tenants:
        if tenant.documents != "clinic":
            continue
        pdf_dir = cache_dir / tenant.slug
        built_paths = build_clinic_pdfs(seed_dir / "clinic", pdf_dir)
        docs = []
        for spec, pdf_path in zip(clinic_specs_by_tenant[tenant.slug], built_paths, strict=True):
            _, sha256 = _sha256_file(pdf_path)
            docs.append(
                _PreparedDocument(
                    slug=spec.slug,
                    pdf_path=pdf_path,
                    sha256=sha256,
                    meta=spec.meta,
                )
            )
        prepared_docs[tenant.slug] = docs

    # 3. Run golden_check on every tenant's golden set against the prepared PDFs.
    for tenant in tenants:
        golden_path = golden_dir / f"{tenant.slug}.jsonl"
        try:
            _, _, problems = check_golden_file(golden_path, cache_dir / tenant.slug)
        except (OSError, UnicodeDecodeError) as exc:
            raise SeedError(f"golden check failed for {tenant.slug}: {exc}") from exc
        if problems:
            sample = "; ".join(problems[:5])
            raise SeedError(
                f"golden check failed for {tenant.slug} ({len(problems)} problems): {sample}"
            )

    return [
        _PreparedTenant(spec=tenant, documents=prepared_docs[tenant.slug]) for tenant in tenants
    ]


# --- Estimate (D-027 point 6) ---------------------------------------------------------------


def estimate_seed(
    *,
    seed_dir: Path,
    golden_dir: Path,
    cache_dir: Path,
    fetch: Fetcher = fetch_file,
    chunk_chars: int,
    chunk_overlap: int,
    price_in: float,
) -> Estimate:
    """Prepare PDFs, verify golden sets, and estimate paid indexing cost (no DB writes)."""
    if isinstance(price_in, bool) or not isinstance(price_in, int | float):
        raise SeedError("price_in must be a finite number >= 0")
    if not math.isfinite(price_in) or price_in < 0:
        raise SeedError("price_in must be a finite number >= 0")
    try:
        chunk_pages([], chunk_chars, chunk_overlap)
    except ValueError as exc:
        raise SeedError(str(exc)) from exc

    prepared = _prepare_seed(Path(seed_dir), Path(golden_dir), Path(cache_dir), fetch)

    raw_stats: list[tuple[str, str, int, int, int]] = []
    for tenant in prepared:
        for doc in tenant.documents:
            try:
                pages = extract_pages(doc.pdf_path)
            except (PyPdfError, OSError) as exc:
                raise SeedError(f"{doc.slug}: failed to extract PDF text ({exc})") from exc
            if not any(page.strip() for page in pages):
                raise SeedError(f"{doc.slug}: PDF has no extractable text")
            chunks = chunk_pages(pages, chunk_chars, chunk_overlap)
            doc_chars = sum(len(chunk.text) for chunk in chunks)
            raw_stats.append((tenant.spec.slug, doc.slug, len(pages), doc_chars, len(chunks)))

    total_pages = sum(item[2] for item in raw_stats)
    total_chars = sum(item[3] for item in raw_stats)
    total_chunks = sum(item[4] for item in raw_stats)
    total_tokens = total_chars // CHARS_PER_TOKEN
    total_cost = total_tokens * float(price_in) / MICRO_USD

    by_document: dict[str, float] = {}
    details: list[DocumentEstimate] = []
    for tenant_slug, doc_slug, doc_pages, doc_chars, doc_chunks in raw_stats:
        # Split total_cost by chunk characters so per-document costs sum to cost_usd.
        doc_cost = (total_cost * doc_chars / total_chars) if total_chars else 0.0
        by_document[doc_slug] = doc_cost
        details.append(
            DocumentEstimate(
                tenant=tenant_slug,
                slug=doc_slug,
                pages=doc_pages,
                characters=doc_chars,
                chunks=doc_chunks,
                tokens=doc_chars // CHARS_PER_TOKEN,
                cost_usd=doc_cost,
            )
        )

    return Estimate(
        documents=len(details),
        pages=total_pages,
        characters=total_chars,
        chunks=total_chunks,
        tokens=total_tokens,
        cost_usd=total_cost,
        by_document=by_document,
        details=tuple(details),
    )


# --- Database seeding (D-027 points 1, 4, 5) ------------------------------------------------


def run_seed(
    *,
    seed_dir: Path,
    golden_dir: Path,
    cache_dir: Path,
    data_dir: Path,
    maintenance_url: str,
    app_url: str,
    embed: Embedder,
    embedding_model: str,
    chunk_chars: int,
    chunk_overlap: int,
    fetch: Fetcher = fetch_file,
    retry_failed: bool = False,
) -> SeedReport:
    """Validate inputs, upsert showcase tenants, register missing PDFs, and ingest them."""
    ingestor = Ingestor(
        maintenance_url,
        app_url,
        data_dir=data_dir,
        embed=embed,
        embedding_model=embedding_model,
        chunk_chars=chunk_chars,
        chunk_overlap=chunk_overlap,
    )
    prepared = _prepare_seed(Path(seed_dir), Path(golden_dir), Path(cache_dir), fetch)

    # Inspect existing tenants and seed documents before writing anything to the database.
    slugs = [tenant.spec.slug for tenant in prepared]
    with psycopg.connect(maintenance_url) as connection:
        existing_tenants = {
            row[0]: row[1]
            for row in connection.execute(
                "SELECT slug, id FROM tenant WHERE slug = ANY(%s)", (slugs,)
            ).fetchall()
        }

    existing_rows_by_key: dict[tuple[str, str], list[tuple[uuid.UUID, str, str | None]]] = {}
    stopped: list[tuple[_PreparedDocument, uuid.UUID, str]] = []

    for tenant in prepared:
        tenant_id = existing_tenants.get(tenant.spec.slug)
        if tenant_id is None:
            continue
        shas = [doc.sha256 for doc in tenant.documents]
        with psycopg.connect(app_url) as connection:
            set_tenant(connection, tenant_id)
            rows = connection.execute(
                """
                SELECT id, sha256, status, failure_reason
                FROM document
                WHERE tenant_id = %s AND sha256 = ANY(%s)
                ORDER BY created_at, id
                """,
                (tenant_id, shas),
            ).fetchall()
        by_sha: dict[str, list[tuple[uuid.UUID, str, str | None]]] = {}
        for doc_id, sha, status, failure_reason in rows:
            by_sha.setdefault(sha, []).append((doc_id, status, failure_reason))
        for doc in tenant.documents:
            matched = by_sha.get(doc.sha256, [])
            existing_rows_by_key[(tenant.spec.slug, doc.slug)] = matched
            for doc_id, status, _ in matched:
                if status in {"failed", "processing"}:
                    stopped.append((doc, doc_id, status))

    if stopped and not retry_failed:
        summary = ", ".join(
            f"{doc.meta.title} ({doc.slug}, status={status})" for doc, _, status in stopped
        )
        raise SeedError(
            f"Seed documents are stopped and will not be retried automatically: {summary}. "
            "Rerun with --retry-failed to process them again."
        )

    # Upsert showcase tenants with the maintenance role (R-TEN-05, D-027 points 4 and 5).
    tenant_ids: dict[str, uuid.UUID] = {}
    with psycopg.connect(maintenance_url) as connection:
        for tenant in prepared:
            spec = tenant.spec
            row = connection.execute(
                """
                INSERT INTO tenant (
                    slug, name, kind, default_locale, modules,
                    public_key, allowed_origins, expires_at
                )
                VALUES (%s, %s, %s, %s, %s, %s, %s, NULL)
                ON CONFLICT (slug) DO UPDATE
                SET name = EXCLUDED.name,
                    kind = EXCLUDED.kind,
                    default_locale = EXCLUDED.default_locale,
                    modules = EXCLUDED.modules,
                    public_key = EXCLUDED.public_key,
                    allowed_origins = EXCLUDED.allowed_origins,
                    expires_at = NULL
                RETURNING id
                """,
                (
                    spec.slug,
                    spec.name,
                    spec.kind,
                    spec.default_locale,
                    Jsonb(spec.modules),
                    spec.public_key,
                    spec.allowed_origins,
                ),
            ).fetchone()
            assert row is not None
            tenant_ids[spec.slug] = row[0]

    # Reset only the stopped seed documents when --retry-failed is set; nothing else is retried.
    retried = 0
    if stopped:
        stopped_ids = [doc_id for _, doc_id, _ in stopped]
        with psycopg.connect(maintenance_url) as connection:
            connection.execute(
                """
                UPDATE document
                SET status = 'pending', failure_reason = NULL
                WHERE id = ANY(%s) AND status IN ('failed', 'processing')
                """,
                (stopped_ids,),
            )
        retried = len({doc.slug for doc, _, _ in stopped})

    # Register seed documents whose SHA-256 the tenant does not yet hold.
    added = 0
    skipped = 0
    tracked: dict[str, list[tuple[_PreparedDocument, list[uuid.UUID]]]] = {}
    stopped_id_set = {doc_id for _, doc_id, _ in stopped}

    for tenant in prepared:
        tenant_id = tenant_ids[tenant.spec.slug]
        tenant_tracked: list[tuple[_PreparedDocument, list[uuid.UUID]]] = []
        for doc in tenant.documents:
            matched = existing_rows_by_key.get((tenant.spec.slug, doc.slug), [])
            if not matched:
                doc_id = add_document(app_url, data_dir, tenant_id, doc.pdf_path, doc.meta)
                added += 1
                tenant_tracked.append((doc, [doc_id]))
            else:
                doc_ids = [row_id for row_id, _, _ in matched]
                if not any(row_id in stopped_id_set for row_id in doc_ids):
                    skipped += 1
                tenant_tracked.append((doc, doc_ids))
        tracked[tenant.spec.slug] = tenant_tracked

    def _failed_seed_documents() -> list[str]:
        failed: list[str] = []
        for tenant in prepared:
            tenant_id = tenant_ids[tenant.spec.slug]
            all_ids = [doc_id for _, doc_ids in tracked[tenant.spec.slug] for doc_id in doc_ids]
            if not all_ids:
                continue
            with psycopg.connect(app_url) as connection:
                set_tenant(connection, tenant_id)
                rows = connection.execute(
                    "SELECT id, failure_reason FROM document "
                    "WHERE tenant_id = %s AND id = ANY(%s) AND status = 'failed'",
                    (tenant_id, all_ids),
                ).fetchall()
            if not rows:
                continue
            reason_by_id = dict(rows)
            for doc, doc_ids in tracked[tenant.spec.slug]:
                for doc_id in doc_ids:
                    if doc_id in reason_by_id:
                        reason = reason_by_id[doc_id]
                        detail = f"failed: {reason}" if reason else "failed"
                        failed.append(f"{doc.meta.title} ({doc.slug}, {detail})")
        return failed

    while ingestor.run_once():
        failed_now = _failed_seed_documents()
        if failed_now:
            raise SeedError(
                "Seed ingestion failed: "
                + ", ".join(failed_now)
                + ". Rerun with --retry-failed to process it again."
            )

    # Verify every seed document ended in `ready`.
    ready = 0
    failures: list[str] = []
    for tenant in prepared:
        tenant_id = tenant_ids[tenant.spec.slug]
        all_ids = [doc_id for _, doc_ids in tracked[tenant.spec.slug] for doc_id in doc_ids]
        with psycopg.connect(app_url) as connection:
            set_tenant(connection, tenant_id)
            rows = connection.execute(
                "SELECT id, status, failure_reason FROM document "
                "WHERE tenant_id = %s AND id = ANY(%s)",
                (tenant_id, all_ids),
            ).fetchall()
        status_by_id = {doc_id: (status, reason) for doc_id, status, reason in rows}
        for doc, doc_ids in tracked[tenant.spec.slug]:
            doc_ok = True
            for doc_id in doc_ids:
                status, reason = status_by_id.get(doc_id, ("missing", None))
                if status != "ready":
                    doc_ok = False
                    detail = f"{status}: {reason}" if reason else status
                    failures.append(f"{doc.meta.title} ({doc.slug}, {detail})")
            if doc_ok:
                ready += 1

    if failures:
        raise SeedError("Seed ingestion failed: " + ", ".join(failures))

    return SeedReport(added=added, skipped=skipped, ready=ready, retried=retried)


# --- CLI (`python -m app.seed`) -------------------------------------------------------------


def _redact_text(text: str, *secrets: str) -> str:
    tokens: list[str] = []
    for item in secrets:
        if not item:
            continue
        tokens.append(item)
        try:
            parsed = urlsplit(item)
        except ValueError:
            parsed = None
        if parsed and parsed.password:
            tokens.append(parsed.password)
            tokens.append(unquote(parsed.password))
        try:
            params = conninfo_to_dict(item)
        except psycopg.ProgrammingError:
            params = {}
        password = params.get("password")
        if isinstance(password, str) and password:
            tokens.append(password)
    redacted = text
    for token in sorted(set(tokens), key=len, reverse=True):
        redacted = redacted.replace(token, "***")
    return redacted


def _parse_price_in(environ: dict[str, str] | os._Environ[str]) -> float:
    raw = environ.get("EMBED_PAID_PRICE_IN")
    if raw is None or not raw.strip():
        raise SeedError("Missing required environment variable: EMBED_PAID_PRICE_IN")
    try:
        price = float(raw.strip())
    except ValueError as exc:
        raise SeedError("Invalid EMBED_PAID_PRICE_IN: must be a finite number >= 0") from exc
    if not math.isfinite(price) or price < 0:
        raise SeedError("Invalid EMBED_PAID_PRICE_IN: must be a finite number >= 0")
    return price


def _format_estimate(estimate: Estimate) -> str:
    lines = [
        f"{'document':32} {'pages':>6} {'chars':>10} {'chunks':>7} {'tokens':>9} {'cost_usd':>11}"
    ]
    for item in estimate.details:
        lines.append(
            f"{item.slug:32} {item.pages:6d} {item.characters:10d} {item.chunks:7d} "
            f"{item.tokens:9d} ${item.cost_usd:10.6f}"
        )
    total_label = f"TOTAL ({estimate.documents} documents)"
    lines.append(
        f"{total_label:32} {estimate.pages:6d} {estimate.characters:10d} {estimate.chunks:7d} "
        f"{estimate.tokens:9d} ${estimate.cost_usd:10.6f}"
    )
    return "\n".join(lines)


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python -m app.seed",
        description="Build showcase tenants and index their PDFs (R-ING-06, D-027).",
    )
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument(
        "--estimate",
        action="store_true",
        help="Verify inputs and print estimated paid indexing cost without touching Postgres.",
    )
    mode.add_argument(
        "--retry-failed",
        action="store_true",
        help="Retry seed documents left in failed or processing state.",
    )
    parser.add_argument(
        "--data-dir",
        default=None,
        help="Root directory for stored tenant PDFs (defaults to DATA_DIR).",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=None,
        help="Cache directory for downloaded/built PDFs (defaults to <repo>/seed/.cache).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = _build_parser()
    args = parser.parse_args(argv)

    try:
        if args.data_dir is not None:
            indexing = IndexingSettings(data_dir=args.data_dir)
        else:
            indexing = IndexingSettings()
    except ValidationError as exc:
        print(f"Invalid indexing configuration: {exc}", file=sys.stderr)
        return 1

    seed_dir = REPO_ROOT / "seed"
    golden_dir = REPO_ROOT / "eval" / "golden"
    cache_dir = args.cache_dir if args.cache_dir is not None else REPO_ROOT / "seed" / ".cache"

    if args.estimate:
        try:
            price_in = _parse_price_in(os.environ)
            estimate = estimate_seed(
                seed_dir=seed_dir,
                golden_dir=golden_dir,
                cache_dir=cache_dir,
                fetch=fetch_file,
                chunk_chars=indexing.chunk_chars,
                chunk_overlap=indexing.chunk_overlap,
                price_in=price_in,
            )
        except SeedError as exc:
            print(f"Estimate failed: {exc}", file=sys.stderr)
            return 1
        except Exception as exc:
            print(f"Estimate failed: {type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
        print(_format_estimate(estimate))
        return 0

    configure_logging()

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
        print(f"Missing required environment variables: {', '.join(missing)}", file=sys.stderr)
        return 1

    secrets_to_redact = [
        app_url,
        maintenance_url,
        os.environ.get("EMBED_PAID_API_KEY", ""),
        os.environ.get("EMBED_API_KEY", ""),
    ]

    try:
        provider_settings = ProviderSettings()
    except ValidationError as exc:
        detail = _redact_text(str(exc), *secrets_to_redact)
        print(f"Invalid provider configuration: {detail}", file=sys.stderr)
        return 1

    for slot in provider_settings.llm_slots:
        secrets_to_redact.append(os.environ.get(slot.api_key_env, ""))

    store = PgUsageStore(lambda: psycopg.connect(app_url))
    providers = ProviderLayer(provider_settings, store)
    try:
        report = run_seed(
            seed_dir=seed_dir,
            golden_dir=golden_dir,
            cache_dir=cache_dir,
            data_dir=indexing.data_dir,
            maintenance_url=maintenance_url,
            app_url=app_url,
            embed=providers.embed_documents,
            embedding_model=provider_settings.embed_model,
            chunk_chars=indexing.chunk_chars,
            chunk_overlap=indexing.chunk_overlap,
            fetch=fetch_file,
            retry_failed=args.retry_failed,
        )
    except SeedError as exc:
        detail = _redact_text(str(exc), *secrets_to_redact)
        print(f"Seed failed: {detail}", file=sys.stderr)
        return 1
    except Exception as exc:
        detail = _redact_text(f"{type(exc).__name__}: {exc}", *secrets_to_redact)
        print(f"Seed failed: {detail}", file=sys.stderr)
        return 1

    print(
        f"Seed complete: added={report.added} skipped={report.skipped} "
        f"retried={report.retried} ready={report.ready}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
