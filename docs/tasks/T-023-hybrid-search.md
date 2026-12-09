# T-023 — Hybrid search

- **Status:** in-progress (implementation, restarted after the D-023 correction: first re-read the corrected Spec; if it raises a question, add it under Spec check and stop without code; otherwise build it and fill the Handoff)
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-023-hybrid-search`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A function searches one tenant's chunks with Postgres full-text search and vector similarity, fuses the two lists by reciprocal rank, and reports the best vector similarity, with a check that says when the evidence is too weak to call the answer model.

**Requirements covered.**
- `R-RET-01`
- `R-RET-02` (the mechanism: a chunk with no shared word is found by its vector; the measurement with the real embedding model on the golden sets' `cross_language` items is T-028 and T-029)
- `R-RET-03` (the check itself; the threshold value is set in T-029, and the route that skips the answer model is T-026)

**Read first.**
- `docs/decisions.md` D-023, corrected version (text-search configuration, OR query, fusion, similarity, filters, known limits) and `docs/spec/architecture.md` section 5 step 2 and 3, section 9 (`RETRIEVAL_TOP_K`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_RRF_K`, `RETRIEVAL_MIN_SIMILARITY`).
- `apps/api/app/migrations/0001_initial.sql` (table `chunk`), `apps/api/app/migrate.py` (how files in `migrations/` are applied), `apps/api/app/tenancy.py` (`set_tenant`), `apps/api/app/config.py`.

**What to build.**

1. Migration `apps/api/app/migrations/0003_search.sql`: create a text-search configuration (corrected D-023) that copies `simple` and maps the word token types (`asciiword`, `word`, `numword`, `asciihword`, `hword`, `hword_part`, `hword_asciipart`, `hword_numpart`) to three dictionaries in order: a `simple`-template dictionary with `STOPWORDS = english, ACCEPT = false`, one with `STOPWORDS = portuguese, ACCEPT = false`, then `simple`. Replace `chunk.tsv` with a stored generated column `to_tsvector(<that configuration>, text)` and create a GIN index on it. No vector index (D-023). Nothing else changes in the schema; `ingest.py` keeps not writing `tsv`.
2. Module `apps/api/app/search.py`:
   - `Hit`: frozen dataclass with `chunk_id`, `document_id`, `title`, `revision`, `page`, `ordinal`, `text`, `similarity` (cosine similarity of that chunk to the question vector, set for every hit, also one found only by keyword) and `score` (its fused score).
   - `SearchResult`: frozen dataclass with `hits: list[Hit]` and `best_similarity: float | None` (the highest cosine similarity among the tenant's searchable chunks, `None` when there is none).
   - `search(connection, tenant_id, *, query, query_vector, embedding_model, top_k, candidates, rrf_k) -> SearchResult`. `connection` is an `app`-role connection not in autocommit; `search` calls `set_tenant` itself and also filters on `tenant_id` in SQL. It considers only chunks of documents with `status = 'ready'` whose `embedding` is not null and whose `embedding_model = embedding_model`, in both lists (spec check 1: so every hit has a comparable similarity; chunks of another model wait for `reembed`). The full-text list: the question's terms are the lexemes of `to_tsvector(<that configuration>, query)` with more than one character, computed by PostgreSQL; they are joined with OR into a tsquery built from those lexemes (for example `string_agg(array_to_tsvector(ARRAY[lexeme])::text, ' | ')::tsquery`), never by putting visitor text in tsquery syntax; chunks whose `tsv` matches it, ordered by `ts_rank_cd`. When no term is left (only common words, signs or nothing), the full-text list is empty and the search is by vector only, never an error. The vector list: those chunks ordered by cosine distance. Within each list, ranks are sequential (`ROW_NUMBER()`), ties broken by `chunk_id` ascending (spec check 2). Each list keeps its first `candidates`; a chunk's score is the sum over the lists it appears in of `1 / (rrf_k + rank)`, ranks counted from 1; hits are ordered by score (ties: higher similarity first, then `chunk_id` ascending) and cut to `top_k`. Read-only: no write.
   - `lacks_evidence(result, min_similarity) -> bool`: `True` when `best_similarity` is `None` or strictly below `min_similarity`.
3. `Settings` (`apps/api/app/config.py`): `retrieval_top_k = 8`, `retrieval_candidates = 30`, `retrieval_rrf_k = 60`, each a positive integer. Add the three keys to `.env.example` with a comment and no value. `RETRIEVAL_MIN_SIMILARITY` is not added in this task (its value is unknown until T-029).

Every number comes from the arguments or `Settings`; nothing is hard-coded in `search.py`. Implementer tests that touch the database use the test Postgres (the `db` fixture), not a fake database.

**Acceptance tests.** Committed on the branch by the writer before implementation: `apps/api/tests/test_search.py` (Postgres, except the last three).
- `test_a_keyword_only_match_is_returned`, `test_a_meaning_only_match_is_returned`, `test_a_chunk_found_by_both_searches_ranks_first_with_the_fused_score`, `test_results_are_capped_at_top_k_and_ordered_by_score`, `test_a_hit_carries_its_document_page_text_and_similarity` — `R-RET-01`, `R-RET-02` mechanism.
- `test_search_never_leaves_the_tenant`, `test_vector_search_ignores_chunks_of_another_embedding_model`, `test_only_ready_documents_are_searched`, `test_a_query_without_words_falls_back_to_vector_search`, `test_full_text_vector_is_filled_from_the_chunk_text` — filters, migration.
- `test_a_full_question_finds_the_chunk_that_shares_only_its_rare_words` (English and Portuguese), `test_common_words_of_both_languages_are_not_indexed` — full questions (owner, 2026-12-09).
- `test_a_question_full_of_query_signs_is_answered_without_error`, `test_a_question_of_only_common_words_falls_back_to_vector_search` — the question never breaks the query (owner, 2026-12-09).
- `test_an_empty_tenant_has_no_evidence`, `test_an_off_topic_question_lacks_evidence`, `test_evidence_is_lacking_only_below_the_threshold` — `R-RET-03`.
- `test_retrieval_settings_have_their_defaults`, `test_retrieval_settings_must_be_positive` — configuration.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env pytest` — every test passes (also `test_schema.py`, `test_isolation.py`, `test_ingest.py` after the migration).
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
If headless mode cannot reach Postgres, say so in the Handoff with the non-database results; the reviewer runs the database tests.

**Out of scope.**
- Embedding the question and calling `search` from a route, and refusing without the answer model: T-026.
- The known limits listed in D-023 (accents, other languages, frequent domain words), the value of `RETRIEVAL_MIN_SIMILARITY` and any tuning of search (owner rule: no tuning before the first baseline table): T-029.
- Any change to `apps/api/app/ingest.py`. Any provider call.

## Spec check (implementer, before any code)

1. **Keyword-only hit without a comparable vector.** The full-text list does not filter on `embedding_model` or `embedding IS NOT NULL` (only the vector list does), while `chunk.embedding` and `chunk.embedding_model` are nullable in `0001_initial.sql` and D-023 says vectors from another model are not comparable. Meanwhile, `Hit.similarity` says cosine similarity is "set for every hit, also one found only by keyword". If a `ready` chunk matches full-text search but has `embedding IS NULL` or `embedding_model != embedding_model`, which behavior is intended?
   - **(a)** Keep it in the full-text list with `Hit.similarity: float | None = None` (sorting `NULLS LAST` on score ties, before `chunk_id`), or
   - **(b)** Also require `embedding_model = embedding_model AND embedding IS NOT NULL` in the full-text list so every hit has a comparable `float` similarity.
2. **Ties within each candidate list.** When chunks tie on `ts_rank_cd` or cosine distance (as in `test_results_are_capped_at_top_k_and_ordered_by_score`), should per-list ranks be sequential (`ROW_NUMBER()`, deterministic tie-break on `chunk_id ASC`) or shared (`RANK()`)? Also confirming the final `chunk_id` tie-breaker is ascending (`chunk_id ASC`).

## Handoff (implementer)

## Review (reviewer)
