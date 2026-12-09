from dataclasses import dataclass
from pathlib import Path

from app.pdf import extract_pages


@dataclass(frozen=True)
class Chunk:
    """A contiguous, page-bound slice of extracted PDF text."""

    page: int
    ordinal: int
    text: str


class NoTextError(Exception):
    """Raised when a PDF has no extractable text (R-ING-01)."""

    reason = "no_text"


def _validate_chunk_params(chunk_chars: int, chunk_overlap: int) -> None:
    if isinstance(chunk_chars, bool) or isinstance(chunk_overlap, bool):
        raise ValueError("chunk_chars and chunk_overlap must be integers")
    if chunk_chars <= 0:
        raise ValueError("chunk_chars must be positive")
    if chunk_overlap < 0 or chunk_overlap >= chunk_chars:
        raise ValueError("chunk_overlap must be >= 0 and < chunk_chars")


def _next_word_start(text: str, pos: int) -> int:
    """Return the first word-start index >= pos in a stripped, non-empty string."""
    length = len(text)
    if pos <= 0:
        return 0
    if pos >= length:
        return length
    if not text[pos].isspace() and not text[pos - 1].isspace():
        while pos < length and not text[pos].isspace():
            pos += 1
    while pos < length and text[pos].isspace():
        pos += 1
    return pos


def _split_page(page: str, chunk_chars: int, chunk_overlap: int) -> list[str]:
    text = page.strip()
    if not text:
        return []

    chunks: list[str] = []
    length = len(text)
    start = 0

    while start < length:
        limit = start + chunk_chars
        if limit >= length:
            chunks.append(text[start:])
            break

        if text[limit].isspace():
            ws = limit
        else:
            ws = limit - 1
            while ws > start and not text[ws].isspace():
                ws -= 1

        if ws == start:
            # No whitespace in this window: hard-cut at chunk_chars.
            chunk_end = limit
            chunks.append(text[start:chunk_end])
            start = chunk_end - chunk_overlap
            continue

        chunk_end = ws
        while chunk_end > start and text[chunk_end - 1].isspace():
            chunk_end -= 1
        chunks.append(text[start:chunk_end])

        after_chunk = chunk_end
        while after_chunk < length and text[after_chunk].isspace():
            after_chunk += 1
        next_word_end = after_chunk
        while next_word_end < length and not text[next_word_end].isspace():
            next_word_end += 1

        target = chunk_end - chunk_overlap
        # Guarantee the next chunk reaches past chunk_end instead of re-emitting a suffix.
        min_progress = min(after_chunk, next_word_end - chunk_chars)
        start = _next_word_start(text, max(target, start + 1, min_progress))

    return chunks


def chunk_pages(pages: list[str], chunk_chars: int, chunk_overlap: int) -> list[Chunk]:
    """Split per-page text into page-bound chunks with 0-based document ordinals."""
    _validate_chunk_params(chunk_chars, chunk_overlap)
    chunks: list[Chunk] = []
    for page_number, page_text in enumerate(pages, start=1):
        for piece in _split_page(page_text, chunk_chars, chunk_overlap):
            chunks.append(Chunk(page=page_number, ordinal=len(chunks), text=piece))
    return chunks


def chunk_document(path: Path, chunk_chars: int, chunk_overlap: int) -> list[Chunk]:
    """Extract a PDF page by page and chunk it, refusing PDFs with no extractable text."""
    _validate_chunk_params(chunk_chars, chunk_overlap)
    pages = extract_pages(path)
    if not any(page.strip() for page in pages):
        raise NoTextError("PDF has no extractable text")
    return chunk_pages(pages, chunk_chars, chunk_overlap)
