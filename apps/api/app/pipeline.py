"""Shared question pipeline for the messages route and evaluation (architecture 5, D-028)."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from typing import Protocol

import psycopg

from app.answer import generate_answer
from app.config import Settings
from app.providers import (
    EmbedResult,
    Generation,
    LimitReached,
    ProviderError,
    ProviderSettings,
    Slot,
    slots_for_profile,
)
from app.search import Hit, lacks_evidence, search
from app.verify import Verified, refuse_no_evidence, verify


class QuestionProviders(Protocol):
    settings: ProviderSettings

    def embed_query(self, text: str) -> EmbedResult: ...

    def generate(
        self, messages: list[dict], schema: dict, slots: list[Slot] | None = None
    ) -> Generation: ...


@dataclass(frozen=True)
class PipelineResult:
    verified: Verified
    hits: list[Hit]
    generations: tuple[Generation, ...]
    embed_cost: float
    best_similarity: float | None = None


def summarize_usage(
    embed_cost: float, generations: Sequence[Generation]
) -> tuple[int | None, int | None, Decimal, str | None, str | None]:
    """Aggregate tokens, cost, last provider slot and model across calls (D-025 point 4)."""
    reported_in = [g.tokens_in for g in generations if g.tokens_in is not None]
    reported_out = [g.tokens_out for g in generations if g.tokens_out is not None]
    tokens_in = sum(reported_in) if reported_in else None
    tokens_out = sum(reported_out) if reported_out else None
    cost_usd = sum((Decimal(str(g.cost_usd)) for g in generations), Decimal(str(embed_cost)))
    provider_slot = next((g.slot for g in reversed(generations) if g.slot is not None), None)
    model = next((g.model for g in reversed(generations) if g.model is not None), None)
    return tokens_in, tokens_out, cost_usd, provider_slot, model


def answer_question(
    connection: psycopg.Connection,
    tenant_id: uuid.UUID | str,
    llm_profile: object,
    question: str,
    settings: Settings,
    providers: QuestionProviders,
) -> PipelineResult:
    """Embed, search, check threshold, generate and verify without persisting anything."""
    try:
        embed_result = providers.embed_query(question)
    except LimitReached:
        return PipelineResult(
            verified=Verified(outcome="limit_reached"),
            hits=[],
            generations=(),
            embed_cost=0.0,
            best_similarity=None,
        )
    except ProviderError:
        return PipelineResult(
            verified=Verified(outcome="error"),
            hits=[],
            generations=(),
            embed_cost=0.0,
            best_similarity=None,
        )

    embed_cost = embed_result.cost_usd
    search_result = search(
        connection,
        tenant_id,
        query=question,
        query_vector=embed_result.vector,
        embedding_model=providers.settings.embed_model,
        top_k=settings.retrieval_top_k,
        candidates=settings.retrieval_candidates,
        rrf_k=settings.retrieval_rrf_k,
    )
    hits = search_result.hits
    best_similarity = search_result.best_similarity
    if not hits:
        return PipelineResult(
            verified=refuse_no_evidence([]),
            hits=hits,
            generations=(),
            embed_cost=embed_cost,
            best_similarity=best_similarity,
        )
    if settings.retrieval_min_similarity is not None and lacks_evidence(
        search_result, settings.retrieval_min_similarity
    ):
        return PipelineResult(
            verified=refuse_no_evidence(hits),
            hits=hits,
            generations=(),
            embed_cost=embed_cost,
            best_similarity=best_similarity,
        )

    # Pass slots=None when the tenant has no profile so LLM_PIN_SLOT still applies.
    slots = slots_for_profile(llm_profile, providers.settings) if llm_profile is not None else None
    answer_result = generate_answer(providers, question, hits, slots)
    verified = verify(answer_result, hits)
    return PipelineResult(
        verified=verified,
        hits=hits,
        generations=answer_result.generations,
        embed_cost=embed_cost,
        best_similarity=best_similarity,
    )
