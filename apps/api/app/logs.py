"""Structured JSON logging with per-tenant context (R-OPS-02, D-025 point 6)."""

import json
import logging
import sys
import uuid
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, datetime

_tenant_id: ContextVar[str | None] = ContextVar("tenant_id", default=None)


@contextmanager
def tenant_scope(tenant_id: uuid.UUID | str | None) -> Iterator[None]:
    """Bind `tenant_id` for the current execution context and restore the previous value on exit."""
    value = str(tenant_id) if tenant_id is not None else None
    if value == "":
        value = None
    token = _tenant_id.set(value)
    try:
        yield
    finally:
        _tenant_id.reset(token)


class JsonFormatter(logging.Formatter):
    """Formats every log record as one JSON line with optional `tenant_id` and `exception`."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, object] = {
            "time": datetime.fromtimestamp(record.created, tz=UTC).isoformat(),
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
        }
        record_tenant = getattr(record, "tenant_id", None)
        tenant_id = record_tenant if record_tenant is not None else _tenant_id.get()
        if tenant_id is not None:
            tenant_text = str(tenant_id)
            if tenant_text:
                payload["tenant_id"] = tenant_text
        if record.exc_info and (
            not isinstance(record.exc_info, tuple) or record.exc_info[0] is not None
        ):
            payload["exception"] = self.formatException(record.exc_info)
        elif record.exc_text:
            payload["exception"] = record.exc_text
        return json.dumps(payload, ensure_ascii=False)


def configure_logging(level: int = logging.INFO) -> None:
    """Install a JSON stdout handler on the root logger without removing existing handlers."""
    root = logging.getLogger()
    if not any(isinstance(handler.formatter, JsonFormatter) for handler in root.handlers):
        handler = logging.StreamHandler(sys.stdout)
        handler.setFormatter(JsonFormatter())
        root.addHandler(handler)
    root.setLevel(level)
