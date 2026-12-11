"""Implementer unit tests for T-021b: no-answer reservation branches not covered by acceptance."""

import logging

import pytest

from app import providers
from app.providers import (
    MICRO_USD,
    Generation,
    LimitReached,
    PaidEmbedResting,
    ProviderError,
    ProviderLayer,
    TransportError,
    urllib_transport,
)

from .provider_fakes import Clock, MemoryUsageStore, chat_ok, respond
from .test_providers import (
    COOLDOWN,
    ENV,
    MESSAGES,
    SCHEMA,
    by_host,
    keys_used,
    layer,
    settings,
    slot,
)


class TrackingStore(MemoryUsageStore):
    """MemoryUsageStore that records reservations and post-call adjustments."""

    def __init__(self):
        super().__init__()
        self.reserved: list[int] = []
        self.adjustments: list[int] = []

    def reserve_paid(self, micro_usd: int, cap_micro_usd: int, now) -> bool:
        accepted = super().reserve_paid(micro_usd, cap_micro_usd, now)
        if accepted:
            self.reserved.append(micro_usd)
        return accepted

    def adjust_paid(self, delta_micro_usd: int, now) -> None:
        self.adjustments.append(delta_micro_usd)
        super().adjust_paid(delta_micro_usd, now)


def _measure_answer_reservation(paid_slot=None) -> int:
    probe_store = TrackingStore()
    probe, _ = layer(
        settings([paid_slot or slot("p", paid=True)]),
        lambda *_: respond(500, {}),
        store=probe_store,
    )
    probe.generate(MESSAGES, SCHEMA)
    assert len(probe_store.reserved) == 1 and probe_store.reserved[0] > 0
    return probe_store.reserved[0]


def _measure_embed_reservation(texts: list[str]) -> int:
    probe_store = TrackingStore()
    probe, _ = layer(settings([slot("a")]), lambda *_: respond(503, {}), store=probe_store)
    with pytest.raises(ProviderError):
        probe.embed_documents(texts)
    assert len(probe_store.reserved) == 1 and probe_store.reserved[0] > 0
    return probe_store.reserved[0]


# --- Answers --------------------------------------------------------------------------------


def test_paid_answer_transport_error_logs_rests_from_end_and_skips_adjust(caplog):
    store, clock = TrackingStore(), Clock()

    def slow_timeout(*_):
        clock.advance(15)
        raise TransportError("TimeoutError")

    providers_, transport = layer(
        settings([slot("p", paid=True)]), slow_timeout, store=store, clock=clock
    )

    with caplog.at_level(logging.WARNING, logger="app.providers"):
        result = providers_.generate(MESSAGES, SCHEMA)

    assert result == Generation(outcome="error", cost_usd=0.0)
    assert "slot p: no answer (TimeoutError)" in caplog.text
    assert store.adjustments == []
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]

    # Cooldown starts after the slow call ends, so COOLDOWN - 1 s later the slot still rests.
    clock.advance(COOLDOWN - 1)
    assert providers_.generate(MESSAGES, SCHEMA).outcome == "limit_reached"
    assert len(transport.calls) == 1

    # Once cooldown passes, the next no-answer reserves and keeps a second reservation.
    clock.advance(2)
    assert providers_.generate(MESSAGES, SCHEMA).outcome == "error"
    assert len(transport.calls) == 2
    assert store.adjustments == []
    assert store.paid_spent_micro_usd(clock()) == 2 * store.reserved[0]


def test_pinned_paid_slot_keeps_reservation_rests_and_hits_cap():
    reserved = _measure_answer_reservation()
    cap_micro = reserved + reserved // 2
    store, clock = TrackingStore(), Clock()
    config = settings(
        [slot("a"), slot("p", paid=True)],
        llm_pin_slot="p",
        paid_daily_cap_usd=cap_micro / MICRO_USD,
    )

    def handler(*_):
        raise TransportError("ConnectionResetError")

    providers_, transport = layer(config, handler, store=store, clock=clock)

    first = providers_.generate(MESSAGES, SCHEMA)
    during_cooldown = providers_.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)
    after_cooldown = providers_.generate(MESSAGES, SCHEMA)

    assert (first.outcome, during_cooldown.outcome, after_cooldown.outcome) == (
        "error",
        "limit_reached",
        "limit_reached",
    )
    assert transport.hosts() == ["p.example"]
    assert store.adjustments == []
    assert store.paid_spent_micro_usd(clock()) == reserved
    assert store.paid_spent_micro_usd(clock()) <= cap_micro


def test_multiple_paid_slots_first_no_answer_second_succeeds_keeps_both_charges():
    store, clock = TrackingStore(), Clock()

    def timeout(*_):
        raise TransportError("TimeoutError")

    handler = by_host({"p": timeout, "t": chat_ok("{}", prompt_tokens=1000, completion_tokens=200)})
    providers_, transport = layer(
        settings([slot("p", paid=True), slot("t", paid=True)]),
        handler,
        store=store,
        clock=clock,
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["p.example", "t.example"]
    assert (result.outcome, result.slot) == ("ok", "t")
    # Second slot settled at 800 micro-USD (1,000 * $0.30 + 200 * $2.50); first kept its reserve.
    assert result.cost_usd == pytest.approx(800 / MICRO_USD)
    assert len(store.reserved) == 2
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0] + 800


def test_multiple_paid_slots_first_no_answer_exhausts_cap_for_second():
    reserved = _measure_answer_reservation()
    cap_micro = reserved + reserved // 2
    store, clock = TrackingStore(), Clock()

    def timeout(*_):
        raise TransportError("TimeoutError")

    handler = by_host({"p": timeout, "t": chat_ok()})
    providers_, transport = layer(
        settings(
            [slot("p", paid=True), slot("t", paid=True)],
            paid_daily_cap_usd=cap_micro / MICRO_USD,
        ),
        handler,
        store=store,
        clock=clock,
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert result == Generation(outcome="error", cost_usd=0.0)
    assert transport.hosts() == ["p.example"]
    assert store.adjustments == []
    assert store.paid_spent_micro_usd(clock()) == reserved
    assert store.paid_spent_micro_usd(clock()) <= cap_micro


# --- Embeddings -----------------------------------------------------------------------------


def test_embed_query_free_no_answer_then_paid_no_answer_keeps_reservation_and_scrubs(caplog):
    question = "Confidential clinic question"

    def handler(url, headers, body):
        if headers["Authorization"] == f"Bearer {ENV['EMBED_API_KEY']}":
            raise TransportError("TimeoutError")
        raise TransportError(f"ConnectionResetError for {ENV['EMBED_PAID_API_KEY']} on {question}")

    store, clock = TrackingStore(), Clock()
    providers_, transport = layer(settings([slot("a")]), handler, store=store, clock=clock)

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError) as failure,
    ):
        providers_.embed_query(question)

    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]
    assert "free embedding key unavailable: TimeoutError; using the paid key" in caplog.text
    assert "embedding request failed:" in caplog.text
    for text in (str(failure.value), caplog.text):
        assert "ConnectionResetError" in text
        assert ENV["EMBED_PAID_API_KEY"] not in text
        assert question not in text
    assert store.adjustments == []
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.paid_spent_micro_usd(clock()) == store.reserved[0]


@pytest.mark.parametrize(
    "paid_answer",
    [respond(429, {}), respond(503, {}), respond(400, {})],
    ids=["429", "503", "400"],
)
def test_embed_query_free_no_answer_then_paid_http_error_releases_reservation(paid_answer):
    def handler(url, headers, body):
        if headers["Authorization"] == f"Bearer {ENV['EMBED_API_KEY']}":
            raise TransportError("TimeoutError")
        return paid_answer

    store, clock = TrackingStore(), Clock()
    providers_, transport = layer(settings([slot("a")]), handler, store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers_.embed_query("How tight is the nut?")

    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]
    assert len(store.reserved) == 1 and store.reserved[0] > 0
    assert store.adjustments == [-store.reserved[0]]
    assert store.paid_spent_micro_usd(clock()) == 0


def test_embed_query_free_no_answer_blocked_by_cap_after_kept_reservation():
    question = "Question long enough to reserve multiple micro dollars " * 4
    reserved = _measure_embed_reservation([question])
    cap_micro = reserved + reserved // 2

    def handler(*_):
        raise TransportError("TimeoutError")

    store, clock = TrackingStore(), Clock()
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
    assert store.adjustments == []
    assert store.paid_spent_micro_usd(clock()) == reserved
    assert store.paid_spent_micro_usd(clock()) <= cap_micro


def test_embed_documents_reaches_daily_cap_after_kept_no_answer_reservation():
    batch = ["chunk text for indexing " * 4]
    reserved = _measure_embed_reservation(batch)
    cap_micro = reserved + reserved // 2

    def handler(*_):
        raise TransportError("TimeoutError")

    store, clock = TrackingStore(), Clock()
    providers_, transport = layer(
        settings([slot("a")], paid_daily_cap_usd=cap_micro / MICRO_USD),
        handler,
        store=store,
        clock=clock,
    )

    with pytest.raises(ProviderError):
        providers_.embed_documents(batch)
    clock.advance(COOLDOWN + 1)
    with pytest.raises(LimitReached) as raised:
        providers_.embed_documents(batch)
    assert not isinstance(raised.value, PaidEmbedResting)

    assert len(transport.calls) == 1
    assert store.adjustments == []
    assert store.paid_spent_micro_usd(clock()) == reserved
    assert store.paid_spent_micro_usd(clock()) <= cap_micro


# --- urllib_transport end-to-end ------------------------------------------------------------


@pytest.mark.parametrize(
    ("urlopen_error", "expected_name"),
    [
        (TimeoutError("timed out"), "TimeoutError"),
        (ConnectionResetError("reset by peer"), "ConnectionResetError"),
    ],
    ids=["timeout", "reset"],
)
def test_urllib_transport_network_failure_keeps_reservation_for_answer_and_embed(
    monkeypatch, caplog, urlopen_error, expected_name
):
    def fake_urlopen(request, timeout):
        raise urlopen_error

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)
    store, clock = TrackingStore(), Clock()
    providers_ = ProviderLayer(
        settings([slot("p", paid=True)]),
        store=store,
        transport=urllib_transport,
        now=clock,
        environ=ENV,
    )

    with caplog.at_level(logging.WARNING, logger="app.providers"):
        generation = providers_.generate(MESSAGES, SCHEMA)
        with pytest.raises(ProviderError) as failure:
            providers_.embed_documents(["chunk text for urllib test"])

    assert generation.outcome == "error"
    assert expected_name in str(failure.value)
    assert ENV["KEY_P"] not in caplog.text
    assert ENV["EMBED_PAID_API_KEY"] not in str(failure.value)
    assert ENV["EMBED_PAID_API_KEY"] not in caplog.text
    assert store.adjustments == []
    assert len(store.reserved) == 2 and all(r > 0 for r in store.reserved)
    assert store.paid_spent_micro_usd(clock()) == sum(store.reserved)


def test_urllib_transport_mid_body_read_failure_on_204_keeps_reservation(monkeypatch):
    class Broken204:
        status = 204
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            raise TimeoutError("mid-body read timeout")

    monkeypatch.setattr(providers, "urlopen", lambda request, timeout: Broken204())
    store, clock = TrackingStore(), Clock()
    providers_ = ProviderLayer(
        settings([slot("p", paid=True)]),
        store=store,
        transport=urllib_transport,
        now=clock,
        environ=ENV,
    )

    assert providers_.generate(MESSAGES, SCHEMA).outcome == "error"
    with pytest.raises(ProviderError, match="TimeoutError"):
        providers_.embed_documents(["chunk text for mid-body test"])

    assert store.adjustments == []
    assert len(store.reserved) == 2 and all(r > 0 for r in store.reserved)
    assert store.paid_spent_micro_usd(clock()) == sum(store.reserved)
