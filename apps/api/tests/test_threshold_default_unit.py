"""Acceptance tests for T-029b: the evidence threshold defaults to 0.60; -1 is off (D-033)."""

import uuid
from pathlib import Path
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
COMPOSE = Path(__file__).parents[3] / "docker-compose.yml"
KEY = "RETRIEVAL_MIN_SIMILARITY"


# --- Settings --------------------------------------------------------------------------------


def test_unset_threshold_defaults_to_0_60(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)

    assert Settings(**REQUIRED).retrieval_min_similarity == 0.60


@pytest.mark.parametrize("raw", ["", "   ", "\t"])
def test_blank_threshold_env_means_the_default_0_60(monkeypatch, raw):
    monkeypatch.setenv(KEY, raw)

    assert Settings(**REQUIRED).retrieval_min_similarity == 0.60


@pytest.mark.parametrize("raw", ["-1", "-1.0", " -1 ", "-1.00"])
def test_minus_one_in_env_turns_the_threshold_off(monkeypatch, raw):
    monkeypatch.setenv(KEY, raw)

    assert Settings(**REQUIRED).retrieval_min_similarity is None


@pytest.mark.parametrize("value", [-1, -1.0])
def test_minus_one_as_argument_turns_the_threshold_off(monkeypatch, value):
    monkeypatch.delenv(KEY, raising=False)

    assert Settings(**REQUIRED, retrieval_min_similarity=value).retrieval_min_similarity is None


@pytest.mark.parametrize(
    ("raw", "expected"), [("0.42", 0.42), ("0", 0.0), ("1", 1.0), ("-0.99", -0.99)]
)
def test_other_threshold_values_in_range_are_kept(monkeypatch, raw, expected):
    monkeypatch.setenv(KEY, raw)

    assert Settings(**REQUIRED).retrieval_min_similarity == expected


@pytest.mark.parametrize("raw", ["abc", "1.5", "-1.01", "nan", "inf", "-inf"])
def test_invalid_threshold_env_is_rejected(monkeypatch, raw):
    monkeypatch.setenv(KEY, raw)

    with pytest.raises(ValidationError):
        Settings(**REQUIRED)


# --- docker-compose.yml ----------------------------------------------------------------------


def test_compose_passes_the_0_60_default_to_the_api():
    text = COMPOSE.read_text(encoding="utf-8")
    api = text.split("\n  api:\n", 1)[1].split("\n  web:\n", 1)[0]

    assert f"      {KEY}: ${{{KEY}:-0.60}}" in api


# --- Pipeline: the check runs by default (R-RET-03) ------------------------------------------


class ModelCalled(Exception):
    pass


def _hit(similarity: float) -> Hit:
    return Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title="Doc",
        revision=None,
        page=1,
        ordinal=0,
        text="Some text.",
        similarity=similarity,
        score=0.5,
    )


def _run(monkeypatch, settings: Settings, best: float):
    hits = [_hit(best)]
    monkeypatch.setattr(
        pipeline, "search", lambda *a, **k: SearchResult(hits=hits, best_similarity=best)
    )

    def no_model(*args, **kwargs):
        raise ModelCalled

    monkeypatch.setattr(pipeline, "generate_answer", no_model)
    providers = SimpleNamespace(
        settings=SimpleNamespace(embed_model="m"),
        embed_query=lambda text: EmbedResult(vector=[1.0], key="paid", cost_usd=0.0),
    )
    return pipeline.answer_question(None, uuid.uuid4(), None, "Off-topic?", settings, providers)


def test_default_settings_refuse_below_0_60_without_a_model_call(monkeypatch):
    monkeypatch.delenv(KEY, raising=False)

    result = _run(monkeypatch, Settings(**REQUIRED), best=0.59)

    assert result.verified.outcome == "refused_no_evidence"
    assert result.generations == ()


def test_blank_env_refuses_below_0_60_without_a_model_call(monkeypatch):
    monkeypatch.setenv(KEY, "")

    result = _run(monkeypatch, Settings(**REQUIRED), best=0.30)

    assert result.verified.outcome == "refused_no_evidence"


def test_minus_one_sends_a_low_similarity_question_to_the_model(monkeypatch):
    monkeypatch.setenv(KEY, "-1")

    with pytest.raises(ModelCalled):
        _run(monkeypatch, Settings(**REQUIRED), best=-0.5)
