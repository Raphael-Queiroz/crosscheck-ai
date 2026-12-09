"""Implementer tests for T-021: branches the acceptance tests do not reach."""

import io
from datetime import timedelta
from urllib.error import HTTPError

import pytest
from pydantic import ValidationError

from app import providers
from app.providers import (
    HttpResponse,
    LimitReached,
    ProviderError,
    TransportError,
    slots_for_profile,
    urllib_transport,
)

from .provider_fakes import Clock, MemoryUsageStore, chat_ok, embed_ok, respond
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
