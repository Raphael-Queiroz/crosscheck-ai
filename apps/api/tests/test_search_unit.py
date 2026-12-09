"""Unit tests for T-023 pure-Python validation, dataclasses, evidence check and settings."""

import dataclasses
import math
import uuid
from pathlib import Path

import pytest

from app.config import Settings
from app.search import Hit, SearchResult, lacks_evidence, search

REQUIRED_SETTINGS = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}
ENV_EXAMPLE = Path(__file__).resolve().parents[3] / ".env.example"


def test_hit_and_search_result_are_frozen_dataclasses():
    hit = Hit(
        chunk_id=uuid.uuid4(),
        document_id=uuid.uuid4(),
        title="Manual",
        revision=None,
        page=1,
        ordinal=0,
        text="Safety wire",
        similarity=0.8,
        score=0.016,
    )
    result = SearchResult(hits=[hit], best_similarity=0.8)

    with pytest.raises(dataclasses.FrozenInstanceError):
        hit.score = 0.0  # type: ignore[misc]
    with pytest.raises(dataclasses.FrozenInstanceError):
        result.best_similarity = 0.0  # type: ignore[misc]


@pytest.mark.parametrize(
    ("best", "threshold", "expected"),
    [
        (None, 0.0, True),
        (None, -1.0, True),
        (math.nan, 0.0, True),
        (-0.5, 0.0, True),
        (0.0, 0.0, False),
        (0.5, 0.5, False),
        (0.499999, 0.5, True),
        (1.0, 0.5, False),
    ],
)
def test_lacks_evidence_handles_boundaries_and_nan(best, threshold, expected):
    result = SearchResult(hits=[], best_similarity=best)

    assert lacks_evidence(result, threshold) is expected


@pytest.mark.parametrize("bad_threshold", [math.nan, math.inf, -math.inf, True, False, "0.5"])
def test_lacks_evidence_rejects_non_finite_or_non_numeric_threshold(bad_threshold):
    result = SearchResult(hits=[], best_similarity=0.5)

    with pytest.raises(ValueError, match="min_similarity"):
        lacks_evidence(result, bad_threshold)


def _call_search(**overrides):
    kwargs = {
        "query": "castellated",
        "query_vector": [1.0, 0.0],
        "embedding_model": "embed-v1",
        "top_k": 4,
        "candidates": 10,
        "rrf_k": 60,
    }
    kwargs.update(overrides)
    # Validation must fail before touching the connection.
    return search(None, uuid.uuid4(), **kwargs)  # type: ignore[arg-type]


@pytest.mark.parametrize("param", ["top_k", "candidates", "rrf_k"])
@pytest.mark.parametrize("bad_value", [0, -1, True, False, 1.5, "8"])
def test_search_rejects_non_positive_or_non_integer_limits(param, bad_value):
    with pytest.raises(ValueError, match=param):
        _call_search(**{param: bad_value})


@pytest.mark.parametrize(
    "bad_vector",
    [
        [],
        [0.0, 0.0, 0.0],
        [1.0, math.nan],
        [1.0, math.inf],
        [1.0, -math.inf],
        [True, 0.0],
        ["1.0", 0.0],
        [None, 1.0],
        "1.0",
    ],
)
def test_search_rejects_invalid_query_vector(bad_vector):
    with pytest.raises(ValueError, match="query_vector"):
        _call_search(query_vector=bad_vector)


@pytest.mark.parametrize("bad_model", ["", "   ", None, 123])
def test_search_rejects_blank_embedding_model(bad_model):
    with pytest.raises(ValueError, match="embedding_model"):
        _call_search(embedding_model=bad_model)


def test_search_rejects_non_string_query():
    with pytest.raises(ValueError, match="query"):
        _call_search(query=None)


def test_search_rejects_invalid_tenant_id_before_querying():
    with pytest.raises(ValueError):
        search(
            None,  # type: ignore[arg-type]
            "not-a-uuid",
            query="castellated",
            query_vector=[1.0, 0.0],
            embedding_model="embed-v1",
            top_k=4,
            candidates=10,
            rrf_k=60,
        )


@pytest.mark.parametrize("key", ["retrieval_top_k", "retrieval_candidates", "retrieval_rrf_k"])
def test_retrieval_settings_reject_negative_values(key):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **REQUIRED_SETTINGS, **{key: -3})


def test_retrieval_settings_accept_custom_positive_values():
    settings = Settings(
        _env_file=None,
        **REQUIRED_SETTINGS,
        retrieval_top_k=5,
        retrieval_candidates=20,
        retrieval_rrf_k=40,
    )

    assert (settings.retrieval_top_k, settings.retrieval_candidates, settings.retrieval_rrf_k) == (
        5,
        20,
        40,
    )


def test_env_example_lists_retrieval_keys_without_values():
    entries = {}
    for line in ENV_EXAMPLE.read_text(encoding="utf-8").splitlines():
        stripped = line.strip()
        if stripped and not stripped.startswith("#") and "=" in stripped:
            key, value = stripped.split("=", 1)
            entries[key.strip()] = value.strip()

    # RETRIEVAL_MIN_SIMILARITY joined the list in T-026 (D-025 point 1).
    for key in (
        "RETRIEVAL_TOP_K",
        "RETRIEVAL_CANDIDATES",
        "RETRIEVAL_RRF_K",
        "RETRIEVAL_MIN_SIMILARITY",
    ):
        assert key in entries
        assert entries[key] == ""
