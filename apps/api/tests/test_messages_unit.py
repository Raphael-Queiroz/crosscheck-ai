"""Acceptance tests for T-026 without a database: worker loop, logs, settings, compose keys."""

import json
import logging
import sys
import threading
from pathlib import Path

import pytest
from pydantic import ValidationError

from app.config import Settings
from app.ingest import run_worker
from app.logs import JsonFormatter, tenant_scope

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}
TENANT = "6f1c2d3e-4b5a-4c6d-8e7f-0a1b2c3d4e5f"
COMPOSE = Path(__file__).parents[3] / "docker-compose.yml"


# --- Worker loop (D-025 point 7) -------------------------------------------------------------


class RecordingStop(threading.Event):
    """A stop event whose wait returns at once and records each timeout."""

    def __init__(self):
        super().__init__()
        self.waits: list[float] = []

    def wait(self, timeout=None):
        self.waits.append(timeout)
        return self.is_set()


class ScriptedIngestor:
    def __init__(self, stop, script):
        self.stop = stop
        self.script = list(script)
        self.recovered = 0
        self.runs = 0

    def recover_interrupted(self):
        self.recovered += 1
        return 0

    def run_once(self):
        self.runs += 1
        step = self.script.pop(0)
        if not self.script:
            self.stop.set()
        if isinstance(step, Exception):
            raise step
        return step


def test_the_worker_loop_survives_an_exception_and_keeps_going(caplog):
    stop = RecordingStop()
    ingestor = ScriptedIngestor(stop, [RuntimeError("database went away"), True, True])

    with caplog.at_level(logging.ERROR):
        run_worker(ingestor, stop, poll_seconds=5)

    assert ingestor.runs == 3
    # T-033a: the error is logged redacted and without a traceback.
    errors = [record for record in caplog.records if record.levelno == logging.ERROR]
    assert any("RuntimeError: database went away" in record.getMessage() for record in errors)
    assert not any(record.exc_info for record in errors)


def test_the_worker_loop_recovers_interrupted_documents_once_and_waits_when_idle():
    stop = RecordingStop()
    ingestor = ScriptedIngestor(stop, [True, False, RuntimeError("boom"), False])

    run_worker(ingestor, stop, poll_seconds=2.5)

    assert ingestor.recovered == 1
    assert ingestor.runs == 4
    # No wait after work was done; one wait after idle, after the error and after the last idle.
    assert stop.waits == [2.5, 2.5, 2.5]


# --- Logs (R-OPS-02) -------------------------------------------------------------------------


def record(message="question handled", **extra):
    log_record = logging.LogRecord("app.main", logging.INFO, __file__, 1, message, None, None)
    for key, value in extra.items():
        setattr(log_record, key, value)
    return log_record


def test_a_log_line_outside_a_tenant_has_no_tenant_id():
    line = json.loads(JsonFormatter().format(record()))

    assert line["message"] == "question handled"
    assert line["level"] == "INFO"
    assert line["logger"] == "app.main"
    assert "time" in line
    assert "tenant_id" not in line

    with tenant_scope(TENANT):
        assert json.loads(JsonFormatter().format(record()))["tenant_id"] == TENANT
    assert "tenant_id" not in json.loads(JsonFormatter().format(record()))


def test_a_log_record_with_a_tenant_in_extra_keeps_it():
    line = json.loads(JsonFormatter().format(record(tenant_id=TENANT)))

    assert line["tenant_id"] == TENANT

    try:
        raise ValueError("ingestion failed")
    except ValueError:
        failed = record("Ingestion failed", tenant_id=TENANT)
        failed.exc_info = sys.exc_info()
    line = json.loads(JsonFormatter().format(failed))
    assert "ValueError: ingestion failed" in line["exception"]
    assert "\n" not in JsonFormatter().format(failed)


# --- Settings (R-ABU-08, D-025 point 1) ------------------------------------------------------


def test_question_and_threshold_settings_have_their_defaults(monkeypatch):
    monkeypatch.delenv("QUESTION_MAX_CHARS", raising=False)
    monkeypatch.setenv("RETRIEVAL_MIN_SIMILARITY", "")

    settings = Settings(**REQUIRED)

    assert settings.question_max_chars == 500
    # An empty value means the default 0.60, not "threshold off" (D-033, T-029b).
    assert settings.retrieval_min_similarity == 0.60


@pytest.mark.parametrize(
    "override",
    [
        {"question_max_chars": 0},
        {"question_max_chars": -5},
        {"retrieval_min_similarity": 1.5},
        {"retrieval_min_similarity": -1.01},
    ],
)
def test_question_and_threshold_settings_are_validated(override):
    with pytest.raises(ValidationError):
        Settings(**REQUIRED, **override)
    assert Settings(**REQUIRED, retrieval_min_similarity=0.42).retrieval_min_similarity == 0.42


# --- docker-compose.yml (PLAN item from T-021) -----------------------------------------------


def api_service() -> str:
    text = COMPOSE.read_text(encoding="utf-8")
    return text.split("\n  api:\n", 1)[1].split("\n  web:\n", 1)[0]


API_KEYS = [
    "LLM_SLOTS",
    "LLM_PIN_SLOT",
    "LLM_SLOT_COOLDOWN_SECONDS",
    "LLM_REQUEST_TIMEOUT_SECONDS",
    "ANSWER_MAX_OUTPUT_TOKENS",
    "PAID_DAILY_CAP_USD",
    "PAID_MAX_REQUEST_USD",
    "EMBED_BASE_URL",
    "EMBED_MODEL",
    "EMBED_DIM",
    "EMBED_BATCH_SIZE",
    "EMBED_PAID_PRICE_IN",
    "EMBED_FREE_TEXTS_PER_MINUTE",
    "GLOBAL_EMBED_CALLS_PER_DAY",
    "GEMINI_FREE_API_KEY",
    "GEMINI_PAID_API_KEY",
    "GROQ_API_KEY",
    "EMBED_API_KEY",
    "EMBED_PAID_API_KEY",
    "RETRIEVAL_TOP_K",
    "RETRIEVAL_CANDIDATES",
    "RETRIEVAL_RRF_K",
    "RETRIEVAL_MIN_SIMILARITY",
    "QUESTION_MAX_CHARS",
]


@pytest.mark.parametrize("key", API_KEYS)
def test_the_api_container_receives_the_provider_and_route_keys(key):
    assert f"      {key}: ${{{key}" in api_service()


def test_the_api_container_gets_no_admin_credentials():
    # The maintenance URL is now passed for the worker (D-037 point 2, test_worker_config.py).
    assert "DATABASE_URL_ADMIN" not in api_service()
