# T-025 — Citation verifier and outcomes

- **Status:** approved
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-025-citation-verifier`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A function takes the result of the answer model (T-024) and the chunks that were sent, verifies every citation in code, removes what is not verified, and returns the outcome with the statements, sources and "possibly related" entries of the response payload.

**Requirements covered.**
- `R-ANS-02`
- `R-ANS-03`
- `R-ANS-04` (outcome and empty statements; the refusal sentence is interface text, T-030)
- `R-ANS-06`
- `R-LNG-02`

**Read first.**
- `docs/decisions.md` D-002 and D-024 (the rules this task builds).
- `docs/spec/architecture.md` section 5 (steps 5 and 6, the response payload).
- `apps/api/app/answer.py` (`Answer`, `AnswerResult`; chunk `n` is `hits[n - 1]`), `apps/api/app/search.py` (`Hit`), `apps/api/app/text.py` (`normalize`).

**What to build.** New module `apps/api/app/verify.py`:

1. `Verified`: frozen dataclass with `outcome` (`answered`, `partially_verified`, `refused_no_evidence`, `refused_unverified`, `limit_reached`, `error`), `language: str | None`, `statements: list[dict]`, `sources: list[dict]`, `related: list[dict]`. The dicts have the shapes of the payload in architecture section 5: statement `{"text", "sources": [n, ...]}`; source `{"n", "document_id", "title", "page", "quote", "revision", "url"}`; related `{"title", "page", "url"}`. `document_id` is the UUID as a string; `url` is `/v1/documents/{document_id}/file#page={page}`.
2. `find_quote(quote: str, chunk_text: str) -> str | None`: the span of `chunk_text` whose normalization (`text.normalize`) contains `normalize(quote)`, returned as the original characters of `chunk_text` from the first to the last matched character; `None` when the normalized quote is empty or not found. The span is always a substring of `chunk_text` (`R-LNG-02`), also when `casefold` changes the length of a character (`ß` becomes `ss`). First occurrence wins.
3. `verify(result: AnswerResult, hits: Sequence[Hit]) -> Verified`, following D-024:
   - `limit_reached` and `error` results: that outcome, `language` `None`, nothing else.
   - `invalid` result: `refused_unverified`.
   - `answerable: false`: `refused_no_evidence`, whatever statements the model sent.
   - Otherwise each citation is kept when `1 <= chunk <= len(hits)` and `find_quote(quote, hits[chunk - 1].text)` finds a span; a statement with no kept citation is removed. No statement left: `refused_unverified`. All statements kept: `answered`. At least one removed: `partially_verified`.
   - Sources are numbered from 1 in the order of first citation across the kept statements; one source per distinct (chunk number, span) pair; a statement lists each of its sources once, in citation order. The source `quote` is the span, never the model's text.
   - `language` is the model's `language` when the model gave a valid answer, else `None`.
   - Every refusal (`refused_no_evidence`, `refused_unverified`) has empty `statements` and `sources`, and `related` holds up to `RELATED_MAX = 3` (fixed by `R-ANS-06`) entries, one per distinct (document, page) among `hits`, in `hits` order. Answers and `limit_reached`/`error` have empty `related`.
4. `refuse_no_evidence(hits: Sequence[Hit]) -> Verified`: the payload for the evidence check of `R-RET-03` (no model call; used by T-026): `refused_no_evidence`, `language` `None`, `related` as above.

No configuration key: the only number is the "three" written in `R-ANS-06`. Nothing is read from the environment, the database or the network.

**Acceptance tests.** Committed on the branch by the writer before implementation: `apps/api/tests/test_verify.py` (no database, no network).
- `R-ANS-02`: `test_a_literal_quote_is_verified`, `test_a_quote_that_differs_only_in_spacing_and_case_is_verified`, `test_an_altered_quote_is_dropped`, `test_a_quote_from_another_chunk_is_dropped`, `test_a_chunk_number_that_was_not_sent_is_dropped` (0, -1, one past the end).
- `R-ANS-03`: `test_every_statement_verified_is_answered`, `test_a_removed_statement_makes_the_answer_partially_verified`, `test_a_statement_that_keeps_one_good_citation_stays`.
- `R-ANS-04`: `test_no_statement_left_is_refused_unverified`, `test_a_model_refusal_is_refused_no_evidence_even_with_statements`, `test_invalid_output_twice_is_refused_unverified`, `test_a_provider_limit_or_error_passes_through_with_nothing_shown`.
- `R-ANS-06`: `test_a_refusal_lists_up_to_three_related_pages_without_quotes`, `test_an_answer_lists_no_related_pages`, `test_refusing_for_lack_of_evidence_lists_related_pages`.
- `R-LNG-02`: `test_the_source_quote_is_the_chunk_text_not_the_model_copy`, `test_a_portuguese_quote_stays_portuguese_in_an_english_answer`, `test_find_quote_returns_a_substring_when_casefold_changes_length`, `test_find_quote_finds_nothing_for_a_blank_quote`.
- Sources: `test_sources_are_numbered_by_first_citation_and_shared`, `test_a_source_carries_document_page_revision_and_link`.

**Verification.** From `apps/api`:
- `uv run --env-file ../../.env pytest` — every test passes.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.

**Out of scope.**
- The route, the stored message, usage and logging, the refusal sentence: T-026 and T-030.
- Any change to `answer.py`, `search.py`, `text.py` or the prompt.
- A minimum quote length or any other new rule not in D-024 (propose it in the Handoff).

## Spec check (implementer, before any code)

No questions (the implementer wrote the spec and D-024).

## Handoff (implementer)

**What changed.**
- `apps/api/app/verify.py` — `Verified`, `RELATED_MAX = 3`, `find_quote` (walks the chunk once, building the normalized text with the source index of each output character, so a `casefold` expansion or a collapsed whitespace run maps back to the original characters), `verify` and `refuse_no_evidence` as D-024 says.
- `apps/api/tests/test_verify.py` — the acceptance tests (written first; they failed with `ModuleNotFoundError: No module named 'app.verify'`).
- `apps/api/tests/test_verify_unit.py` — implementer tests: 3,000 random chunks over an alphabet with Unicode spaces, `ß`/`ẞ`, `İ`, final sigma and a ligature, checking that every span is a substring of the chunk that contains the normalized quote, and that `find_quote` finds a quote exactly when `normalize(quote) in normalize(chunk)`; first occurrence; the last chunk number sent; `revision` `None`; an `ok` result without an answer.

**Verification output.** From `apps/api`, Postgres up:
- `uv run --env-file ../../.env pytest -q`
  ```
  634 passed, 2 skipped, 1 warning in 18.11s
  ```
  (the 2 skipped are the T-024 live tests)
- `uv run ruff check .` and `uv run ruff format --check .`
  ```
  All checks passed!
  45 files already formatted
  ```

**Deviations from the spec.** None.

**Notes.**
- Look first at `find_quote` (`verify.py`): its index map must agree with `text.normalize`; `test_verify_unit.py` checks both directions on random text.
- Risk for T-029, not fixed here (no new rule outside D-024): a very short quote such as "the" verifies against almost any chunk, so a statement can pass with a citation that does not support it. A minimum quote length would be a new rule (owner decision).
- `language` of a refusal by the model keeps the model's code, so the interface can write the refusal in the question's language; T-026 chooses the language when it is `None`.

## Review (reviewer)

Round 1, on commit `aa5040f` (spec, D-024 and acceptance tests `901466e`, T-021a status housekeeping `d1e67c6`, base `3739361`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-ANS-02` | pass | `verify` (`apps/api/app/verify.py:100-106`) checks `1 <= citation.chunk <= len(hits)` (rejecting `0`, negative indices, and out-of-range indices; `Citation.chunk` is strict `int` in `apps/api/app/answer.py:82-86`, rejecting `bool`/`float`) and verifies `find_quote(citation.quote, hit.text)` against `hits[citation.chunk - 1].text`, dropping any citation that fails. `find_quote` (`:37-60`) normalizes `quote` via `app.text.normalize`, rejects empty/blank quotes (`:40-41`), walks `chunk_text` once with identical `isspace()` collapse and `casefold()` expansion while recording each output character's source index in `origin`, and slices `chunk_text` from first to last matched character (first occurrence wins). All `R-ANS-02` acceptance tests (`tests/test_verify.py:85-134`), `tests/test_verify_unit.py:18-45, 63-70` (6,000 randomized checks), and the reviewer's exhaustive probe over all 1,114,112 Unicode code points (`split_mismatch=0`, `empty_fold=0`, `space_fold=0`, 0 context-dependent casefold differences, 0 failures across all 104 multi-character casefold expansions) pass locally. |
| `R-ANS-03` | pass | `verify` (`apps/api/app/verify.py:98-134`) appends a statement only when `cited` is non-empty (`:123-124`), dropping statements with no verified citation (including empty `citations`); keeps any statement retaining at least one verified citation; and sets `outcome="partially_verified"` when `len(statements) < len(answer.statements)` and `"answered"` otherwise (`:128-130`), matching `D-024`. All `R-ANS-03` acceptance tests (`tests/test_verify.py:140-172`) and reviewer Probes 4, 9, and 10 pass locally. |
| `R-ANS-04` | pass | `limit_reached` and `error` pass through with `language=None` and empty `statements`/`sources`/`related` (`apps/api/app/verify.py:87-88`); `invalid`, any non-`ok` outcome, or `answer is None` returns `_refusal("refused_unverified", hits)` with `language=None` (`:90-91`); `not answer.answerable` returns `_refusal("refused_no_evidence", hits, answer.language)` regardless of any statements the model sent (`:92-93`); zero kept statements (including `answerable=True` with empty `statements` or empty `hits`) returns `_refusal("refused_unverified", hits, answer.language)` (`:126-127`). Every refusal constructs a `Verified` with empty `statements` and `sources` (`:28-29, 77-78`), so no unverified text is returned. All `R-ANS-04` acceptance tests (`tests/test_verify.py:183-224`), `tests/test_verify_unit.py:73-77`, and reviewer Probes 3–8 pass locally. |
| `R-ANS-06` | pass | `RELATED_MAX = 3` (`apps/api/app/verify.py:12`, fixed by `R-ANS-06`, no config key). `_related` (`:63-74`) collects up to 3 entries `{"title", "page", "url"}` (no quote, no statement), deduplicated by `(hit.document_id, hit.page)` in `hits` order; `_refusal` attaches them to every `refused_no_evidence` and `refused_unverified` payload, including `refuse_no_evidence(hits)` (`:81-83`, for `R-RET-03`); `answered`, `partially_verified`, `limit_reached`, and `error` return `related=[]`. All `R-ANS-06` acceptance tests (`tests/test_verify.py:230-265`) and reviewer Probes 3–7 and 14 pass locally. |
| `R-LNG-02` | pass | `find_quote` (`apps/api/app/verify.py:60`) returns a direct slice of `chunk_text` (never the model's copy), stored as `sources[i]["quote"]` (`:116`). Because no non-whitespace Unicode character casefolds to whitespace, normalized endpoints never land on synthetic spaces and `origin` is monotonically non-decreasing, guaranteeing a non-empty substring of `chunk_text` in the document's original language, case, and internal spacing even across casefold length changes (`ß` -> `ss`, `İ` -> `i̇`, `ﬁ` -> `fi`). All `R-LNG-02` acceptance tests (`tests/test_verify.py:271-315`), `tests/test_verify_unit.py:18-45`, and reviewer Unicode / Probes 11–12 pass locally. |
| Sources, payload shape & `D-024` | pass | `Verified` (`apps/api/app/verify.py:24-30`) is a frozen dataclass with independent list defaults (`default_factory=list`); sources are numbered from 1 in order of first verified citation across kept statements, deduplicated by `(citation.chunk, span)` (`:107-120`), with each statement listing its source numbers once in citation order (`:121-122`) and dropped statements never polluting numbering; every source carries `{"n", "document_id": str(hit.document_id), "title", "page", "quote": span, "revision", "url": "/v1/documents/{document_id}/file#page={page}"}` matching architecture section 5 (server-built links from `Hit` metadata only). Acceptance tests (`tests/test_verify.py:321-362`), `tests/test_verify_unit.py:63-70`, and reviewer Probes 1, 9–14 pass locally. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git show --stat d1e67c6 901466e aa5040f`, and `git diff 901466e..HEAD -- apps/api/tests/test_verify.py docs/spec/ docs/decisions.md apps/api/pyproject.toml apps/api/uv.lock .env.example apps/api/app/answer.py apps/api/app/search.py apps/api/app/text.py` (empty): implementation commit `aa5040f` changed only `apps/api/app/verify.py`, `apps/api/tests/test_verify_unit.py`, `docs/PLAN.md` (status), and this task file. No acceptance test was edited, deleted, skipped, or weakened; `docs/decisions.md` (`D-024`) was added only in writer commit `901466e` and `d1e67c6` is orchestrator housekeeping marking T-021a `done`; no secrets; no new dependencies; no changes to `docs/spec/*`, `.env.example`, `answer.py`, `search.py`, or `text.py`; no hard-coded limits beyond `RELATED_MAX = 3` specified by `R-ANS-06`; no HTML rendering; every branch in `apps/api/app/verify.py` is covered by tests; static `R-TEN-05` checks in `tests/test_isolation.py` and `tests/test_env_example.py` pass.

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
45 files already formatted

repo root> uv --directory apps/api run pytest tests/test_verify.py tests/test_verify_unit.py -v
35 passed in 0.38s

repo root> uv --directory apps/api run pytest tests/test_answer.py tests/test_answer_unit.py tests/test_env_example.py -v
66 passed in 0.37s

repo root> uv --directory apps/api run pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 1.17s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv --directory apps/api run pytest -q
2 failed, 496 passed, 2 skipped, 1 warning, 136 errors in 6.40s
(2 failed are tests/test_transport_user_agent.py hitting the sandbox HTTP proxy on 127.0.0.1 with 400 "Direct IP access is not allowed", confirmed directly; 2 skipped are tests/test_answer_live.py; all 136 errors are db fixture setup failures for missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 496 + 2 + 136 = 634, plus 2 skipped = 636 total, matching the implementer's run)

# Exhaustive Unicode probe across all 1,114,112 code points against app.text.normalize and app.verify.find_quote:
split_mismatch: 0 []
empty_fold: 0 []
space_fold: 0 []
non_single_fold count: 104
non_single_fold probe failures: 0 []

# 14 reviewer edge-case probes against app.verify (frozen dataclass, independent default lists,
# strict bool/float chunk rejection via parse_answer/Citation, answerable=True with empty statements,
# statement with empty citations, invalid/answer=None related population, limit_reached/error with
# unexpected answer, empty hits, overlapping chunks with identical text, dropped first statement
# numbering, casefold span deduplication, first-occurrence precedence over later literal match,
# JSON serializability, and exact architecture section 5 key sets):
ALL 14 PROBES PASSED
```

**Checks not run directly by the reviewer (headless mode).** Every T-025 test (all 35 tests in `tests/test_verify.py` and `tests/test_verify_unit.py`) ran and passed directly because `app/verify.py` has no database or network dependencies. The 136 unrelated Postgres tests and 2 localhost-HTTP-server tests in `tests/test_transport_user_agent.py` could not run inside AGY's sandbox (no `.env` access / Postgres / unproxied `127.0.0.1`) and were corroborated by the exact test count (`496 + 2 + 136 = 634`, matching the implementer's `634 passed, 2 skipped`); GitHub Actions CI job `API` provides the independent full-suite gate before merge.

**Findings.** None. (Seconding the Handoff note for T-029: very short or single-character/punctuation quotes verify under `D-024`'s substring rule without a minimum-length or word-boundary threshold, correctly left out of scope here pending baseline measurement and owner decision.)

**Verdict.** approved
