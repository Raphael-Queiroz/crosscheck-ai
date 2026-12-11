"""Implementer unit tests for T-033a worker settings and redacted worker logging (no Postgres)."""

import logging
import threading

import pytest
from pydantic import ValidationError

from app.config import WorkerSettings
from app.ingest import run_worker

SECRET_PW = "maint_super_secret_pw_987"
MAINT_URL = f"postgresql://maintenance:{SECRET_PW}@db:5432/crosscheck"
APP_PW = "app_super_secret_pw_654"
APP_URL = f"postgresql://app:{APP_PW}@db:5432/crosscheck"


def test_worker_settings_repr_hides_maintenance_url():
    ws = WorkerSettings(database_url_maintenance=MAINT_URL, worker_poll_seconds=1.5)

    assert WorkerSettings.model_fields["database_url_maintenance"].repr is False
    for text in (repr(ws), str(ws)):
        assert MAINT_URL not in text
        assert SECRET_PW not in text


@pytest.mark.parametrize(
    "bad_poll",
    [False, "", "   ", "abc", -0.001, threading.TIMEOUT_MAX + 1, 1e308],
    ids=["false", "empty", "blank", "alpha", "neg", "above_timeout_max", "huge"],
)
def test_worker_settings_rejects_poll_seconds_edge_values_without_leaking_url(bad_poll):
    with pytest.raises(ValidationError) as raised:
        WorkerSettings(database_url_maintenance=MAINT_URL, worker_poll_seconds=bad_poll)

    text = str(raised.value)
    assert "worker_poll_seconds" in text
    assert MAINT_URL not in text
    assert SECRET_PW not in text


def test_worker_settings_accepts_timeout_max_boundary():
    ws = WorkerSettings(
        database_url_maintenance=MAINT_URL, worker_poll_seconds=threading.TIMEOUT_MAX
    )
    assert ws.worker_poll_seconds == threading.TIMEOUT_MAX


def test_run_worker_rejects_poll_seconds_above_timeout_max():
    class DummyIngestor:
        def recover_interrupted(self):
            return 0

        def run_once(self):
            return False

    with pytest.raises(ValueError, match="poll_seconds"):
        run_worker(DummyIngestor(), threading.Event(), poll_seconds=threading.TIMEOUT_MAX + 1)


def test_run_worker_redacts_both_urls_and_omits_traceback(caplog):
    stop = threading.Event()
    calls = 0

    class LeakyIngestor:
        maintenance_conninfo = MAINT_URL
        app_conninfo = APP_URL

        def recover_interrupted(self):
            raise RuntimeError(f"cannot reach {MAINT_URL} (pw={SECRET_PW})")

        def run_once(self):
            nonlocal calls
            calls += 1
            stop.set()
            raise OSError(f"connection reset on {APP_URL} and {MAINT_URL}")

    with caplog.at_level(logging.ERROR, logger="app.ingest"):
        run_worker(LeakyIngestor(), stop, poll_seconds=0.01)

    assert calls == 1
    assert len(caplog.records) == 2
    for record in caplog.records:
        assert record.levelno == logging.ERROR
        assert record.exc_info is None
        message = record.getMessage()
        assert "***" in message
        for secret in (MAINT_URL, SECRET_PW, APP_URL, APP_PW):
            assert secret not in message
    assert "RuntimeError:" in caplog.records[0].getMessage()
    assert "OSError:" in caplog.records[1].getMessage()
