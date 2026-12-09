"""Acceptance tests for T-027a: embedding answers without `index`, charges kept after HTTP 200,
and failure reasons in the logs (R-LLM-05, R-LLM-03, R-ABU-05, R-ING-06)."""

import logging

import pytest

from app.providers import ProviderError
from tests.provider_fakes import Clock, MemoryUsageStore, chat_ok, respond
from tests.test_providers import EMBED_DIM, ENV, MESSAGES, SCHEMA, layer, settings, slot

QUESTION = "Which documents do I need to bring to my first appointment at the clinic?"
CHUNKS = [
    "Bring an identity document with a photo and your health plan card.",
    "Arrive fifteen minutes early to update your registration at the front desk.",
    "Exams done elsewhere in the last six months should come with the written report.",
]


def gemini_answer(body):
    """An embeddings answer as the Gemini OpenAI-compatible endpoint sends it (live, 2026-12-09):
    the first item has no `index` (proto3 omits the default 0), the others carry 1, 2, ..."""
    data = []
    for n, _ in enumerate(body["input"]):
        item = {"object": "embedding", "embedding": [float(n + 1)] + [0.5] * (EMBED_DIM - 1)}
        if n:
            item["index"] = n
        data.append(item)
    return respond(200, {"object": "list", "data": data})


# --- R-LLM-05: a missing `index` counts as 0; vectors follow the indexes ---------------------


def test_indexing_reads_an_answer_without_index_in_the_order_sent():
    providers, transport = layer(
        settings([slot("a")], embed_batch_size=2), lambda url, headers, body: gemini_answer(body)
    )

    vectors = providers.embed_documents(CHUNKS)

    assert [call["body"]["input"] for call in transport.calls] == [CHUNKS[:2], CHUNKS[2:]]
    assert [vector[0] for vector in vectors] == [1.0, 2.0, 1.0]


def test_question_embedding_reads_an_answer_without_index():
    providers, _ = layer(settings([slot("a")]), lambda url, headers, body: gemini_answer(body))

    result = providers.embed_query(QUESTION)

    assert (result.key, result.vector[0], len(result.vector)) == ("free", 1.0, EMBED_DIM)


# --- R-LLM-03 / R-ABU-05: a paid call the provider answered with 200 stays charged --------------


@pytest.mark.parametrize(
    "answer",
    [respond(200, b"{"), respond(200, {"data": [{"object": "embedding"}]}), respond(200, {})],
    ids=["not-json", "no-vector", "no-data"],
)
def test_paid_embedding_answered_200_but_unreadable_keeps_its_charge(answer):
    store, clock = MemoryUsageStore(), Clock()
    providers, _ = layer(settings([slot("a")]), lambda *_: answer, store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers.embed_documents(CHUNKS)

    assert store.paid_spent_micro_usd(clock()) > 0


@pytest.mark.parametrize(
    "answer", [respond(400, {}), respond(429, {}), respond(503, {})], ids=["400", "429", "503"]
)
def test_paid_embedding_refused_by_the_provider_is_not_charged(answer):
    store, clock = MemoryUsageStore(), Clock()
    providers, _ = layer(settings([slot("a")]), lambda *_: answer, store=store, clock=clock)

    with pytest.raises(ProviderError):
        providers.embed_documents(CHUNKS)

    assert store.paid_spent_micro_usd(clock()) == 0


@pytest.mark.parametrize(
    "answer",
    [respond(200, b"not json"), respond(200, {"choices": []}), chat_ok(content=None)],
    ids=["not-json", "no-choice", "no-content"],
)
def test_paid_slot_answered_200_but_unusable_keeps_its_charge(answer):
    store, clock = MemoryUsageStore(), Clock()
    providers, _ = layer(
        settings([slot("p", paid=True)]), lambda *_: answer, store=store, clock=clock
    )

    generation = providers.generate(MESSAGES, SCHEMA)

    assert generation.outcome == "error"
    assert store.paid_spent_micro_usd(clock()) > 0


# --- Failure reasons: status and reason in the log and in the error, never the key -------------


@pytest.mark.parametrize(
    ("answer", "expected"),
    [
        (respond(503, {"error": {"message": "The model is overloaded."}}), "HTTP 503"),
        (respond(400, {"error": {"message": "Invalid dimensions."}}), "HTTP 400"),
        (respond(200, {"data": [{"object": "embedding"}]}), "HTTP 200"),
    ],
    ids=["503", "400", "200-unreadable"],
)
def test_embedding_failure_names_status_and_reason_without_the_key(answer, expected, caplog):
    providers, _ = layer(settings([slot("a")]), lambda *_: answer)

    with caplog.at_level(logging.WARNING), pytest.raises(ProviderError) as failure:
        providers.embed_documents(CHUNKS)

    logged = "\n".join(record.getMessage() for record in caplog.records)
    for text in (str(failure.value), logged):
        assert expected in text
        assert ENV["EMBED_PAID_API_KEY"] not in text
    if answer.status != 200:
        assert any(
            reason in logged for reason in ("The model is overloaded.", "Invalid dimensions.")
        )
