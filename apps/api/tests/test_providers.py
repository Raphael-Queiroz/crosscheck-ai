"""Acceptance tests for T-021: the provider layer (R-LLM-01..06, R-ABU-08). No Postgres needed."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.providers import (
    LimitReached,
    ProviderError,
    ProviderLayer,
    ProviderSettings,
    Slot,
    slots_for_profile,
)

from .provider_fakes import (
    GROQ_DAILY,
    GROQ_DAILY_NO_RESET,
    GROQ_MINUTE,
    Clock,
    MemoryUsageStore,
    StubTransport,
    chat_ok,
    embed_ok,
    google_quota,
    network_error,
    respond,
)

ENV = {
    "KEY_A": "sk-test-a",
    "KEY_B": "sk-test-b",
    "KEY_P": "sk-test-paid",
    "KEY_T": "sk-test-tenant",
    "EMBED_API_KEY": "test-free-embed",
    "EMBED_PAID_API_KEY": "test-paid-embed",
}
MESSAGES = [
    {"role": "system", "content": "Answer from the chunks."},
    {"role": "user", "content": "Q?"},
]
SCHEMA = {"type": "object", "properties": {"ok": {"type": "boolean"}}, "required": ["ok"]}
COOLDOWN = 60
EMBED_DIM = 4


def slot(name: str, paid: bool = False, **extra) -> Slot:
    return Slot(
        name=name,
        base_url=f"https://{name}.example/v1",
        model=f"model-{name}",
        api_key_env=f"KEY_{name.upper()}",
        paid=paid,
        price_in=0.30 if paid else 0.0,
        price_out=2.50 if paid else 0.0,
        **extra,
    )


def settings(slots: list[Slot], **overrides) -> ProviderSettings:
    values = {
        "llm_slots": slots,
        "llm_slot_cooldown_seconds": COOLDOWN,
        "llm_request_timeout_seconds": 30,
        "embed_base_url": "https://embed.example/v1",
        "embed_model": "embed-model",
        "embed_dim": EMBED_DIM,
        "embed_paid_price_in": 0.15,
    }
    values.update(overrides)
    return ProviderSettings(_env_file=None, **values)


def layer(config, handler, store=None, clock=None):
    transport = StubTransport(handler)
    built = ProviderLayer(
        config,
        store=store or MemoryUsageStore(),
        transport=transport,
        now=clock or Clock(),
        environ=ENV,
    )
    return built, transport

    """Answers by host. A value is a response, a list used in order (last one repeats) or a callable."""
    """Handler that answers by host; a value may be a response, a list consumed in order, or a callable."""

    def handler(url, headers, body):
        host = url.split("/")[2].split(".")[0]
        answer = responses[host]
        if isinstance(answer, list):
            answer = answer.pop(0) if len(answer) > 1 else answer[0]
        return answer(url, headers, body) if callable(answer) else answer

    return handler


# --- R-LLM-01: one interface over the OpenAI-compatible protocol, slots from configuration ----


def test_slots_come_from_configuration_and_none_is_hard_coded():
    config = settings([slot("a"), slot("b")])
    providers, transport = layer(config, lambda *_: chat_ok())

    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["a.example", "b.example"]
    assert [call["body"]["model"] for call in transport.calls] == ["model-a", "model-b"]


def test_request_is_an_openai_chat_completion_with_schema_and_slot_settings():
    config = settings(
        [slot("a", reasoning_params={"reasoning_effort": "low"}, max_output_tokens=900)]
    )
    providers, transport = layer(config, lambda *_: chat_ok('{"ok": true}', 120, 40))

    result = providers.generate(MESSAGES, SCHEMA)

    call = transport.calls[0]
    assert call["url"] == "https://a.example/v1/chat/completions"
    assert call["headers"]["Authorization"] == "Bearer sk-test-a"
    assert call["timeout"] == 30
    body = call["body"]
    assert body["messages"] == MESSAGES
    assert body["response_format"]["type"] == "json_schema"
    assert body["response_format"]["json_schema"]["schema"] == SCHEMA
    assert body["max_tokens"] == 900
    assert body["reasoning_effort"] == "low"
    assert (result.outcome, result.slot, result.model) == ("ok", "a", "model-a")
    assert (result.content, result.tokens_in, result.tokens_out) == ('{"ok": true}', 120, 40)
    assert result.cost_usd == 0


def test_output_limit_defaults_to_answer_max_output_tokens():
    providers, transport = layer(
        settings([slot("a")], answer_max_output_tokens=600), lambda *_: chat_ok()
    )

    providers.generate(MESSAGES, SCHEMA)

    assert transport.calls[0]["body"]["max_tokens"] == 600


@pytest.mark.parametrize("key", ["model", "messages", "max_tokens", "response_format", "stream"])
def test_reasoning_params_cannot_override_the_request(key):
    with pytest.raises(ValidationError):
        slot("a", reasoning_params={key: "x"})


def test_slot_names_must_be_unique_and_the_list_not_empty():
    with pytest.raises(ValidationError):
        settings([slot("a"), slot("a")])
    with pytest.raises(ValidationError):
        settings([])


def test_slot_with_missing_key_is_skipped_and_the_key_name_is_not_a_value():
    config = settings([slot("a"), slot("b")])
    providers, transport = layer(config, lambda *_: chat_ok())
    providers.environ = {k: v for k, v in ENV.items() if k != "KEY_A"}

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.slot == "b"
    assert transport.hosts() == ["b.example"]


# --- R-LLM-02: free slots take turns; rate limits and server errors cool a slot down ---------


def test_free_slots_take_turns_per_request():
    providers, transport = layer(settings([slot("a"), slot("b")]), lambda *_: chat_ok())

    for _ in range(4):
        providers.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["a.example", "b.example", "a.example", "b.example"]


@pytest.mark.parametrize(
    "failure",
    [respond(429, GROQ_MINUTE), respond(500, {"error": "boom"}), respond(503, b"unavailable")],
)
def test_rate_limited_or_failing_slot_cools_down_and_the_request_moves_on(failure):
    clock = Clock()
    handler = by_host({"a": [failure, chat_ok()], "b": chat_ok()})
    providers, transport = layer(settings([slot("a"), slot("b")]), handler, clock=clock)

    first = providers.generate(MESSAGES, SCHEMA)
    second = providers.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)

    assert (first.outcome, first.slot, second.slot) == ("ok", "b", "b")
    assert transport.hosts() == ["a.example", "b.example", "b.example", "a.example", "b.example"]


def test_network_error_cools_the_slot_down():
    providers, transport = layer(
        settings([slot("a"), slot("b")]), by_host({"a": network_error, "b": chat_ok()})
    )

    first = providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)

    assert first.slot == "b"
    assert transport.hosts() == ["a.example", "b.example", "b.example"]


def test_other_client_error_moves_on_without_cooling_down():
    handler = by_host(
        {"a": [respond(400, {"error": "json_validate_failed"}), chat_ok()], "b": chat_ok()}
    )
    providers, transport = layer(settings([slot("a"), slot("b")]), handler)

    first = providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)

    assert first.slot == "b"
    assert transport.hosts() == ["a.example", "b.example", "b.example", "a.example"]


def test_minute_limit_rests_only_for_the_cooldown():
    clock = Clock()
    minute = respond(
        429, google_quota("GenerateRequestsPerMinutePerProjectPerModel-FreeTier", "20s")
    )
    providers, transport = layer(
        settings([slot("a"), slot("b")]),
        by_host({"a": [minute, chat_ok()], "b": chat_ok()}),
        clock=clock,
    )

    providers.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)

    assert "a.example" in transport.hosts()[-2:]


@pytest.mark.parametrize(
    "daily, rest_seconds",
    [
        (respond(429, GROQ_DAILY, {"retry-after": "3724"}), 3724),
        (
            respond(
                429, google_quota("GenerateRequestsPerDayPerProjectPerModel-FreeTier", "7200s")
            ),
            7200,
        ),
    ],
    ids=["groq", "google"],
)
def test_daily_quota_rests_until_the_reset_the_provider_reports(daily, rest_seconds):
    clock = Clock()
    providers, transport = layer(
        settings([slot("a"), slot("b")]),
        by_host({"a": [daily, chat_ok()], "b": chat_ok()}),
        clock=clock,
    )

    providers.generate(MESSAGES, SCHEMA)
    clock.advance(COOLDOWN + 1)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)
    assert transport.hosts() == ["a.example", "b.example", "b.example", "b.example"]

    clock.advance(rest_seconds - COOLDOWN)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)
    assert "a.example" in transport.hosts()[-2:]


def test_daily_quota_without_a_reported_reset_rests_until_midnight_utc():
    clock = Clock(datetime(2026, 12, 9, 10, 0, 0, tzinfo=UTC))
    handler = by_host({"a": [respond(429, GROQ_DAILY_NO_RESET), chat_ok()], "b": chat_ok()})
    providers, transport = layer(settings([slot("a"), slot("b")]), handler, clock=clock)

    providers.generate(MESSAGES, SCHEMA)
    clock.current = datetime(2026, 12, 9, 23, 59, 0, tzinfo=UTC)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)
    assert "a.example" not in transport.hosts()[1:]

    clock.current = datetime(2026, 12, 10, 0, 0, 1, tzinfo=UTC)
    providers.generate(MESSAGES, SCHEMA)
    providers.generate(MESSAGES, SCHEMA)
    assert "a.example" in transport.hosts()[-2:]


def test_every_slot_rate_limited_is_limit_reached():
    providers, _ = layer(settings([slot("a"), slot("b")]), lambda *_: respond(429, GROQ_MINUTE))

    result = providers.generate(MESSAGES, SCHEMA)

    assert (result.outcome, result.content) == ("limit_reached", None)


def test_failure_that_is_not_a_limit_is_error():
    providers, _ = layer(settings([slot("a")]), lambda *_: respond(400, {"error": "bad request"}))

    assert providers.generate(MESSAGES, SCHEMA).outcome == "error"


# --- R-LLM-03: the paid slot, only when every free slot cools down, within both caps ----------


def test_paid_slot_is_not_used_while_a_free_slot_is_available():
    providers, transport = layer(settings([slot("a"), slot("p", paid=True)]), lambda *_: chat_ok())

    for _ in range(3):
        providers.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["a.example"] * 3


def test_paid_slot_is_used_when_every_free_slot_is_cooling_down_and_its_cost_is_recorded():
    store = MemoryUsageStore()
    clock = Clock()
    handler = by_host(
        {"a": respond(429, GROQ_MINUTE), "b": respond(500, {}), "p": chat_ok("{}", 1000, 200)}
    )
    providers, transport = layer(
        settings([slot("a"), slot("b"), slot("p", paid=True)]), handler, store=store, clock=clock
    )

    result = providers.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["a.example", "b.example", "p.example"]
    assert (result.outcome, result.slot) == ("ok", "p")
    # 1,000 tokens in at $0.30 and 200 out at $2.50 per million: $0.0008.
    assert result.cost_usd == pytest.approx(0.0008)
    assert store.paid_spent_micro_usd(clock()) == 800


def test_paid_request_above_the_per_request_cap_is_limit_reached_without_a_call():
    config = settings([slot("p", paid=True)], paid_max_request_usd=0.0001)
    providers, transport = layer(config, lambda *_: chat_ok())

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.outcome == "limit_reached"
    assert transport.calls == []


def test_paid_request_above_the_daily_cap_is_limit_reached_without_a_call():
    store = MemoryUsageStore()
    clock = Clock()
    store.reserve_paid(500_000, 500_000, clock())
    config = settings([slot("p", paid=True)], paid_daily_cap_usd=0.50)
    providers, transport = layer(config, lambda *_: chat_ok(), store=store, clock=clock)

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.outcome == "limit_reached"
    assert transport.calls == []


def test_failed_paid_call_releases_its_reservation():
    store = MemoryUsageStore()
    clock = Clock()
    providers, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: respond(500, {}), store=store, clock=clock
    )

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.outcome == "error"
    assert store.paid_spent_micro_usd(clock()) == 0


def test_paid_call_without_reported_usage_keeps_its_reserved_estimate():
    store = MemoryUsageStore()
    clock = Clock()
    no_usage = respond(200, {"choices": [{"message": {"content": "{}"}, "finish_reason": "stop"}]})
    providers, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: no_usage, store=store, clock=clock
    )

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.outcome == "ok"
    assert store.paid_spent_micro_usd(clock()) > 0
    assert result.cost_usd == pytest.approx(store.paid_spent_micro_usd(clock()) / 1_000_000)


# --- R-LLM-04: pinning ------------------------------------------------------------------------


def test_pinned_slot_is_the_only_one_used():
    providers, transport = layer(
        settings([slot("a"), slot("b")], llm_pin_slot="b"), lambda *_: chat_ok()
    )

    for _ in range(3):
        providers.generate(MESSAGES, SCHEMA)

    assert transport.hosts() == ["b.example"] * 3


def test_pinned_slot_gets_no_fallback_when_it_is_limited():
    handler = by_host({"a": chat_ok(), "b": respond(429, GROQ_MINUTE)})
    providers, transport = layer(settings([slot("a"), slot("b")], llm_pin_slot="b"), handler)

    result = providers.generate(MESSAGES, SCHEMA)

    assert result.outcome == "limit_reached"
    assert transport.hosts() == ["b.example"]


def test_pinned_paid_slot_still_obeys_the_caps():
    config = settings(
        [slot("a"), slot("p", paid=True)], llm_pin_slot="p", paid_max_request_usd=0.0001
    )
    providers, transport = layer(config, lambda *_: chat_ok())

    assert providers.generate(MESSAGES, SCHEMA).outcome == "limit_reached"
    assert transport.calls == []


def test_pin_must_name_a_configured_slot():
    with pytest.raises(ValidationError):
        settings([slot("a")], llm_pin_slot="missing")


# --- R-LLM-05: embeddings, free key first for questions, paid key only for indexing ------------


def embed_handler(free=None, paid=None, reverse=False):
    def handler(url, headers, body):
        key = headers["Authorization"].removeprefix("Bearer ")
        override = free if key == ENV["EMBED_API_KEY"] else paid
        return override if override is not None else embed_ok(body, EMBED_DIM, reverse=reverse)

    return handler


def keys_used(transport):
    return [call["headers"]["Authorization"].removeprefix("Bearer ") for call in transport.calls]


def test_question_embedding_uses_the_free_key_first():
    providers, transport = layer(settings([slot("a")]), embed_handler())

    result = providers.embed_query("How tight is the nut?")

    call = transport.calls[0]
    assert call["url"] == "https://embed.example/v1/embeddings"
    assert call["body"] == {
        "model": "embed-model",
        "input": ["How tight is the nut?"],
        "dimensions": EMBED_DIM,
    }
    assert keys_used(transport) == [ENV["EMBED_API_KEY"]]
    assert (result.key, len(result.vector), result.cost_usd) == ("free", EMBED_DIM, 0)


@pytest.mark.parametrize("failure", [respond(429, {}), respond(503, {})])
def test_question_embedding_moves_to_the_paid_key_when_the_free_key_fails(failure):
    providers, transport = layer(settings([slot("a")]), embed_handler(free=failure))

    result = providers.embed_query("q")

    assert keys_used(transport) == [ENV["EMBED_API_KEY"], ENV["EMBED_PAID_API_KEY"]]
    assert result.key == "paid"


def test_question_embedding_moves_to_the_paid_key_at_the_daily_free_ceiling():
    providers, transport = layer(
        settings([slot("a")], global_embed_calls_per_day=2), embed_handler()
    )

    keys = [providers.embed_query("q").key for _ in range(3)]

    assert keys == ["free", "free", "paid"]


def test_question_embedding_moves_to_the_paid_key_at_the_per_minute_free_ceiling():
    clock = Clock()
    providers, _ = layer(
        settings([slot("a")], embed_free_texts_per_minute=2), embed_handler(), clock=clock
    )

    keys = [providers.embed_query("q").key for _ in range(3)]
    clock.advance(61)
    keys.append(providers.embed_query("q").key)

    assert keys == ["free", "free", "paid", "free"]


def test_indexing_uses_only_the_paid_key_in_batches_and_keeps_the_order():
    providers, transport = layer(
        settings([slot("a")], embed_batch_size=2), embed_handler(reverse=True)
    )

    vectors = providers.embed_documents(["t0", "t1", "t2", "t3", "t4"])

    assert keys_used(transport) == [ENV["EMBED_PAID_API_KEY"]] * 3
    assert [call["body"]["input"] for call in transport.calls] == [
        ["t0", "t1"],
        ["t2", "t3"],
        ["t4"],
    ]
    assert all(call["body"]["dimensions"] == EMBED_DIM for call in transport.calls)
    assert [vector[0] for vector in vectors] == [0.0, 1.0, 0.0, 1.0, 0.0]


def test_indexing_cost_counts_toward_the_daily_cap():
    store = MemoryUsageStore()
    clock = Clock()
    store.reserve_paid(500_000, 500_000, clock())
    providers, transport = layer(settings([slot("a")]), embed_handler(), store=store, clock=clock)

    with pytest.raises(LimitReached):
        providers.embed_documents(["t0"])
    assert transport.calls == []


def test_indexing_spend_is_recorded():
    store = MemoryUsageStore()
    clock = Clock()

    def handler(url, headers, body):
        return embed_ok(body, EMBED_DIM, prompt_tokens=20_000)

    providers, _ = layer(settings([slot("a")]), handler, store=store, clock=clock)

    providers.embed_documents(["t0", "t1"])

    # 20,000 tokens at $0.15 per million: $0.003.
    assert store.paid_spent_micro_usd(clock()) == 3000


def test_embedding_of_the_wrong_size_is_an_error():
    def handler(url, headers, body):
        return embed_ok(body, EMBED_DIM + 1)

    providers, _ = layer(settings([slot("a")]), handler)

    with pytest.raises(ProviderError):
        providers.embed_documents(["t0"])


# --- R-LLM-06: a tenant profile replaces the global slots when present ------------------------


def test_absent_tenant_profile_uses_the_global_slots():
    config = settings([slot("a")])

    assert slots_for_profile(None, config) == config.llm_slots


def test_tenant_profile_replaces_the_global_slots():
    config = settings([slot("a")])
    profile = [slot("t").model_dump()]
    providers, transport = layer(config, lambda *_: chat_ok())

    result = providers.generate(MESSAGES, SCHEMA, slots=slots_for_profile(profile, config))

    assert result.slot == "t"
    assert transport.hosts() == ["t.example"]
