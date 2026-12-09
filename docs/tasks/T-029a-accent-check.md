# T-029a — Accent check: search with and without accents

- **Status:** in-progress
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

**Verification output.**

**Deviations from the spec.**

**Notes.**

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-RET-01` / `R-RET-03` measured, unchanged | | |

**Commands run by the reviewer.**

**Findings.**

**Verdict.**
