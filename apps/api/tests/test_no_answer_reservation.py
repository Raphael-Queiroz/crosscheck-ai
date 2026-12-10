"""Acceptance tests for T-021b: a paid call that got no answer keeps its reservation (D-034).

"No answer" means the transport raised `TransportError`: no HTTP status came back (timeout,
connection reset, any other network failure). An HTTP answer that refuses the call (4xx, 429,
5xx) still gives the reservation back. No Postgres and no real provider: fakes only.
"""

import pytest

from app.providers import ProviderError, TransportError

from .provider_fakes import GROQ_MINUTE, Clock, MemoryUsageStore, embed_ok, respond
from .test_providers import (
    COOLDOWN,
    EMBED_DIM,
    ENV,
    MESSAGES,
    SCHEMA,
    keys_used,
    layer,
    settings,
    slot,
)

NO_ANSWER = [
    TransportError("TimeoutError"),
    TransportError("ConnectionResetError"),
    TransportError(""),
]
NO_ANSWER_IDS = ["timeout", "reset", "blank"]


class RecordingStore(MemoryUsageStore):
    """MemoryUsageStore that also records each accepted reservation, in order."""

    def __init__(self):
        super().__init__()
        self.reserved: list[int] = []

    def reserve_paid(self, micro_usd: int, cap_micro_usd: int, now) -> bool:
        accepted = super().reserve_paid(micro_usd, cap_micro_usd, now)
        if accepted:
            self.reserved.append(micro_usd)
        return accepted


def raising(error: Exception):
    def handler(*_):
        raise error

    return handler


# --- Answers --------------------------------------------------------------------------------


@pytest.mark.parametrize("error", NO_ANSWER, ids=NO_ANSWER_IDS)
def test_paid_answer_with_no_answer_keeps_its_reservation(error):
    store, clock = RecordingStore(), Clock()
    providers_, transport = layer(
        settings([slot("p", paid=True)]), raising(error), store=store, clock=clock
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert result.outcome == "error"
    assert len(transport.calls) == 1
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]


def test_paid_judge_slot_with_no_answer_keeps_its_reservation():
    store, clock = RecordingStore(), Clock()
    providers_, _ = layer(settings([slot("a")]), raising(NO_ANSWER[0]), store=store, clock=clock)

    result = providers_.generate(MESSAGES, SCHEMA, slots=[slot("t", paid=True)])

    assert result.outcome == "error"
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]


def test_kept_reservations_reach_the_daily_cap_and_never_pass_it():
    probe_store = RecordingStore()
    probe, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: respond(500, {}), store=probe_store
    )
    probe.generate(MESSAGES, SCHEMA)
    reserved = probe_store.reserved[0]
    cap_micro = reserved + reserved // 2  # room for one reservation, not two

    store, clock = RecordingStore(), Clock()
    providers_, transport = layer(
        settings([slot("p", paid=True)], paid_daily_cap_usd=cap_micro / 1_000_000),
        raising(NO_ANSWER[0]),
        store=store,
        clock=clock,
    )

    first = providers_.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)  # the slot no longer rests, so only the cap can stop it
    second = providers_.generate(MESSAGES, SCHEMA)

    assert (first.outcome, second.outcome) == ("error", "limit_reached")
    assert len(transport.calls) == 1
    assert store.paid_spent_micro_usd(clock()) == reserved
    assert store.paid_spent_micro_usd(clock()) <= cap_micro


@pytest.mark.parametrize(
    "answer",
    [respond(400, {}), respond(429, GROQ_MINUTE), respond(503, {})],
    ids=["400", "429", "503"],
)
def test_paid_answer_refused_with_an_http_status_still_releases(answer):
    store, clock = RecordingStore(), Clock()
    providers_, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: answer, store=store, clock=clock
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert result.outcome in ("error", "limit_reached")
    assert len(store.reserved) == 1
    assert store.paid_spent_micro_usd(clock()) == 0


# --- Embeddings -----------------------------------------------------------------------------


@pytest.mark.parametrize("error", NO_ANSWER, ids=NO_ANSWER_IDS)
def test_paid_indexing_with_no_answer_keeps_its_reservation(error):
    store, clock = RecordingStore(), Clock()
    providers_, _ = layer(settings([slot("a")]), raising(error), store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers_.embed_documents(["chunk text for the index"])

    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]


def test_question_embedding_on_the_paid_key_with_no_answer_keeps_its_reservation():
    def handler(url, headers, body):
        if headers["Authorization"] == f"Bearer {ENV['EMBED_API_KEY']}":
            return respond(429, {})
        raise TransportError("TimeoutError")

    store, clock = RecordingStore(), Clock()
    providers_, transport = layer(settings([slot("a")]), handler, store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers_.embed_query("How tight is the nut?")

    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]


def test_indexing_stops_at_the_unanswered_batch_and_keeps_what_it_reserved():
    seen = []

    def handler(url, headers, body):
        seen.append(body["input"])
        if len(seen) == 2:
            raise TransportError("TimeoutError")
        return embed_ok(body, EMBED_DIM, prompt_tokens=20_000)

    store, clock = RecordingStore(), Clock()
    providers_, _ = layer(
        settings([slot("a")], embed_batch_size=2), handler, store=store, clock=clock
    )

    with pytest.raises(ProviderError):
        providers_.embed_documents(["t0", "t1", "t2", "t3", "t4"])

    assert seen == [["t0", "t1"], ["t2", "t3"]]
    # First batch settled at its reported 20,000 tokens x $0.15 per million (3,000 micro-USD);
    # the second keeps its whole reservation.
    assert len(store.reserved) == 2 and store.reserved[1] > 0
    assert store.paid_spent_micro_usd(clock()) == 3000 + store.reserved[1]
