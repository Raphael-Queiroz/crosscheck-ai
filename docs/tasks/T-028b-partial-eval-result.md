# T-028b — A failed evaluation run keeps its finished items (audit A4)

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-028b-partial-eval-result`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** When `eval run` fails after some items finished, the finished items are written to a separate partial result file marked incomplete, so a failure at item 49 of 50 no longer loses 48 results. A partial file never overwrites a complete result.

**Requirements covered.**
- `R-EVL-03` (a failed run still leaves a result file for the items it finished)
- `R-EVL-07` (the partial result carries the same header fields and says it is incomplete)

**Read first.**
- `docs/audit-2026-12-10-action-plan.md`: item A4, and decision 4 of section 1.
- `docs/spec/architecture.md`, section 10 (`eval/results/<date>-<tenant>.json` and `.md`).
- `apps/api/app/eval.py`: `run_eval` (`:542-686`) and `render_markdown` (`:358-426`).
- `apps/api/app/seed.py`: `_write_bytes_atomic` (`:482`).
- `apps/api/tests/test_eval_runner_db.py`: `ScriptedEvalLayer`, `eval_tenant` and the settings helpers the new tests reuse.

**What to build.**
1. **When.** An exception of any kind (`BaseException`, so `KeyboardInterrupt` included) raised while the items run: inside `answer_question`, the judges, scoring, the item interval `sleep`, or the database connection. The tenant lookup and golden-file checks before the first item are not "while the items run"; they write nothing, as today.
2. **No finished item.** If no item finished, write nothing and re-raise. Today's behavior.
3. **Partial files.** If at least one item finished, write `<out_dir>/<date>-<tenant>-partial.json` and `<out_dir>/<date>-<tenant>-partial.md` with `_write_bytes_atomic`, then re-raise the original exception unchanged (same object, same type and message). The complete files `<date>-<tenant>.json` and `.md` are never written, replaced or deleted by a failed run. A later partial run of the same date and tenant replaces the earlier partial files. A later complete run does not delete a partial file.
4. **Partial JSON.** Same shape as the complete report (`meta`, `summary`, `items`), built from the finished items only, in golden order. `summary` is `summarize` over those items. `meta` has every key of the complete run, with:
   - `"items"`: the number of finished items;
   - `"complete": false`;
   - `"items_planned"`: the number of items the run set out to do (after `limit`);
   - `"error"`: the exception's type name only (`type(exc).__name__`). Never the message: it can hold a database URL or a key.
5. **Complete JSON.** `meta` gains `"complete": true`. No other change to the complete report.
6. **Markdown.** `render_markdown` reads `meta.get("complete")`. When it is `False`:
   - the title line becomes `# Evaluation — <tenant> (<date>) — incomplete`;
   - one line is added to the header list, after the `Items` line (and after the `Item interval` line when present): `- **Incomplete run:** <items> of <items_planned> items finished; stopped by <error>.`
   When `complete` is `True` or missing (old result files), the output is exactly today's.
7. **Log.** After writing the partial files, log one `WARNING` on the `app.eval` logger that names the partial JSON path and the counts of finished and planned items. No exception message, question or answer text in it.
8. **The write itself fails.** If writing a partial file raises, log it (type name only, no message) and still re-raise the original exception, not the write error.
9. **CLI.** `main` does not change: it still prints `Evaluation failed: ...` and returns 1; the warning line of item 7 tells the operator where the partial file is.
10. **`AGENTS.md` section 8.** In the `eval run` row, after "`eval/results/<date>-<tenant>.json` and `.md`", add: "; a run that fails after some items writes them to `<date>-<tenant>-partial.json` and `.md` instead". No other change to that file.

**Acceptance tests.** Committed on the branch by the writer before implementation, in `apps/api/tests/test_eval_partial.py` (new; Postgres through the `db` fixture, fake providers, no network):
- `test_failed_run_writes_finished_items_to_the_partial_file` — item 3 of 3 raises: the original `RuntimeError` propagates; the partial JSON and Markdown hold items `e1`, `e2` with `complete: false`, `items` 2, `items_planned` 3, `error` `RuntimeError`; no complete file is written; the exception message appears in neither file nor in the warning, which names the partial JSON file.
- `test_partial_file_never_overwrites_a_complete_result_of_the_same_date` — a complete run, then a failing run on the same date: the complete files are byte-for-byte unchanged and the partial file holds 1 item.
- `test_complete_run_is_marked_complete_and_writes_no_partial_file` — `meta.complete` is `true`, no partial file, no "incomplete" in the Markdown.
- `test_interrupt_during_the_item_interval_keeps_the_finished_items` — `KeyboardInterrupt` raised by `sleep` after item 1, with `limit=2` on the five-item set: `items` 1, `items_planned` 2, `limit` 2, `error` `KeyboardInterrupt`.
- `test_failure_before_any_item_finishes_writes_nothing` — guard of item 2; passes before and after.
- `test_a_failed_partial_write_does_not_hide_the_original_error` — `out_dir` is a file, so the partial write fails: the original `RuntimeError` still propagates. Guard of item 8; passes before and after.
- `test_render_markdown_marks_an_incomplete_run` — the incomplete title and line; `complete: true` and a missing `complete` render today's title with no "incomplete".

Writer's check before handover (2026-12-10): on `main`'s code the 5 new-behavior tests fail with failed assertions or the missing partial file (`assert False` from `partial_json.is_file()`, `FileNotFoundError` on `...-partial.json`, `assert None is True` for `meta.get("complete")`, title `'# Evaluation — aviation (2026-12-09)'` without `— incomplete`); the 2 guards pass.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_eval_partial.py tests/test_eval.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval_unit.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes.

**Out of scope.**
- The open minors that `docs/PLAN.md` lists for `app/eval.py` (audit decision 4), the stop on a pending migration, any resume of a partial run.
- `docs/spec/*`, `docs/decisions.md`, and every file already in `eval/results/`.
- Running `eval run` for real, or any paid or live call. Expected paid spend: US$ 0.
- T-027b, `docker-compose.prod.yml`.

## Spec check (implementer, before any code)

No questions.

## Handoff (implementer)

**What changed.**
- `apps/api/app/eval.py`:
  - Updated `render_markdown` so when `meta.get("complete") is False`, the title appends ` — incomplete` and the header adds `- **Incomplete run:** <items> of <items_planned> items finished; stopped by <error>.` right after `Items` (and after `Item interval` when present). Output when `complete` is `True` or missing is unchanged.
  - Added `_write_report` to serialize and atomically write a report's `.json` and `.md` files with `_write_bytes_atomic`.
  - Updated `run_eval` to add `"complete": True` to complete report `meta`, record each item's answer model in `answer_models` only after `score_item` succeeds so partial `meta.answer_models` reflects finished items only, and wrap the database session and item loop in `try ... except BaseException as exc:`: when at least one item finished, it builds and writes `<date>-<tenant>-partial.json` and `.md` with `complete: False`, `items` (finished count), `items_planned` (planned count after `limit`), and `error` (`type(exc).__name__` only), logs one `WARNING` on `app.eval` inside `tenant_scope(tenant_id)` naming the partial JSON path and counts, or logs only the write-error type name if writing fails, and always re-raises the original exception unchanged.
- `AGENTS.md`:
  - Section 8 (`eval run` row): appended "; a run that fails after some items writes them to `<date>-<tenant>-partial.json` and `.md` instead" after "`eval/results/<date>-<tenant>.json` and `.md`".
- `apps/api/tests/test_eval_partial_extra_db.py` (new, real test Postgres via `db` fixture + one pure unit test):
  - Covers judge failure (verifying original exception object identity, `answer_models` excluding the unfinished item's slot, exact partial `meta` keys, Markdown placement after `Item interval`, and JSON `WARNING` log with `tenant_id` and no leaked exception/question/answer text), `score_item` failure, real Postgres backend termination via `pg_terminate_backend` both mid-run and during the final judge call before connection exit, a later partial run replacing an earlier partial file and a later complete run keeping it intact (with no `items_planned`/`error` on complete `meta`), partial write failures on the 1st or 2nd `_write_bytes_atomic` call logging only the write-error type name without hiding the original exception, pre-loop errors writing nothing, `main` CLI end-to-end keeping the partial result on failure while redacting secrets, and `render_markdown` line placement with/without `item_interval_seconds` and with `limit`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  78 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_eval_partial.py tests/test_eval.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval_unit.py` (exit 0):
  ```
  tests\test_eval_partial.py .......                                       [ 12%]
  tests\test_eval.py .............                                         [ 37%]
  tests\test_eval_db.py ..                                                 [ 40%]
  tests\test_eval_runner_db.py ..........                                  [ 59%]
  tests\test_eval_unit.py ......................                           [100%]
  ======================== 54 passed, 1 warning in 3.34s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_eval_partial.py tests/test_eval_partial_extra_db.py tests/test_eval.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval_unit.py` (exit 0):
  ```
  tests\test_eval_partial.py .......                                       [ 10%]
  tests\test_eval_partial_extra_db.py ..........                           [ 26%]
  tests\test_eval.py .............                                         [ 46%]
  tests\test_eval_db.py ..                                                 [ 50%]
  tests\test_eval_runner_db.py ..........                                  [ 65%]
  tests\test_eval_unit.py ......................                           [100%]
  ======================== 64 passed, 1 warning in 4.37s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_eval.py .............                                         [ 20%]
  tests\test_eval_db.py ..                                                 [ 20%]
  tests\test_eval_partial.py .......                                       [ 21%]
  tests\test_eval_partial_extra_db.py ..........                           [ 22%]
  tests\test_eval_runner_db.py ..........                                  [ 22%]
  tests\test_eval_unit.py ......................                           [ 25%]
  ...
  tests\test_transport_user_agent.py ...                                   [ 90%]
  tests\test_verify.py ..............................                      [ 93%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ============ 1063 passed, 3 skipped, 1 warning in 75.00s (0:01:14) ============
  ```

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`tests/test_eval_partial.py`, `tests/test_eval.py`, `tests/test_eval_db.py`, `tests/test_eval_runner_db.py`, `tests/test_eval_unit.py`), `app.eval.main`, `docs/spec/*`, `docs/decisions.md`, `docs/PLAN.md`, `eval/results/*`, and `docker-compose.prod.yml` were not modified.
- `answer_models.add(...)` was moved after `score_item(...)` inside `run_eval` so that an item failing during judging or scoring does not leak its answer slot into the partial report's `meta.answer_models`.
- All 1,063 non-live tests pass (the 3 skipped tests are `tests/test_answer_live.py`). Changes remain unstaged on `fix/T-028b-partial-eval-result` for the orchestrator.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-03` | pass | `apps/api/app/eval.py:612-735`: `except BaseException` around the connection and item loop; with at least one finished item it writes `<date>-<tenant>-partial.json` and `.md` through `_write_report` (`:552-567`, `_write_bytes_atomic`), then a bare `raise` re-raises the original exception; with none it re-raises and writes nothing. Write failure logs the type name only (`:726`). The complete stem is written only after the `try` (`:736-738`), so a failed run never touches it. Tests: `test_failed_run_writes_finished_items_to_the_partial_file`, `test_partial_file_never_overwrites_a_complete_result_of_the_same_date`, `test_interrupt_during_the_item_interval_keeps_the_finished_items`, `test_failure_before_any_item_finishes_writes_nothing`, `test_a_failed_partial_write_does_not_hide_the_original_error`. |
| `R-EVL-07` | pass | `_base_meta` (`:598-609`) gives the partial and complete reports the same header keys; the partial adds `items_planned` (`len(golden_items)` after `limit`, `:591`) and `error` = `type(exc).__name__` (`:715`), never the message. `render_markdown` (`:366-386`) adds ` — incomplete` to the title and the `Incomplete run` line after `Items` / `Item interval` only when `complete is False`; `True` or missing renders today's output. Tests: `test_render_markdown_marks_an_incomplete_run`, `test_complete_run_is_marked_complete_and_writes_no_partial_file`, `test_render_markdown_incomplete_line_placement_and_limit`. |

Complete-run behavior: the item loop is moved inside the `try` unchanged except that `answer_models.add` now runs after `score_item` (so a failed item does not leak its slot into a partial report); on a complete run the set is the same. `meta.items` is now `len(report_items)`, equal to `len(golden_items)` on a complete run; the only other change to the complete report is `complete: true` (spec item 5). The pre-existing eval tests pass unchanged.

Acceptance tests: `git diff 81914c6 HEAD -- apps/api/tests/` shows only the new `test_eval_partial_extra_db.py`; `test_eval_partial.py` and the older eval tests are unchanged.

What the diff should not contain: no change outside the task (`AGENTS.md` section 8 row per spec item 10, `docs/PLAN.md` row, task file); no dependency, lockfile or `eval/results/` change; no hard-coded limit; no exception message in the partial files or the warning (asserted in the tests, the CLI test included with a fake key inside the message). Tests read no environment file and open no network connection: providers go through `StubTransport` / the scripted layer, `REPO_ROOT` is patched to `tmp_path` in the CLI test, and every connection uses `db.admin` or `db.app` (the `crosscheck_test` database the `db` fixture recreates). `pg_terminate_backend` targets only the backend PID the test itself recorded.

**Commands run by the reviewer.** From `apps/api`:

```
uv run --env-file ../../.env.test pytest tests/test_eval_partial.py tests/test_eval_partial_extra_db.py -q
17 passed, 1 warning in 2.76s

uv run --env-file ../../.env.test pytest -k eval -q
88 passed, 978 deselected, 1 warning in 6.00s

uv run ruff check .
All checks passed!
uv run ruff format --check .
78 files already formatted
```

Full suite not rerun; the Handoff shows `1063 passed, 3 skipped` (the 3 skipped are the live tests). CI is the independent check.

**Findings.**
- minor — `apps/api/tests/test_eval_partial_extra_db.py:576`: the CLI test's cleanup deletes every `paid_usd_micro` row in `usage_counter`, not only what the test created. It runs only on the `crosscheck_test` database and follows the existing pattern (`tests/test_eval_runner_db.py:554`, `:646`, `:782`; `tests/test_accent_check_db.py:814`), so it cannot touch a real counter. A narrower cleanup could go with the next change to these tests.
- minor — `apps/api/app/eval.py:718-726`: if the JSON partial is written and the Markdown write then fails, a lone partial JSON stays on disk while the log says the partial write failed. The spec does not ask for both-or-neither, and the original error still propagates.

**Verdict.** approved
