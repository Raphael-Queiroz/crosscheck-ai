"""Secret redaction for error messages and CLI output."""

from urllib.parse import unquote, urlsplit

import psycopg
from psycopg.conninfo import conninfo_to_dict


def redact_text(text: str, *secrets: str) -> str:
    """Replace secrets, URL passwords, and libpq conninfo passwords with `***`, longest first."""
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
