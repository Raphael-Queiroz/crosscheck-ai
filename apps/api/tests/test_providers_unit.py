"""Implementer tests for T-021: branches the acceptance tests do not reach."""

import http.client
import io
import json
import logging
from datetime import UTC, datetime, timedelta
from urllib.error import HTTPError

import pytest
from pydantic import ValidationError

from app import providers
from app.providers import (
    POSTGRES_INT_MAX,
    HttpResponse,
    LimitReached,
    ProviderError,
    TransportError,
    slots_for_profile,
    urllib_transport,
)

from .provider_fakes import GROQ_DAILY_NO_RESET, Clock, MemoryUsageStore, chat_ok, embed_ok, respond
from .test_providers import (
    EMBED_DIM,
    ENV,
    MESSAGES,
    SCHEMA,
    by_host,
    embed_handler,
    keys_used,
    layer,
    settings,
    slot,
)

# --- urllib transport -----------------------------------------------------------------------


class FakeResponse(io.BytesIO):
    status = 200
    headers = {"Retry-After": "5", "Content-Type": "application/json"}

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False


def test_transport_posts_json_and_lowercases_headers(monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen.update(url=request.full_url, data=request.data, timeout=timeout)
        seen["auth"] = request.get_header("Authorization")
        return FakeResponse(b'{"ok": 1}')

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)

    response = urllib_transport("https://x.example/v1", {"Authorization": "Bearer k"}, {"a": 1}, 7)

    assert response == HttpResponse(
        200, {"retry-after": "5", "content-type": "application/json"}, b'{"ok": 1}'
    )
    assert (seen["data"], seen["timeout"], seen["auth"]) == (b'{"a": 1}', 7, "Bearer k")


def test_transport_returns_http_errors_as_responses(monkeypatch):
    def fake_urlopen(request, timeout):
        raise HTTPError(
            request.full_url, 429, "Too Many", {"Retry-After": "9"}, io.BytesIO(b"slow")
        )

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)

    response = urllib_transport("https://x.example", {}, {}, 1)

    assert (response.status, response.headers["retry-after"], response.body) == (429, "9", b"slow")


@pytest.mark.parametrize("error", [TimeoutError("timed out"), ConnectionResetError("reset")])
def test_transport_turns_network_failures_into_transport_error_without_details(monkeypatch, error):
    def fake_urlopen(request, timeout):
        raise error

    monkeypatch.setattr(providers, "urlopen", fake_urlopen)

    with pytest.raises(TransportError) as caught:
        urllib_transport("https://x.example", {"Authorization": "Bearer secret-key"}, {}, 1)
    assert "secret-key" not in str(caught.value)


# --- Configuration --------------------------------------------------------------------------


def test_blank_pin_means_no_pin():
    assert settings([slot("a")], llm_pin_slot="  ").llm_pin_slot is None


def test_slots_are_read_from_json_in_the_environment(monkeypatch):
    monkeypatch.setenv(
        "LLM_SLOTS",
        '[{"name": "a", "base_url": "https://a.example/v1", "model": "m", "api_key_env": "KEY_A",'
        ' "paid": false, "price_in": 0, "price_out": 0,'
        ' "reasoning_params": {"reasoning_effort": "low"}}]',
    )
    config = providers.ProviderSettings(
        _env_file=None,
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=30,
        embed_base_url="https://e.example",
        embed_model="e",
        embed_paid_price_in=0.15,
    )

    assert config.llm_slots[0].reasoning_params == {"reasoning_effort": "low"}


@pytest.mark.parametrize("profile", [[], [slot("t").model_dump(), slot("t").model_dump()]])
def test_tenant_profile_is_validated_like_the_global_slots(profile):
    with pytest.raises(ValueError):
        slots_for_profile(profile, settings([slot("a")]))


@pytest.mark.parametrize("field", ["price_in", "price_out"])
def test_negative_prices_are_refused(field):
    with pytest.raises(ValidationError):
        providers.Slot(**{**slot("a").model_dump(), field: -1})


# --- Answers --------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        respond(200, {"choices": []}),
        respond(200, b"not json"),
        respond(200, {"choices": [{"message": {"content": None}}]}),
    ],
)
def test_success_status_without_a_message_moves_on(answer):
    providers_, transport = layer(
        settings([slot("a"), slot("b")]), by_host({"a": answer, "b": chat_ok()})
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert (result.outcome, result.slot) == ("ok", "b")


def test_groq_wait_in_minutes_and_seconds_is_parsed():
    clock = Clock()
    daily = respond(
        429, {"error": {"message": "Limit on tokens per day (TPD). Please try again in 2m30.5s."}}
    )
    providers_, _ = layer(settings([slot("a")]), lambda *_: daily, clock=clock)

    providers_.generate(MESSAGES, SCHEMA)

    assert providers_._resting_until["a"] == clock() + timedelta(seconds=150.5)


def test_daily_rest_is_never_shorter_than_the_cooldown():
    clock = Clock()
    daily = respond(429, {"error": {"message": "tokens per day (TPD). Please try again in 120ms."}})
    providers_, _ = layer(settings([slot("a")]), lambda *_: daily, clock=clock)

    providers_.generate(MESSAGES, SCHEMA)

    assert (providers_._resting_until["a"] - clock()).total_seconds() == 60


def test_paid_slot_resting_after_a_rate_limit_is_limit_reached():
    store = MemoryUsageStore()
    clock = Clock()
    providers_, _ = layer(
        settings([slot("p", paid=True)]),
        lambda *_: respond(429, {}),
        store=store,
        clock=clock,
    )

    assert providers_.generate(MESSAGES, SCHEMA).outcome == "limit_reached"
    assert store.paid_spent_micro_usd(clock()) == 0


# --- Embeddings -----------------------------------------------------------------------------


def test_question_embedding_without_a_free_key_uses_the_paid_key():
    providers_, transport = layer(settings([slot("a")]), embed_handler())
    providers_.environ = {k: v for k, v in ENV.items() if k != "EMBED_API_KEY"}

    assert providers_.embed_query("q").key == "paid"
    assert keys_used(transport) == [ENV["EMBED_PAID_API_KEY"]]


def test_free_key_client_error_is_a_provider_error_not_a_fallback():
    providers_, transport = layer(settings([slot("a")]), embed_handler(free=respond(400, {})))

    with pytest.raises(ProviderError):
        providers_.embed_query("q")
    assert keys_used(transport) == [ENV["EMBED_API_KEY"]]


def test_missing_paid_embedding_key_is_a_provider_error():
    providers_, _ = layer(settings([slot("a")]), embed_handler())
    providers_.environ = {k: v for k, v in ENV.items() if k != "EMBED_PAID_API_KEY"}

    with pytest.raises(ProviderError):
        providers_.embed_documents(["t"])


def test_failed_paid_embedding_releases_its_reservation():
    store = MemoryUsageStore()
    clock = Clock()
    providers_, _ = layer(
        settings([slot("a")]), embed_handler(paid=respond(503, {})), store=store, clock=clock
    )

    with pytest.raises(ProviderError):
        providers_.embed_documents(["t"])
    assert store.paid_spent_micro_usd(clock()) == 0


@pytest.mark.parametrize(
    "answer",
    [respond(200, b"{"), respond(200, {"data": [{"index": 0}]}), respond(200, {"data": []})],
)
def test_unreadable_or_short_embedding_response_is_a_provider_error(answer):
    providers_, _ = layer(settings([slot("a")]), lambda *_: answer)

    with pytest.raises(ProviderError):
        providers_.embed_documents(["t"])


def test_paid_embedding_above_the_per_request_cap_is_limit_reached():
    providers_, transport = layer(settings([slot("a")], paid_max_request_usd=0), embed_handler())

    with pytest.raises(LimitReached):
        providers_.embed_documents(["some text"])
    assert transport.calls == []


def test_empty_indexing_makes_no_call():
    providers_, transport = layer(
        settings([slot("a")]), lambda url, headers, body: embed_ok(body, EMBED_DIM)
    )

    assert providers_.embed_documents([]) == []
    assert transport.calls == []


# --- Rework round 1 (AGY review) ------------------------------------------------------------


@pytest.mark.parametrize(
    "answer",
    [
        respond(400, {}),
        respond(401, {}),
    ],
    ids=["400", "401"],
)
def test_every_failed_paid_embedding_releases_its_reservation(answer):
    store = MemoryUsageStore()
    clock = Clock()
    providers_, _ = layer(settings([slot("a")]), lambda *_: answer, store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers_.embed_documents(["some text"])
    assert store.paid_spent_micro_usd(clock()) == 0


@pytest.mark.parametrize("failure", ["timeout", "slow-503"])
def test_rest_starts_when_a_slow_call_ends_and_the_paid_slot_takes_over(failure):
    clock = Clock()
    cooldown = 60

    def slow_free(url, headers, body):
        clock.advance(cooldown)  # the call takes as long as the whole cooldown
        if failure == "timeout":
            raise TransportError("timeout")
        return respond(503, {})

    handler = by_host({"a": slow_free, "p": chat_ok()})
    providers_, transport = layer(settings([slot("a"), slot("p", paid=True)]), handler, clock=clock)

    result = providers_.generate(MESSAGES, SCHEMA)

    assert (result.outcome, result.slot) == ("ok", "p")
    assert transport.hosts() == ["a.example", "p.example"]
    assert providers_._resting_until["a"] == clock() + timedelta(seconds=cooldown)


@pytest.mark.parametrize(
    "usage",
    [
        "n/a",
        [1],
        {"prompt_tokens": True, "completion_tokens": False},
        {"prompt_tokens": -500, "completion_tokens": 10},
    ],
    ids=["string", "list", "bool", "negative"],
)
def test_malformed_usage_keeps_the_reserved_estimate(usage):
    store = MemoryUsageStore()
    clock = Clock()
    answer = respond(200, {"choices": [{"message": {"content": "{}"}}], "usage": usage})
    providers_, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: answer, store=store, clock=clock
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert (result.outcome, result.tokens_in, result.tokens_out) == ("ok", None, None)
    assert store.paid_spent_micro_usd(clock()) > 0
    assert result.cost_usd == pytest.approx(store.paid_spent_micro_usd(clock()) / 1_000_000)


@pytest.mark.parametrize("usage", ["n/a", {"prompt_tokens": True}, {"prompt_tokens": -1}])
def test_malformed_embedding_usage_keeps_the_reserved_estimate(usage):
    store = MemoryUsageStore()
    clock = Clock()

    def handler(url, headers, body):
        answer = embed_ok(body, EMBED_DIM)
        payload = json.loads(answer.body)
        payload["usage"] = usage
        return respond(200, payload)

    providers_, _ = layer(settings([slot("a")]), handler, store=store, clock=clock)

    providers_.embed_documents(["some text here"])

    assert store.paid_spent_micro_usd(clock()) > 0


@pytest.mark.parametrize("retry_after", ["inf", "nan", "1e20"])
def test_absurd_reported_wait_falls_back_to_midnight_and_releases_the_reservation(retry_after):
    store = MemoryUsageStore()
    clock = Clock()
    daily = respond(429, GROQ_DAILY_NO_RESET, {"retry-after": retry_after})
    providers_, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: daily, store=store, clock=clock
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert result.outcome == "limit_reached"
    assert store.paid_spent_micro_usd(clock()) == 0
    assert providers_._resting_until["p"] == datetime(2026, 12, 10, tzinfo=UTC)


@pytest.mark.parametrize(
    "field", ["llm_slot_cooldown_seconds", "llm_request_timeout_seconds", "paid_daily_cap_usd"]
)
def test_infinite_settings_are_refused(field):
    with pytest.raises(ValidationError):
        settings([slot("a")], **{field: float("inf")})


def test_infinite_slot_price_is_refused():
    with pytest.raises(ValidationError):
        providers.Slot(**{**slot("a").model_dump(), "price_out": float("inf")})


def test_question_embedding_moves_to_the_paid_key_when_the_free_key_gives_no_answer():
    def handler(url, headers, body):
        if headers["Authorization"] == f"Bearer {ENV['EMBED_API_KEY']}":
            raise TransportError("timeout")
        return embed_ok(body, EMBED_DIM)

    providers_, transport = layer(settings([slot("a")]), handler)

    assert providers_.embed_query("q").key == "paid"
    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]


# --- T-027a: embedding index shapes, HTTP 200 charging, usage bounds, scrubbing --------------


def test_transport_read_failure_after_200_returns_empty_200_response(monkeypatch):
    class Broken200:
        status = 200
        headers = {"Content-Type": "application/json"}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            raise http.client.IncompleteRead(b'{"data":')

    monkeypatch.setattr(providers, "urlopen", lambda req, timeout: Broken200())

    response = urllib_transport("https://x.example/embeddings", {}, {}, 5)

    assert response == HttpResponse(200, {"content-type": "application/json"}, b"")


def test_transport_read_failure_after_non_200_raises_transport_error(monkeypatch):
    class Broken204:
        status = 204
        headers = {}

        def __enter__(self):
            return self

        def __exit__(self, *_):
            return False

        def read(self):
            raise TimeoutError("mid-body timeout")

    monkeypatch.setattr(providers, "urlopen", lambda req, timeout: Broken204())

    with pytest.raises(TransportError, match="TimeoutError"):
        urllib_transport("https://x.example/embeddings", {}, {}, 5)


@pytest.mark.parametrize(
    ("payload", "expected_reason"),
    [
        ({"data": "not-a-list"}, "invalid data"),
        ({"data": ["not-a-dict"]}, "invalid data item"),
        ({"data": None}, "no data"),
        ([1, 2, 3], "invalid response"),
        (
            {
                "data": [
                    {"index": 0, "embedding": [0.1] * EMBED_DIM},
                    {"embedding": [0.2] * EMBED_DIM},
                ]
            },
            "duplicate index",
        ),
        (
            {
                "data": [
                    {"embedding": [0.1] * EMBED_DIM},
                    {"embedding": [0.2] * EMBED_DIM},
                ]
            },
            "duplicate index",
        ),
        (
            {
                "data": [
                    {"index": None, "embedding": [0.1] * EMBED_DIM},
                    {"index": 1, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid index",
        ),
        (
            {
                "data": [
                    {"index": False, "embedding": [0.1] * EMBED_DIM},
                    {"index": True, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid index",
        ),
        (
            {
                "data": [
                    {"index": 0.0, "embedding": [0.1] * EMBED_DIM},
                    {"index": 1.0, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid index",
        ),
        (
            {
                "data": [
                    {"index": "0", "embedding": [0.1] * EMBED_DIM},
                    {"index": "1", "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid index",
        ),
        (
            {
                "data": [
                    {"index": 0, "embedding": [0.1] * EMBED_DIM},
                    {"index": 0, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "duplicate index",
        ),
        (
            {
                "data": [
                    {"index": -1, "embedding": [0.1] * EMBED_DIM},
                    {"index": 0, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "index out of range",
        ),
        (
            {
                "data": [
                    {"index": 0, "embedding": [0.1] * EMBED_DIM},
                    {"index": 2, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "index out of range",
        ),
        ({"data": [{"embedding": [0.1] * EMBED_DIM}]}, "wrong vector count"),
        (
            {"data": [{"embedding": "1234"}, {"index": 1, "embedding": [0.2] * EMBED_DIM}]},
            "missing or invalid embedding",
        ),
        (
            {
                "data": [
                    {"embedding": [True, 0.1, 0.2, 0.3]},
                    {"index": 1, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid embedding value",
        ),
        (
            {
                "data": [
                    {"embedding": ["0.1", 0.2, 0.3, 0.4]},
                    {"index": 1, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "invalid embedding value",
        ),
        (
            {
                "data": [
                    {"embedding": [10**400, 0.1, 0.2, 0.3]},
                    {"index": 1, "embedding": [0.2] * EMBED_DIM},
                ]
            },
            "non-finite embedding value",
        ),
    ],
    ids=[
        "data-not-list",
        "data-item-not-dict",
        "data-null",
        "top-level-list",
        "duplicate-zero-explicit-and-missing",
        "duplicate-zero-both-missing",
        "index-null",
        "index-bool",
        "index-float",
        "index-str",
        "duplicate-index",
        "negative-index",
        "index-too-large",
        "wrong-vector-count",
        "embedding-string",
        "embedding-bool-item",
        "embedding-str-item",
        "embedding-huge-int",
    ],
)
def test_malformed_embedding_shapes_are_provider_errors_that_keep_charge(payload, expected_reason):
    store, clock = MemoryUsageStore(), Clock()
    raw = json.dumps(payload).encode()
    providers_, _ = layer(
        settings([slot("a")]), lambda *_: respond(200, raw), store=store, clock=clock
    )

    with pytest.raises(ProviderError) as failure:
        providers_.embed_documents(["first text", "second text"])

    assert f"HTTP 200 ({expected_reason})" in str(failure.value)
    assert store.paid_spent_micro_usd(clock()) > 0


@pytest.mark.parametrize(
    "data",
    [
        [
            {"embedding": [1.0, 0.0, 0.0, 0.0]},
            {"index": 1, "embedding": [2.0, 0.0, 0.0, 0.0]},
            {"index": 2, "embedding": [3.0, 0.0, 0.0, 0.0]},
        ],
        [
            {"index": 2, "embedding": [3.0, 0.0, 0.0, 0.0]},
            {"embedding": [1.0, 0.0, 0.0, 0.0]},
            {"index": 1, "embedding": [2.0, 0.0, 0.0, 0.0]},
        ],
    ],
    ids=["missing-zero-in-order", "missing-zero-shuffled"],
)
def test_missing_index_counts_as_zero_and_places_vectors_by_index(data):
    providers_, _ = layer(settings([slot("a")]), lambda *_: respond(200, {"data": data}))

    vectors = providers_.embed_documents(["first", "second", "third"])

    assert [vector[0] for vector in vectors] == [1.0, 2.0, 3.0]


def test_explicit_zero_plus_two_missing_indexes_is_rejected_and_keeps_charge():
    store, clock = MemoryUsageStore(), Clock()
    answer = respond(
        200,
        {
            "data": [
                {"index": 0, "embedding": [1.0] * EMBED_DIM},
                {"embedding": [2.0] * EMBED_DIM},
                {"embedding": [3.0] * EMBED_DIM},
            ]
        },
    )
    providers_, _ = layer(settings([slot("a")]), lambda *_: answer, store=store, clock=clock)

    with pytest.raises(ProviderError, match=r"HTTP 200 \(duplicate index\)"):
        providers_.embed_documents(["first", "second", "third"])

    assert store.paid_spent_micro_usd(clock()) > 0


@pytest.mark.parametrize("raw_value", [b"NaN", b"Infinity", b"-Infinity"])
def test_non_finite_embedding_values_are_rejected_and_keep_charge(raw_value):
    store, clock = MemoryUsageStore(), Clock()
    raw = b'{"data": [{"embedding": [' + raw_value + b", 0.1, 0.2, 0.3]}]}"
    providers_, _ = layer(
        settings([slot("a")]), lambda *_: respond(200, raw), store=store, clock=clock
    )

    with pytest.raises(ProviderError, match="HTTP 200"):
        providers_.embed_documents(["single text"])

    assert store.paid_spent_micro_usd(clock()) > 0


def test_integer_embedding_values_without_index_are_converted_to_floats():
    answer = respond(200, {"data": [{"embedding": [1, 0, -2, 3]}]})
    providers_, _ = layer(settings([slot("a")]), lambda *_: answer)

    vectors = providers_.embed_documents(["single text"])

    assert vectors == [[1.0, 0.0, -2.0, 3.0]]
    assert all(isinstance(v, float) for v in vectors[0])


def test_paid_embedding_unreadable_200_uses_reported_usage_when_valid():
    store, clock = MemoryUsageStore(), Clock()
    answer = respond(200, {"data": [], "usage": {"prompt_tokens": 20_000}})
    providers_, _ = layer(settings([slot("a")]), lambda *_: answer, store=store, clock=clock)

    with pytest.raises(ProviderError, match="HTTP 200"):
        providers_.embed_documents(["short text"])

    # 20,000 tokens at $0.15 per million = 3,000 micro-USD.
    assert store.paid_spent_micro_usd(clock()) == 3000


def test_paid_slot_unusable_200_uses_reported_usage_and_returns_zero_generation_cost():
    store, clock = MemoryUsageStore(), Clock()
    answer = respond(
        200,
        {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 200}},
    )
    providers_, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: answer, store=store, clock=clock
    )

    generation = providers_.generate(MESSAGES, SCHEMA)

    assert generation.outcome == "error"
    assert generation.cost_usd == 0.0
    # 1,000 * $0.30 + 200 * $2.50 = 800 micro-USD.
    assert store.paid_spent_micro_usd(clock()) == 800


def test_paid_slot_unusable_200_accepts_zero_completion_tokens_when_prompt_tokens_positive():
    store, clock = MemoryUsageStore(), Clock()
    answer = respond(
        200,
        {"choices": [], "usage": {"prompt_tokens": 1000, "completion_tokens": 0}},
    )
    providers_, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: answer, store=store, clock=clock
    )

    generation = providers_.generate(MESSAGES, SCHEMA)

    assert generation.outcome == "error"
    assert store.paid_spent_micro_usd(clock()) == 300


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 0},
        {"prompt_tokens": POSTGRES_INT_MAX + 1},
        {"prompt_tokens": 10**400},
        {"prompt_tokens": 2_000_000_000},
    ],
    ids=["zero", "above-int4", "overflow-float", "cost-above-int4"],
)
def test_unreadable_or_overflow_embedding_usage_keeps_reservation(usage):
    store, clock = MemoryUsageStore(), Clock()
    raw = json.dumps({"data": [{"embedding": [0.1] * EMBED_DIM}], "usage": usage}).encode()
    providers_, _ = layer(
        settings([slot("a")], embed_paid_price_in=2.0),
        lambda *_: respond(200, raw),
        store=store,
        clock=clock,
    )

    providers_.embed_documents(["some text here"])

    assert 0 < store.paid_spent_micro_usd(clock()) < 1000


@pytest.mark.parametrize(
    "usage",
    [
        {"prompt_tokens": 0, "completion_tokens": 0},
        {"prompt_tokens": 0, "completion_tokens": 50},
        {"prompt_tokens": POSTGRES_INT_MAX + 1, "completion_tokens": 10},
        {"prompt_tokens": 10**400, "completion_tokens": 10},
        {"prompt_tokens": 2_000_000_000, "completion_tokens": 10},
    ],
    ids=["both-zero", "prompt-zero", "above-int4", "overflow-float", "cost-above-int4"],
)
def test_unreadable_or_overflow_chat_usage_keeps_reservation(usage):
    store, clock = MemoryUsageStore(), Clock()
    raw = json.dumps({"choices": [{"message": {"content": "{}"}}], "usage": usage}).encode()
    paid_slot = providers.Slot(**{**slot("p", paid=True).model_dump(), "price_in": 2.0})
    providers_, _ = layer(
        settings([paid_slot]),
        lambda *_: respond(200, raw),
        store=store,
        clock=clock,
    )

    result = providers_.generate(MESSAGES, SCHEMA)

    assert (result.outcome, result.tokens_in, result.tokens_out) == ("ok", None, None)
    assert store.paid_spent_micro_usd(clock()) > 0
    assert result.cost_usd == pytest.approx(store.paid_spent_micro_usd(clock()) / 1_000_000)


@pytest.mark.parametrize(
    ("status", "body", "expected_reason"),
    [
        (429, [{"error": {"message": "Google quota exceeded."}}], "Google quota exceeded."),
        (503, [{"error": {"message": "Upstream overloaded."}}], "Upstream overloaded."),
        (200, {"error": {"message": "Model unavailable in 200."}}, "Model unavailable in 200."),
        (200, [{"error": {"message": "List error in 200."}}], "List error in 200."),
    ],
    ids=["429-list", "503-list", "200-dict-error", "200-list-error"],
)
def test_embedding_error_extracts_object_and_list_error_messages(
    status, body, expected_reason, caplog
):
    store, clock = MemoryUsageStore(), Clock()
    providers_, _ = layer(
        settings([slot("a")]), lambda *_: respond(status, body), store=store, clock=clock
    )

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError) as failure,
    ):
        providers_.embed_documents(["chunk text"])

    for text in (str(failure.value), caplog.text):
        assert f"HTTP {status}" in text
        assert expected_reason in text
    assert (store.paid_spent_micro_usd(clock()) > 0) == (status == 200)


def test_non_json_embedding_error_body_reports_only_http_status(caplog):
    providers_, _ = layer(
        settings([slot("a")]),
        lambda *_: respond(502, b"<html><body>502 Bad Gateway raw html</body></html>"),
    )

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError) as failure,
    ):
        providers_.embed_documents(["chunk text"])

    for text in (str(failure.value), caplog.text):
        assert "HTTP 502" in text
        assert "Bad Gateway" not in text
        assert "<html>" not in text


@pytest.mark.parametrize(
    ("error", "expected"),
    [(TransportError("TimeoutError"), "TimeoutError"), (TransportError(""), "TransportError")],
)
def test_embedding_transport_error_names_type_and_keeps_reservation(error, expected, caplog):
    store, clock = MemoryUsageStore(), Clock()

    def boom(*_):
        raise error

    providers_, _ = layer(settings([slot("a")]), boom, store=store, clock=clock)

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError) as failure,
    ):
        providers_.embed_documents(["chunk text"])

    # T-021b (D-034): no HTTP answer, so the reservation is kept.
    assert store.paid_spent_micro_usd(clock()) > 0
    for text in (str(failure.value), caplog.text):
        assert expected in text


def test_missing_paid_embedding_key_logs_warning_and_keeps_message(caplog):
    providers_, _ = layer(settings([slot("a")]), embed_handler())
    providers_.environ = {k: v for k, v in ENV.items() if k != "EMBED_PAID_API_KEY"}

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError, match="EMBED_PAID_API_KEY is not set"),
    ):
        providers_.embed_documents(["chunk text"])

    assert "EMBED_PAID_API_KEY is not set" in caplog.text


def test_embedding_error_scrubs_secrets_urls_inputs_and_truncates(caplog):
    secret_key = "sk+paid/key=42"
    url_pass_raw = "url!pass#9"
    url_pass_encoded = "url!pass%239"
    sent_input = "Sensitive patient question\nwith two lines"
    echoed = (
        f"Failed\n\tfor key {secret_key} and encoded sk%2Bpaid%2Fkey%3D42 and sk%2bpaid%2fkey%3d42 "
        f"at https://user:otherpw@proxy.example/v1/embeddings (pw={url_pass_raw}) "
        f"on text '{sent_input}' " + ("x" * 300)
    )
    config = settings(
        [slot("a")],
        embed_base_url=f"https://svc:{url_pass_encoded}@embed.example/v1",
        provider_error_max_chars=120,
    )
    providers_, _ = layer(config, lambda *_: respond(400, {"error": {"message": echoed}}))
    providers_.environ = {**ENV, "EMBED_PAID_API_KEY": secret_key}

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError) as failure,
    ):
        providers_.embed_documents([sent_input])

    prefix = "embedding request failed: HTTP 400 ("
    message = str(failure.value)
    assert message.startswith(prefix) and message.endswith(")")
    reason_part = message[len(prefix) : -1]
    assert len(reason_part) <= 120
    assert "\n" not in message and "\r" not in message and "\t" not in message
    for text in (message, caplog.text):
        assert secret_key not in text
        assert "sk%2Bpaid%2Fkey%3D42" not in text
        assert "sk%2bpaid%2fkey%3d42" not in text
        assert url_pass_raw not in text
        assert url_pass_encoded not in text
        assert "otherpw" not in text
        assert "user:" not in text
        assert "Sensitive patient question" not in text
        assert "[input]" in text


def test_free_key_fallback_warning_includes_status_and_scrubbed_reason(caplog):
    question = "Confidential clinic question"
    free_err = respond(
        429,
        [
            {
                "error": {
                    "message": (f"Rate limit for {ENV['EMBED_API_KEY']} on {question}\nsecond line")
                }
            }
        ],
    )
    providers_, transport = layer(settings([slot("a")]), embed_handler(free=free_err))

    with caplog.at_level(logging.WARNING, logger="app.providers"):
        result = providers_.embed_query(question)

    assert result.key == "paid"
    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]
    assert "HTTP 429" in caplog.text
    assert "[input]" in caplog.text
    assert ENV["EMBED_API_KEY"] not in caplog.text
    assert question not in caplog.text


def test_free_key_unreadable_200_does_not_fall_back_and_logs_without_key(caplog):
    providers_, transport = layer(
        settings([slot("a")]),
        embed_handler(free=respond(200, {"error": {"message": f"bad {ENV['EMBED_API_KEY']}"}})),
    )

    with (
        caplog.at_level(logging.WARNING, logger="app.providers"),
        pytest.raises(ProviderError, match="HTTP 200") as failure,
    ):
        providers_.embed_query("question")

    assert keys_used(transport) == [ENV["EMBED_API_KEY"]]
    for text in (str(failure.value), caplog.text):
        assert ENV["EMBED_API_KEY"] not in text


@pytest.mark.parametrize("bad_max", [0, -10])
def test_provider_error_max_chars_must_be_positive(bad_max):
    with pytest.raises(ValidationError):
        settings([slot("a")], provider_error_max_chars=bad_max)
