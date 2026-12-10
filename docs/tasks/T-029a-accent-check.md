# T-029a — Accent check: search with and without accents

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-029a-accent-check`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A read-only diagnostic command shows, for every question of a showcase golden set, whether the search still finds the reference page when the question is typed without accents. It feeds the owner's "accents in search" decision in T-029. It calls no answer model and no judge.

**Requirements covered.** `R-RET-01` and `R-RET-03` are measured, not changed. The search, the threshold and the prompts stay exactly as they are (owner, 2026-12-09: "do not change the search before I decide").

**Read first.**
- `docs/tasks/T-029-baseline.md` (context) and D-030 in `docs/decisions.md`. D-030 is on the T-029 branch: `RETRIEVAL_MIN_SIMILARITY` = 0.60.
- `apps/api/app/pipeline.py::answer_question`: how the question is embedded (`providers.embed_query`) and searched (`search(...)` with `top_k`, `candidates`, `rrf_k` from `Settings`).
- `apps/api/app/eval.py`: `run_eval` (connection, `resolve_tenant`, `set_tenant`, `tenant_scope`), `_load_golden`, `_load_tenant_config`, `main` (configuration errors and secret redaction), `_write_bytes_atomic`.
- `apps/api/app/search.py`: `Hit`, `SearchResult`.

**What to build.** A new module `apps/api/app/accent_check.py`, run as `python -m app.accent_check <tenant> --max-paid-usd <USD> --interval-seconds <S>`.
1. `strip_accents(text: str) -> str`: Unicode NFD, drop every character whose `unicodedata.combining` is not 0, return NFC. `ç` becomes `c`. Text without accents comes back unchanged.
2. `reference_rank(hits, sources, titles) -> int | None`: `hits` is a sequence of objects with `title` and `page`; `sources` is a golden item's `sources` list (`document_slug`, `page`); `titles` maps slug to document title. Returns the 1-based position of the first hit whose `(title, page)` matches any source, or `None`. A source slug missing from `titles` raises `ValueError`.
3. `run_accent_check(...)`: for each golden item, search the original question and `strip_accents(question)` the same way `answer_question` does (same settings, same tenant scope, `app` role). When the two are equal, embed and search once and reuse the result for both. Record per version: `best_similarity`, `rank` (answerable items only), `below_threshold` (`best_similarity` < `settings.retrieval_min_similarity`, or `null` when the threshold is unset), and the embedding key used (`free` or `paid`).
4. Paid cap: add up the cost of every embedding that used the paid key. Before each embedding call, if the paid total has reached `--max-paid-usd` (`>=`), stop with exit code 1 and write no result file. The check runs only before calls: if the last call of the run brings the total to or past the cap, the run finishes and writes its files (one query embedding costs about US$ 0.000003, so the overshoot is negligible). (Answers spec check 1.)
5. Pace: sleep `--interval-seconds` between embedding calls (injectable `sleep`, as in `run_eval`).
6. Output: `eval/results/<date>-<tenant>-accents.json` (meta with tenant, date, golden-set version, embedding model, top_k, threshold, item count, embedding calls by key, paid cost; then one entry per item) and `.md` with:
   - a summary table: answerable items with the reference page in the top `RETRIEVAL_TOP_K`, with and without accents; items whose rank got worse, better, or the page was lost or found; items below the threshold, with and without accents, for answerable and unanswerable items; questions that had no accents;
   - a table of the items whose `rank` changed (answerable items, page lost or found included) or whose `below_threshold` flipped (any item), with id, rank with/without, best similarity with/without and below-threshold with/without. A change in best similarity alone does not list an item; the JSON keeps every value. (Answers spec check 2, option a.)
7. CLI: both flags are required. `--max-paid-usd` must be greater than 0 and `--interval-seconds` at least 0; any other value prints an error and returns 1, checked before any configuration is read. (Answers spec check 1, option c.) Configuration errors and unknown tenants print one line without secrets and return 1, as `eval.main` does. Add the command to `AGENTS.md` section 8.

If `providers.embed_query` raises `LimitReached` or `ProviderError`, the run stops at once with exit code 1, writes no result file, and prints one line without secrets, as `eval.main` does. (Answers spec check 3, option a.)

The command writes nothing to the database except what the provider layer already records for embedding usage. No new configuration key, no new dependency.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_accent_check_unit.py::test_strip_accents_removes_marks_and_keeps_plain_text`
- `apps/api/tests/test_accent_check_unit.py::test_reference_rank_finds_first_matching_page`
- `apps/api/tests/test_accent_check_unit.py::test_reference_rank_rejects_unknown_slug`
- `apps/api/tests/test_accent_check_unit.py::test_cli_requires_cap_and_interval`

The implementer adds database tests (the `db` fixture and a stub embedder, as in `tests/test_eval_db.py`) for: one embedding when the question has no accents; the stop at the paid cap with no file written; the pause between calls; the JSON and Markdown output.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_accent_check_unit.py tests/test_accent_check_db.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes.
- The real run (`--env-file ../../.env`, free embedding key) is done by the orchestrator, not by the implementer: AGY never reads `.env`.

**Out of scope.**
- Any change to `app/search.py`, `app/pipeline.py`, `app/eval.py`, the migrations, the threshold or the prompts.
- Calling an answer model or a judge.
- Changes to `docs/spec/*` or `docs/decisions.md`.

## Spec check (implementer, before any code)

1. **`--max-paid-usd 0` and crossing the paid cap on the final call (points 4 and 7).** Point 7 rejects only negative values (`tests/test_accent_check_unit.py:53` tests `-0.001`), so `--max-paid-usd 0` is accepted by the CLI, while point 4 checks before each embedding call whether the paid total has reached `--max-paid-usd`. With a literal pre-call `paid_total >= max_paid_usd`, `--max-paid-usd 0` stops before call 1 (`0 >= 0`) even when every call uses the free key.
   - **(a)** Free calls remain allowed when `--max-paid-usd 0`: stop before the next call once at least one paid call has occurred and `paid_total >= max_paid_usd` (and if `max_paid_usd == 0` and any paid call happened, including on the final call, still stop with exit code 1 and write no file);
   - **(b)** Literal pre-call `paid_total >= max_paid_usd` (so `--max-paid-usd 0` stops before call 1 without calling the provider); or
   - **(c)** Reject `--max-paid-usd 0` in the CLI alongside negative values (`max_paid_usd <= 0` returns 1).
   - Also confirm for `--max-paid-usd > 0`: if the final embedding call of the run brings `paid_total >= max_paid_usd`, does the run finish and write the result files (check strictly before each call), or abort without writing?

2. **Which items belong in the Markdown diff table (point 6).** Point 6 asks for "a table of the items whose result differs between the two versions (id, rank with/without, best similarity with/without)." Because stripping accents changes the query text sent to the embedding model, `best_similarity` will shift slightly on almost every accented question (most of `clinic.jsonl`), even when `rank` and `below_threshold` are unchanged. Should this table list:
   - **(a)** only items whose `rank` changed (answerable items, including lost/found) or whose `below_threshold` flipped (answerable or unanswerable); or
   - **(b)** every item where `rank`, `below_threshold`, or `best_similarity` differs between the two versions?

3. **Handling `LimitReached` or `ProviderError` from `providers.embed_query` (point 3).** Point 3 says to search "the same way `answer_question` does", and `apps/api/app/pipeline.py:68-85` catches `LimitReached` and `ProviderError`. However, points 3 and 6 define no `outcome`/`error` field or error count in the output, and point 4 stops with exit code 1 and no result file on the paid cap. If `providers.embed_query` raises `LimitReached` or `ProviderError`, should `run_accent_check`:
   - **(a)** abort immediately and write no result file (CLI prints one redacted line to stderr and returns 1, matching point 4 and `eval.main`); or
   - **(b)** catch it, record `null` values (and an error marker) for that version, continue the remaining items, and write the result files?

## Handoff (implementer)

**What changed.**
- `apps/api/app/accent_check.py`:
  - `strip_accents(text: str) -> str`: Unicode NFD decomposition, drops characters with `unicodedata.combining(ch) != 0`, returns NFC (`ç` -> `c`, plain text unchanged).
  - `reference_rank(hits, sources, titles) -> int | None`: validates every source's `document_slug` against `titles` (raising `ValueError` on missing slugs) and returns the 1-based position of the first hit matching any `(titles[slug], page)`, or `None`.
  - `summarize_accent_check(items, *, threshold)` and `render_markdown(meta, summary, items)`: computes the summary metrics (answerable items with reference page in top `RETRIEVAL_TOP_K` with/without accents; disjoint rank-change counts for worse, better, page lost, page found; below-threshold counts for answerable and unanswerable items with/without accents or `—` when unset; questions without accents) and renders the Markdown report with a summary table and a changed-items table listing only items whose `rank` changed (answerable items, including lost/found) or whose `below_threshold` flipped (any item), excluding similarity-only shifts (spec check 2a).
  - `run_accent_check(...)`: validates tenant slug, flag bounds, golden items and source slugs up front; opens one `app`-role connection (`resolve_tenant`, `set_tenant`, `tenant_scope`); embeds via `providers.embed_query` and searches via `app.search.search` with `top_k`, `candidates`, `rrf_k` and `lacks_evidence` from `Settings`; embeds and searches once when `strip_accents(question) == question` and reuses the result for both versions; tracks paid embedding cost in `Decimal` (counting only `key == "paid"` calls) and raises `PaidCapReached` before the next embedding call when `paid_cost_usd >= max_paid_usd` without writing any file (allowing the final call to finish if it crosses the cap, spec check 1); sleeps `interval_seconds` strictly between embedding calls; lets `LimitReached` and `ProviderError` abort immediately without writing any file (spec check 3a); writes `eval/results/<date>-<tenant>-accents.json` (with `meta` including `tenant`, `date`, `golden_version`, `embedding_model`, `top_k`, `threshold`, `items`, `max_paid_usd`, `interval_seconds`, `embedding_calls`, `paid_cost_usd`, plus `summary` and per-item entries) and `.md` atomically via `_write_bytes_atomic`. Calls no answer model and no judge, and writes nothing to the database except what `ProviderLayer` records in `usage_counter`.
  - `main(argv)`: CLI `python -m app.accent_check <tenant> --max-paid-usd <USD> --interval-seconds <S>` requiring both flags; rejects non-finite or `<= 0` `--max-paid-usd` and non-finite or `< 0` `--interval-seconds` before reading any configuration (spec check 1c); prints single-line secret-redacted errors to stderr and returns `1` on unknown tenant, missing golden file, invalid configuration, paid cap reached, `LimitReached`, `ProviderError`, or other runtime failure.
- `AGENTS.md`: added the `python -m app.accent_check <tenant> --max-paid-usd <USD> --interval-seconds <S>` command row to section 8.
- `apps/api/tests/test_accent_check_db.py`: 8 Postgres-backed tests using the real `db` fixture and stub embedders/`StubTransport` covering single embedding for plain questions and pacing strictly between calls, paid-cap abort before the next call with no files written + final-call overshoot allowed + free calls excluded from paid cap, full JSON and Markdown coverage of all rank transitions (worse, better, lost, found), threshold flips (answerable and unanswerable), similarity-only exclusion from the diff table, RLS isolation, zero DB writes and tenant-scoped non-leaking logs, unset threshold and empty corpus handling, immediate abort with no files on `LimitReached`/`ProviderError`, unknown `public_key`/unknown source slug rejection, and end-to-end `main()` against Postgres with `ProviderLayer` + `PgUsageStore` + `StubTransport` (free run, paid-cap abort, redacted `ProviderError` abort).
- `apps/api/tests/test_accent_check_extra_unit.py`: 7 pure unit tests (keeping acceptance test `tests/test_accent_check_unit.py` untouched) covering `strip_accents` NFD/uppercase edge cases, `reference_rank` empty/multi-source error cases, `summarize_accent_check`/`render_markdown` unset-threshold and missing-similarity formatting, CLI rejection of `0`/`nan`/`inf` before configuration, and single-line secret-redacted CLI errors on unknown tenant, missing golden file, and invalid configuration.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  69 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_accent_check_unit.py tests/test_accent_check_db.py` (exit 0):
  ```
  tests\test_accent_check_unit.py ....                                     [ 33%]
  tests\test_accent_check_db.py ........                                   [100%]
  ======================== 12 passed, 1 warning in 2.57s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_accent_check_unit.py tests/test_accent_check_extra_unit.py tests/test_accent_check_db.py` (exit 0):
  ```
  tests\test_accent_check_unit.py ....                                     [ 21%]
  tests\test_accent_check_extra_unit.py .......                            [ 57%]
  tests\test_accent_check_db.py ........                                   [100%]
  ======================== 19 passed, 1 warning in 2.77s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 1 — 971 passed, 3 skipped in `test_answer_live.py`, 2 known sandbox-proxy failures in untouched `tests/test_transport_user_agent.py`):
  ```
  tests\test_transport_user_agent.py FF.                                   [ 89%]
  tests\test_verify.py ..............................                      [ 92%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ...
  =========================== short test summary info ===========================
  FAILED tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent
  FAILED tests/test_transport_user_agent.py::test_the_user_agent_is_never_urllib_default
  ======= 2 failed, 971 passed, 3 skipped, 1 warning in 84.40s (0:01:24) ========
  ```

**Deviations from the spec.**
- `meta` in the JSON output also records `max_paid_usd` and `interval_seconds` alongside the required fields (`tenant`, `date`, `golden_version`, `embedding_model`, `top_k`, `threshold`, `items`, `embedding_calls`, `paid_cost_usd`) so each artifact preserves the exact CLI cap and pacing it ran with.

**Notes.**
- The two failures in untouched `tests/test_transport_user_agent.py` are the known terminal sandbox proxy rejection (`400 Direct IP access is not allowed` on loopback `127.0.0.1`). All 19 T-029a tests (4 acceptance, 7 extra unit, 8 Postgres DB) and all 952 other non-live tests passed.
- No acceptance test (`tests/test_accent_check_unit.py`), `app/search.py`, `app/pipeline.py`, `app/eval.py`, migrations, prompts, `pyproject.toml`, `uv.lock`, `docs/spec/*`, `docs/decisions.md`, or `docs/PLAN.md` was modified; `.env` was never read and no real provider or network call was run. Changes remain unstaged on `feat/T-029a-accent-check` for the orchestrator.

## Review (reviewer)

Reviewed from `git diff main...HEAD` (head `dfa2a01`), not from the Handoff text.

| Requirement / point | Result | Evidence |
|---|---|---|
| `R-RET-01` / `R-RET-03` measured, unchanged | pass | Diff touches only `app/accent_check.py`, three test files, `AGENTS.md`, `docs/PLAN.md` and this file. `app/search.py`, `app/pipeline.py`, `app/eval.py`, migrations, prompts, `pyproject.toml`, `uv.lock` untouched. No new configuration key; the only numbers in code are flag bounds (`> 0`, `>= 0`). |
| 1. `strip_accents` | pass | `accent_check.py:64-68`: NFD, drop `combining != 0`, NFC. Acceptance test passes. |
| 2. `reference_rank` | pass | `accent_check.py:71-88`: unknown slug raises `ValueError`, 1-based first match on `(title, page)`, else `None`. |
| 3. Same search as `answer_question`, one embedding without accents | pass | `accent_check.py:350-359` calls `search` with the same `query`, `query_vector`, `embedding_model`, `top_k`, `candidates`, `rrf_k` as `pipeline.py:87-96`; `below_threshold` uses `lacks_evidence` as `pipeline.py:106`, `null` when the threshold is unset. Connection on `settings.database_url` with `resolve_tenant`, `set_tenant`, `tenant_scope`, as `eval.run_eval`. Plain questions reuse the result (`accent_check.py:384-387`); `test_unaccented_question_embeds_once_and_pauses_only_between_calls` asserts 5 calls for 3 items. |
| 4. Paid cap | pass | `accent_check.py:334` checks `paid_cost_usd >= cap_usd` before each call, before the pause; only `key == "paid"` is summed (`:347`). Files are written only after the loop. `test_paid_cap_stops_before_next_call_with_no_file_and_allows_final_call_overshoot` covers the stop (2 calls, no directory), the final-call overshoot (files written) and free calls not counting. |
| `LimitReached` / `ProviderError` | pass | Not caught in `run_accent_check`, so they abort before any write; `main` prints one redacted line and returns 1 (`:537-540`). `test_provider_errors_abort_immediately_with_no_result_files` and the `main` end-to-end test (secret not in stderr). |
| 5. Pacing | pass | `accent_check.py:338-339` sleeps only between calls; tested (`pauses == [1.5]*4`). |
| 6. JSON and Markdown | pass | Meta has every required field (`:410-426`). Summary table has every required row (`:212-231`). Diff table lists only answerable rank changes and any `below_threshold` flip (`_item_changed`, `:91-96`); the transitions test covers worse, better, lost, found, flips on both item kinds and a similarity-only shift that is not listed. |
| 7. CLI | pass | Both flags required (argparse exit 2, acceptance test); `_validate_flag_values` runs before `_load_tenant_config` and `Settings()` (`:472-476`); rejects `0`, negatives, `nan`, `inf`. Config errors, unknown tenant and missing golden file print one line and return 1. `AGENTS.md` section 8 row added. |
| Writes nothing else to the database | pass | `run_accent_check` only reads; usage rows come from `ProviderLayer`/`PgUsageStore` as in `eval.main`. The transitions test checks for no DB writes. |
| Environment files / network | pass | `os.environ.get` calls (`:493-499`, `:514`) only collect values for redaction, the same list as `eval.main`. No other env-file read, socket, HTTP client or subprocess in the module or tests; the `main` end-to-end test uses `StubTransport` and `monkeypatch.setenv` with fake values, and `REPO_ROOT` is patched to `tmp_path`. Database tests write only to the throwaway database the `db` fixture creates; they insert their own tenants and delete them, and the `usage_counter` cleanup follows `test_eval_runner_db.py` and `test_providers_db.py`. |

**Commands run by the reviewer.** From `apps/api`:
```
uv run ruff check .
All checks passed!
uv run ruff format --check .
69 files already formatted
uv run --env-file ../../.env.test pytest tests/test_accent_check_unit.py tests/test_accent_check_extra_unit.py tests/test_accent_check_db.py
======================== 19 passed, 1 warning in 2.59s ========================
```
Full suite not rerun (CLAUDE.md): the Handoff shows 971 passed, 3 skipped, 2 failed in `tests/test_transport_user_agent.py`, a file this diff does not touch; the failures come from the sandbox's loopback proxy (`400 Direct IP access is not allowed`). CI is the check for the whole suite. The real command was not run; the orchestrator runs it after approval.

**Findings.**
- minor: `run_accent_check` (`accent_check.py:304-314`) checks source slugs again, as `reference_rank` already does, and raises a bare `ValueError` there, so the CLI prints `Accent check failed: ValueError: Unknown source document_slug ...`. The early check is useful (it fails before any paid call). Only the wording differs from the other errors.
- minor (accepted deviation): `meta` also records `max_paid_usd` and `interval_seconds`. This adds two keys, removes nothing and makes each result file record the settings it ran with. Accepted.

No blocker, no major.

**Verdict.** approved.
