import hashlib
import hmac
import time
import uuid
from datetime import date

TOKEN_VERSION = "v1"


def _sign(secret: str, message: str) -> str:
    return hmac.new(secret.encode(), message.encode(), hashlib.sha256).hexdigest()


def issue_token(visitor_id: uuid.UUID, secret: str, issued_at: int) -> str:
    """Visitor token `v1.<visitor id>.<issued at>.<HMAC>` (architecture section 6)."""
    payload = f"{TOKEN_VERSION}.{visitor_id}.{issued_at}"
    return f"{payload}.{_sign(secret, payload)}"


def verify_token(
    token: str, secret: str, *, max_age_seconds: int | None = None, now: int | None = None
) -> uuid.UUID | None:
    """The visitor id of a well-formed token signed with `secret`, otherwise None.

    With `max_age_seconds`, the token is valid only while `now - issued_at < max_age_seconds`.
    """
    # compare_digest raises on non-ASCII str, and some non-ASCII digits pass isdigit().
    if not token.isascii():
        return None
    parts = token.split(".")
    if len(parts) != 4 or parts[0] != TOKEN_VERSION or not parts[2].isdigit():
        return None
    try:
        visitor_id = uuid.UUID(parts[1])
    except ValueError:
        return None
    expected = _sign(secret, ".".join(parts[:3]))
    if not hmac.compare_digest(expected, parts[3]):
        return None
    if max_age_seconds is not None:
        current = int(time.time()) if now is None else now
        if current - int(parts[2]) >= max_age_seconds:
            return None
    return visitor_id


def hash_ip(ip: str, secret: str, day: date) -> str:
    """Keyed hash of an IP address; the key changes every UTC day (R-ABU-03)."""
    day_key = _sign(secret, f"ip-hash:{day.isoformat()}")
    return _sign(day_key, ip)
