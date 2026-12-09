# T-015 — Golden-set verification script

- **Status:** approved
- **Milestone:** M1
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-015-golden-check`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A command checks a golden-set file against the PDFs it cites: every item has the fields the evaluation needs, and every supporting quote is on the stated page of the stated document. The curation of T-013 and T-014 runs it on every item before handing a golden set over.

**Requirements covered.**
- `R-EVL-02` — the whole requirement.
- `R-EVL-01` — the file validation only (fields and types of each item). The golden sets themselves come in T-013 and T-014.

**Read first.**
- `docs/spec/architecture.md` section 10 (golden-set line format) and section 2 (layout).
- `docs/decisions.md` `D-005` (page = position in the file, from 1), `D-006` (`pypdf`), `D-012`.
- `R-ANS-02` in `docs/spec/requirements.md`: the same normalization (whitespace and case) will verify citations later. This task writes the shared helper.
- `docs/spikes/pdf-extraction.md` sections 1 and 3: how `pypdf` text looks on the FAA files.
- `apps/api/tests/test_golden_check.py` and `apps/api/tests/pdf_fixtures.py` (test helper that writes small text PDFs).

**What to build.**

1. **Dependency.** Add `pypdf` to `apps/api` (`uv add "pypdf>=7.3.1"`, the version measured in T-003; BSD-3-Clause). No other new dependency.
2. **`apps/api/app/text.py`** — `normalize(text: str) -> str`: replace every run of whitespace with one space, strip the ends, `casefold()`. Nothing else (no Unicode normalization, no hyphen repair): it must stay what `R-ANS-02` says.
3. **`apps/api/app/pdf.py`** — `extract_pages(path: Path) -> list[str]`: `pypdf.PdfReader(path)`, one string per page in file order (index 0 is page 1), `page.extract_text()`, `""` where it returns nothing. Ingestion (M2) will reuse it, so the golden set and the chunks see the same text.
4. **`apps/api/app/golden_check.py`** — `main(argv: list[str] | None = None) -> int` and `if __name__ == "__main__": raise SystemExit(main())`.
   - Usage: `uv run python -m app.golden_check <golden.jsonl> --pdf-dir <dir>`. The PDF of document `<slug>` is `<dir>/<slug>.pdf`.
   - Returns `2`, with a message, when the golden file or the PDF directory does not exist.
   - Reads the file as UTF-8, one JSON object per line; blank lines are skipped. Line numbers count from 1 and include blank lines.
   - Checks on each item (a problem names the item by `id`, or by `line N` when the line is not a JSON object or has no string `id`):
     - `id`: non-empty string, unique in the file.
     - `question`, `reference_answer`: non-empty after stripping.
     - `language`: `en` or `pt`.
     - `type`: `direct`, `hard`, `unanswerable` or `cross_language`.
     - `answerable`: a JSON boolean, and `false` exactly when `type` is `unanswerable`.
     - `sources`: a list; empty when `answerable` is `false`, non-empty when `true`. Each source has `document_slug` (non-empty string), `page` (integer ≥ 1, not a boolean) and `supporting_quote` (non-empty after stripping).
     - For each source of an answerable item: the PDF exists, `page` is not past the last page, and `normalize(supporting_quote)` is a substring of `normalize(<text of that page>)`.
   - Extracts each PDF once per run.
   - Prints one line per problem, then a summary line (items, sources checked, problems). Returns `1` if there is any problem, else `0`. Every problem is reported, not only the first.
   - Prints no page text beyond what a problem needs to be understood.
5. **`AGENTS.md` section 8** — add the row: `apps/api` | `uv run python -m app.golden_check ../../eval/golden/<tenant>.jsonl --pdf-dir <dir>` | Check a golden set (`R-EVL-02`).

**Acceptance tests.** Committed by the writer: `apps/api/tests/test_golden_check.py` (with `apps/api/tests/pdf_fixtures.py`).
- `test_normalize_collapses_whitespace_and_case`, `test_extract_pages_returns_one_text_per_page_in_file_order` — the shared helpers.
- `test_a_golden_set_whose_quotes_all_match_passes` — exit 0; unanswerable items are not looked up in PDFs.
- `test_a_quote_on_another_page_fails`, `test_an_altered_quote_fails`, `test_a_page_past_the_end_of_the_document_fails`, `test_a_document_without_a_pdf_fails`, `test_every_source_of_an_item_is_checked` — exit 1 and the item's id in the output (`R-EVL-02`).
- `test_whitespace_line_breaks_and_case_do_not_matter`, `test_a_portuguese_quote_matches` — normalization and non-ASCII text.
- `test_every_failing_item_is_reported_not_only_the_first` — all problems listed; a passing item is not named.
- `test_a_malformed_item_fails_with_its_id[…]` (19 cases), `test_an_item_without_an_id_is_reported_by_line`, `test_a_line_that_is_not_a_json_object_is_reported_by_line[…]`, `test_duplicate_ids_fail`, `test_blank_lines_are_ignored` — the file validation of `R-EVL-01`.
- `test_a_missing_golden_file_is_a_usage_error`, `test_a_missing_pdf_directory_is_a_usage_error` — exit 2.

They fail now with `ModuleNotFoundError: No module named 'app.golden_check'`. Until the module exists, `ruff check` reports `I001` on the test file because it cannot place the unknown import; that clears with the module.

**Verification.** From `apps/api`:
- `uv sync --locked` after `uv add` (the lock file changes with the dependency).
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- `uv run pytest tests/test_golden_check.py tests/test_env_example.py` — all pass. These need no database. The reviewer runs the full suite with Postgres.

**Out of scope.**
- Downloading or hashing the FAA PDFs, the manifest and the seed (`R-ING-06`); building the clinic PDFs.
- Writing any golden set (T-013, T-014). Checking that unanswerable items really have no answer: the curation reviewer does that.
- Ingestion and citation verification themselves; only the two helpers they will reuse.
- A minimum quote length or any other threshold.

## Spec check (implementer, before any code)

No questions.

## Handoff (implementer)

**What changed.**
- `apps/api/pyproject.toml` — added `"pypdf>=7.3.1"` to project dependencies (no other dependency). Note: `apps/api/uv.lock` could not be rewritten from inside the headless Windows sandbox (`os error 5` when `uv` creates its atomic `.tmp*` file in `apps/api/`); see Notes.
- `apps/api/app/text.py` — `normalize(text: str) -> str` collapsing whitespace runs to a single space, stripping ends, and applying `casefold()` only (`R-ANS-02`).
- `apps/api/app/pdf.py` — `extract_pages(path: Path) -> list[str]` using `pypdf.PdfReader(path)` as a context manager to extract one string per page in file order (`""` when extraction returns nothing).
- `apps/api/app/golden_check.py` — CLI module (`main(argv)` + `check_golden_file`) validating every `R-EVL-01` field/type/consistency rule and verifying every answerable source quote against its PDF (`R-EVL-02`), caching each PDF extraction once per run, rejecting path-traversal `document_slug` values, printing one line per problem (with zero page text) plus a summary line, and returning `0`, `1`, or `2`.
- `apps/api/tests/test_golden_check_unit.py` — 31 unit tests covering branches not exercised by the acceptance tests: empty/casefold/no-Unicode-normalization/no-hyphen-repair behavior in `normalize`, `None`/empty `extract_text()` in `extract_pages`, single extraction per PDF per run, line numbering across blank lines, `cross_language` and `unanswerable` consistency, invalid/non-hashable JSON field types, path-traversal slug rejection, corrupt PDF handling and caching, no page-text leakage on mismatch, empty golden files, and stderr messages for all exit-2 usage errors.
- `AGENTS.md` — added the `uv run python -m app.golden_check ../../eval/golden/<tenant>.jsonl --pdf-dir <dir>` row to section 8.

**Verification output.**
- `uv add --directory apps/api "pypdf>=7.3.1"` (exit 1 in headless Windows sandbox):
  ```
  Resolved 37 packages in 382ms
  error: Acesso negado. (os error 5) at path "\\\\?\\E:\\Portfolio\\projetos\\01-crosscheck-ai\\apps\\api\\.tmpoRwXar"
  ```
- `uv lock --dry-run --directory apps/api` (exit 0 — confirms single package resolution):
  ```
  Resolved 37 packages in 184ms
  Add pypdf v7.3.1
  ```
- `uv lock --directory apps/api` (exit 1 in headless Windows sandbox):
  ```
  Resolved 37 packages in 33ms
  error: Acesso negado. (os error 5) at path "\\\\?\\E:\\Portfolio\\projetos\\01-crosscheck-ai\\apps\\api\\.tmpXsf2ql"
  ```
- `uv sync --locked --directory apps/api` (exit 1 until `uv lock` runs outside the sandbox):
  ```
  Resolved 37 packages in 24ms
  error: The lockfile at `uv.lock` needs to be updated, but `--locked` was provided.

  hint: To update the lockfile, run `uv lock`.
  ```
- `uv run --no-sync --directory apps/api ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `uv run --no-sync --directory apps/api ruff format --check .` (exit 0):
  ```
  22 files already formatted
  ```
- `uv run --no-sync --with "pypdf>=7.3.1" --directory apps/api pytest tests/test_golden_check.py tests/test_golden_check_unit.py tests/test_env_example.py` (exit 0):
  ```
  tests\test_golden_check.py .....................................         [ 53%]
  tests\test_golden_check_unit.py ...............................          [ 98%]
  tests\test_env_example.py .                                              [100%]

  ============================= 69 passed in 1.00s ==============================
  ```
- `uv run --no-sync --with "pypdf>=7.3.1" --directory apps/api python -m app.golden_check --help` (exit 0):
  ```
  usage: python -m app.golden_check [-h] --pdf-dir PDF_DIR golden_file

  Check a golden-set JSONL file against the PDFs it cites (R-EVL-02).
  ```

**Deviations from the spec.**
- `apps/api/uv.lock` was not updated in this session because `uv add` and `uv lock` fail in the Windows headless sandbox with `os error 5` when creating `.tmp*` files directly in `apps/api/`. `"pypdf>=7.3.1"` is already added to `apps/api/pyproject.toml`; the orchestrator/reviewer must run `uv lock` and `uv sync --locked` in `apps/api` before committing and reviewing.

**Notes.**
- All 37 acceptance tests in `tests/test_golden_check.py`, 31 new unit tests in `tests/test_golden_check_unit.py`, and `tests/test_env_example.py` ran and passed against real `pypdf==7.3.1` via `--no-sync --with "pypdf>=7.3.1"`. No existing acceptance test or fixture was modified.
- `app/golden_check.py` rejects `document_slug` values containing `/`, `\`, `:`, `\x00`, or `.` / `..` so PDF lookup stays strictly inside `--pdf-dir`.
- Unstaged changes are left on `feat/T-015-golden-check` for the orchestrator to run `uv lock`, `uv sync --locked`, commit, and review.

## Review (reviewer)

Reviewed from `git diff main...HEAD` (commits `724c23a`, `cb8abf8`, `f2f0852`). `git diff 724c23a HEAD -- apps/api/tests/test_golden_check.py apps/api/tests/pdf_fixtures.py` is empty: the acceptance tests and fixture are unchanged.

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-02` | pass | Each answerable source with a valid slug, page and quote is looked up: PDF at `<dir>/<slug>.pdf` (`apps/api/app/golden_check.py:60`), page past the end (`:170`), `normalize(quote)` substring of the normalized page text (`:175`). Each PDF is extracted once per run through `pdf_cache` (`:56-69`; unit test `test_each_pdf_is_extracted_once_per_run`). Every problem is collected and printed, then a summary line, exit `1` when there is any problem (`:209-214`). CLI probe: a quote on the wrong page gives `q2: source #1: quote not found on manual page 1` and exit 1; the good file gives `Summary: 2 items, 1 sources checked, 0 problems` and exit 0; a missing golden file or PDF directory gives a stderr message and exit 2. No page text in the output (probe page marker `SECRETMARK` absent; unit test `test_output_prints_no_page_text_on_mismatch`). `normalize` is whitespace collapse, strip, `casefold()` only (`apps/api/app/text.py:3`); a decomposed `c` + U+0327 does not match the composed `ç` on the page (probe `q8`), so there is no Unicode normalization. `extract_pages` is one string per page in file order, `""` when empty (`apps/api/app/pdf.py:8-9`). |
| `R-EVL-01` (file validation only) | pass | UTF-8, blank lines skipped, line numbers counted from 1 including blank lines (`golden_check.py:53-80`; unit test `test_blank_lines_are_counted_in_line_numbers`). Not JSON / not an object reported by `line N` (`:81-89`). `id` non-empty string and unique, otherwise labelled `line N` (`:91-100`). `question`, `reference_answer` (`:102-104`), `language` (`:106-108`), `type` (`:110-115`), `answerable` boolean and `false` exactly for `unanswerable` (`:117-127`), `sources` list, empty/non-empty by `answerable` (`:129-137`), each source's `document_slug`, `page` integer ≥ 1 and not bool (`:152`), `supporting_quote` (`:157`). Probe: `page` `2.0` rejected, `page` `10**30` reported past the last page, `NaN` values and `null` / string lines reported, not crashed. All 37 acceptance tests pass. |

**Commands run by the reviewer.** From `apps/api`, on `feat/T-015-golden-check`.

- `uv sync --locked`
  ```
  Resolved 37 packages in 0.77ms
  Checked 34 packages in 3ms
  ```
- `uv run ruff check .`
  ```
  All checks passed!
  ```
- `uv run ruff format --check .`
  ```
  22 files already formatted
  ```
- Full suite against a throwaway `pgvector/pgvector:0.8.7-pg18` container on `127.0.0.1:55432` (test credentials only), `uv run pytest`
  ```
  tests\test_env_example.py .                                              [  0%]
  tests\test_golden_check.py .....................................         [ 18%]
  tests\test_golden_check_unit.py ...............................          [ 32%]
  tests\test_health.py ..                                                  [ 33%]
  tests\test_isolation.py ................................................ [ 56%]
  ..                                                                       [ 57%]
  tests\test_migrate.py ......................                             [ 68%]
  tests\test_schema.py .............                                       [ 74%]
  tests\test_visitors.py ................................................. [ 97%]
  .....                                                                    [100%]
  ======================= 210 passed, 1 warning in 7.26s ========================
  ```
  (The warning is an existing `opentelemetry._logs` deprecation inside FastAPI.)
- `uv run python -m app.golden_check <probe>/good.jsonl --pdf-dir <probe>/pdfs` (PDF built with `tests/pdf_fixtures.py`)
  ```
  Summary: 2 items, 1 sources checked, 0 problems
  exit=0
  ```
- Same command on `<probe>/bad.jsonl` (13 lines: wrong page, garbage and truncated PDFs, float and huge pages, decomposed Unicode, `NaN`, `null`, a string line)
  ```
  q2: source #1: quote not found on manual page 1
  q3: source #1: could not read garbage.pdf (PdfStreamError: Stream has ended unexpectedly)
  q4: source #1: could not read truncated.pdf (PdfStreamError: Stream has ended unexpectedly)
  q6: source #1 'page' must be an integer >= 1
  q7: source #1: manual page 1000000000000000000000000000000 is past the last page (3)
  q8: source #1: quote not found on manual page 3
  line 9: expected a JSON object
  q9: 'question' must be a non-empty string
  ...
  line 11: expected a JSON object
  line 12: expected a JSON object
  Summary: 13 items, 8 sources checked, 15 problems
  exit=1
  ```
- Missing golden file, then missing PDF directory
  ```
  Golden file does not exist: ...\case\nope.jsonl
  exit=2
  PDF directory does not exist: ...\case\nodir
  exit=2
  ```
- Robustness probes: a line with a 5000-digit integer, a line with 100000 nested arrays, and 300 PDFs with 5 random bytes changed each.
  ```
  ValueError: Exceeds the limit (4300 digits) for integer string conversion ...   exit=1, traceback, no summary
  RecursionError: maximum recursion depth exceeded while decoding a JSON array ... exit=1, traceback, no summary
  {'ok': 162, 'caught:PdfReadError': 116, 'caught:PdfStreamError': 21, 'UNCAUGHT:TypeError': 1}
  ```

**Findings.**
- `minor` — An input that makes the parser raise something other than the caught exception types ends the run with a traceback: `json.loads` raising `ValueError` (integer over 4300 digits) or `RecursionError` (deep nesting) is not caught (`golden_check.py:81-85` catches only `JSONDecodeError`), and one of 300 fuzzed PDFs raised `TypeError` from `pypdf`, which `:66` does not catch. The exit code is still non-zero, so no mismatch passes silently, but the remaining problems and the summary are not printed. The inputs are pathological for a curated golden set and a hash-pinned PDF; catching `ValueError`/`RecursionError` per line and `Exception` per PDF would turn them into reported problems.
- `minor` — Two checks are stricter than the spec, and the Handoff names only the second: an `id` of only whitespace is rejected (spec: "non-empty string", `golden_check.py:92`), and `document_slug` containing `/`, `\`, `:`, NUL, or equal to `.`/`..` is rejected (`:19-28`). Both are reasonable (the slug rule keeps lookups inside `--pdf-dir`); the writer may want to record them in the spec.
- `minor` — `pypdf` logs warnings such as `invalid pdf header` and `EOF marker not found` to stderr for a corrupt PDF, before the problem lines. They contain no page text; noise only.

No unrelated changes (the `docs/PLAN.md` and T-012 status lines come from the writer's commit `724c23a`), no secrets, no hard-coded limits, no dependency other than `pypdf` 7.3.1 (BSD-3-Clause, no transitive packages added to `uv.lock`). The lock file deviation in the Handoff was resolved by the orchestrator in `f2f0852`; `uv sync --locked` passes. The 31 added unit tests cover the new branches (path-traversal slugs, corrupt PDF, single extraction, line numbering, usage errors).

**Verdict.** approved
