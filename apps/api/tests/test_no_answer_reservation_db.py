"""Postgres-backed implementer tests for T-021b (uses the real `db` fixture and PgUsageStore)."""

import threading
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from app.providers import (
    MICRO_USD,
    LimitReached,
    PaidEmbedResting,
    PgUsageStore,
    ProviderError,
    TransportError,
)

from .provider_fakes import Clock, MemoryUsageStore, chat_ok, respond
from .test_providers import (
    COOLDOWN,
    ENV,
    MESSAGES,
    SCHEMA,
    keys_used,
    layer,
    settings,
    slot,
)

T0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)


@pytest.fixture
def store(db):
    with psycopg.connect(db.admin) as connection:
        connection.execute("DELETE FROM usage_counter")
    return PgUsageStore(lambda: psycopg.connect(db.app))


def _measure_answer_reservation(paid_slot=None) -> int:
    probe_store = MemoryUsageStore()
    clock = Clock(T0)
    probe, _ = layer(
        settings([paid_slot or slot("p", paid=True)]),
        lambda *_: respond(200, {"choices": []}),
        store=probe_store,
        clock=clock,
    )
    probe.generate(MESSAGES, SCHEMA)
    reserved = probe_store.paid_spent_micro_usd(clock())
    assert reserved > 0
    return reserved


def _measure_embed_reservation(texts: list[str]) -> int:
    probe_store = MemoryUsageStore()
    clock = Clock(T0)
    probe, _ = layer(
        settings([slot("a")]),
        lambda *_: respond(200, b"{"),
        store=probe_store,
        clock=clock,
    )
    with pytest.raises(ProviderError):
        probe.embed_documents(texts)
    reserved = probe_store.paid_spent_micro_usd(clock())
    assert reserved > 0
    return reserved


def test_pg_paid_answer_no_answer_keeps_reservation_blocks_at_cap_and_resets_next_day(store):
    reserved = _measure_answer_reservation()
    cap_micro = reserved + reserved // 2
    clock = Clock(T0)
    calls = 0

    def handler(*_):
        nonlocal calls
        calls += 1
        if calls == 1:
            raise TransportError("TimeoutError")
        return chat_ok("{}", prompt_tokens=100, completion_tokens=50)

    providers_, transport = layer(
        settings([slot("p", paid=True)], paid_daily_cap_usd=cap_micro / MICRO_USD),
        handler,
        store=store,
        clock=clock,
    )

    first = providers_.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)
    blocked = providers_.generate(MESSAGES, SCHEMA)

    assert (first.outcome, blocked.outcome) == ("error", "limit_reached")
    assert len(transport.calls) == 1
    assert store.paid_spent_micro_usd(T0) == reserved
    assert store.paid_spent_micro_usd(T0) <= cap_micro

    # Next UTC day starts fresh while the prior day's counter keeps its kept reservation.
    clock.current = T0 + timedelta(days=1)
    next_day = providers_.generate(MESSAGES, SCHEMA)
    assert next_day.outcome == "ok"
    assert store.paid_spent_micro_usd(T0) == reserved
    assert store.paid_spent_micro_usd(clock()) > 0


def test_pg_paid_embedding_no_answer_keeps_reservation_while_http_error_releases(store):
    batch = ["postgres batch chunk text " * 4]
    reserved = _measure_embed_reservation(batch)
    cap_micro = reserved + reserved // 2
    clock = Clock(T0)
    responses: list[object] = [respond(503, {}), TransportError("ConnectionResetError")]

    def handler(*_):
        item = responses.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    providers_, transport = layer(
        settings([slot("a")], paid_daily_cap_usd=cap_micro / MICRO_USD),
        handler,
        store=store,
        clock=clock,
    )

    # HTTP 503 releases its reservation in Postgres.
    with pytest.raises(ProviderError):
        providers_.embed_documents(batch)
    assert store.paid_spent_micro_usd(T0) == 0

    # TransportError keeps its reservation in Postgres.
    with pytest.raises(ProviderError):
        providers_.embed_documents(batch)
    assert store.paid_spent_micro_usd(T0) == reserved

    # Next batch after cooldown is blocked by the daily cap (not the rest) without a provider call.
    clock.advance(COOLDOWN + 1)
    with pytest.raises(LimitReached) as raised:
        providers_.embed_documents(batch)
    assert not isinstance(raised.value, PaidEmbedResting)
    assert len(transport.calls) == 2
    assert store.paid_spent_micro_usd(T0) == reserved
    assert store.paid_spent_micro_usd(T0) <= cap_micro


def test_pg_embed_query_free_to_paid_no_answer_persists_and_blocks_next(store):
    question = "Question text that reserves paid budget in Postgres " * 4
    reserved = _measure_embed_reservation([question])
    cap_micro = reserved + reserved // 2
    clock = Clock(T0)

    def handler(*_):
        raise TransportError("TimeoutError")

    providers_, transport = layer(
        settings([slot("a")], paid_daily_cap_usd=cap_micro / MICRO_USD),
        handler,
        store=store,
        clock=clock,
    )

    with pytest.raises(ProviderError):
        providers_.embed_query(question)
    clock.advance(COOLDOWN + 1)
    with pytest.raises(LimitReached) as raised:
        providers_.embed_query(question)
    assert not isinstance(raised.value, PaidEmbedResting)

    assert keys_used(transport) == [
        ENV["EMBED_API_KEY"],
        ENV["EMBED_PAID_API_KEY"],
        ENV["EMBED_API_KEY"],
    ]
    assert store.paid_spent_micro_usd(T0) == reserved
    assert store.paid_spent_micro_usd(T0) <= cap_micro


def test_pg_concurrent_paid_answer_no_answers_never_exceed_daily_cap(store):
    worker_count = 6
    allowed = 3
    paid_slots = [
        slot(f"p{i}", paid=True).model_copy(update={"api_key_env": "KEY_P"})
        for i in range(worker_count)
    ]
    reserved = _measure_answer_reservation(paid_slots[0])
    cap_micro = allowed * reserved + reserved // 2
    clock = Clock(T0)

    def handler(*_):
        raise TransportError("TimeoutError")

    providers_, transport = layer(
        settings(paid_slots, paid_daily_cap_usd=cap_micro / MICRO_USD),
        handler,
        store=store,
        clock=clock,
    )

    barrier = threading.Barrier(worker_count, timeout=5)
    outcomes: list[str] = []
    errors: list[BaseException] = []

    def worker(worker_slot):
        try:
            barrier.wait()
            result = providers_.generate(MESSAGES, SCHEMA, slots=[worker_slot])
            outcomes.append(result.outcome)
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(s,)) for s in paid_slots]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert outcomes.count("error") == allowed
    assert outcomes.count("limit_reached") == worker_count - allowed
    assert len(transport.calls) == allowed
    assert store.paid_spent_micro_usd(T0) == allowed * reserved
    assert store.paid_spent_micro_usd(T0) <= cap_micro


def test_pg_concurrent_paid_embedding_no_answers_never_exceed_daily_cap(store):
    worker_count = 6
    allowed = 3
    batch = ["concurrent indexing chunk text " * 4]
    reserved = _measure_embed_reservation(batch)
    cap_micro = allowed * reserved + reserved // 2
    clock = Clock(T0)
    config = settings([slot("a")], paid_daily_cap_usd=cap_micro / MICRO_USD)

    def handler(*_):
        raise TransportError("TimeoutError")

    # Separate ProviderLayer per thread over the shared PgUsageStore so the paid-key rest does
    # not mask the Postgres daily-cap atomicity check.
    worker_pairs = [layer(config, handler, store=store, clock=clock) for _ in range(worker_count)]

    barrier = threading.Barrier(worker_count, timeout=5)
    outcomes: list[str] = []
    errors: list[BaseException] = []

    def worker(providers_):
        try:
            barrier.wait()
            try:
                providers_.embed_documents(batch)
            except ProviderError:
                outcomes.append("provider_error")
            except PaidEmbedResting as exc:
                errors.append(exc)
            except LimitReached:
                outcomes.append("limit_reached")
        except BaseException as exc:  # pragma: no cover - surfaced by assertion below
            errors.append(exc)

    threads = [threading.Thread(target=worker, args=(p,)) for p, _ in worker_pairs]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert outcomes.count("provider_error") == allowed
    assert outcomes.count("limit_reached") == worker_count - allowed
    assert sum(len(transport.calls) for _, transport in worker_pairs) == allowed
    assert store.paid_spent_micro_usd(T0) == allowed * reserved
    assert store.paid_spent_micro_usd(T0) <= cap_micro
