"""Unit tests for T-029b branches not covered by the acceptance tests."""

import uuid
from decimal import Decimal
from types import SimpleNamespace

import pytest
from pydantic import ValidationError

from app import pipeline
from app.config import Settings
from app.providers import EmbedResult
from app.search import Hit, SearchResult

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}
KEY = "RETRIEVAL_MIN_SIMILARITY"


@pytest.mark.parametrize("env_value", [None, "", "0.75"])
def test_none_argument_turns_threshold_off_regardless_of_env(monkeypatch, env_value):
    if env_value is None:
        monkeypatch.delenv(KEY, raising=False)
    else:
        monkeypatch.setenv(KEY, env_value)

    settings = Settings(**REQUIRED, retrieval_min_similarity=None)

    assert settings.retrieval_min_similarity is None


@pytest.mark.parametrize("raw", ["", "   "])
def test_blank_argument_uses_default_0_60(monkeypatch, raw):
    monkeypatch.delenv(KEY, raising=False)

    assert Settings(**REQUIRED, retrieval_min_similarity=raw).retrieval_min_similarity == 0.60


def test_other_minus_one_forms_turn_threshold_off(monkeypatch):
    monkeypatch.setenv(KEY, "-1e0")
    assert Settings(**REQUIRED).retrieval_min_similarity is None

    monkeypatch.delenv(KEY, raising=False)
    assert Settings(**REQUIRED, retrieval_min_similarity="-1").retrieval_min_similarity is None
    assert (
        Settings(**REQUIRED, retrieval_min_similarity=Decimal("-1")).retrieval_min_similarity
        is None
    )


@pytest.mark.parametrize("raw", ["true", "false", "null", "None"])
def test_boolean_and_null_strings_in_env_are_rejected(monkeypatch, raw):
    monkeypatch.setenv(KEY, raw)

    with pytest.raises(ValidationError):
        Settings(**REQUIRED)


def test_default_threshold_accepts_exact_0_60_similarity(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)
    hit = Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title="Doc",
        revision=None,
        page=1,
        ordinal=0,
        text="Some text.",
        similarity=0.60,
        score=0.5,
    )
    monkeypatch.setattr(
        pipeline, "search", lambda *a, **k: SearchResult(hits=[hit], best_similarity=0.60)
    )
    called = False

    def reach_model(*args, **kwargs):
        nonlocal called
        called = True
        raise RuntimeError("reached")

    monkeypatch.setattr(pipeline, "generate_answer", reach_model)
    providers = SimpleNamespace(
        settings=SimpleNamespace(embed_model="m"),
        embed_query=lambda text: EmbedResult(vector=[1.0], key="paid", cost_usd=0.0),
    )

    with pytest.raises(RuntimeError, match="reached"):
        pipeline.answer_question(
            None, uuid.uuid4(), None, "On-topic?", Settings(**REQUIRED), providers
        )

    assert called
