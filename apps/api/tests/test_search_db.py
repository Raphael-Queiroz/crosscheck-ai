"""Implementer Postgres tests for T-023: SQL edge cases, filters, ties and read-only guarantees."""

import uuid

import psycopg
import pytest

from app.search import SearchResult, search

MODEL = "embed-v1"
RRF_K = 60


def vec(dim: int, *pairs: tuple[int, float]) -> list[float]:
    vector = [0.0] * dim
    for index, value in pairs:
        vector[index] = value
    return vector


def literal(vector: list[float]) -> str:
    return "[" + ",".join(repr(float(x)) for x in vector) + "]"


def make_tenant(db) -> uuid.UUID:
    tenant_id = uuid.uuid4()
    with psycopg.connect(db.admin) as connection:
        connection.execute(
            "INSERT INTO tenant (id, slug, name, kind, default_locale, public_key) "
            "VALUES (%s, %s, 'Test', 'showcase', 'en', %s)",
            (tenant_id, f"s-{tenant_id.hex[:8]}", f"pk_{tenant_id.hex}"),
        )
    return tenant_id


def make_document(
    db,
    tenant: uuid.UUID,
    *,
    status: str = "ready",
    title: str = "Manual",
    revision: str | None = "B",
) -> uuid.UUID:
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
            "VALUES (%s, %s, 'pdf', %s, 'x', %s) RETURNING id",
            (tenant, title, revision, status),
        ).fetchone()[0]


def add_chunk(
    db,
    tenant: uuid.UUID,
    document: uuid.UUID,
    text: str,
    vector: list[float] | None,
    *,
    page: int = 1,
    ordinal: int = 0,
    model: str | None = MODEL,
    chunk_id: uuid.UUID | None = None,
) -> uuid.UUID:
    chunk_id = chunk_id or uuid.uuid4()
    vector_sql = literal(vector) if vector is not None else None
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "INSERT INTO chunk (id, tenant_id, document_id, page, ordinal, text, embedding, "
            "embedding_model) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s::vector, %s) RETURNING id",
            (chunk_id, tenant, document, page, ordinal, text, vector_sql, model),
        ).fetchone()[0]


def run(
    db,
    tenant: uuid.UUID | str,
    query: str,
    vector: list[float],
    *,
    top_k: int = 4,
    candidates: int = 3,
    model: str = MODEL,
) -> SearchResult:
    with psycopg.connect(db.app) as connection:
        return search(
            connection,
            tenant,
            query=query,
            query_vector=vector,
            embedding_model=model,
            top_k=top_k,
            candidates=candidates,
            rrf_k=RRF_K,
        )


@pytest.fixture
def corpus(db):
    tenant = make_tenant(db)
    return tenant, make_document(db, tenant)


@pytest.fixture
def q(db):
    return vec(db.embed_dim, (0, 1.0))


def test_keyword_match_with_null_embedding_is_excluded(db, corpus, q):
    tenant, document = corpus
    unembedded = add_chunk(db, tenant, document, "castellated nut torque", None, model=None)
    searchable = add_chunk(db, tenant, document, "unrelated note", vec(db.embed_dim, (1, 1.0)))

    result = run(db, tenant, "castellated nut torque", q)

    assert [hit.chunk_id for hit in result.hits] == [searchable]
    assert unembedded not in [hit.chunk_id for hit in result.hits]


def test_keyword_match_with_other_embedding_model_is_excluded(db, corpus, q):
    tenant, document = corpus
    stale = add_chunk(db, tenant, document, "castellated nut torque", q, model="old-model")
    current = add_chunk(db, tenant, document, "unrelated note", vec(db.embed_dim, (1, 1.0)))

    result = run(db, tenant, "castellated nut torque", q)

    assert [hit.chunk_id for hit in result.hits] == [current]
    assert stale not in [hit.chunk_id for hit in result.hits]
    assert result.best_similarity == pytest.approx(0.0, abs=1e-6)


def test_keyword_only_hit_outside_vector_candidates_carries_its_similarity(db, corpus, q):
    tenant, document = corpus
    vec_only = add_chunk(db, tenant, document, "general maintenance note", q)
    kw_only = add_chunk(
        db, tenant, document, "castellated nut", vec(db.embed_dim, (0, 0.6), (1, 0.8))
    )

    result = run(db, tenant, "castellated", q, top_k=2, candidates=1)

    by_id = {hit.chunk_id: hit for hit in result.hits}
    assert set(by_id) == {vec_only, kw_only}
    assert by_id[kw_only].similarity == pytest.approx(0.6)
    assert by_id[kw_only].score == pytest.approx(1 / (RRF_K + 1))


def test_best_similarity_uses_all_searchable_chunks_even_when_top_k_excludes_best_vector(
    db, corpus, q
):
    tenant, document = corpus
    add_chunk(db, tenant, document, "unrelated paragraph", q)
    fused = add_chunk(
        db, tenant, document, "castellated nut", vec(db.embed_dim, (0, 0.6), (1, 0.8))
    )

    result = run(db, tenant, "castellated nut", q, top_k=1, candidates=3)

    assert [hit.chunk_id for hit in result.hits] == [fused]
    assert result.hits[0].similarity == pytest.approx(0.6)
    assert result.best_similarity == pytest.approx(1.0)


def test_tied_ranks_are_sequential_and_ordered_by_chunk_id_ascending(db, corpus, q):
    tenant, document = corpus
    low, high = sorted((uuid.uuid4(), uuid.uuid4()))
    add_chunk(db, tenant, document, "castellated", q, chunk_id=high)
    add_chunk(db, tenant, document, "castellated", q, chunk_id=low)

    result = run(db, tenant, "castellated", q, top_k=2, candidates=2)

    assert [hit.chunk_id for hit in result.hits] == [low, high]
    assert result.hits[0].score == pytest.approx(2 / (RRF_K + 1))
    assert result.hits[1].score == pytest.approx(2 / (RRF_K + 2))


def test_score_ties_break_by_higher_similarity_then_chunk_id_ascending(db, corpus, q):
    tenant, document = corpus
    # Score tie with different similarity: higher similarity beats smaller chunk_id.
    low_id_low_sim, high_id_high_sim = sorted((uuid.uuid4(), uuid.uuid4()))
    add_chunk(
        db,
        tenant,
        document,
        "castellated",
        vec(db.embed_dim, (1, 1.0)),
        chunk_id=low_id_low_sim,
    )
    add_chunk(db, tenant, document, "unrelated paragraph", q, chunk_id=high_id_high_sim)

    result = run(db, tenant, "castellated", q, top_k=2, candidates=1)

    assert [hit.chunk_id for hit in result.hits] == [high_id_high_sim, low_id_low_sim]
    assert result.hits[0].score == pytest.approx(result.hits[1].score)


def test_score_and_similarity_ties_break_by_chunk_id_ascending(db, corpus, q):
    tenant, document = corpus
    low_id, high_id = sorted((uuid.uuid4(), uuid.uuid4()))
    shared_vec = vec(db.embed_dim, (0, 1.0), (1, 0.3))
    # low_id gets vec rank 1 (chunk_id tie-break) and FTS rank 2;
    # high_id gets vec rank 2 and FTS rank 1.
    add_chunk(db, tenant, document, "castellated nut", shared_vec, chunk_id=high_id)
    add_chunk(db, tenant, document, "castellated", shared_vec, chunk_id=low_id)

    result = run(db, tenant, "castellated nut", q, top_k=2, candidates=2)

    assert [hit.chunk_id for hit in result.hits] == [low_id, high_id]
    assert result.hits[0].score == pytest.approx(result.hits[1].score)
    assert result.hits[0].similarity == pytest.approx(result.hits[1].similarity)


@pytest.mark.parametrize("query", ["", "   ", "é", "x"])
def test_blank_and_one_character_queries_fall_back_to_vector_only(db, corpus, q, query):
    tenant, document = corpus
    chunk = add_chunk(db, tenant, document, "é x safety wire", q)

    result = run(db, tenant, query, q)

    assert [hit.chunk_id for hit in result.hits] == [chunk]
    assert result.hits[0].score == pytest.approx(1 / (RRF_K + 1))


def test_hostile_query_with_urls_paths_and_quotes_runs_without_error(db, corpus, q):
    tenant, document = corpus
    for i in range(1, 5):
        add_chunk(
            db,
            tenant,
            document,
            f"general maintenance note {i}",
            vec(db.embed_dim, (0, 1.0), (i, 0.3)),
        )
    keyword = add_chunk(
        db,
        tenant,
        document,
        "Torque the castellated nut",
        vec(db.embed_dim, (9, 1.0)),
    )

    result = run(
        db,
        tenant,
        r"https://example.com/a?b=1&c=2 don't C:\temp\a:b 'foo' castellated",
        q,
    )

    assert keyword in [hit.chunk_id for hit in result.hits]


def test_search_rejects_autocommit_connection(db, corpus, q):
    tenant, _ = corpus
    with psycopg.connect(db.app, autocommit=True) as connection:
        with pytest.raises(ValueError, match="autocommit"):
            search(
                connection,
                tenant,
                query="castellated",
                query_vector=q,
                embedding_model=MODEL,
                top_k=4,
                candidates=3,
                rrf_k=RRF_K,
            )


def test_search_is_read_only_accepts_str_tenant_id_and_preserves_ordinal_and_null_revision(db, q):
    tenant = make_tenant(db)
    document = make_document(db, tenant, title="Checklist", revision=None)
    chunk = add_chunk(db, tenant, document, "Inspect safety wire", q, page=2, ordinal=7)

    with psycopg.connect(db.app) as connection:
        connection.execute("SET TRANSACTION READ ONLY")
        result = search(
            connection,
            str(tenant),
            query="safety wire",
            query_vector=q,
            embedding_model=MODEL,
            top_k=4,
            candidates=3,
            rrf_k=RRF_K,
        )

    (hit,) = result.hits
    assert (hit.chunk_id, hit.document_id, hit.title, hit.revision, hit.page, hit.ordinal) == (
        chunk,
        document,
        "Checklist",
        None,
        2,
        7,
    )
