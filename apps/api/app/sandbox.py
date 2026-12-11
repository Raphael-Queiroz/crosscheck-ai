"""Free-trial lifecycle, streaming multipart validation and PDF reading (R-SBX-01..03, R-SBX-06).

Kept free of top-level imports of `app.main`, `psycopg`, `app.db`, `app.tenancy`, `app.providers`,
`fastapi`, `pypdf` and `python_multipart` so the spawned PDF-reading child process starts light.
"""

import hashlib
import io
import logging
import math
import multiprocessing
import secrets
import threading
import time
import unicodedata
import uuid
from collections.abc import AsyncIterator, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from multiprocessing.connection import Connection
from pathlib import Path
from typing import Any
from urllib.parse import unquote_to_bytes

from app.files import tenant_file

PUBLIC_KEY_PREFIX = "sbx_"
# 128 random bits from the cryptographic generator (D-037 point 8); security parameter, not a limit.
PUBLIC_KEY_RANDOM_BYTES = 16
BYTES_PER_MIB = 1024 * 1024
PDF_MAGIC = b"%PDF-"
UPLOAD_CHARS_SCOPE = "upload_chars"
DEFAULT_DOCUMENT_TITLE = "document.pdf"

_RFC5987_CHARSETS = frozenset(
    {"utf-8", "utf8", "iso-8859-1", "latin-1", "latin1", "us-ascii", "ascii"}
)
_HEX_DIGITS = frozenset("0123456789abcdefABCDEF")

# One PDF is read at a time across the whole API process (R-SBX-06, D-037 point 6).
PDF_LOCK = threading.Lock()


class SandboxNotFoundError(Exception):
    """Trial is unknown, expired, a showcase, or owned by another visitor (always 404)."""


class SandboxRefusal(Exception):
    """Validation or capacity refusal answered with `{"reason": "<code>"}`."""

    def __init__(
        self,
        status_code: int,
        reason: str,
        *,
        retry_after: int | None = None,
        log_detail: str | None = None,
    ) -> None:
        super().__init__(reason)
        self.status_code = status_code
        self.reason = reason
        self.retry_after = retry_after
        self.log_detail = log_detail


class _BadMultipart(Exception):
    """Signals invalid multipart structure inside streaming callbacks to stop reading at once."""


@dataclass(frozen=True)
class ParsedUpload:
    filename: str | None
    data: bytes


@dataclass(frozen=True)
class PdfStats:
    page_count: int
    char_count: int
    has_text: bool


@dataclass(frozen=True)
class TrialBudget:
    files_used: int
    pages_used: int
    chars_used: int


@dataclass(frozen=True)
class CreatedSandbox:
    key: str
    expires_at: str


@dataclass(frozen=True)
class StoredDocument:
    id: str
    title: str
    status: str
    page_count: int
    char_count: int


@dataclass(frozen=True)
class SandboxFileItem:
    id: str
    title: str
    status: str
    failure_reason: str | None
    page_count: int | None
    char_count: int | None
    created_at: str


@dataclass(frozen=True)
class SandboxStatus:
    key: str
    expires_at: str
    files: list[SandboxFileItem]
    budget: dict[str, dict[str, int]]


# --- Filename & Content-Disposition parsing --------------------------------------------------


def _decode_header_bytes(raw: bytes) -> str:
    """Decode header bytes as strict UTF-8 with Latin-1 fallback (never surrogateescape)."""
    try:
        return raw.decode("utf-8")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


def _decode_rfc5987(value: str) -> str | None:
    """Decode a valid RFC 5987 `charset'language'pct-encoded` value, or None if invalid."""
    if not value.isascii():
        return None
    parts = value.split("'", 2)
    if len(parts) != 3:
        return None
    charset, _language, encoded = parts
    charset_key = charset.strip().lower()
    if charset_key not in _RFC5987_CHARSETS:
        return None
    idx = 0
    while (pos := encoded.find("%", idx)) != -1:
        if (
            pos + 2 >= len(encoded)
            or encoded[pos + 1] not in _HEX_DIGITS
            or encoded[pos + 2] not in _HEX_DIGITS
        ):
            return None
        idx = pos + 3
    try:
        return unquote_to_bytes(encoded).decode(charset_key, errors="strict")
    except UnicodeDecodeError:
        return None


def _split_header_segments(text: str) -> list[str]:
    """Split a header value on `;` outside double-quoted strings."""
    segments: list[str] = []
    current: list[str] = []
    in_quotes = False
    escaped = False
    for ch in text:
        if in_quotes:
            current.append(ch)
            if escaped:
                escaped = False
            elif ch == "\\":
                escaped = True
            elif ch == '"':
                in_quotes = False
        else:
            if ch == '"':
                in_quotes = True
                current.append(ch)
            elif ch == ";":
                segments.append("".join(current))
                current = []
            else:
                current.append(ch)
    if in_quotes:
        raise _BadMultipart("unclosed quoted string in header")
    segments.append("".join(current))
    return segments


def _unquote_param_value(raw_val: str) -> str:
    """Unquote a header value, unescaping only `\\\\` and `\\\"` so Windows paths stay intact."""
    if raw_val.startswith('"'):
        if len(raw_val) < 2 or not raw_val.endswith('"'):
            raise _BadMultipart("malformed quoted parameter")
        inner = raw_val[1:-1]
        out: list[str] = []
        i = 0
        while i < len(inner):
            if inner[i] == "\\" and i + 1 < len(inner) and inner[i + 1] in ('"', "\\"):
                out.append(inner[i + 1])
                i += 2
            else:
                out.append(inner[i])
                i += 1
        return "".join(out)
    if '"' in raw_val:
        raise _BadMultipart("unexpected quote in unquoted parameter")
    return raw_val


def _parse_content_disposition(raw: bytes) -> tuple[str | None, str | None]:
    """Parse `Content-Disposition` bytes; require `form-data` and return `(name, filename)`."""
    # Latin-1 maps every raw byte 1-to-1 so splitting ASCII syntax preserves raw UTF-8 sequences.
    segments = _split_header_segments(raw.decode("latin-1"))
    if not segments:
        raise _BadMultipart("empty content-disposition")
    disposition = segments[0].strip(" \t").lower()
    if disposition != "form-data":
        raise _BadMultipart("disposition is not form-data")

    name: str | None = None
    plain_filename: str | None = None
    ext_filename: str | None = None

    for segment in segments[1:]:
        trimmed = segment.strip(" \t")
        if not trimmed:
            continue
        if "=" not in trimmed:
            raise _BadMultipart("parameter missing '='")
        raw_key, _, raw_val = trimmed.partition("=")
        key = raw_key.strip(" \t").lower()
        val_text = _unquote_param_value(raw_val.strip(" \t"))
        if not key:
            raise _BadMultipart("empty parameter name")
        val_bytes = val_text.encode("latin-1")
        if key == "name":
            if name is not None:
                raise _BadMultipart("duplicate name parameter")
            name = _decode_header_bytes(val_bytes)
        elif key == "filename":
            plain_filename = _decode_header_bytes(val_bytes)
        elif key == "filename*":
            decoded_ext = _decode_rfc5987(val_text)
            if decoded_ext is not None:
                ext_filename = decoded_ext

    return name, (ext_filename if ext_filename is not None else plain_filename)


def sanitize_title(raw_filename: str | None) -> str:
    """Strip path prefixes, Unicode Cc controls and outer whitespace; fallback to `document.pdf`."""
    if raw_filename is None:
        return DEFAULT_DOCUMENT_TITLE
    slash = max(raw_filename.rfind("/"), raw_filename.rfind("\\"))
    base = raw_filename[slash + 1 :] if slash != -1 else raw_filename
    cleaned = "".join(ch for ch in base if unicodedata.category(ch) != "Cc").strip()
    return cleaned or DEFAULT_DOCUMENT_TITLE


# --- Step 3: Streaming size cut and in-memory multipart parsing ------------------------------


def _check_content_length(content_length_headers: Sequence[str], max_bytes: int) -> None:
    if not content_length_headers:
        return
    if len(content_length_headers) > 1:
        raise SandboxRefusal(422, "bad_request")
    raw = content_length_headers[0].strip()
    if not raw or not (raw.isascii() and raw.isdigit()):
        raise SandboxRefusal(422, "bad_request")
    try:
        declared = int(raw)
    except ValueError:
        # An all-digit value past Python's int-string limit is oversized.
        raise SandboxRefusal(413, "file_too_large") from None
    if declared > max_bytes:
        raise SandboxRefusal(413, "file_too_large")


async def parse_multipart_upload(
    *,
    content_length_headers: Sequence[str],
    content_type: str | None,
    stream: AsyncIterator[bytes],
    max_bytes: int,
) -> ParsedUpload:
    """Validate size while streaming and parse one `file` multipart part strictly in memory."""
    from python_multipart.exceptions import FormParserError, MultipartParseError
    from python_multipart.multipart import MultipartParser, parse_options_header

    _check_content_length(content_length_headers, max_bytes)

    if not content_type:
        raise SandboxRefusal(422, "bad_request")
    try:
        media_type, options = parse_options_header(content_type)
    except (UnicodeEncodeError, ValueError):
        raise SandboxRefusal(422, "bad_request") from None
    if media_type != b"multipart/form-data":
        raise SandboxRefusal(422, "bad_request")
    boundary = options.get(b"boundary")
    if not boundary or any(byte in boundary for byte in (0, 10, 13)):
        raise SandboxRefusal(422, "bad_request")

    part_count = 0
    in_file_part = False
    file_part_ended = False
    parser_ended = False
    header_name = bytearray()
    header_value = bytearray()
    disposition_bytes: bytes | None = None
    raw_filename: str | None = None
    file_buffer = bytearray()

    def on_part_begin() -> None:
        nonlocal part_count, in_file_part, disposition_bytes
        part_count += 1
        if part_count > 1:
            raise _BadMultipart("more than one multipart part")
        in_file_part = False
        disposition_bytes = None

    def on_header_begin() -> None:
        header_name.clear()
        header_value.clear()

    def on_header_field(data: bytes, start: int, end: int) -> None:
        header_name.extend(data[start:end])

    def on_header_value(data: bytes, start: int, end: int) -> None:
        # Discard every part header except Content-Disposition immediately.
        if header_name.lower() == b"content-disposition":
            header_value.extend(data[start:end])

    def on_header_end() -> None:
        nonlocal disposition_bytes
        if header_name.lower() == b"content-disposition":
            if disposition_bytes is not None:
                raise _BadMultipart("duplicate content-disposition header")
            disposition_bytes = bytes(header_value)
        header_name.clear()
        header_value.clear()

    def on_headers_finished() -> None:
        nonlocal in_file_part, raw_filename
        if disposition_bytes is None:
            raise _BadMultipart("missing content-disposition header")
        part_name, filename = _parse_content_disposition(disposition_bytes)
        if part_name != "file":
            raise _BadMultipart("unexpected part name")
        raw_filename = filename
        in_file_part = True

    def on_part_data(data: bytes, start: int, end: int) -> None:
        if in_file_part:
            file_buffer.extend(data[start:end])

    def on_part_end() -> None:
        nonlocal in_file_part, file_part_ended
        if in_file_part:
            file_part_ended = True
            in_file_part = False

    def on_end() -> None:
        nonlocal parser_ended
        parser_ended = True

    try:
        parser = MultipartParser(
            boundary,
            callbacks={
                "on_part_begin": on_part_begin,
                "on_header_begin": on_header_begin,
                "on_header_field": on_header_field,
                "on_header_value": on_header_value,
                "on_header_end": on_header_end,
                "on_headers_finished": on_headers_finished,
                "on_part_data": on_part_data,
                "on_part_end": on_part_end,
                "on_end": on_end,
            },
        )
    except (FormParserError, ValueError):
        raise SandboxRefusal(422, "bad_request") from None

    total_bytes = 0
    try:
        async for chunk in stream:
            if not chunk:
                continue
            total_bytes += len(chunk)
            if total_bytes > max_bytes:
                raise SandboxRefusal(413, "file_too_large")
            parser.write(chunk)
        parser.finalize()
    except (_BadMultipart, MultipartParseError, FormParserError):
        raise SandboxRefusal(422, "bad_request") from None

    if part_count != 1 or not file_part_ended or not parser_ended:
        raise SandboxRefusal(422, "bad_request")

    data = bytes(file_buffer)
    file_buffer.clear()
    return ParsedUpload(filename=raw_filename, data=data)


# --- Steps 5 to 8: Contained child PDF reader -----------------------------------------------


def read_pdf(
    data: bytes,
    pages_used: int,
    max_pages_per_file: int,
    max_pages_total: int,
    max_chars_per_page: int,
) -> tuple[str, int, int, bool] | tuple[str, str]:
    """Read and validate PDF bytes inside the child process in R-SBX-03 order."""
    # Silence pypdf warnings in the child so malformed visitor PDFs never echo fragments to logs.
    logging.getLogger("pypdf").setLevel(logging.CRITICAL + 1)
    from pypdf import PdfReader

    try:
        with PdfReader(io.BytesIO(data)) as reader:
            if reader.is_encrypted:
                return ("error", "not_pdf")
            page_count = len(reader.pages)
            if page_count > max_pages_per_file:
                return ("error", "too_many_pages")
            if pages_used + page_count > max_pages_total:
                return ("error", "page_budget")
            char_count = 0
            has_text = False
            for page in reader.pages:
                text = page.extract_text() or ""
                if len(text) > max_chars_per_page:
                    return ("error", "page_too_long")
                char_count += len(text)
                if not has_text and text.strip():
                    has_text = True
            return ("ok", page_count, char_count, has_text)
    except Exception:
        return ("error", "not_pdf")


# Looked up on each upload so tests can substitute a slow reader.
PDF_READER: Callable[..., Any] = read_pdf


def _child_entry(
    conn: Connection,
    reader: Callable[..., Any],
    data: bytes,
    pages_used: int,
    max_pages_per_file: int,
    max_pages_total: int,
    max_chars_per_page: int,
) -> None:
    try:
        result = reader(
            data,
            pages_used,
            max_pages_per_file,
            max_pages_total,
            max_chars_per_page,
        )
        conn.send(result)
    except BaseException:
        try:
            conn.send(("error", "not_pdf"))
        except OSError:
            pass
    finally:
        try:
            conn.close()
        except OSError:
            pass


def read_pdf_contained(
    data: bytes,
    *,
    pages_used: int,
    max_pages_per_file: int,
    max_pages_total: int,
    max_chars_per_page: int,
    timeout_seconds: float,
) -> PdfStats:
    """Run `PDF_READER` in a spawned child process with a hard wall-clock timeout (R-SBX-06)."""
    reader = PDF_READER
    ctx = multiprocessing.get_context("spawn")
    parent_conn, child_conn = ctx.Pipe(duplex=False)
    process = ctx.Process(
        target=_child_entry,
        args=(
            child_conn,
            reader,
            data,
            pages_used,
            max_pages_per_file,
            max_pages_total,
            max_chars_per_page,
        ),
    )
    started = False
    try:
        process.start()
        started = True
        deadline = time.monotonic() + timeout_seconds
        # Close the parent's copy of the write end so a dead child triggers immediate EOF.
        child_conn.close()
        remaining = max(0.0, deadline - time.monotonic())
        ready = parent_conn.poll(remaining)
        if not ready:
            if process.is_alive():
                process.kill()
                process.join()
                raise SandboxRefusal(422, "parse_timeout")
            if not parent_conn.poll(0):
                raise SandboxRefusal(422, "not_pdf")
        try:
            payload = parent_conn.recv()
        except (EOFError, OSError):
            raise SandboxRefusal(422, "not_pdf") from None
        # Let a finished child exit cleanly within the remaining timeout before kill runs.
        grace = max(0.0, deadline - time.monotonic())
        if grace > 0:
            process.join(timeout=grace)
    finally:
        child_conn.close()
        parent_conn.close()
        if started:
            if process.is_alive():
                process.kill()
            process.join()
        process.close()

    if (
        isinstance(payload, tuple)
        and len(payload) == 4
        and payload[0] == "ok"
        and type(payload[1]) is int
        and type(payload[2]) is int
        and type(payload[3]) is bool
    ):
        return PdfStats(page_count=payload[1], char_count=payload[2], has_text=payload[3])
    if (
        isinstance(payload, tuple)
        and len(payload) == 2
        and payload[0] == "error"
        and isinstance(payload[1], str)
    ):
        raise SandboxRefusal(422, payload[1])
    raise SandboxRefusal(422, "not_pdf")


def validate_pdf_bytes(
    data: bytes,
    *,
    pages_used: int,
    chars_used: int,
    max_pages_per_file: int,
    max_pages_total: int,
    max_chars_per_page: int,
    max_chars_total: int,
    parse_timeout_seconds: float,
) -> PdfStats:
    """Acquire `PDF_LOCK` without waiting and run steps 6 to 8 (R-SBX-03, R-SBX-06)."""
    if not PDF_LOCK.acquire(blocking=False):
        raise SandboxRefusal(429, "busy", retry_after=math.ceil(parse_timeout_seconds))
    try:
        stats = read_pdf_contained(
            data,
            pages_used=pages_used,
            max_pages_per_file=max_pages_per_file,
            max_pages_total=max_pages_total,
            max_chars_per_page=max_chars_per_page,
            timeout_seconds=parse_timeout_seconds,
        )
        if not stats.has_text:
            raise SandboxRefusal(422, "no_text")
        if chars_used + stats.char_count > max_chars_total:
            raise SandboxRefusal(422, "text_budget")
        return stats
    finally:
        PDF_LOCK.release()


# --- Database and storage helpers (app-role connection supplied by app.main) -----------------


def _utc_iso(value: datetime) -> str:
    return value.astimezone(UTC).isoformat()


def create_sandbox(
    connection: Any,
    *,
    tenant_id: uuid.UUID,
    visitor_id: uuid.UUID,
    locale: str,
    ttl_hours: int,
) -> CreatedSandbox:
    """Insert a new sandbox tenant row in the caller's scoped app-role transaction."""
    public_key = f"{PUBLIC_KEY_PREFIX}{secrets.token_urlsafe(PUBLIC_KEY_RANDOM_BYTES)}"
    slug = f"sbx-{tenant_id.hex}"
    row = connection.execute(
        """
        INSERT INTO tenant (
            id, slug, name, kind, default_locale, modules, public_key,
            allowed_origins, llm_profile, owner_visitor_id, expires_at
        )
        VALUES (
            %s, %s, 'Trial', 'sandbox', %s, '{}'::jsonb, %s,
            '{}', NULL, %s, now() + make_interval(hours => %s)
        )
        RETURNING expires_at
        """,
        (tenant_id, slug, locale, public_key, visitor_id, ttl_hours),
    ).fetchone()
    expires_at = row[0]
    return CreatedSandbox(key=public_key, expires_at=_utc_iso(expires_at))


def get_sandbox_status(
    connection: Any,
    *,
    tenant_id: uuid.UUID,
    visitor_id: uuid.UUID,
    key: str,
    max_files: int,
    max_pages_total: int,
    max_chars_total: int,
) -> SandboxStatus:
    """Return a trial's files (oldest first) and budget, or raise `SandboxNotFoundError`."""
    tenant_row = connection.execute(
        """
        SELECT expires_at
        FROM tenant
        WHERE id = %s
          AND kind = 'sandbox'
          AND owner_visitor_id = %s
          AND expires_at > now()
        """,
        (tenant_id, visitor_id),
    ).fetchone()
    if tenant_row is None:
        raise SandboxNotFoundError

    rows = connection.execute(
        """
        SELECT id, title, status, failure_reason, page_count, char_count, created_at
        FROM document
        WHERE tenant_id = %s
        ORDER BY created_at, id
        """,
        (tenant_id,),
    ).fetchall()

    files = [
        SandboxFileItem(
            id=str(doc_id),
            title=title,
            status=status,
            failure_reason=failure_reason,
            page_count=page_count,
            char_count=char_count,
            created_at=_utc_iso(created_at),
        )
        for doc_id, title, status, failure_reason, page_count, char_count, created_at in rows
    ]
    pages_used = sum(item.page_count or 0 for item in files)
    chars_used = sum(item.char_count or 0 for item in files)
    return SandboxStatus(
        key=key,
        expires_at=_utc_iso(tenant_row[0]),
        files=files,
        budget={
            "files": {"used": len(files), "max": max_files},
            "pages": {"used": pages_used, "max": max_pages_total},
            "chars": {"used": chars_used, "max": max_chars_total},
        },
    )


def load_sandbox_budget(
    connection: Any,
    *,
    tenant_id: uuid.UUID,
    visitor_id: uuid.UUID,
) -> TrialBudget:
    """Verify trial ownership and active status, then snapshot current document totals."""
    owned = connection.execute(
        """
        SELECT 1
        FROM tenant
        WHERE id = %s
          AND kind = 'sandbox'
          AND owner_visitor_id = %s
          AND expires_at > now()
        """,
        (tenant_id, visitor_id),
    ).fetchone()
    if owned is None:
        raise SandboxNotFoundError

    files_used, pages_used, chars_used = connection.execute(
        """
        SELECT COUNT(*), COALESCE(SUM(page_count), 0), COALESCE(SUM(char_count), 0)
        FROM document
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    ).fetchone()
    return TrialBudget(
        files_used=int(files_used),
        pages_used=int(pages_used),
        chars_used=int(chars_used),
    )


def store_sandbox_document(
    connection: Any,
    *,
    tenant_id: uuid.UUID,
    visitor_id: uuid.UUID,
    data_dir: Path,
    data: bytes,
    title: str,
    page_count: int,
    char_count: int,
    max_files: int,
    max_pages_total: int,
    max_chars_total: int,
    global_upload_chars_per_day: int,
) -> StoredDocument:
    """Run steps 9 to 11 in one transaction: lock tenant, re-check budgets, reserve and store."""
    # Lock order across transactions: tenant -> usage_counter -> document.
    locked = connection.execute(
        """
        SELECT id
        FROM tenant
        WHERE id = %s
          AND kind = 'sandbox'
          AND owner_visitor_id = %s
          AND expires_at > now()
        FOR UPDATE
        """,
        (tenant_id, visitor_id),
    ).fetchone()
    if locked is None:
        connection.rollback()
        raise SandboxNotFoundError

    files_used, pages_used, chars_used = connection.execute(
        """
        SELECT COUNT(*), COALESCE(SUM(page_count), 0), COALESCE(SUM(char_count), 0)
        FROM document
        WHERE tenant_id = %s
        """,
        (tenant_id,),
    ).fetchone()
    if int(files_used) >= max_files:
        connection.rollback()
        raise SandboxRefusal(422, "too_many_files")
    if int(pages_used) + page_count > max_pages_total:
        connection.rollback()
        raise SandboxRefusal(422, "page_budget")
    if int(chars_used) + char_count > max_chars_total:
        connection.rollback()
        raise SandboxRefusal(422, "text_budget")

    # Step 10: global daily extracted-character budget (guard first row of the UTC day too).
    if char_count > global_upload_chars_per_day:
        connection.rollback()
        raise SandboxRefusal(429, "limit_reached")
    day_start = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
    reserved = connection.execute(
        """
        INSERT INTO usage_counter (scope, key, window_start, count)
        VALUES (%s, 'day', %s, %s)
        ON CONFLICT (scope, key, window_start) DO UPDATE
        SET count = usage_counter.count + EXCLUDED.count
        WHERE usage_counter.count::bigint + EXCLUDED.count::bigint <= %s::bigint
        RETURNING count
        """,
        (UPLOAD_CHARS_SCOPE, day_start, char_count, global_upload_chars_per_day),
    ).fetchone()
    if reserved is None:
        connection.rollback()
        raise SandboxRefusal(429, "limit_reached")

    # Step 11: exclusive write to <DATA_DIR>/<tenant_id>/<document_id>.pdf, close before insert.
    document_id = uuid.uuid4()
    relative_path = f"{tenant_id}/{document_id}.pdf"
    sha256 = hashlib.sha256(data).hexdigest()

    created = False
    destination: Path | None = None
    try:
        root = data_dir.resolve()
        tenant_dir = (data_dir / str(tenant_id)).resolve()
        if not tenant_dir.is_relative_to(root):
            raise OSError("tenant folder escapes data_dir")
        destination = tenant_file(data_dir, tenant_id, relative_path)
        destination.parent.mkdir(parents=True, exist_ok=True)
        if not destination.parent.resolve().is_relative_to(root):
            raise OSError("tenant folder escapes data_dir")
        with destination.open("xb") as handle:
            created = True
            handle.write(data)
    except (OSError, ValueError) as exc:
        if created and destination is not None:
            try:
                destination.unlink(missing_ok=True)
            except OSError:
                pass
        connection.rollback()
        raise SandboxRefusal(
            503,
            "storage_unavailable",
            log_detail=type(exc).__name__,
        ) from None

    try:
        connection.execute(
            """
            INSERT INTO document (
                id, tenant_id, title, source_type, source_url, revision,
                effective_date, sha256, page_count, char_count, language,
                status, file_path
            )
            VALUES (
                %s, %s, %s, 'pdf', NULL, NULL,
                NULL, %s, %s, %s, NULL,
                'pending', %s
            )
            """,
            (
                document_id,
                tenant_id,
                title,
                sha256,
                page_count,
                char_count,
                relative_path,
            ),
        )
        connection.commit()
    except BaseException:
        try:
            destination.unlink(missing_ok=True)
        except OSError:
            pass
        try:
            connection.rollback()
        except Exception:
            pass
        raise

    return StoredDocument(
        id=str(document_id),
        title=title,
        status="pending",
        page_count=page_count,
        char_count=char_count,
    )
