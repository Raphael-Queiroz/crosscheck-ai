# T-025 — Citation verifier and outcomes

- **Status:** ready-for-review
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
