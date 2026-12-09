"""Signed links to tenant files (D-026) and the tenant-folder check (R-TEN-04)."""

import hashlib
import hmac
import logging
import re
import uuid
from pathlib import Path
from urllib.parse import unquote_plus

TOKEN_VERSION = "f1"
# Domain separation: a file signature can never equal a visitor-token signature.
_SIGNING_PREFIX = "file"
_QUERY_PARAMETER = re.compile(r"([?&])([^=&#\s]*)=([^&#\s]*)")


def _sign(secret: str, tenant_id: uuid.UUID, document_id: uuid.UUID, expires_at: int) -> str:
    message = f"{_SIGNING_PREFIX}|{tenant_id}|{document_id}|{expires_at}"
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def sign_file_token(
    tenant_id: uuid.UUID, document_id: uuid.UUID, secret: str, expires_at: int
) -> str:
    """Token `f1.<tenant id>.<expiry>.<HMAC>` for one document of one tenant."""
    signature = _sign(secret, tenant_id, document_id, expires_at)
    return f"{TOKEN_VERSION}.{tenant_id}.{expires_at}.{signature}"


def read_file_token(token: str, document_id: uuid.UUID, secret: str, now: int) -> uuid.UUID | None:
    """The tenant id of a valid, unexpired token for `document_id`; None for anything else."""
    # compare_digest raises on non-ASCII str, and some non-ASCII digits pass isdigit().
    if not token.isascii():
        return None
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != TOKEN_VERSION or not parts[2].isdigit():
        return None
    try:
        tenant_id = uuid.UUID(parts[1])
        expires_at = int(parts[2])  # raises past sys.get_int_max_str_digits()
    except ValueError:
        return None
    expected = _sign(secret, tenant_id, document_id, expires_at)
    if not hmac.compare_digest(expected, parts[3]) or now >= expires_at:
        return None
    return tenant_id


def signed_url(url: str, tenant_id: uuid.UUID, secret: str, expires_at: int) -> str:
    """`/v1/documents/{id}/file#page=N` -> `/v1/documents/{id}/file?t=<token>#page=N`."""
    path, hash_mark, fragment = url.partition("#")
    document_id = uuid.UUID(path.split("/")[3])
    token = sign_file_token(tenant_id, document_id, secret, expires_at)
    return f"{path}?t={token}{hash_mark}{fragment}"


def tenant_file(data_dir: Path, tenant_id: uuid.UUID, file_path: str) -> Path:
    """The absolute path of `file_path`; ValueError unless it lies inside `<data_dir>/<tenant>`."""
    relative = Path(file_path)
    if relative.is_absolute() or relative.drive or relative.root:
        raise ValueError(f"document file_path must be relative: {file_path!r}")
    tenant_dir = (data_dir / str(tenant_id)).resolve()
    resolved = (data_dir / relative).resolve()
    if not resolved.is_relative_to(tenant_dir):
        raise ValueError(f"document file_path escapes tenant directory: {file_path!r}")
    return resolved


def _redact_token(match: re.Match[str]) -> str:
    separator, name, value = match.groups()
    # uvicorn logs the raw query while Starlette decodes names: `%74=` is also `t`.
    if unquote_plus(name) == "t":
        value = "[redacted]"
    return f"{separator}{name}={value}"


class RedactFileTokens(logging.Filter):
    """Replaces the value of a `t` query parameter in uvicorn access lines (D-026 point 5)."""

    def filter(self, record: logging.LogRecord) -> bool:
        if isinstance(record.args, tuple):
            record.args = tuple(
                _QUERY_PARAMETER.sub(_redact_token, arg) if isinstance(arg, str) else arg
                for arg in record.args
            )
        return True
