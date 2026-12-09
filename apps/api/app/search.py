"""Tenant-scoped hybrid search (full-text + exact cosine vector, RRF) and evidence check."""

import math
import uuid
from collections.abc import Sequence
from dataclasses import dataclass

import psycopg

from app.tenancy import set_tenant

# Drop 1-char lexemes such as Portuguese "é" (absent from PostgreSQL's portuguese stop list, D-023).
_SEARCH_SQL = """
WITH query_tsq AS (
    SELECT string_agg(array_to_tsvector(ARRAY[t.lexeme])::text, ' | ')::tsquery AS tsq
    FROM unnest(
        tsvector_to_array(to_tsvector('public.hybrid_search'::regconfig, %(query)s))
    ) AS t(lexeme)
    WHERE char_length(t.lexeme) > 1
),
fts AS (
    SELECT
        sub.chunk_id,
        ROW_NUMBER() OVER (ORDER BY sub.fts_score DESC, sub.chunk_id ASC) AS fts_rank
    FROM (
        SELECT
            c.id AS chunk_id,
            ts_rank_cd(c.tsv, q.tsq) AS fts_score
        FROM chunk AS c
        JOIN document AS d
            ON d.id = c.document_id
           AND d.tenant_id = c.tenant_id
        CROSS JOIN query_tsq AS q
        WHERE c.tenant_id = %(tenant_id)s
          AND d.tenant_id = %(tenant_id)s
          AND d.status = 'ready'
          AND c.embedding IS NOT NULL
          AND c.embedding_model = %(embedding_model)s
          AND q.tsq IS NOT NULL
          AND c.tsv @@ q.tsq
        ORDER BY fts_score DESC, c.id ASC
        LIMIT %(candidates)s
    ) AS sub
),
vec AS (
    SELECT
        sub.chunk_id,
        sub.distance,
        ROW_NUMBER() OVER (ORDER BY sub.distance ASC, sub.chunk_id ASC) AS vec_rank
    FROM (
        SELECT
            c.id AS chunk_id,
            (c.embedding <=> %(query_vector)s::vector) AS distance
        FROM chunk AS c
        JOIN document AS d
            ON d.id = c.document_id
           AND d.tenant_id = c.tenant_id
        WHERE c.tenant_id = %(tenant_id)s
          AND d.tenant_id = %(tenant_id)s
          AND d.status = 'ready'
          AND c.embedding IS NOT NULL
          AND c.embedding_model = %(embedding_model)s
        ORDER BY distance ASC, c.id ASC
        LIMIT %(candidates)s
    ) AS sub
),
best AS (
    SELECT (1.0::double precision - distance) AS best_similarity
    FROM vec
    WHERE vec_rank = 1
),
fused AS (
    SELECT
        COALESCE(f.chunk_id, v.chunk_id) AS chunk_id,
        v.distance AS vec_distance,
        COALESCE(
            1.0::double precision / (%(rrf_k)s::double precision + f.fts_rank),
            0.0::double precision
        )
        + COALESCE(
            1.0::double precision / (%(rrf_k)s::double precision + v.vec_rank),
            0.0::double precision
        ) AS score
    FROM fts AS f
    FULL OUTER JOIN vec AS v ON v.chunk_id = f.chunk_id
)
SELECT
    c.id,
    c.document_id,
    d.title,
    d.revision,
    c.page,
    c.ordinal,
    c.text,
    (
        1.0::double precision
        - COALESCE(u.vec_distance, c.embedding <=> %(query_vector)s::vector)
    ) AS similarity,
    u.score,
    b.best_similarity
FROM fused AS u
JOIN chunk AS c
    ON c.id = u.chunk_id
   AND c.tenant_id = %(tenant_id)s
JOIN document AS d
    ON d.id = c.document_id
   AND d.tenant_id = c.tenant_id
CROSS JOIN best AS b
ORDER BY
    u.score DESC,
    COALESCE(u.vec_distance, c.embedding <=> %(query_vector)s::vector) ASC,
    c.id ASC
LIMIT %(top_k)s
"""


@dataclass(frozen=True)
class Hit:
    chunk_id: uuid.UUID
    document_id: uuid.UUID
    title: str
    revision: str | None
    page: int
    ordinal: int
    text: str
    similarity: float
    score: float


@dataclass(frozen=True)
class SearchResult:
    hits: list[Hit]
    best_similarity: float | None


def _require_positive_int(name: str, value: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _vector_literal(vector: Sequence[float]) -> str:
    if isinstance(vector, (str, bytes)) or not vector:
        raise ValueError("query_vector must be a non-empty sequence of finite numbers")
    values: list[str] = []
    has_nonzero = False
    for item in vector:
        if isinstance(item, (bool, str, bytes)):
            raise ValueError("query_vector values must be finite numbers")
        try:
            number = float(item)
        except TypeError as exc:
            raise ValueError("query_vector values must be finite numbers") from exc
        if not math.isfinite(number):
            raise ValueError("query_vector values must be finite numbers")
        if number != 0.0:
            has_nonzero = True
        values.append(repr(number))
    if not has_nonzero:
        raise ValueError("query_vector must not be all zeros")
    return "[" + ",".join(values) + "]"


def search(
    connection: psycopg.Connection,
    tenant_id: uuid.UUID | str,
    *,
    query: str,
    query_vector: Sequence[float],
    embedding_model: str,
    top_k: int,
    candidates: int,
    rrf_k: int,
) -> SearchResult:
    """Search one tenant's ready chunks with full-text + exact cosine search fused by RRF."""
    if not isinstance(query, str):
        raise ValueError("query must be a string")
    if not isinstance(embedding_model, str) or not embedding_model.strip():
        raise ValueError("embedding_model must not be blank")
    top_k = _require_positive_int("top_k", top_k)
    candidates = _require_positive_int("candidates", candidates)
    rrf_k = _require_positive_int("rrf_k", rrf_k)
    vector_sql = _vector_literal(query_vector)
    tenant_uuid = tenant_id if isinstance(tenant_id, uuid.UUID) else uuid.UUID(str(tenant_id))

    set_tenant(connection, tenant_uuid)
    rows = connection.execute(
        _SEARCH_SQL,
        {
            "tenant_id": tenant_uuid,
            "query": query,
            "query_vector": vector_sql,
            "embedding_model": embedding_model,
            "candidates": candidates,
            "rrf_k": rrf_k,
            "top_k": top_k,
        },
    ).fetchall()

    if not rows:
        return SearchResult(hits=[], best_similarity=None)

    hits = [
        Hit(
            chunk_id=row[0],
            document_id=row[1],
            title=row[2],
            revision=row[3],
            page=row[4],
            ordinal=row[5],
            text=row[6],
            similarity=float(row[7]),
            score=float(row[8]),
        )
        for row in rows
    ]
    return SearchResult(hits=hits, best_similarity=float(rows[0][9]))


def lacks_evidence(result: SearchResult, min_similarity: float) -> bool:
    """Return True when no searchable chunk reached min_similarity (R-RET-03)."""
    if isinstance(min_similarity, bool) or not isinstance(min_similarity, (int, float)):
        raise ValueError("min_similarity must be a finite number")
    threshold = float(min_similarity)
    if not math.isfinite(threshold):
        raise ValueError("min_similarity must be a finite number")
    if result.best_similarity is None or math.isnan(result.best_similarity):
        return True
    return result.best_similarity < threshold
