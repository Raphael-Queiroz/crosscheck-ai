"""Unit tests for T-024: parser edges, retry branches, ProviderLayer glue and live guards."""

import dataclasses
import json
import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.answer import (
    ANSWER_SCHEMA,
    SYSTEM_PROMPT,
    Answer,
    AnswerResult,
    Citation,
    Statement,
    build_messages,
    generate_answer,
    parse_answer,
)
from app.providers import Generation, ProviderLayer, ProviderSettings, Slot
from app.search import Hit

from .provider_fakes import Clock, MemoryUsageStore, StubTransport, chat_ok
from .test_answer_live import _build_free_layer, _FailUsageStore, _free_slots


def _hit(text: str, title: str = "Guia do paciente", page: int = 1, ordinal: int = 0) -> Hit:
    return Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title=title,
        revision="2026-01",
        page=page,
        ordinal=ordinal,
        text=text,
        similarity=0.75,
        score=0.03,
    )


def _ok_gen(content: str | None) -> Generation:
    return Generation(
        outcome="ok",
        slot="free-gemini",
        model="gemini-3.5-flash-lite",
        content=content,
        tokens_in=200,
        tokens_out=40,
        cost_usd=0.0,
        latency_ms=300,
    )


class _ScriptedLayer:
    def __init__(self, *results: Generation):
        self.results = list(results)
        self.calls: list[dict] = []

    def generate(self, messages, schema, slots=None):
        self.calls.append({"messages": messages, "schema": schema, "slots": slots})
        return self.results.pop(0)


VALID_PAYLOAD = {
    "answerable": True,
    "language": "en",
    "statements": [
        {
            "text": "The clinic opens at 8 a.m. on Saturdays.",
            "citations": [{"chunk": 1, "quote": "Saturdays from 8 a.m. to 12 p.m."}],
        }
    ],
}


# --- Model and parser edge cases -------------------------------------------------------------


def test_values_are_kept_verbatim_without_stripping_or_case_change():
    raw = json.dumps(
        {
            "answerable": True,
            "language": " Pt-BR ",
            "statements": [
                {
                    "text": "  Aos sábados, das 8h às 12h.  ",
                    "citations": [{"chunk": 1, "quote": "  das 8h às 12h  "}],
                }
            ],
        },
        ensure_ascii=False,
    )

    answer = parse_answer(raw)

    assert answer is not None
    assert answer.language == " Pt-BR "
    assert answer.statements[0].text == "  Aos sábados, das 8h às 12h.  "
    assert answer.statements[0].citations[0].quote == "  das 8h às 12h  "


def test_zero_negative_chunk_and_answerable_without_statements_stay_valid_for_verifier():
    raw = json.dumps(
        {
            "answerable": True,
            "language": "en",
            "statements": [
                {
                    "text": "Statement with out-of-range chunk numbers.",
                    "citations": [
                        {"chunk": 0, "quote": "zero"},
                        {"chunk": -2, "quote": "negative"},
                    ],
                }
            ],
        }
    )

    answer = parse_answer(raw)
    assert answer is not None
    assert [c.chunk for c in answer.statements[0].citations] == [0, -2]

    empty_answerable = parse_answer(
        json.dumps({"answerable": True, "language": "en", "statements": []})
    )
    assert empty_answerable is not None
    assert empty_answerable.answerable is True
    assert empty_answerable.statements == []


INVALID_EDGE_CASES = {
    "chunk as whole-number float 1.0": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": 1.0, "quote": "q"}]}]}'
    ),
    "chunk as scientific float 1e2": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": 1e2, "quote": "q"}]}]}'
    ),
    "chunk as false boolean": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": false, "quote": "q"}]}]}'
    ),
    "chunk as null": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": null, "quote": "q"}]}]}'
    ),
    "extra citation key": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": 1, "quote": "q", "page": 2}]}]}'
    ),
    "missing language": '{"answerable": false, "statements": []}',
    "language as int": '{"answerable": false, "language": 1, "statements": []}',
    "answerable as 0": '{"answerable": 0, "language": "en", "statements": []}',
    "answerable as null": '{"answerable": null, "language": "en", "statements": []}',
    "missing statement text": (
        '{"answerable": true, "language": "en", "statements": [{"citations": []}]}'
    ),
    "missing citation chunk": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"quote": "q"}]}]}'
    ),
    "missing citation quote": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": 1}]}]}'
    ),
    "whitespace-only quote": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": [{"chunk": 1, "quote": " \\t\\n "}]}]}'
    ),
    "citations not a list": (
        '{"answerable": true, "language": "en", '
        '"statements": [{"text": "ok", "citations": {"chunk": 1, "quote": "q"}}]}'
    ),
    "statement item not an object": '{"answerable": true, "language": "en", "statements": ["ok"]}',
    "citation item not an object": (
        '{"answerable": true, "language": "en", "statements": [{"text": "ok", "citations": ["q"]}]}'
    ),
    "leading prose around JSON": "Sure: " + json.dumps(VALID_PAYLOAD),
    "trailing prose after JSON": json.dumps(VALID_PAYLOAD) + " hope this helps!",
    "UTF-8 BOM prefix": "\ufeff" + json.dumps(VALID_PAYLOAD),
}


@pytest.mark.parametrize("content", INVALID_EDGE_CASES.values(), ids=INVALID_EDGE_CASES.keys())
def test_parse_answer_rejects_additional_invalid_cases(content):
    assert parse_answer(content) is None


def test_parse_answer_rejects_non_string_inputs():
    assert parse_answer(None) is None  # type: ignore[arg-type]
    assert parse_answer(json.dumps(VALID_PAYLOAD).encode()) is None  # type: ignore[arg-type]


def test_pydantic_models_enforce_strict_types_and_forbid_extras_directly():
    citation = Citation(chunk=1, quote="verbatim")
    statement = Statement(text="Claim.", citations=[citation])
    answer = Answer(answerable=True, language="en", statements=[statement])
    assert answer.statements[0].citations[0].quote == "verbatim"

    with pytest.raises(ValidationError):
        Citation(chunk=True, quote="q")
    with pytest.raises(ValidationError):
        Citation(chunk=1, quote="q", extra=1)  # type: ignore[call-arg]
    with pytest.raises(ValidationError):
        Citation(chunk=1, quote="   ")
    with pytest.raises(ValidationError):
        Statement(text="   ", citations=[])
    with pytest.raises(ValidationError):
        Answer(answerable=1, language="en", statements=[])  # type: ignore[arg-type]


# --- build_messages and AnswerResult ---------------------------------------------------------


def test_build_messages_numbers_hits_in_sequence_order_and_handles_empty_or_tuple():
    hits = (
        _hit("First chunk: café", title="Doc A", page=1),
        _hit('Second chunk: "quoted" \\ slash\nline 2', title="Doc B", page=7),
        _hit("Third chunk", title="Doc A", page=2),
    )

    messages = build_messages("Pergunta com acentuação?", hits)

    assert messages[0] == {"role": "system", "content": SYSTEM_PROMPT}
    assert "acentuação" in messages[1]["content"]
    assert "café" in messages[1]["content"]
    assert json.loads(messages[1]["content"]) == {
        "question": "Pergunta com acentuação?",
        "chunks": [
            {"chunk": 1, "document": "Doc A", "page": 1, "text": "First chunk: café"},
            {
                "chunk": 2,
                "document": "Doc B",
                "page": 7,
                "text": 'Second chunk: "quoted" \\ slash\nline 2',
            },
            {"chunk": 3, "document": "Doc A", "page": 2, "text": "Third chunk"},
        ],
    }

    empty_messages = build_messages("Anything?", ())
    assert json.loads(empty_messages[1]["content"]) == {"question": "Anything?", "chunks": []}


def test_answer_result_is_frozen():
    result = AnswerResult(outcome="invalid", answer=None, generations=())

    with pytest.raises(dataclasses.FrozenInstanceError):
        result.outcome = "ok"  # type: ignore[misc]


# --- generate_answer retry branches and ProviderLayer integration ----------------------------


def test_error_on_retry_is_reported_with_both_generations():
    first = _ok_gen("not json")
    second = Generation(outcome="error")
    layer = _ScriptedLayer(first, second)

    result = generate_answer(layer, "Question?", (_hit("Some text"),))

    assert result.outcome == "error"
    assert result.answer is None
    assert result.generations == (first, second)
    assert len(layer.calls) == 2


def test_ok_generation_with_none_content_is_retried_and_then_invalid():
    first = _ok_gen(None)
    second = _ok_gen(None)
    layer = _ScriptedLayer(first, second)

    result = generate_answer(layer, "Question?", [_hit("Some text")])

    assert result.outcome == "invalid"
    assert result.answer is None
    assert result.generations == (first, second)
    assert len(layer.calls) == 2


def test_generate_answer_works_end_to_end_with_provider_layer_and_retries_invalid_json():
    free_slot = Slot(
        name="free-a",
        base_url="https://free-a.example/v1",
        model="model-free",
        api_key_env="KEY_FREE",
        paid=False,
        price_in=0.0,
        price_out=0.0,
        reasoning_params={"reasoning_effort": "low"},
    )
    paid_slot = Slot(
        name="paid-a",
        base_url="https://paid-a.example/v1",
        model="model-paid",
        api_key_env="KEY_PAID",
        paid=True,
        price_in=0.3,
        price_out=2.5,
    )
    config = ProviderSettings(
        _env_file=None,
        llm_slots=[free_slot, paid_slot],
        llm_pin_slot="paid-a",
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model="embed-model",
        embed_dim=4,
        embed_paid_price_in=0.15,
    )
    responses = [
        chat_ok("not valid json", prompt_tokens=110, completion_tokens=20),
        chat_ok(json.dumps(VALID_PAYLOAD), prompt_tokens=115, completion_tokens=45),
    ]
    transport = StubTransport(lambda url, headers, body: responses.pop(0))
    layer = ProviderLayer(
        settings=config,
        store=MemoryUsageStore(),
        transport=transport,
        now=Clock(),
        environ={"KEY_FREE": "sk-free", "KEY_PAID": "sk-paid"},
    )
    hits = [_hit("Saturdays from 8 a.m. to 12 p.m.", title="Guide", page=2)]

    # Passing tenant/free slots ignores llm_pin_slot and hits only free-a.
    result = generate_answer(layer, "When does it open?", hits, slots=[free_slot])

    assert result.outcome == "ok"
    assert result.answer is not None
    assert result.answer.language == "en"
    assert len(result.generations) == 2
    assert [g.slot for g in result.generations] == ["free-a", "free-a"]
    assert [g.tokens_in for g in result.generations] == [110, 115]
    assert len(transport.calls) == 2
    assert transport.hosts() == ["free-a.example", "free-a.example"]
    body = transport.calls[0]["body"]
    assert body["messages"] == build_messages("When does it open?", hits)
    assert body["response_format"] == {
        "type": "json_schema",
        "json_schema": {"name": "crosscheck_answer", "strict": True, "schema": ANSWER_SCHEMA},
    }
    assert transport.calls[0]["body"] == transport.calls[1]["body"]


# --- Live test safety helpers ----------------------------------------------------------------


def test_live_helpers_filter_paid_slots_strip_paid_keys_and_fail_on_usage_store(monkeypatch):
    free_slot = Slot(
        name="free-only",
        base_url="https://free.example/v1",
        model="m-free",
        api_key_env="FREE_KEY",
        paid=False,
        price_in=0.0,
        price_out=0.0,
    )
    paid_slot = Slot(
        name="paid-only",
        base_url="https://paid.example/v1",
        model="m-paid",
        api_key_env="PAID_KEY",
        paid=True,
        price_in=0.3,
        price_out=2.5,
    )
    settings_mixed = ProviderSettings(
        _env_file=None,
        llm_slots=[free_slot, paid_slot],
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model="embed-model",
        embed_dim=4,
        embed_paid_price_in=0.15,
    )
    settings_paid_only = ProviderSettings(
        _env_file=None,
        llm_slots=[paid_slot],
        llm_slot_cooldown_seconds=60,
        llm_request_timeout_seconds=10,
        embed_base_url="https://embed.example/v1",
        embed_model="embed-model",
        embed_dim=4,
        embed_paid_price_in=0.15,
    )

    assert _free_slots(settings_mixed) == [free_slot]
    with pytest.raises(AssertionError):
        _free_slots(settings_paid_only)

    monkeypatch.setenv("FREE_KEY", "sk-free-val")
    monkeypatch.setenv("PAID_KEY", "sk-paid-val")
    layer = _build_free_layer(settings_mixed, free_slot)
    assert layer.environ == {"FREE_KEY": "sk-free-val"}
    assert "PAID_KEY" not in layer.environ

    with pytest.raises(AssertionError):
        _build_free_layer(settings_mixed, paid_slot)

    store = _FailUsageStore()
    now = datetime(2026, 12, 9, 12, 0, tzinfo=UTC)
    with pytest.raises(pytest.fail.Exception):
        store.paid_spent_micro_usd(now)
    with pytest.raises(pytest.fail.Exception):
        store.reserve_paid(1, 100, now)
    with pytest.raises(pytest.fail.Exception):
        store.adjust_paid(1, now)
    with pytest.raises(pytest.fail.Exception):
        store.reserve_free_embed(1, 100, 10, now)
