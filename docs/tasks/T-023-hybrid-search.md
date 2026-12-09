# T-023 — Hybrid search

- **Status:** ready-for-review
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

**What changed.**
- `apps/api/app/migrations/0003_search.sql` — creates `public.english_stop` (`simple` template, `STOPWORDS = english, ACCEPT = false`), `public.portuguese_stop` (`simple` template, `STOPWORDS = portuguese, ACCEPT = false`), and `public.hybrid_search` (`COPY = pg_catalog.simple`) mapping the eight word token types (`asciiword`, `word`, `numword`, `asciihword`, `hword`, `hword_part`, `hword_asciipart`, `hword_numpart`) through `english_stop`, `portuguese_stop`, `pg_catalog.simple`; replaces `chunk.tsv` with a stored generated column `to_tsvector('public.hybrid_search'::regconfig, text)` and adds GIN index `chunk_tsv_gin_idx` (no vector index).
- `apps/api/app/search.py` — new read-only search module with frozen dataclasses `Hit` and `SearchResult`, `search(connection, tenant_id, *, query, query_vector, embedding_model, top_k, candidates, rrf_k)` and `lacks_evidence(result, min_similarity)`. Calls `set_tenant` and filters `tenant_id`, `d.status = 'ready'`, `c.embedding IS NOT NULL`, and `c.embedding_model = embedding_model` in both candidate lists; builds an OR `tsquery` from PostgreSQL lexemes of `to_tsvector('public.hybrid_search'::regconfig, query)` with `char_length > 1` using `array_to_tsvector(ARRAY[t.lexeme])::text` (never putting visitor text in tsquery syntax, falling back to vector-only when empty); ranks each list with sequential `ROW_NUMBER()` (`chunk_id ASC` tie-break), fuses with `1 / (rrf_k + rank)`, orders by `score DESC`, cosine distance `ASC` (higher similarity first, `NaN` last), `chunk_id ASC`, computes `similarity` for every hit including keyword-only hits, and reports `best_similarity` from the tenant's best searchable chunk (`None` when none exist).
- `apps/api/app/config.py` — adds `retrieval_top_k = 8`, `retrieval_candidates = 30`, and `retrieval_rrf_k = 60` to `Settings`, validated as positive integers.
- `.env.example` — adds `RETRIEVAL_TOP_K=`, `RETRIEVAL_CANDIDATES=`, and `RETRIEVAL_RRF_K=` with a comment and no values (`RETRIEVAL_MIN_SIMILARITY` omitted per spec).
- `apps/api/tests/test_search_unit.py` — 53 pure-Python unit tests (no fake database) covering frozen dataclasses, `lacks_evidence` boundaries/NaN/invalid threshold, `search` argument validation before touching the connection, `Settings` retrieval overrides/negatives, and `.env.example` entries.
- `apps/api/tests/test_search_db.py` — 14 Postgres tests using the `db` fixture (no fake database) covering `embedding IS NULL` and wrong-`embedding_model` keyword exclusion, keyword-only hit `similarity` outside vector `candidates`, `best_similarity` when `top_k` cuts off the #1 vector chunk, sequential `ROW_NUMBER()` tie-breaks, score and similarity tie-breaks, blank/1-char queries, hostile URL/path/quote queries, autocommit rejection, string `tenant_id`, `Hit.ordinal`/`revision=None`, and `SET TRANSACTION READ ONLY`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  37 files already formatted
  ```
- `Set-Location apps/api; uv run pytest tests/test_search.py tests/test_search_db.py --collect-only` (exit 0):
  ```
  ========================= 38 tests collected in 0.30s =========================
  ```
- `Set-Location apps/api; uv run pytest tests/test_search_unit.py tests/test_search.py::test_evidence_is_lacking_only_below_the_threshold tests/test_search.py::test_retrieval_settings_have_their_defaults tests/test_search.py::test_retrieval_settings_must_be_positive tests/test_env_example.py tests/test_health.py tests/test_migrate.py tests/test_chunking.py tests/test_chunking_unit.py tests/test_golden_check.py tests/test_golden_check_unit.py tests/test_ingest_unit.py tests/test_providers.py tests/test_providers_unit.py tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role` (exit 0):
  ```
  tests\test_search_unit.py .............................................. [ 13%]
  .......                                                                  [ 15%]
  tests\test_search.py .......                                             [ 17%]
  tests\test_env_example.py .                                              [ 17%]
  tests\test_health.py ..                                                  [ 17%]
  tests\test_migrate.py ......................                             [ 24%]
  tests\test_chunking.py .....................                             [ 30%]
  tests\test_chunking_unit.py ............................................ [ 42%]
  ......                                                                   [ 44%]
  tests\test_golden_check.py .....................................         [ 54%]
  tests\test_golden_check_unit.py ...............................          [ 63%]
  tests\test_ingest_unit.py .................................              [ 73%]
  tests\test_providers.py ...........................................      [ 85%]
  tests\test_providers_unit.py ........................................... [ 97%]
  ...                                                                      [ 98%]
  tests\test_providers_db.py .                                             [ 98%]
  tests\test_isolation.py .....                                            [100%]

  ======================= 352 passed, 2 warnings in 3.35s =======================
  ```

**Deviations from the spec.**
None.

**Notes.**
- Headless sandbox mode cannot read `.env` (`os error 5`) or reach Docker/Postgres, so the database test suite (`uv run --env-file ../../.env pytest`, including `tests/test_search.py`, `tests/test_search_db.py`, `tests/test_schema.py`, `tests/test_isolation.py`, and `tests/test_ingest.py`) could not be run in this session and is left for the reviewer to verify against Postgres 18.
- Please verify `0003_search.sql` under `SET LOCAL ROLE owner` (`CREATE TEXT SEARCH DICTIONARY/CONFIGURATION`, `ALTER MAPPING`, stored generated `tsv` column, and GIN index) and the `query_tsq` / RRF query in `app/search.py` against Postgres 18.
- `tests/test_search.py:285` emits a Python `SyntaxWarning: invalid escape sequence '\ '` because the test string is not a raw string; left untouched per `AGENTS.md` section 4 (do not edit acceptance tests).
- No acceptance tests, `app/ingest.py`, `docs/spec/*`, or `docs/decisions.md` were modified; changes are unstaged on `feat/T-023-hybrid-search` for the orchestrator to commit.

## Review (reviewer)
