"""Implementer unit tests for T-033a paid-embedding rest edge cases (fakes only)."""

import threading
from datetime import UTC, datetime, timedelta

import pytest

from app.providers import LimitReached, PaidEmbedResting, ProviderError, TransportError

from .provider_fakes import Clock, MemoryUsageStore, chat_ok, embed_ok, respond
from .test_paid_embed_rest import FREE_KEY, PAID_KEY, Script, by_key, ok
from .test_providers import COOLDOWN, EMBED_DIM, MESSAGES, SCHEMA, layer, settings, slot


def test_question_paid_fallback_no_answer_rests_embed_documents():
    store, clock = MemoryUsageStore(), Clock()
    free = Script(respond(429, {"error": {"message": "quota"}}))
    paid = Script(TransportError("TimeoutError"), ok)
    providers, _ = layer(settings([slot("a")]), by_key(free, paid), store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers.embed_query("How tight is the nut?")
    spent = store.paid_spent_micro_usd(clock())
    assert spent > 0

    clock.advance(COOLDOWN - 1)
    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["document chunk"])

    assert paid.keys == [PAID_KEY]
    assert store.paid_spent_micro_usd(clock()) == spent


def test_free_key_transport_error_alone_does_not_rest_paid_key():
    clock = Clock()
    free = Script(TransportError("TimeoutError"))
    paid = Script(ok)
    providers, _ = layer(settings([slot("a")]), by_key(free, paid), clock=clock)

    result = providers.embed_query("How tight is the nut?")
    vectors = providers.embed_documents(["document chunk"])

    assert result.key == "paid"
    assert len(vectors) == 1
    assert free.keys == [FREE_KEY]
    assert paid.keys == [PAID_KEY, PAID_KEY]


def test_paid_answer_slot_and_paid_embed_rests_are_independent():
    clock = Clock()

    def handler(url, headers, body):
        if url.endswith("/chat/completions"):
            if clock() == datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC):
                raise TransportError("TimeoutError")
            return chat_ok("{}")
        if clock() > datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC):
            raise TransportError("TimeoutError")
        return embed_ok(body, EMBED_DIM, prompt_tokens=10)

    # Even a slot name that resembles an internal paid-embed name cannot collide.
    named_paid = slot("_paid_embed", paid=True).model_copy(update={"api_key_env": "KEY_P"})
    providers, _ = layer(settings([named_paid]), handler, clock=clock)

    # Answer slot hits TransportError and rests; paid embedding still works immediately.
    assert providers.generate(MESSAGES, SCHEMA).outcome == "error"
    assert len(providers.embed_documents(["chunk 1"])) == 1

    # Advance past answer-slot rest; paid embedding hits TransportError and rests; answer works.
    clock.advance(COOLDOWN + 1)
    with pytest.raises(ProviderError):
        providers.embed_documents(["chunk 2"])
    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["chunk 3"])
    assert providers.generate(MESSAGES, SCHEMA).outcome == "ok"


def test_embed_query_uses_fresh_now_after_slow_free_call_past_rest_and_midnight():
    # (a) Paid rest expires while the free-key call is in flight: fallback must succeed.
    clock = Clock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    free = Script(respond(429, {}), clock=clock, call_seconds=5)
    paid = Script(TransportError("TimeoutError"), ok)
    providers, _ = layer(settings([slot("a")]), by_key(free, paid), clock=clock)

    with pytest.raises(ProviderError):
        providers.embed_documents(["seed rest"])
    clock.advance(COOLDOWN - 2)

    result = providers.embed_query("question crossing rest expiry")

    assert result.key == "paid"
    assert paid.keys == [PAID_KEY, PAID_KEY]

    # (b) Slow free-key call crosses 00:00 UTC: paid spend is booked on Day 2, not Day 1.
    day1 = datetime(2026, 12, 9, 23, 59, 58, tzinfo=UTC)
    day2 = datetime(2026, 12, 10, 0, 0, 3, tzinfo=UTC)
    store = MemoryUsageStore()
    midnight_clock = Clock(day1)
    free_midnight = Script(respond(429, {}), clock=midnight_clock, call_seconds=5)
    paid_midnight = Script(ok)
    providers_midnight, _ = layer(
        settings([slot("a")]),
        by_key(free_midnight, paid_midnight),
        store=store,
        clock=midnight_clock,
    )

    midnight_result = providers_midnight.embed_query("question crossing utc midnight")

    assert midnight_result.key == "paid"
    assert store.paid_spent_micro_usd(day1) == 0
    assert store.paid_spent_micro_usd(day2) > 0


def test_embed_documents_empty_list_succeeds_while_resting():
    clock = Clock()
    providers, transport = layer(
        settings([slot("a")]), Script(TransportError("TimeoutError"), ok), clock=clock
    )
    with pytest.raises(ProviderError):
        providers.embed_documents(["first"])

    assert providers.embed_documents([]) == []
    assert len(transport.calls) == 1


def test_multibatch_embed_documents_stops_when_rest_starts_between_batches():
    store, clock = MemoryUsageStore(), Clock()
    providers = None
    batches_seen: list[list[str]] = []

    def handler(url, headers, body):
        key = headers["Authorization"].removeprefix("Bearer ")
        if key == FREE_KEY:
            return respond(429, {})
        if body["input"] == ["concurrent question"]:
            raise TransportError("TimeoutError")
        batches_seen.append(body["input"])
        if len(batches_seen) == 1:
            assert providers is not None
            with pytest.raises(ProviderError):
                providers.embed_query("concurrent question")
        return embed_ok(body, EMBED_DIM, prompt_tokens=10)

    providers, _ = layer(
        settings([slot("a")], embed_batch_size=2), handler, store=store, clock=clock
    )

    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["c1", "c2", "c3", "c4"])

    assert batches_seen == [["c1", "c2"]]


def test_per_request_cap_raises_plain_limit_reached_not_resting():
    providers, transport = layer(settings([slot("a")], paid_max_request_usd=0), Script(ok))

    with pytest.raises(LimitReached) as raised:
        providers.embed_documents(["chunk"])

    assert not isinstance(raised.value, PaidEmbedResting)
    assert transport.calls == []


def test_concurrent_paid_embed_rest_never_shortens_under_out_of_order_finishes():
    t0 = datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC)
    times = {
        "late": t0 + timedelta(seconds=10),
        "early": t0 + timedelta(seconds=2),
    }
    current_time = [t0]
    in_flight = threading.Barrier(2, timeout=5)
    after_barrier = threading.Event()
    late_done = threading.Event()

    def now_fn() -> datetime:
        name = threading.current_thread().name
        if name in times and after_barrier.is_set():
            return times[name]
        return current_time[0]

    def handler(url, headers, body):
        name = threading.current_thread().name
        if name not in times:
            return embed_ok(body, EMBED_DIM, prompt_tokens=10)
        in_flight.wait()
        after_barrier.set()
        if name == "early":
            assert late_done.wait(timeout=5)
        raise TransportError("TimeoutError")

    providers, transport = layer(settings([slot("a")]), handler, clock=now_fn)
    errors: list[BaseException] = []

    def run_late():
        try:
            with pytest.raises(ProviderError):
                providers.embed_documents(["late"])
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)
        finally:
            late_done.set()

    def run_early():
        try:
            with pytest.raises(ProviderError):
                providers.embed_documents(["early"])
        except BaseException as exc:  # pragma: no cover
            errors.append(exc)

    t_late = threading.Thread(target=run_late, name="late")
    t_early = threading.Thread(target=run_early, name="early")
    t_late.start()
    t_early.start()
    t_late.join(timeout=5)
    t_early.join(timeout=5)

    assert errors == []
    # Rest must hold until t0 + 10 + COOLDOWN, NOT shortened to t0 + 2 + COOLDOWN.
    current_time[0] = t0 + timedelta(seconds=COOLDOWN + 5)
    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["during longer rest"])
    assert len(transport.calls) == 2

    current_time[0] = t0 + timedelta(seconds=COOLDOWN + 10)
    assert len(providers.embed_documents(["after longer rest"])) == 1
    assert len(transport.calls) == 3
