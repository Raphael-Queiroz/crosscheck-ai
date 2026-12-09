# T-023 — Hybrid search

- **Status:** approved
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

Reviewed `git diff origin/main...HEAD`. The local `main` is one commit behind `origin/main`, so `git diff main...HEAD` also shows the `CLAUDE.md` and T-022 lines of the merged docs PR #25. Against `origin/main` the diff holds only T-023 files. `apps/api/app/ingest.py`, `pyproject.toml` and `uv.lock` are unchanged. The implementer commit `94ec6b7` does not touch `tests/test_search.py`. The only later change to that file is the writer's raw string in `8f63924`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-RET-01` | pass | `apps/api/app/search.py:13-114`. The full-text list matches `c.tsv @@` an OR tsquery built only from PostgreSQL lexemes of the question (`:15-20`, one-character lexemes dropped at `:19`). The vector list orders by cosine distance (`:44-65`). Each list keeps `candidates` rows, ranked by `ROW_NUMBER()` with `chunk_id ASC` as the tie-break (`:24`, `:49`). The score is `Σ 1/(rrf_k + rank)` over a `FULL OUTER JOIN` (`:72-86`). Hits are ordered by score, then distance ASC, then `chunk_id` ASC, and cut at `LIMIT top_k` (`:109-113`). `similarity` is set for every hit, including keyword-only hits (`:94-98`). All values are bound parameters. Acceptance tests `test_search.py:105-170` and implementer tests `test_search_db.py:132-210` pass. |
| `R-RET-02` (mechanism) | pass | A chunk that shares no word with the question comes in through the vector list alone. `test_a_meaning_only_match_is_returned` (`test_search.py:118`) passes. The full-question tests `[en]` and `[pt]` (`:248`) pass. Measuring this with the real embedding model is left to T-028/T-029. |
| `R-RET-03` (check) | pass | `best_similarity` is `1 - distance` of the vector list's rank-1 row (`search.py:67-71`). That list covers all of the tenant's searchable chunks, before `top_k`, so the value is the tenant-wide best. When there are none, `CROSS JOIN best` returns no rows and the result is `None` (`:108`, `:197-198`). `lacks_evidence` returns `True` for `None`/NaN or for a value strictly below the threshold (`:220-229`). `test_search.py:303-328` passes, and so does `test_best_similarity_uses_all_searchable_chunks_even_when_top_k_excludes_best_vector`. |
| Filters and tenant | pass | `set_tenant` is called at `search.py:186`. Both lists filter on `c.tenant_id` and `d.tenant_id`, `d.status = 'ready'`, `embedding IS NOT NULL` and `embedding_model` (`:34-38`, `:58-62`). The final join filters on tenant again (`:104`). In the reviewer script, a search for another tenant's id returned `SearchResult(hits=[], best_similarity=None)`. |
| Migration (D-023) | pass | `0003_search.sql`: `english_stop` and `portuguese_stop` (template `simple`, `ACCEPT = false`) come before `pg_catalog.simple` for the eight word token types. `tsv` is `GENERATED ALWAYS ... STORED` with a GIN index, and there is no vector index. The catalog shows the dictionaries and the configuration owned by `owner`, `attgenerated = 's'`, `to_tsvector('hybrid_search'::regconfig, text)`, and the only indexes on `chunk` are `chunk_pkey` and `chunk_tsv_gin_idx`. Running `migrate()` a second time on the test database returned `[]`. |
| Configuration | pass | `config.py:17-19` and `:32-34` add the keys, each validated positive. `.env.example` lists the three keys with no value and no `RETRIEVAL_MIN_SIMILARITY`. `search.py` has no hard-coded limit: its only literals are the formula's `1.0`/`0.0`, rank 1, and the spec's "more than one character". |

**Commands run by the reviewer.** All from `apps/api`, with Postgres running.

`uv run --env-file ../../.env pytest -q --durations=15`:
```
0.22s call     tests/test_search.py::test_a_full_question_finds_the_chunk_that_shares_only_its_rare_words[en]
0.20s call     tests/test_search.py::test_a_keyword_only_match_is_returned
0.20s call     tests/test_search.py::test_a_full_question_finds_the_chunk_that_shares_only_its_rare_words[pt]
0.19s call     tests/test_search.py::test_a_meaning_only_match_is_returned
0.19s call     tests/test_search_db.py::test_hostile_query_with_urls_paths_and_quotes_runs_without_error
0.19s call     tests/test_ingest.py::test_documents_are_taken_oldest_first_one_at_a_time
0.18s call     tests/test_search.py::test_search_never_leaves_the_tenant
531 passed, 1 warning in 17.40s
```
`uv run ruff check .` gave `All checks passed!`. `uv run ruff format --check .` gave `37 files already formatted`.

Time per file from `--durations=0`: `test_ingest.py` 4.05 s, `test_isolation.py` 3.53 s, `test_search.py` 2.86 s, `test_search_db.py` 1.73 s. The run takes about 4.4 s longer than the earlier ~13 s on main. The two new search files (4.6 s, about 45 database tests at roughly 0.1 s each) account for all of it. Their helpers open a new admin connection for every insert. No search query is slow.

The reviewer's scratch script (outside the repository) ran `search` as `app` against `crosscheck_test`, on chunks containing quotes, backslashes, a URL with a path and query, and tsquery signs. These questions all returned results without error, about 0.03 s each: `''`, `' '`, `'`, `''`, `\`, `\'`, `a & b | !c`, `castellated:*`, `castellated:* & !nut`, `(castellated <-> nut)`, `<-> <2> & | ! : * ( )`, `'castellated' | 'nut'`, `it's`, `quote's \ backslash`, `http://example.com/a?b=c&d=e`, `C:\x\y`, `'; DROP TABLE chunk; --`, `%(query)s %s {}`, control characters, `é a o`, `the and of`, and CJK text. The questions with no term left fell back to vector-only. Long questions also worked: a 600 000-character repeated word (0.06 s), 20 000 distinct words (0.68 s), and a 5 000-character single word (0.02 s). The tenant's chunk count was unchanged afterwards. `to_tsvector('public.hybrid_search', 'É o horário de pico: a b c manutenção')` gives `'b' 'c' 'horário' 'manutenção' 'pico' 'é'`. In the question, `search.py:19` drops the one-character lexemes `é`, `b` and `c`.

**Findings.**
- `minor`: a question containing a NUL byte (`"a\x00b"`) makes psycopg raise `DataError: PostgreSQL text fields cannot contain NUL (0x00) bytes` before anything reaches the database. Nothing is injected, but the search does not fall back to vector-only. PostgreSQL `text` cannot store NUL anywhere, so the T-026 route has to reject or strip it when it validates the question. Recorded here for T-026, with no change in this task (`search.py:187`).
- `minor`: extra validation beyond the spec. `_vector_literal` rejects an all-zero or non-finite `query_vector` (`search.py:142-161`), and `lacks_evidence` treats a NaN `best_similarity` as lacking evidence and rejects a non-finite threshold (`:222-228`). This is harmless and covered by `test_search_unit.py`.

**Verdict.** approved
