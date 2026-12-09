"""Implementer tests for app.files (T-026a): token parsing edges, url signing, log filter."""

import logging
import uuid
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.files import RedactFileTokens, read_file_token, sign_file_token, signed_url
from app.visitors import issue_token

SECRET = "unit-secret"
TENANT = uuid.UUID("6f1c2d3e-4b5a-4c6d-8e7f-0a1b2c3d4e5f")
DOCUMENT = uuid.UUID("0a1b2c3d-4e5f-4a6b-8c7d-9e0f1a2b3c4d")
EXPIRES = 2_000_000_000
REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def test_a_token_round_trips_until_its_expiry():
    token = sign_file_token(TENANT, DOCUMENT, SECRET, EXPIRES)

    assert read_file_token(token, DOCUMENT, SECRET, EXPIRES - 1) == TENANT
    assert read_file_token(token, DOCUMENT, SECRET, EXPIRES) is None
    assert read_file_token(token, DOCUMENT, "other-secret", EXPIRES - 1) is None


@pytest.mark.parametrize(
    "token",
    [
        "",
        "f1",
        "f1.a.b.c.d",
        f"v1.{TENANT}.{EXPIRES}.00",
        f"f1.not-a-uuid.{EXPIRES}.00",
        f"f1.{TENANT}.-5.00",
        f"f1.{TENANT}.١٢٣.00",  # non-ASCII digits pass str.isdigit()
        f"f1.{TENANT}.{EXPIRES}.é",
    ],
)
def test_malformed_tokens_are_refused_without_raising(token):
    assert read_file_token(token, DOCUMENT, SECRET, 0) is None


def test_a_visitor_token_signed_with_the_same_secret_is_refused():
    visitor = issue_token(TENANT, SECRET, EXPIRES)

    assert read_file_token(visitor, DOCUMENT, SECRET, 0) is None


def test_signed_url_keeps_the_page_fragment_and_works_without_one():
    url = f"/v1/documents/{DOCUMENT}/file"
    token = sign_file_token(TENANT, DOCUMENT, SECRET, EXPIRES)

    assert signed_url(url + "#page=7", TENANT, SECRET, EXPIRES) == f"{url}?t={token}#page=7"
    assert signed_url(url, TENANT, SECRET, EXPIRES) == f"{url}?t={token}"


def access_record(args):
    return logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "%s %s", args, None)


def test_the_log_filter_redacts_only_the_t_parameter():
    record = access_record(("GET", "/v1/documents/x/file?page=2&t=f1.secret.1.ab&b=1"))

    assert RedactFileTokens().filter(record) is True
    assert record.getMessage() == "GET /v1/documents/x/file?page=2&t=[redacted]&b=1"


def test_the_log_filter_leaves_other_lines_alone():
    plain = access_record(("GET", "/v1/assistants/pk_abc?x=1"))
    no_args = logging.LogRecord("uvicorn.access", logging.INFO, __file__, 1, "started", None, None)

    assert RedactFileTokens().filter(plain) and RedactFileTokens().filter(no_args)
    assert plain.getMessage() == "GET /v1/assistants/pk_abc?x=1"
    assert no_args.getMessage() == "started"


# --- Rework round 1 (AGY review) -------------------------------------------------------------


def test_an_expiry_too_long_for_int_is_refused_without_raising():
    # Python refuses int() on more than sys.get_int_max_str_digits() (4300) digits.
    token = f"f1.{TENANT}.{'9' * 5000}.00"

    assert read_file_token(token, DOCUMENT, SECRET, 0) is None


@pytest.mark.parametrize("name", ["t", "%74", "%2574"])
def test_the_log_filter_redacts_a_percent_encoded_t(name):
    token = sign_file_token(TENANT, DOCUMENT, SECRET, EXPIRES)
    record = access_record(("GET", f"/v1/documents/x/file?a=1&{name}={token}"))

    RedactFileTokens().filter(record)

    if name == "%2574":  # decodes to "%74", a different parameter: left as it is
        assert token in record.getMessage()
    else:
        assert token not in record.getMessage()
        assert record.getMessage() == f"GET /v1/documents/x/file?a=1&{name}=[redacted]"


@pytest.mark.parametrize("value", ["", "   ", ".", Path("")])
def test_a_blank_data_dir_is_refused(value, monkeypatch):
    with pytest.raises(ValidationError):
        Settings(**REQUIRED, data_dir=value)
    monkeypatch.setenv("DATA_DIR", "")
    with pytest.raises(ValidationError):
        Settings(**REQUIRED)
