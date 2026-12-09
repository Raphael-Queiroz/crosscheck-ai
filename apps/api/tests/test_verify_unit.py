"""Implementer tests for T-025: the span finder against text.normalize, and edge cases."""

import random
import uuid

from app.answer import Answer, AnswerResult
from app.search import Hit
from app.text import normalize
from app.verify import find_quote, verify

ALPHABET = list("abc ABC\t\n  ßẞİıΣσςﬁÉé.,") + ["  "]


def random_text(rng: random.Random, size: int) -> str:
    return "".join(rng.choice(ALPHABET) for _ in range(size))


def test_every_span_is_a_substring_that_contains_the_quote():
    rng = random.Random(25)
    for _ in range(3000):
        chunk = random_text(rng, rng.randint(0, 30))
        start = rng.randint(0, len(chunk))
        quote = chunk[start : start + rng.randint(0, 10)]
        span = find_quote(quote, chunk)
        if not normalize(quote):
            assert span is None
            continue
        assert span is not None, (quote, chunk)
        assert span in chunk
        assert normalize(quote) in normalize(span)


def test_a_quote_not_in_the_chunk_is_never_found():
    rng = random.Random(26)
    for _ in range(3000):
        chunk = random_text(rng, rng.randint(0, 20))
        quote = random_text(rng, rng.randint(1, 6))
        span = find_quote(quote, chunk)
        assert (span is not None) == (
            bool(normalize(quote)) and normalize(quote) in normalize(chunk)
        )


def test_the_first_occurrence_wins():
    assert find_quote("on board", "Keep it on Board. Then on board again.") == "on Board"


def hit(text: str, revision: str | None = None) -> Hit:
    return Hit(uuid.uuid4(), uuid.uuid4(), "Doc", revision, 1, 0, text, 0.5, 0.01)


def result(chunk: int, quote: str) -> AnswerResult:
    answer = Answer.model_validate(
        {
            "answerable": True,
            "language": "en",
            "statements": [{"text": "A fact.", "citations": [{"chunk": chunk, "quote": quote}]}],
        }
    )
    return AnswerResult(outcome="ok", answer=answer, generations=())


def test_the_last_chunk_sent_can_be_cited_and_a_missing_revision_stays_none():
    hits = [hit("first chunk"), hit("second chunk"), hit("third chunk")]

    verified = verify(result(3, "third"), hits)

    assert verified.outcome == "answered"
    assert verified.sources[0]["quote"] == "third"
    assert verified.sources[0]["revision"] is None


def test_an_ok_result_without_an_answer_is_refused_unverified():
    verified = verify(AnswerResult(outcome="ok", answer=None, generations=()), [hit("x")])

    assert verified.outcome == "refused_unverified"
    assert verified.statements == []
