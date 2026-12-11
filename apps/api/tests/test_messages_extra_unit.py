"""Unit tests for T-026 branches, limits and edge cases (no database)."""

import json
import logging
import math
import sys
import threading
import uuid
from decimal import Decimal
from pathlib import Path

import pytest
from fastapi import HTTPException
from pydantic import ValidationError

from app import main
from app.config import Settings, get_settings
from app.ingest import run_worker
from app.logs import JsonFormatter, configure_logging, tenant_scope
from app.providers import Generation, PgUsageStore, ProviderLayer, Slot

REPO_ROOT = Path(__file__).resolve().parents[3]
ENV_EXAMPLE = REPO_ROOT / ".env.example"
COMPOSE = REPO_ROOT / "docker-compose.yml"

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def make_record(message: str = "event", **extra: object) -> logging.LogRecord:
    record = logging.LogRecord("app.main", logging.INFO, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(record, key, value)
    return record


# --- Logs ------------------------------------------------------------------------------------


def test_nested_tenant_scopes_restore_outer_tenant_and_recover_from_exceptions():
    outer = uuid.uuid4()
    inner = uuid.uuid4()
    formatter = JsonFormatter()

    assert "tenant_id" not in json.loads(formatter.format(make_record()))
    with tenant_scope(outer):
        assert json.loads(formatter.format(make_record()))["tenant_id"] == str(outer)
        with pytest.raises(RuntimeError), tenant_scope(inner):
            assert json.loads(formatter.format(make_record()))["tenant_id"] == str(inner)
            raise RuntimeError("boom")
        assert json.loads(formatter.format(make_record()))["tenant_id"] == str(outer)
    assert "tenant_id" not in json.loads(formatter.format(make_record()))


@pytest.mark.parametrize("empty_value", [None, ""])
def test_tenant_scope_treats_none_and_empty_as_unset(empty_value):
    outer = uuid.uuid4()
    formatter = JsonFormatter()

    with tenant_scope(outer), tenant_scope(empty_value):
        assert "tenant_id" not in json.loads(formatter.format(make_record()))


def test_extra_tenant_id_takes_precedence_over_context_scope():
    scoped = str(uuid.uuid4())
    explicit = str(uuid.uuid4())
    formatter = JsonFormatter()

    with tenant_scope(scoped):
        line = json.loads(formatter.format(make_record(tenant_id=explicit)))

    assert line["tenant_id"] == explicit


def test_empty_exc_info_tuple_omits_exception_and_multiline_message_stays_one_line():
    formatter = JsonFormatter()
    record = make_record("first line\nsecond line")
    record.exc_info = (None, None, None)

    formatted = formatter.format(record)

    assert "\n" not in formatted
    parsed = json.loads(formatted)
    assert parsed["message"] == "first line\nsecond line"
    assert "exception" not in parsed


def test_configure_logging_is_idempotent_and_keeps_existing_handlers():
    root = logging.getLogger()
    sentinel = logging.NullHandler()
    root.addHandler(sentinel)
    try:
        before = sum(isinstance(h.formatter, JsonFormatter) for h in root.handlers)
        configure_logging()
        configure_logging()
        after = sum(isinstance(h.formatter, JsonFormatter) for h in root.handlers)
        assert sentinel in root.handlers
        assert after == max(before, 1)
    finally:
        root.removeHandler(sentinel)


# --- Settings and .env.example ---------------------------------------------------------------


# -1 turns the threshold off (D-033); its own tests are in test_threshold_default_unit.py.
@pytest.mark.parametrize("value", [-0.99, 0.0, 1.0])
def test_retrieval_min_similarity_accepts_boundary_values(value):
    settings = Settings(**REQUIRED, retrieval_min_similarity=value)

    assert settings.retrieval_min_similarity == value


def test_whitespace_retrieval_min_similarity_env_means_the_default(monkeypatch):
    monkeypatch.setenv("RETRIEVAL_MIN_SIMILARITY", "   ")

    settings = Settings(**REQUIRED)

    assert settings.retrieval_min_similarity == 0.60


@pytest.mark.parametrize("bad", [float("nan"), float("inf"), float("-inf"), True, False])
def test_retrieval_min_similarity_rejects_non_finite_and_bool(bad):
    with pytest.raises(ValidationError):
        Settings(**REQUIRED, retrieval_min_similarity=bad)


def test_question_max_chars_reads_env_override(monkeypatch):
    monkeypatch.setenv("QUESTION_MAX_CHARS", "120")

    settings = Settings(**REQUIRED)

    assert settings.question_max_chars == 120


def test_env_example_lists_question_and_threshold_keys_without_values():
    entries = {}
    for raw_line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if line and not line.startswith("#") and "=" in line:
            key, value = line.split("=", 1)
            entries[key.strip()] = value.strip()

    assert entries["QUESTION_MAX_CHARS"] == ""
    assert entries["RETRIEVAL_MIN_SIMILARITY"] == ""


# --- Worker loop -----------------------------------------------------------------------------


class RecordingStop(threading.Event):
    def __init__(self):
        super().__init__()
        self.waits: list[float] = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


@pytest.mark.parametrize("bad_poll", [0, -0.5, float("nan"), float("inf"), True, False])
def test_run_worker_rejects_invalid_poll_seconds(bad_poll):
    class DummyIngestor:
        def recover_interrupted(self):
            return 0

        def run_once(self):
            return False

    with pytest.raises(ValueError):
        run_worker(DummyIngestor(), threading.Event(), poll_seconds=bad_poll)


def test_run_worker_exits_immediately_when_already_stopped():
    stop = RecordingStop()
    stop.set()
    calls = []

    class DummyIngestor:
        def recover_interrupted(self):
            calls.append("recover")
            return 0

        def run_once(self):
            calls.append("run")
            return False

    run_worker(DummyIngestor(), stop, poll_seconds=1.0)

    assert calls == []
    assert stop.waits == []


def test_run_worker_survives_exception_in_recover_interrupted(caplog):
    stop = RecordingStop()
    runs = 0

    class FlakyRecoveryIngestor:
        def recover_interrupted(self):
            raise RuntimeError("db unavailable at startup")

        def run_once(self):
            nonlocal runs
            runs += 1
            stop.set()
            return True

    with caplog.at_level(logging.ERROR):
        run_worker(FlakyRecoveryIngestor(), stop, poll_seconds=3.0)

    assert runs == 1
    assert stop.waits == [3.0]
    assert any(
        record.levelno == logging.ERROR
        and "RuntimeError: db unavailable at startup" in record.getMessage()
        and record.exc_info is None
        for record in caplog.records
    )


def test_run_worker_skips_run_once_if_stopped_during_recovery():
    stop = RecordingStop()
    runs = 0

    class StoppingRecoveryIngestor:
        def recover_interrupted(self):
            stop.set()
            return 1

        def run_once(self):
            nonlocal runs
            runs += 1
            return False

    run_worker(StoppingRecoveryIngestor(), stop, poll_seconds=1.0)

    assert runs == 0
    assert stop.waits == []


# --- Route helpers and get_providers ---------------------------------------------------------


@pytest.mark.parametrize(
    "question",
    ["", "   \t\n ", "a" * 11, "\x00hello", "hel\x00lo", "hello\x00"],
)
def test_validate_question_rejects_invalid_inputs(question):
    with pytest.raises(HTTPException) as exc_info:
        main._validate_question(question, max_chars=10)

    assert exc_info.value.status_code == 422


def test_validate_question_accepts_exact_limit():
    main._validate_question("a" * 10, max_chars=10)


def test_summarize_usage_aggregates_retries_and_missing_fields():
    # Zero generations: tokens/slot/model are None, cost equals embedding cost.
    assert main._summarize_usage(0.000005, ()) == (
        None,
        None,
        Decimal("0.000005"),
        None,
        None,
    )

    # Two generations: sums reported tokens (including 0) and exact costs; picks last slot/model.
    first = Generation(
        outcome="ok",
        slot="free-gemini",
        model="gemini-3.5-flash-lite",
        content="bad",
        tokens_in=1000,
        tokens_out=0,
        cost_usd=0.0001,
    )
    second = Generation(
        outcome="ok",
        slot="free-groq",
        model="openai/gpt-oss-120b",
        content="ok",
        tokens_in=None,
        tokens_out=55,
        cost_usd=0.0002,
    )
    assert main._summarize_usage(0.000005, (first, second)) == (
        1000,
        55,
        Decimal("0.000305"),
        "free-groq",
        "openai/gpt-oss-120b",
    )

    # Retry hits limit_reached (no slot): keeps the slot and model of the last call that had one.
    limited = Generation(outcome="limit_reached")
    assert main._summarize_usage(0.000005, (first, limited)) == (
        1000,
        0,
        Decimal("0.000105"),
        "free-gemini",
        "gemini-3.5-flash-lite",
    )


def test_get_providers_builds_once_per_process(monkeypatch):
    slot = Slot(
        name="free-gemini",
        base_url="https://example.test/v1",
        model="gemini-3.5-flash-lite",
        api_key_env="GEMINI_FREE_API_KEY",
        paid=False,
        price_in=0,
        price_out=0,
    )
    env = {
        "DATABASE_URL": "postgresql://app@localhost/x",
        "SESSION_SECRET": "s",
        "TURNSTILE_SECRET": "t",
        "VISITOR_TOKEN_TTL_HOURS": "24",
        "LLM_SLOTS": json.dumps([slot.model_dump()]),
        "LLM_PIN_SLOT": "",
        "LLM_SLOT_COOLDOWN_SECONDS": "60",
        "LLM_REQUEST_TIMEOUT_SECONDS": "10",
        "EMBED_BASE_URL": "https://embed.example/v1",
        "EMBED_MODEL": "gemini-embedding-001",
        "EMBED_DIM": "768",
        "EMBED_PAID_PRICE_IN": "0.15",
    }
    for key, value in env.items():
        monkeypatch.setenv(key, value)
    get_settings.cache_clear()
    main.get_providers.cache_clear()
    try:
        first = main.get_providers()
        second = main.get_providers()
        assert isinstance(first, ProviderLayer)
        assert isinstance(first.store, PgUsageStore)
        assert first is second
        assert first.settings.embed_model == "gemini-embedding-001"
    finally:
        main.get_providers.cache_clear()
        get_settings.cache_clear()


# --- docker-compose.yml interpolation rules (spec check 2, answer a) -------------------------


def _api_env_lines() -> dict[str, str]:
    text = COMPOSE.read_text(encoding="utf-8")
    section = text.split("\n  api:\n", 1)[1].split("\n    ports:\n", 1)[0]
    env_block = section.split("\n    environment:\n", 1)[1]
    result = {}
    for line in env_block.splitlines():
        stripped = line.strip()
        if ":" in stripped:
            key, value = stripped.split(":", 1)
            result[key.strip()] = value.strip()
    return result


def test_docker_compose_api_uses_required_defaults_and_optional_syntax():
    env = _api_env_lines()

    required = [
        "LLM_SLOTS",
        "LLM_SLOT_COOLDOWN_SECONDS",
        "LLM_REQUEST_TIMEOUT_SECONDS",
        "EMBED_BASE_URL",
        "EMBED_MODEL",
        "EMBED_DIM",
        "EMBED_PAID_PRICE_IN",
    ]
    for key in required:
        assert env[key].startswith(f"${{{key}:?"), f"{key} must be required with :?"

    defaults = {
        "ANSWER_MAX_OUTPUT_TOKENS": "600",
        "PAID_DAILY_CAP_USD": "0.50",
        "PAID_MAX_REQUEST_USD": "0.01",
        "EMBED_BATCH_SIZE": "50",
        "EMBED_FREE_TEXTS_PER_MINUTE": "90",
        "GLOBAL_EMBED_CALLS_PER_DAY": "700",
        "RETRIEVAL_TOP_K": "8",
        "RETRIEVAL_CANDIDATES": "30",
        "RETRIEVAL_RRF_K": "60",
        "QUESTION_MAX_CHARS": "500",
        "RETRIEVAL_MIN_SIMILARITY": "0.60",
    }
    for key, default in defaults.items():
        assert env[key] == f"${{{key}:-{default}}}"

    optional = [
        "LLM_PIN_SLOT",
        "GEMINI_FREE_API_KEY",
        "GEMINI_PAID_API_KEY",
        "GROQ_API_KEY",
        "EMBED_API_KEY",
        "EMBED_PAID_API_KEY",
    ]
    for key in optional:
        assert env[key] == f"${{{key}:-}}"


def test_json_formatter_preserves_stdout_handler_and_exception_formatting():
    formatter = JsonFormatter()
    try:
        raise ZeroDivisionError("division by zero")
    except ZeroDivisionError:
        rec = make_record("failed")
        rec.exc_info = sys.exc_info()

    line = formatter.format(rec)
    data = json.loads(line)
    assert "ZeroDivisionError: division by zero" in data["exception"]
    assert math.isfinite(rec.created)
