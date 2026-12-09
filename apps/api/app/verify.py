"""Citation verification and outcomes (architecture section 5, steps 5 and 6; D-002, D-024)."""

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Literal

from app.answer import AnswerResult
from app.search import Hit
from app.text import normalize

# R-ANS-06: "up to three" possibly related sources.
RELATED_MAX = 3

Outcome = Literal[
    "answered",
    "partially_verified",
    "refused_no_evidence",
    "refused_unverified",
    "limit_reached",
    "error",
]


@dataclass(frozen=True)
class Verified:
    outcome: Outcome
    language: str | None = None
    statements: list[dict] = field(default_factory=list)
    sources: list[dict] = field(default_factory=list)
    related: list[dict] = field(default_factory=list)
    dropped_citations: int = 0


def _url(hit: Hit) -> str:
    return f"/v1/documents/{hit.document_id}/file#page={hit.page}"


def find_quote(quote: str, chunk_text: str) -> str | None:
    """The original span of chunk_text whose normalization contains normalize(quote)."""
    needle = normalize(quote)
    if not needle:
        return None
    # Normalize chunk_text as text.normalize does, keeping each output character's source index.
    chars: list[str] = []
    origin: list[int] = []
    pending_space = False
    for index, char in enumerate(chunk_text):
        if char.isspace():
            pending_space = bool(chars)
            continue
        if pending_space:
            chars.append(" ")
            origin.append(index - 1)
            pending_space = False
        for folded in char.casefold():
            chars.append(folded)
            origin.append(index)
    start = "".join(chars).find(needle)
    if start < 0:
        return None
    return chunk_text[origin[start] : origin[start + len(needle) - 1] + 1]


def _related(hits: Sequence[Hit]) -> list[dict]:
    related: list[dict] = []
    seen: set[tuple] = set()
    for hit in hits:
        key = (hit.document_id, hit.page)
        if key in seen:
            continue
        seen.add(key)
        related.append({"title": hit.title, "page": hit.page, "url": _url(hit)})
        if len(related) == RELATED_MAX:
            break
    return related


def _refusal(
    outcome: Outcome,
    hits: Sequence[Hit],
    language: str | None = None,
    dropped_citations: int = 0,
) -> Verified:
    return Verified(
        outcome=outcome,
        language=language,
        related=_related(hits),
        dropped_citations=dropped_citations,
    )


def refuse_no_evidence(hits: Sequence[Hit]) -> Verified:
    """Payload when the evidence check refuses without calling the model (R-RET-03)."""
    return _refusal("refused_no_evidence", hits)


def verify(result: AnswerResult, hits: Sequence[Hit]) -> Verified:
    if result.outcome in ("limit_reached", "error"):
        return Verified(outcome=result.outcome)
    answer = result.answer
    if result.outcome != "ok" or answer is None:
        return _refusal("refused_unverified", hits)
    if not answer.answerable:
        return _refusal("refused_no_evidence", hits, answer.language)

    statements: list[dict] = []
    sources: list[dict] = []
    numbers: dict[tuple[int, str], int] = {}
    dropped_citations = 0
    for statement in answer.statements:
        cited: list[int] = []
        for citation in statement.citations:
            if not 1 <= citation.chunk <= len(hits):
                dropped_citations += 1
                continue
            hit = hits[citation.chunk - 1]
            span = find_quote(citation.quote, hit.text)
            if span is None:
                dropped_citations += 1
                continue
            key = (citation.chunk, span)
            if key not in numbers:
                numbers[key] = len(sources) + 1
                sources.append(
                    {
                        "n": numbers[key],
                        "document_id": str(hit.document_id),
                        "title": hit.title,
                        "page": hit.page,
                        "quote": span,
                        "revision": hit.revision,
                        "url": _url(hit),
                    }
                )
            if numbers[key] not in cited:
                cited.append(numbers[key])
        if cited:
            statements.append({"text": statement.text, "sources": cited})

    if not statements:
        return _refusal("refused_unverified", hits, answer.language, dropped_citations)
    removed = len(statements) < len(answer.statements)
    return Verified(
        outcome="partially_verified" if removed else "answered",
        language=answer.language,
        statements=statements,
        sources=sources,
        dropped_citations=dropped_citations,
    )
