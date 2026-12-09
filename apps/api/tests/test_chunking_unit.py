"""Unit tests covering edge cases and branches of app.chunking and chunk settings."""

from dataclasses import FrozenInstanceError

import pytest
from pydantic import ValidationError

from app import chunking
from app.chunking import Chunk, NoTextError, chunk_document, chunk_pages
from app.config import Settings

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def test_chunk_is_frozen_and_hashable():
    chunk = Chunk(page=1, ordinal=0, text="Check the torque.")
    assert chunk == Chunk(page=1, ordinal=0, text="Check the torque.")
    assert hash(chunk) == hash(Chunk(page=1, ordinal=0, text="Check the torque."))
    with pytest.raises(FrozenInstanceError):
        chunk.text = "changed"  # type: ignore[misc]


def test_empty_and_whitespace_only_page_lists_return_no_chunks():
    assert chunk_pages([], 200, 50) == []
    assert chunk_pages(["", "   \n\t\r  ", "\u00a0"], 200, 50) == []


def test_zero_page_pdf_raises_no_text(tmp_path, monkeypatch):
    monkeypatch.setattr(chunking, "extract_pages", lambda _path: [])

    with pytest.raises(NoTextError) as caught:
        chunk_document(tmp_path / "empty.pdf", 200, 50)

    assert caught.value.reason == "no_text"


@pytest.mark.parametrize(
    "chars, overlap",
    [
        (0, 0),
        (-10, 0),
        (10, -1),
        (10, 10),
        (10, 15),
        (True, 0),
        (10, False),
    ],
)
def test_invalid_params_rejected_before_reading_pdf(tmp_path, monkeypatch, chars, overlap):
    def should_not_be_called(_path):
        raise AssertionError("extract_pages should not be called on invalid params")

    monkeypatch.setattr(chunking, "extract_pages", should_not_be_called)

    with pytest.raises(ValueError):
        chunk_pages([], chars, overlap)
    with pytest.raises(ValueError):
        chunk_document(tmp_path / "never.pdf", chars, overlap)


def test_zero_overlap_splits_cleanly_without_overlap():
    page = "alpha beta gamma delta epsilon zeta eta theta"
    chunks = chunk_pages([page], chunk_chars=18, chunk_overlap=0)

    assert len(chunks) > 1
    assert all(0 < len(c.text) <= 18 for c in chunks)
    # With zero overlap and normal words, each word appears once in reading order.
    assert [w for c in chunks for w in c.text.split()] == page.split()


def test_zero_overlap_hard_cut_loses_no_characters():
    page = "x" * 25 + " tail"
    chunks = chunk_pages([page], chunk_chars=10, chunk_overlap=0)

    assert [c.text for c in chunks] == ["x" * 10, "x" * 10, "xxxxx tail"]


def test_smallest_valid_chunk_size_one_with_zero_overlap():
    chunks = chunk_pages(["a b cd"], chunk_chars=1, chunk_overlap=0)

    assert [c.text for c in chunks] == ["a", "b", "c", "d"]


def test_word_ending_at_exact_limit_is_not_cut():
    page = "0123456789 next"
    chunks = chunk_pages([page], chunk_chars=10, chunk_overlap=3)

    assert [c.text for c in chunks] == ["0123456789", "next"]


def test_long_word_after_prose_produces_no_redundant_suffix_chunks():
    page = "one two three " + "x" * 25
    chunks = chunk_pages([page], chunk_chars=20, chunk_overlap=5)

    assert [c.text for c in chunks] == ["one two three", "x" * 20, "x" * 10]


def test_long_word_before_prose_transitions_back_to_word_boundaries():
    page = "x" * 25 + " alpha beta gamma delta"
    chunks = chunk_pages([page], chunk_chars=20, chunk_overlap=5)

    assert all(0 < len(c.text) <= 20 for c in chunks)
    assert chunks[0].text == "x" * 20
    assert chunks[1].text.startswith("x" * 10 + " ")
    all_words = {w for c in chunks for w in c.text.split()}
    assert {"alpha", "beta", "gamma", "delta"} <= all_words


def test_huge_whitespace_gap_produces_no_redundant_chunks():
    page = "a b c d e" + " " * 120 + "z"
    chunks = chunk_pages([page], chunk_chars=20, chunk_overlap=5)

    assert [c.text for c in chunks] == ["a b c d e", "z"]


def test_pypdf_leading_blank_lines_and_trailing_spaces_preserve_exact_slices():
    page = "   \n" * 30 + "Line one text.   \nLine two text.   \nLine three text.   \n"
    chunks = chunk_pages([page], chunk_chars=30, chunk_overlap=8)

    assert len(chunks) > 1
    for chunk in chunks:
        assert 0 < len(chunk.text) <= 30
        assert chunk.text == chunk.text.strip()
        assert chunk.text in page


def test_maximum_overlap_terminates_and_advances():
    page = "a b c d e f g h"
    chunks = chunk_pages([page], chunk_chars=5, chunk_overlap=4)

    assert [c.text for c in chunks] == ["a b c", "b c d", "c d e", "d e f", "e f g", "f g h"]


def test_unicode_text_and_nbsp_preserved_verbatim():
    page = "Clínica\u00a0Serra Clara atendimento das 8h às 18h na rua das Acácias."
    chunks = chunk_pages([page], chunk_chars=28, chunk_overlap=8)

    assert len(chunks) > 1
    for chunk in chunks:
        assert chunk.text in page
        assert len(chunk.text) <= 28
    assert set(page.split()) <= {w for c in chunks for w in c.text.split()}


@pytest.mark.parametrize(
    "page",
    [
        "short",
        "a " * 60 + "end",
        "word1" + " " * 30 + "word2 " + "word3 " * 15,
        "alpha " + "x" * 45 + " beta " + "y" * 45 + " gamma",
        "w1 w2 w3 w4 w5 " + "z" * 19 + " tail",
        "x" * 21 + " " + "y" * 21,
    ],
)
@pytest.mark.parametrize("chars, overlap", [(20, 0), (20, 5), (20, 19), (7, 2)])
def test_invariants_across_tricky_inputs(page, chars, overlap):
    chunks = chunk_pages([page], chunk_chars=chars, chunk_overlap=overlap)

    assert chunks
    assert [c.ordinal for c in chunks] == list(range(len(chunks)))
    assert all(c.page == 1 for c in chunks)

    # Verify a valid monotonic slicing of page exists that covers every non-whitespace character.
    first_non_ws = len(page) - len(page.lstrip())
    assert page.startswith(chunks[0].text, first_non_ws)
    states = {(first_non_ws, first_non_ws + len(chunks[0].text))}

    for chunk in chunks:
        assert 0 < len(chunk.text) <= chars
        assert chunk.text == chunk.text.strip()

    for chunk in chunks[1:]:
        next_states: set[tuple[int, int]] = set()
        for prev_start, prev_end in states:
            max_start = prev_end
            while max_start < len(page) and page[max_start].isspace():
                max_start += 1
            min_start = max(prev_start + 1, prev_end - len(chunk.text) + 1)
            for start in range(min_start, max_start + 1):
                if page.startswith(chunk.text, start):
                    next_states.add((start, start + len(chunk.text)))
        assert next_states, (chunk, states, page)
        states = next_states

    assert any(page[end:].strip() == "" for _, end in states)

    chunk_words = {w for c in chunks for w in c.text.split()}
    for word in page.split():
        if len(word) <= chars:
            assert word in chunk_words


@pytest.mark.parametrize(
    "overrides",
    [
        {"chunk_chars": -5, "chunk_overlap": 0},
        {"chunk_chars": 100, "chunk_overlap": 150},
        {"chunk_chars": 100},  # default chunk_overlap (150) >= chunk_chars (100)
        {"chunk_overlap": -1},
        {"chunk_overlap": 1000},  # >= default chunk_chars (1000)
    ],
)
def test_settings_rejects_additional_invalid_chunk_combinations(overrides):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **REQUIRED, **overrides)


def test_settings_accepts_zero_overlap_and_env_overrides(monkeypatch):
    monkeypatch.setenv("CHUNK_CHARS", "500")
    monkeypatch.setenv("CHUNK_OVERLAP", "0")

    settings = Settings(_env_file=None, **REQUIRED)

    assert (settings.chunk_chars, settings.chunk_overlap) == (500, 0)
