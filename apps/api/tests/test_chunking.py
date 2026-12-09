"""Acceptance tests for T-020: page-bound extraction and chunks (R-ING-01, R-ING-02)."""

import pytest
from app.chunking import Chunk, NoTextError, chunk_document, chunk_pages
from pydantic import ValidationError

from app.config import Settings
from app.pdf import extract_pages
from app.text import normalize

from .pdf_fixtures import write_image_pdf, write_pdf

CHUNK_CHARS = 200
CHUNK_OVERLAP = 50


def long_page(label: str, lines: int = 12) -> str:
    """About 70 characters per line, every word tagged with its page label."""
    return "\n".join(
        f"{label} line {n} torque the castellated nut and install a new cotter pin"
        for n in range(1, lines + 1)
    )


PAGES = [long_page("alpha"), "", long_page("gamma"), "Short delta page."]


@pytest.fixture
def manual(tmp_path):
    return write_pdf(tmp_path / "manual.pdf", PAGES)


# --- R-ING-01 -----------------------------------------------------------------------------


def test_scanned_pdf_is_rejected_with_reason_no_text(tmp_path):
    scanned = write_image_pdf(tmp_path / "scanned.pdf", page_count=3)

    with pytest.raises(NoTextError) as caught:
        chunk_document(scanned, CHUNK_CHARS, CHUNK_OVERLAP)

    assert caught.value.reason == "no_text"


def test_pdf_whose_pages_are_only_whitespace_is_rejected(tmp_path):
    blank = write_pdf(tmp_path / "blank.pdf", ["", "   ", ""])

    with pytest.raises(NoTextError):
        chunk_document(blank, CHUNK_CHARS, CHUNK_OVERLAP)


def test_pdf_with_text_on_some_pages_is_accepted(tmp_path):
    mixed = write_pdf(tmp_path / "mixed.pdf", ["", "Only page two has text."])

    chunks = chunk_document(mixed, CHUNK_CHARS, CHUNK_OVERLAP)

    assert [chunk.page for chunk in chunks] == [2]


# --- R-ING-02 -----------------------------------------------------------------------------


def test_every_chunk_has_one_page_and_its_text_is_on_that_page(manual):
    pages = [normalize(text) for text in extract_pages(manual)]

    chunks = chunk_document(manual, CHUNK_CHARS, CHUNK_OVERLAP)

    assert chunks
    for chunk in chunks:
        assert isinstance(chunk.page, int) and 1 <= chunk.page <= len(pages)
        assert normalize(chunk.text) in pages[chunk.page - 1], chunk


def test_page_number_is_the_position_in_the_file_including_empty_pages(manual):
    chunks = chunk_document(manual, CHUNK_CHARS, CHUNK_OVERLAP)

    assert {chunk.page for chunk in chunks} == {1, 3, 4}
    assert all("alpha" in chunk.text for chunk in chunks if chunk.page == 1)
    assert all("gamma" in chunk.text for chunk in chunks if chunk.page == 3)
    assert [chunk.text for chunk in chunks if chunk.page == 4] == ["Short delta page."]


def test_chunk_never_mixes_text_of_two_pages(manual):
    chunks = chunk_document(manual, CHUNK_CHARS, CHUNK_OVERLAP)

    for chunk in chunks:
        labels = {label for label in ("alpha", "gamma", "delta") if label in chunk.text}
        assert len(labels) == 1, chunk


def test_ordinals_are_consecutive_from_zero_in_reading_order(manual):
    chunks = chunk_document(manual, CHUNK_CHARS, CHUNK_OVERLAP)

    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    assert [chunk.page for chunk in chunks] == sorted(chunk.page for chunk in chunks)


# --- Size and overlap (architecture section 8, CHUNK_CHARS / CHUNK_OVERLAP) ----------------


def test_chunks_respect_the_size_limit():
    chunks = chunk_pages([long_page("alpha", lines=40)], CHUNK_CHARS, CHUNK_OVERLAP)

    assert len(chunks) > 1
    assert all(0 < len(chunk.text) <= CHUNK_CHARS for chunk in chunks)


def test_consecutive_chunks_of_a_page_overlap():
    chunks = chunk_pages([long_page("alpha", lines=40)], CHUNK_CHARS, CHUNK_OVERLAP)

    for previous, current in zip(chunks, chunks[1:], strict=False):
        assert current.text[:20] in previous.text, (previous, current)


def test_no_word_of_a_page_is_lost_or_cut():
    page = long_page("alpha", lines=40)

    chunks = chunk_pages([page], CHUNK_CHARS, CHUNK_OVERLAP)

    chunk_words = {word for chunk in chunks for word in chunk.text.split()}
    assert set(page.split()) <= chunk_words


def test_short_page_gives_one_stripped_chunk():
    chunks = chunk_pages(["  \n Check the safety wire.  \n"], CHUNK_CHARS, CHUNK_OVERLAP)

    assert chunks == [Chunk(page=1, ordinal=0, text="Check the safety wire.")]


def test_text_without_spaces_is_cut_at_the_limit_and_terminates():
    chunks = chunk_pages(["x" * (CHUNK_CHARS * 3 + 7)], CHUNK_CHARS, CHUNK_OVERLAP)

    assert all(len(chunk.text) <= CHUNK_CHARS for chunk in chunks)
    assert "".join(chunk.text for chunk in chunks).count("x") >= CHUNK_CHARS * 3 + 7


@pytest.mark.parametrize("chars, overlap", [(0, 0), (-5, 0), (100, -1), (100, 100), (100, 150)])
def test_invalid_size_or_overlap_is_refused(chars, overlap):
    with pytest.raises(ValueError):
        chunk_pages(["Some text."], chars, overlap)


# --- Configuration (architecture section 9) -------------------------------------------------

REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def test_chunk_settings_default_to_architecture_values(monkeypatch):
    monkeypatch.delenv("CHUNK_CHARS", raising=False)
    monkeypatch.delenv("CHUNK_OVERLAP", raising=False)

    settings = Settings(_env_file=None, **REQUIRED)

    assert (settings.chunk_chars, settings.chunk_overlap) == (1000, 150)


@pytest.mark.parametrize("chars, overlap", [(0, 0), (100, 100), (100, -1)])
def test_invalid_chunk_settings_are_refused(chars, overlap):
    with pytest.raises(ValidationError):
        Settings(_env_file=None, **REQUIRED, chunk_chars=chars, chunk_overlap=overlap)
