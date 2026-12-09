"""Acceptance tests for T-023: hybrid search inside one tenant, and the evidence check."""

import math
import uuid

import psycopg
import pytest

from app.config import Settings
from app.search import SearchResult, lacks_evidence, search

MODEL = "embed-v1"
RRF_K = 60
REQUIRED = {
    "database_url": "postgresql://app@localhost/x",
    "session_secret": "s",
    "turnstile_secret": "t",
    "visitor_token_ttl_hours": 24,
}


def vec(dim, *pairs):
    """A vector of zeros with the given (index, value) pairs set."""
    vector = [0.0] * dim
    for index, value in pairs:
        vector[index] = value
    return vector


def literal(vector):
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


def make_document(db, tenant, status="ready", title="Manual", revision="B") -> uuid.UUID:
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "INSERT INTO document (tenant_id, title, source_type, revision, sha256, status) "
            "VALUES (%s, %s, 'pdf', %s, 'x', %s) RETURNING id",
            (tenant, title, revision, status),
        ).fetchone()[0]


def add_chunk(db, tenant, document, text, vector, page=1, model=MODEL) -> uuid.UUID:
    with psycopg.connect(db.admin) as connection:
        return connection.execute(
            "INSERT INTO chunk (tenant_id, document_id, page, ordinal, text, embedding, "
            "embedding_model) "
            "VALUES (%s, %s, %s, 0, %s, %s::vector, %s) RETURNING id",
            (tenant, document, page, text, literal(vector), model),
        ).fetchone()[0]


def run(db, tenant, query, vector, top_k=4, candidates=3, model=MODEL) -> SearchResult:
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


def ids(result):
    return [hit.chunk_id for hit in result.hits]


@pytest.fixture
def corpus(db):
    tenant = make_tenant(db)
    return tenant, make_document(db, tenant)


@pytest.fixture
def q(db):
    return vec(db.embed_dim, (0, 1.0))


def near(db, i):
    """Cosine similarity to q of about 0.958."""
    return vec(db.embed_dim, (0, 1.0), (i, 0.3))


def orthogonal(db, i):
    return vec(db.embed_dim, (i, 1.0))


# --- R-RET-01: full-text and vector search fused by reciprocal rank ---------------------------


def test_a_keyword_only_match_is_returned(db, corpus, q):
    tenant, document = corpus
    for i in range(1, 6):
        add_chunk(db, tenant, document, f"general maintenance practice note {i}", near(db, i))
    keyword = add_chunk(
        db, tenant, document, "Torque the castellated nut to the published value", orthogonal(db, 9)
    )

    result = run(db, tenant, "castellated", q)

    assert keyword in ids(result)


def test_a_meaning_only_match_is_returned(db, corpus, q):
    """Also the mechanism behind R-RET-02: no shared word, found by its vector alone."""
    tenant, document = corpus
    for i in range(1, 6):
        add_chunk(db, tenant, document, f"torque castellated nut step {i}", orthogonal(db, i))
    meaning = add_chunk(db, tenant, document, "Os parafusos recebem aperto final", q)

    result = run(db, tenant, "torque castellated", q)

    assert meaning in ids(result)
    assert result.best_similarity == pytest.approx(1.0)


def test_a_chunk_found_by_both_searches_ranks_first_with_the_fused_score(db, corpus, q):
    tenant, document = corpus
    both = add_chunk(db, tenant, document, "castellated nut torque", near(db, 1))
    add_chunk(db, tenant, document, "castellated fitting", orthogonal(db, 2))
    add_chunk(db, tenant, document, "an unrelated paragraph", q)

    result = run(db, tenant, "castellated nut torque", q, top_k=3, candidates=3)

    assert result.hits[0].chunk_id == both
    # second in the vector list, first in the full-text list
    assert result.hits[0].score == pytest.approx(1 / (RRF_K + 1) + 1 / (RRF_K + 2))


def test_results_are_capped_at_top_k_and_ordered_by_score(db, corpus, q):
    tenant, document = corpus
    for i in range(1, 7):
        add_chunk(db, tenant, document, f"castellated nut {i}", near(db, i))

    result = run(db, tenant, "castellated", q, top_k=2, candidates=6)

    assert len(result.hits) == 2
    assert result.hits[0].score >= result.hits[1].score


def test_a_hit_carries_its_document_page_text_and_similarity(db, q):
    tenant = make_tenant(db)
    document = make_document(db, tenant, title="Handbook", revision="C")
    chunk = add_chunk(db, tenant, document, "Inspect the safety wire", q, page=3)

    (hit,) = run(db, tenant, "safety wire", q).hits

    assert (hit.chunk_id, hit.document_id, hit.title, hit.revision, hit.page, hit.text) == (
        chunk,
        document,
        "Handbook",
        "C",
        3,
        "Inspect the safety wire",
    )
    assert hit.similarity == pytest.approx(1.0)


def test_search_never_leaves_the_tenant(db, q):
    tenant_a, tenant_b = make_tenant(db), make_tenant(db)
    own = add_chunk(db, tenant_a, make_document(db, tenant_a), "castellated", orthogonal(db, 1))
    other = add_chunk(db, tenant_b, make_document(db, tenant_b), "castellated nut torque", q)

    result = run(db, tenant_a, "castellated nut torque", q)

    assert ids(result) == [own]
    assert other not in ids(result)
    assert result.best_similarity == pytest.approx(0.0, abs=1e-6)


def test_vector_search_ignores_chunks_of_another_embedding_model(db, corpus, q):
    tenant, document = corpus
    stale = add_chunk(db, tenant, document, "old vector", q, model="old-model")
    add_chunk(db, tenant, document, "current vector", orthogonal(db, 1))

    result = run(db, tenant, "nothing matches this", q)

    assert stale not in ids(result)
    assert result.best_similarity == pytest.approx(0.0, abs=1e-6)


def test_only_ready_documents_are_searched(db, q):
    tenant = make_tenant(db)
    hidden = add_chunk(db, tenant, make_document(db, tenant, status="processing"), "castellated", q)
    shown = add_chunk(db, tenant, make_document(db, tenant), "something else", orthogonal(db, 1))

    result = run(db, tenant, "castellated", q)

    assert ids(result) == [shown]
    assert hidden not in ids(result)


def test_a_query_without_words_falls_back_to_vector_search(db, corpus, q):
    tenant, document = corpus
    chunk = add_chunk(db, tenant, document, "Inspect the safety wire", q)

    assert ids(run(db, tenant, "?! --", q)) == [chunk]


def test_full_text_vector_is_filled_from_the_chunk_text(db, corpus, q):
    tenant, document = corpus
    chunk = add_chunk(db, tenant, document, "Castellated nuts", q)

    with psycopg.connect(db.admin) as connection:
        filled = connection.execute(
            "SELECT tsv @@ websearch_to_tsquery('simple', 'castellated') FROM chunk WHERE id = %s",
            (chunk,),
        ).fetchone()[0]
        indexed = connection.execute(
            "SELECT count(*) FROM pg_indexes WHERE tablename = 'chunk' "
            "AND indexdef ILIKE '%%USING gin%%(tsv)%%'"
        ).fetchone()[0]

    assert filled is True
    assert indexed == 1


@pytest.mark.parametrize(
    "question, text, filler",
    [
        (
            "What torque applies to the castellated nut?",
            "Torque the castellated nut to the published value",
            "What is this for the crew and the day",
        ),
        (
            "Qual é o horário de atendimento da clínica aos sábados?",
            "Atendimento aos sábados: das 8h às 12h",
            "O que é isso para a equipe de hoje",
        ),
    ],
    ids=["en", "pt"],
)
def test_a_full_question_finds_the_chunk_that_shares_only_its_rare_words(
    db, corpus, q, question, text, filler
):
    tenant, document = corpus
    fillers = [
        add_chunk(db, tenant, document, f"{filler} {n}", vec(db.embed_dim, (0, 1.0), (n, 0.1 * n)))
        for n in range(1, 6)
    ]
    keyword = add_chunk(db, tenant, document, text, orthogonal(db, 9))

    result = run(db, tenant, question, q, top_k=4, candidates=3)

    assert keyword in ids(result)
    # Sharing only common words is no full-text match: each filler scores by its vector rank alone.
    for rank, chunk in enumerate(fillers[:3], start=1):
        (hit,) = [h for h in result.hits if h.chunk_id == chunk]
        assert hit.score == pytest.approx(1 / (RRF_K + rank))


def test_common_words_of_both_languages_are_not_indexed(db, corpus, q):
    tenant, document = corpus
    chunk = add_chunk(db, tenant, document, "The of to what is de o para que não isso", q)

    with psycopg.connect(db.admin) as connection:
        tsv = connection.execute("SELECT tsv::text FROM chunk WHERE id = %s", (chunk,)).fetchone()[
            0
        ]

    assert tsv == ""


def test_a_question_full_of_query_signs_is_answered_without_error(db, corpus, q):
    tenant, document = corpus
    for i in range(1, 6):
        add_chunk(db, tenant, document, f"general maintenance practice note {i}", near(db, i))
    keyword = add_chunk(db, tenant, document, "Torque the castellated nut", orthogonal(db, 9))

    result = run(db, tenant, r"castellated & | ! : * ( ) ' \ <-> torque?", q)

    assert keyword in ids(result)


def test_a_question_of_only_common_words_falls_back_to_vector_search(db, corpus, q):
    tenant, document = corpus
    chunk = add_chunk(db, tenant, document, "What is the value of this para o que", q)

    result = run(db, tenant, "What is the de o para que?", q)

    assert ids(result) == [chunk]
    assert result.hits[0].score == pytest.approx(1 / (RRF_K + 1))


# --- R-RET-03: evidence check -----------------------------------------------------------------


def test_an_empty_tenant_has_no_evidence(db, q):
    result = run(db, make_tenant(db), "anything", q)

    assert (result.hits, result.best_similarity) == ([], None)
    assert lacks_evidence(result, 0.5) is True


def test_an_off_topic_question_lacks_evidence(db, corpus, q):
    tenant, document = corpus
    add_chunk(
        db, tenant, document, "Inspect the safety wire", vec(db.embed_dim, (0, 0.2), (1, 1.0))
    )

    result = run(db, tenant, "what is the weather", q)

    expected = 0.2 / math.sqrt(1.04)
    assert result.best_similarity == pytest.approx(expected)
    assert lacks_evidence(result, 0.5) is True


@pytest.mark.parametrize("best, expected", [(0.49, True), (0.5, False), (0.9, False)])
def test_evidence_is_lacking_only_below_the_threshold(best, expected):
    assert lacks_evidence(SearchResult(hits=[], best_similarity=best), 0.5) is expected


# --- Configuration ------------------------------------------------------------------------------


def test_retrieval_settings_have_their_defaults():
    settings = Settings(_env_file=None, **REQUIRED)

    assert (settings.retrieval_top_k, settings.retrieval_candidates, settings.retrieval_rrf_k) == (
        8,
        30,
        60,
    )


@pytest.mark.parametrize("key", ["retrieval_top_k", "retrieval_candidates", "retrieval_rrf_k"])
def test_retrieval_settings_must_be_positive(key):
    with pytest.raises(ValueError):
        Settings(_env_file=None, **REQUIRED, **{key: 0})
