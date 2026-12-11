"""Acceptance tests for T-033a: the paid embedding key rests after a call with no answer (D-037).

After a paid embedding call that got no answer (the transport raised `TransportError`, D-034),
the paid embedding key rests `LLM_SLOT_COOLDOWN_SECONDS` from the end of that call. While it
rests, a paid embedding raises `PaidEmbedResting` (a `LimitReached`) before any reservation or
call. A call refused with an HTTP status does not start a rest, and the daily cap still raises a
plain `LimitReached`. No Postgres and no real provider: fakes only.
"""

import pytest

from app.providers import LimitReached, PaidEmbedResting, ProviderError, TransportError

from .provider_fakes import Clock, MemoryUsageStore, embed_ok, respond
from .test_providers import COOLDOWN, EMBED_DIM, ENV, layer, settings, slot

PAID_KEY = ENV["EMBED_PAID_API_KEY"]
FREE_KEY = ENV["EMBED_API_KEY"]


class Script:
    """Answers each embedding call with the next step: an HttpResponse, an exception, or a
    callable taking the request body; the last step repeats. Records the key of every call."""

    def __init__(self, *steps, clock: Clock | None = None, call_seconds: float = 0):
        self.steps = list(steps)
        self.clock = clock
        self.call_seconds = call_seconds
        self.keys: list[str] = []

    def __call__(self, url, headers, body):
        self.keys.append(headers["Authorization"].removeprefix("Bearer "))
        if self.clock is not None and self.call_seconds:
            self.clock.advance(self.call_seconds)
        step = self.steps.pop(0) if len(self.steps) > 1 else self.steps[0]
        if isinstance(step, Exception):
            raise step
        return step(body) if callable(step) else step


def ok(body):
    return embed_ok(body, EMBED_DIM, prompt_tokens=10)


def by_key(free, paid):
    """Free-key calls go to `free`, paid-key calls to `paid` (each a Script)."""

    def handler(url, headers, body):
        key = headers["Authorization"].removeprefix("Bearer ")
        return (paid if key == PAID_KEY else free)(url, headers, body)

    return handler


def test_resting_error_is_a_limit_reached():
    assert issubclass(PaidEmbedResting, LimitReached)
    assert not issubclass(PaidEmbedResting, ProviderError)


def test_paid_embedding_with_no_answer_rests_the_paid_key_without_a_call_or_a_reservation():
    store, clock = MemoryUsageStore(), Clock()
    providers, transport = layer(
        settings([slot("a")]),
        Script(TransportError("TimeoutError"), ok),
        store=store,
        clock=clock,
    )

    with pytest.raises(ProviderError):
        providers.embed_documents(["first chunk"])
    spent_after_no_answer = store.paid_spent_micro_usd(clock())
    assert spent_after_no_answer > 0  # D-034: the reservation is kept

    clock.advance(COOLDOWN - 1)
    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["second chunk"])

    assert len(transport.calls) == 1
    assert store.paid_spent_micro_usd(clock()) == spent_after_no_answer


def test_paid_key_works_again_once_the_rest_is_over():
    clock = Clock()
    providers, transport = layer(
        settings([slot("a")]),
        Script(TransportError("ConnectionResetError"), ok),
        clock=clock,
    )
    with pytest.raises(ProviderError):
        providers.embed_documents(["first chunk"])

    clock.advance(COOLDOWN)
    vectors = providers.embed_documents(["second chunk"])

    assert len(vectors) == 1
    assert len(transport.calls) == 2


def test_rest_is_counted_from_the_end_of_the_call_with_no_answer():
    clock = Clock()
    script = Script(TransportError("TimeoutError"), ok, clock=clock, call_seconds=8)
    providers, transport = layer(settings([slot("a")]), script, clock=clock)
    with pytest.raises(ProviderError):
        providers.embed_documents(["first chunk"])  # the call ends 8 s after it started

    clock.advance(COOLDOWN - 1)
    with pytest.raises(PaidEmbedResting):
        providers.embed_documents(["second chunk"])
    assert len(transport.calls) == 1

    clock.advance(2)
    providers.embed_documents(["third chunk"])
    assert len(transport.calls) == 2


@pytest.mark.parametrize("status", [429, 500, 503, 400])
def test_paid_embedding_refused_with_an_http_status_does_not_rest_the_key(status):
    store, clock = MemoryUsageStore(), Clock()
    providers, transport = layer(
        settings([slot("a")]),
        Script(respond(status, {"error": {"message": "refused"}}), ok),
        store=store,
        clock=clock,
    )
    with pytest.raises(ProviderError):
        providers.embed_documents(["first chunk"])
    assert store.paid_spent_micro_usd(clock()) == 0

    vectors = providers.embed_documents(["second chunk"])

    assert len(vectors) == 1
    assert len(transport.calls) == 2


def test_question_gets_limit_reached_while_the_paid_key_rests():
    clock = Clock()
    free = Script(respond(429, {"error": {"message": "quota"}}))
    paid = Script(TransportError("TimeoutError"), ok)
    providers, transport = layer(settings([slot("a")]), by_key(free, paid), clock=clock)
    with pytest.raises(ProviderError):
        providers.embed_documents(["chunk"])

    with pytest.raises(PaidEmbedResting):
        providers.embed_query("How tight is the nut?")

    assert free.keys == [FREE_KEY]
    assert paid.keys == [PAID_KEY]  # only the call with no answer


def test_question_on_the_free_key_is_not_affected_by_the_paid_rest():
    clock = Clock()
    free = Script(ok)
    paid = Script(TransportError("TimeoutError"))
    providers, _ = layer(settings([slot("a")]), by_key(free, paid), clock=clock)
    with pytest.raises(ProviderError):
        providers.embed_documents(["chunk"])

    result = providers.embed_query("How tight is the nut?")

    assert result.key == "free"
    assert paid.keys == [PAID_KEY]


def test_daily_cap_raises_a_plain_limit_reached_not_a_rest():
    providers, transport = layer(settings([slot("a")], paid_daily_cap_usd=0), Script(ok))

    with pytest.raises(LimitReached) as raised:
        providers.embed_documents(["chunk"])

    assert not isinstance(raised.value, PaidEmbedResting)
    assert transport.calls == []


def test_a_successful_paid_embedding_does_not_start_a_rest():
    clock = Clock()
    providers, transport = layer(settings([slot("a")]), Script(ok), clock=clock)

    providers.embed_documents(["first chunk"])
    providers.embed_documents(["second chunk"])

    assert len(transport.calls) == 2
