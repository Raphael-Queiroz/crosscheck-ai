"""Implementer unit tests for T-033: settings, compose/env, title & multipart parsing,
and contained child PDF reader edge cases. No Postgres required.
"""

import ast
import io
import math
import multiprocessing
import threading
import time
from collections.abc import AsyncIterator
from pathlib import Path

import anyio
import pytest
import yaml
from pydantic import ValidationError
from pypdf import PdfWriter

from app import sandbox
from app.config import POSTGRES_INT_MAX, Settings

from . import sandbox_extra_readers
from .pdf_fixtures import write_pdf

REPO = Path(__file__).resolve().parents[3]
SANDBOX_MODULE = Path(__file__).resolve().parents[1] / "app" / "sandbox.py"
REQUIRED_SETTINGS = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "test-secret",
    "turnstile_secret": "test-turnstile",
    "visitor_token_ttl_hours": 24,
}
SANDBOX_DEFAULTS = {
    "sbx_max_files": 5,
    "sbx_max_file_mb": 10,
    "sbx_max_pages_per_file": 40,
    "sbx_max_pages_total": 100,
    "sbx_max_chars_per_page": 6000,
    "sbx_max_chars_total": 300000,
    "sbx_ttl_hours": 24,
    "sbx_parse_timeout_seconds": 20,
    "global_upload_chars_per_day": 5_000_000,
}


async def _chunks(*items: bytes) -> AsyncIterator[bytes]:
    for item in items:
        yield item


def _run_parse(
    *,
    headers: list[str] | None = None,
    content_type: str | None = "multipart/form-data; boundary=bnd",
    chunks: tuple[bytes, ...] = (),
    max_bytes: int = 1024 * 1024,
) -> sandbox.ParsedUpload:
    async def run() -> sandbox.ParsedUpload:
        return await sandbox.parse_multipart_upload(
            content_length_headers=headers or [],
            content_type=content_type,
            stream=_chunks(*chunks),
            max_bytes=max_bytes,
        )

    return anyio.run(run)


# --- Settings, .env.example and docker-compose.yml ------------------------------------------


def test_sandbox_settings_defaults_and_env_overrides(monkeypatch):
    for field in SANDBOX_DEFAULTS:
        monkeypatch.delenv(field.upper(), raising=False)

    defaulted = Settings(**REQUIRED_SETTINGS)
    for field, expected in SANDBOX_DEFAULTS.items():
        assert getattr(defaulted, field) == expected

    overrides = {
        "sbx_max_files": 3,
        "sbx_max_file_mb": 4,
        "sbx_max_pages_per_file": 15,
        "sbx_max_pages_total": 25,
        "sbx_max_chars_per_page": 2500,
        "sbx_max_chars_total": 50000,
        "sbx_ttl_hours": 12,
        "sbx_parse_timeout_seconds": 7.5,
        "global_upload_chars_per_day": 123456,
    }
    for field, value in overrides.items():
        monkeypatch.setenv(field.upper(), str(value))

    loaded = Settings(**REQUIRED_SETTINGS)
    for field, expected in overrides.items():
        assert getattr(loaded, field) == expected


@pytest.mark.parametrize("field", list(SANDBOX_DEFAULTS))
@pytest.mark.parametrize("bad_value", [0, -1, True, False, ""])
def test_sandbox_settings_reject_non_positive_bool_and_blank(field, bad_value):
    with pytest.raises(ValidationError):
        Settings(**REQUIRED_SETTINGS, **{field: bad_value})


@pytest.mark.parametrize(
    "bad_timeout",
    [math.inf, -math.inf, math.nan, threading.TIMEOUT_MAX + 1.0, 1e308],
)
def test_sbx_parse_timeout_seconds_bounds(bad_timeout):
    with pytest.raises(ValidationError):
        Settings(**REQUIRED_SETTINGS, sbx_parse_timeout_seconds=bad_timeout)


def test_sbx_parse_timeout_seconds_accepts_platform_timeout_max():
    loaded = Settings(**REQUIRED_SETTINGS, sbx_parse_timeout_seconds=threading.TIMEOUT_MAX)
    assert loaded.sbx_parse_timeout_seconds == threading.TIMEOUT_MAX


def test_global_upload_chars_per_day_enforces_postgres_int4_max():
    loaded = Settings(**REQUIRED_SETTINGS, global_upload_chars_per_day=POSTGRES_INT_MAX)
    assert loaded.global_upload_chars_per_day == POSTGRES_INT_MAX
    with pytest.raises(ValidationError):
        Settings(**REQUIRED_SETTINGS, global_upload_chars_per_day=POSTGRES_INT_MAX + 1)


def test_sandbox_settings_allow_independent_per_file_and_total_limits():
    loaded = Settings(
        **REQUIRED_SETTINGS,
        sbx_max_pages_per_file=40,
        sbx_max_pages_total=3,
        sbx_max_chars_per_page=6000,
        sbx_max_chars_total=100,
    )
    assert loaded.sbx_max_pages_total == 3
    assert loaded.sbx_max_chars_total == 100


def test_env_example_lists_all_sandbox_keys_empty_with_defaults_in_comments():
    lines = (REPO / ".env.example").read_text(encoding="utf-8").splitlines()
    entries: dict[str, tuple[str, str]] = {}
    for idx, raw in enumerate(lines):
        stripped = raw.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            prev_comment = lines[idx - 1].strip() if idx > 0 else ""
            entries[key.strip()] = (value.strip(), prev_comment)

    for field, default in SANDBOX_DEFAULTS.items():
        key = field.upper()
        assert key in entries, f"missing {key} in .env.example"
        value, comment = entries[key]
        assert value == "", f"{key} should be listed empty in .env.example"
        assert comment.startswith("#") and str(default) in comment, (key, comment)


def test_docker_compose_passes_sandbox_defaults_and_linux_data_comment():
    compose_text = (REPO / "docker-compose.yml").read_text(encoding="utf-8")
    data = yaml.safe_load(compose_text)
    env = data["services"]["api"]["environment"]

    for field, default in SANDBOX_DEFAULTS.items():
        key = field.upper()
        assert env[key] == f"${{{key}:-{default}}}"

    assert "10001" in compose_text
    assert "T-050" in compose_text


def test_sandbox_module_has_no_heavy_top_level_imports():
    tree = ast.parse(SANDBOX_MODULE.read_text(encoding="utf-8"))
    forbidden = {
        "app.main",
        "psycopg",
        "app.db",
        "app.tenancy",
        "app.providers",
        "fastapi",
        "pypdf",
        "python_multipart",
    }
    top_level_imports: set[str] = set()
    for node in tree.body:
        if isinstance(node, ast.Import):
            for alias in node.names:
                top_level_imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module:
            top_level_imports.add(node.module)
            if node.module == "app":
                for alias in node.names:
                    top_level_imports.add(f"app.{alias.name}")

    clash = {
        mod for mod in top_level_imports if mod in forbidden or mod.split(".", 1)[0] in forbidden
    }
    assert not clash, f"unexpected top-level imports in app/sandbox.py: {sorted(clash)}"


# --- Title sanitization & Content-Disposition -----------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (None, "document.pdf"),
        ("", "document.pdf"),
        ("   \t\r\n  ", "document.pdf"),
        ("Manual.pdf", "Manual.pdf"),
        ("/etc/secret/report.pdf", "report.pdf"),
        ("a/b/c/file.pdf", "file.pdf"),
        (r"C:\Users\Alice\Private\guide.pdf", "guide.pdf"),
        (r"dir/sub\leaf.pdf", "leaf.pdf"),
        ("/only/a/dir/", "document.pdf"),
        (r"C:\only\a\dir\\", "document.pdf"),
        ("a\x00b/c\x00d\r\n\x1f\x7f\x80\x9fe.pdf", "cde.pdf"),
        ("  <img onerror=alert(1)> & 'World'.pdf  ", "<img onerror=alert(1)> & 'World'.pdf"),
        ("<b>Hello</b>.pdf", "b>.pdf"),  # '/' inside </b> is stripped by the last-slash rule
        ("relatório-clínica.pdf", "relatório-clínica.pdf"),
        ("\x00\x01\x7f", "document.pdf"),
    ],
)
def test_sanitize_title_matrix(raw, expected):
    assert sandbox.sanitize_title(raw) == expected


def test_content_disposition_rfc5987_utf8_and_latin1_fallback():
    part_utf8 = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="fallback.pdf"; '
        b"filename*=UTF-8'pt-BR'relat%C3%B3rio%20final.pdf\r\n\r\n"
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    uploaded = _run_parse(chunks=(part_utf8,))
    assert uploaded.filename == "relatório final.pdf"
    assert sandbox.sanitize_title(uploaded.filename) == "relatório final.pdf"

    # Invalid filename* falls back to plain filename.
    part_bad_ext = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="fallback.pdf"; '
        b"filename*=UTF-8''bad%ZZescape.pdf\r\n\r\n"
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    assert _run_parse(chunks=(part_bad_ext,)).filename == "fallback.pdf"

    # Invalid UTF-8 bytes in filename* fall back to plain filename.
    part_bad_utf8_ext = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="safe.pdf"; '
        b"filename*=UTF-8''%FF%FE.pdf\r\n\r\n"
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    assert _run_parse(chunks=(part_bad_utf8_ext,)).filename == "safe.pdf"

    # Raw Latin-1 byte in filename falls back cleanly from strict UTF-8 to Latin-1 (no surrogates).
    part_latin1 = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="relat\xf3rio.pdf"\r\n\r\n'
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    assert _run_parse(chunks=(part_latin1,)).filename == "relatório.pdf"

    # Missing filename parameter is accepted and becomes document.pdf.
    part_no_name = (
        b'--bnd\r\nContent-Disposition: form-data; name="file"\r\n\r\n%PDF-1.4\r\n--bnd--\r\n'
    )
    uploaded_no_name = _run_parse(chunks=(part_no_name,))
    assert uploaded_no_name.filename is None
    assert sandbox.sanitize_title(uploaded_no_name.filename) == "document.pdf"

    # Windows path in quoted filename keeps backslashes until sanitize_title strips the directory.
    part_win = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; '
        b'filename="C:\\Users\\Alice\\file.pdf"\r\n\r\n'
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    assert sandbox.sanitize_title(_run_parse(chunks=(part_win,)).filename) == "file.pdf"


# --- Streaming multipart parser edge cases --------------------------------------------------


@pytest.mark.parametrize(
    "bad_headers",
    [
        ["not-a-number"],
        ["-1"],
        ["+10"],
        [""],
        ["   "],
        ["10, 10"],
        ["10", "10"],
        ["10", "20"],
    ],
)
def test_malformed_content_length_rejected_before_reading_stream(bad_headers):
    pulled = False

    async def exploding_stream() -> AsyncIterator[bytes]:
        nonlocal pulled
        pulled = True
        yield b"should never be read"

    async def run() -> None:
        await sandbox.parse_multipart_upload(
            content_length_headers=bad_headers,
            content_type="multipart/form-data; boundary=bnd",
            stream=exploding_stream(),
            max_bytes=1024,
        )

    with pytest.raises(sandbox.SandboxRefusal) as exc:
        anyio.run(run)
    assert (exc.value.status_code, exc.value.reason) == (422, "bad_request")
    assert not pulled


def test_huge_all_digit_content_length_and_oversized_beat_content_type():
    pulled = False

    async def exploding_stream() -> AsyncIterator[bytes]:
        nonlocal pulled
        pulled = True
        yield b"should never be read"

    for huge in ("9" * 5000, "2048"):

        async def run(header_val: str = huge) -> None:
            await sandbox.parse_multipart_upload(
                content_length_headers=[header_val],
                content_type="application/json",  # also bad Content-Type; 413 must win
                stream=exploding_stream(),
                max_bytes=1024,
            )

        with pytest.raises(sandbox.SandboxRefusal) as exc:
            anyio.run(run)
        assert (exc.value.status_code, exc.value.reason) == (413, "file_too_large")
        assert not pulled


@pytest.mark.parametrize(
    "bad_ct",
    [
        None,
        "",
        "application/json",
        "multipart/form-data",
        "multipart/form-data; boundary=",
        "multipart/form-data; boundary=   ",
        "multipart/form-data; boundary=" + "a" * 300,
        "multipart/form-data; boundary=bad\r\nline",
        "multipart/form-data; boundary=bad\x00nul",
    ],
)
def test_bad_content_type_rejected(bad_ct):
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        _run_parse(content_type=bad_ct, chunks=(b"--bnd--\r\n",))
    assert (exc.value.status_code, exc.value.reason) == (422, "bad_request")


def test_exact_max_bytes_passes_and_plus_one_stops_streaming_early():
    body = (
        b"--bnd\r\n"
        b'Content-Disposition: form-data; name="file"; filename="a.pdf"\r\n'
        b"X-Ignored: some-value\r\n\r\n"
        b"%PDF-1.4\r\n--bnd--\r\n"
    )
    uploaded = _run_parse(chunks=(body,), max_bytes=len(body))
    assert uploaded.data == b"%PDF-1.4"

    pulled = 0

    async def chunked() -> AsyncIterator[bytes]:
        nonlocal pulled
        for part in (body[:20], body[20:], b"X", b"Y" * 1024):
            pulled += 1
            yield part

    async def run() -> None:
        await sandbox.parse_multipart_upload(
            content_length_headers=[],
            content_type="multipart/form-data; boundary=bnd",
            stream=chunked(),
            max_bytes=len(body),
        )

    with pytest.raises(sandbox.SandboxRefusal) as exc:
        anyio.run(run)
    assert (exc.value.status_code, exc.value.reason) == (413, "file_too_large")
    assert pulled == 3  # stopped on the 1-byte overflow chunk; never pulled the trailing 1024 bytes


@pytest.mark.parametrize(
    "bad_body",
    [
        b"",
        b"--bnd--\r\n",  # 0 parts
        b"not multipart at all",
        # Truncated: missing closing --bnd--
        (b'--bnd\r\nContent-Disposition: form-data; name="file"; filename="a.pdf"\r\n\r\n%PDF-1.4'),
        # Wrong part name
        (b'--bnd\r\nContent-Disposition: form-data; name="other"\r\n\r\nhi\r\n--bnd--\r\n'),
        # Two file parts
        (
            b'--bnd\r\nContent-Disposition: form-data; name="file"\r\n\r\n%PDF-1\r\n'
            b'--bnd\r\nContent-Disposition: form-data; name="file"\r\n\r\n%PDF-2\r\n--bnd--\r\n'
        ),
        # File part plus an extra non-file part
        (
            b'--bnd\r\nContent-Disposition: form-data; name="file"\r\n\r\n%PDF-1\r\n'
            b'--bnd\r\nContent-Disposition: form-data; name="notes"\r\n\r\nhi\r\n--bnd--\r\n'
        ),
        # Duplicate Content-Disposition header
        (
            b'--bnd\r\nContent-Disposition: form-data; name="file"\r\n'
            b'Content-Disposition: form-data; name="file"\r\n\r\n%PDF-1\r\n--bnd--\r\n'
        ),
        # Non-form-data disposition
        (
            b'--bnd\r\nContent-Disposition: attachment; name="file"; filename="a.pdf"\r\n\r\n'
            b"%PDF-1\r\n--bnd--\r\n"
        ),
        # Missing Content-Disposition
        (b"--bnd\r\nContent-Type: application/pdf\r\n\r\n%PDF-1\r\n--bnd--\r\n"),
    ],
)
def test_invalid_multipart_bodies_rejected(bad_body):
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        _run_parse(chunks=(bad_body,))
    assert (exc.value.status_code, exc.value.reason) == (422, "bad_request")


def test_extra_part_stops_reading_stream_immediately():
    pulled = 0

    async def stream_with_extra_part() -> AsyncIterator[bytes]:
        nonlocal pulled
        chunks = [
            b'--bnd\r\nContent-Disposition: form-data; name="notes"\r\n\r\nhello\r\n',
            b"this chunk must never be pulled",
        ]
        for chunk in chunks:
            pulled += 1
            yield chunk

    async def run() -> None:
        await sandbox.parse_multipart_upload(
            content_length_headers=[],
            content_type="multipart/form-data; boundary=bnd",
            stream=stream_with_extra_part(),
            max_bytes=1024 * 1024,
        )

    with pytest.raises(sandbox.SandboxRefusal) as exc:
        anyio.run(run)
    assert (exc.value.status_code, exc.value.reason) == (422, "bad_request")
    assert pulled == 1


# --- Contained child PDF reader edge cases --------------------------------------------------


def _encrypted_pdf_bytes(password: str, tmp_path: Path) -> bytes:
    src = write_pdf(tmp_path / f"plain-{len(password)}.pdf", ["Secret text."])
    writer = PdfWriter()
    writer.append(str(src))
    writer.encrypt(password)
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


@pytest.mark.parametrize("password", ["hunter2", ""], ids=["password", "empty-password"])
def test_encrypted_pdf_rejected_as_not_pdf(tmp_path, password):
    encrypted = _encrypted_pdf_bytes(password, tmp_path)
    assert encrypted.startswith(sandbox.PDF_MAGIC)
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            encrypted,
            pages_used=0,
            chars_used=0,
            max_pages_per_file=40,
            max_pages_total=100,
            max_chars_per_page=6000,
            max_chars_total=300000,
            parse_timeout_seconds=10,
        )
    assert (exc.value.status_code, exc.value.reason) == (422, "not_pdf")
    assert not sandbox.PDF_LOCK.locked()
    assert multiprocessing.active_children() == []


def test_corrupt_pdf_rejected_as_not_pdf():
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            b"%PDF-1.4\ncorrupt trailer and garbage bytes",
            pages_used=0,
            chars_used=0,
            max_pages_per_file=40,
            max_pages_total=100,
            max_chars_per_page=6000,
            max_chars_total=300000,
            parse_timeout_seconds=10,
        )
    assert (exc.value.status_code, exc.value.reason) == (422, "not_pdf")


def test_zero_page_pdf_rejected_as_no_text():
    writer = PdfWriter()
    buf = io.BytesIO()
    writer.write(buf)
    zero_page = buf.getvalue()
    assert zero_page.startswith(sandbox.PDF_MAGIC)
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            zero_page,
            pages_used=0,
            chars_used=0,
            max_pages_per_file=40,
            max_pages_total=100,
            max_chars_per_page=6000,
            max_chars_total=300000,
            parse_timeout_seconds=10,
        )
    assert (exc.value.status_code, exc.value.reason) == (422, "no_text")


def test_page_too_long_on_page_two_beats_text_budget(tmp_path):
    pdf_bytes = write_pdf(
        tmp_path / "p2.pdf",
        ["short", "a very long second page exceeding both limits"],
    ).read_bytes()
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            pdf_bytes,
            pages_used=0,
            chars_used=0,
            max_pages_per_file=10,
            max_pages_total=10,
            max_chars_per_page=10,
            max_chars_total=10,
            parse_timeout_seconds=10,
        )
    assert (exc.value.status_code, exc.value.reason) == (422, "page_too_long")


def test_child_crash_returns_not_pdf_immediately_without_waiting_for_timeout(monkeypatch):
    monkeypatch.setattr(sandbox, "PDF_READER", sandbox_extra_readers.crashing_reader)
    started = time.monotonic()
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            b"%PDF-1.4\n",
            pages_used=0,
            chars_used=0,
            max_pages_per_file=10,
            max_pages_total=10,
            max_chars_per_page=1000,
            max_chars_total=10000,
            parse_timeout_seconds=10,
        )
    elapsed = time.monotonic() - started
    assert (exc.value.status_code, exc.value.reason) == (422, "not_pdf")
    assert elapsed < 5.0  # EOF arrived as soon as the child died, well before the 10 s timeout
    assert not sandbox.PDF_LOCK.locked()
    assert multiprocessing.active_children() == []


@pytest.mark.parametrize(
    "bad_reader",
    [sandbox_extra_readers.raising_reader, sandbox_extra_readers.bad_return_reader],
)
def test_child_exception_or_bad_return_gives_not_pdf(monkeypatch, bad_reader):
    monkeypatch.setattr(sandbox, "PDF_READER", bad_reader)
    with pytest.raises(sandbox.SandboxRefusal) as exc:
        sandbox.validate_pdf_bytes(
            b"%PDF-1.4\n",
            pages_used=0,
            chars_used=0,
            max_pages_per_file=10,
            max_pages_total=10,
            max_chars_per_page=1000,
            max_chars_total=10000,
            parse_timeout_seconds=10,
        )
    assert (exc.value.status_code, exc.value.reason) == (422, "not_pdf")
    assert not sandbox.PDF_LOCK.locked()
    assert multiprocessing.active_children() == []
