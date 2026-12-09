"""Acceptance tests for T-021 that need Postgres: spending and free-key counters, tenant profile."""

import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest

from app.providers import PgUsageStore, ProviderSettings

ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"
T0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def store(db):
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM usage_counter")
    # The API runs as the app role, so the counters must work with its privileges.
    return PgUsageStore(lambda: psycopg.connect(db.app))


def test_tenant_has_an_optional_provider_profile_column(db):
    with psycopg.connect(db.admin) as connection:
        row = connection.execute(
            "SELECT data_type, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'tenant' AND column_name = 'llm_profile'"
        ).fetchone()

    assert row == ("jsonb", "YES")


def test_paid_reservation_respects_the_cap(store):
    assert store.reserve_paid(600, 1000, T0)
    assert not store.reserve_paid(500, 1000, T0)
    assert store.reserve_paid(400, 1000, T0)
    assert store.paid_spent_micro_usd(T0) == 1000


def test_paid_reservations_never_exceed_the_cap_under_concurrency(store):
    results = []

    def reserve():
        results.append(store.reserve_paid(100, 1000, T0))

    threads = [threading.Thread(target=reserve) for _ in range(20)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert results.count(True) == 10
    assert store.paid_spent_micro_usd(T0) == 1000


def test_paid_adjustment_corrects_a_reservation(store):
    store.reserve_paid(1500, 10_000, T0)
    store.adjust_paid(-700, T0)

    assert store.paid_spent_micro_usd(T0) == 800


def test_paid_spend_starts_again_each_utc_day(store):
    store.reserve_paid(1000, 1000, datetime(2026, 12, 9, 23, 59, 59, tzinfo=UTC))
    next_day = datetime(2026, 12, 10, 0, 0, 0, tzinfo=UTC)

    assert store.paid_spent_micro_usd(next_day) == 0
    assert store.reserve_paid(1000, 1000, next_day)


def test_free_embedding_minute_window_counts_the_last_60_seconds(store):
    def at(seconds):
        return T0 + timedelta(seconds=seconds)

    assert store.reserve_free_embed(1, per_day=100, per_minute=3, now=at(0))
    assert store.reserve_free_embed(1, per_day=100, per_minute=3, now=at(20))
    assert store.reserve_free_embed(1, per_day=100, per_minute=3, now=at(40))
    assert not store.reserve_free_embed(1, per_day=100, per_minute=3, now=at(50))
    assert store.reserve_free_embed(1, per_day=100, per_minute=3, now=at(61))


def test_free_embedding_daily_ceiling_starts_again_each_utc_day(store):
    assert store.reserve_free_embed(1, per_day=2, per_minute=100, now=T0)
    assert store.reserve_free_embed(1, per_day=2, per_minute=100, now=T0 + timedelta(minutes=5))
    assert not store.reserve_free_embed(
        1, per_day=2, per_minute=100, now=T0 + timedelta(minutes=10)
    )
    assert store.reserve_free_embed(1, per_day=2, per_minute=100, now=T0 + timedelta(days=1))


def test_every_provider_setting_is_listed_in_env_example():
    listed = {
        line.split("=", 1)[0].strip()
        for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines()
        if "=" in line and not line.lstrip().startswith("#")
    }

    missing = {name.upper() for name in ProviderSettings.model_fields} - listed

    assert not missing, f".env.example is missing: {sorted(missing)}"
