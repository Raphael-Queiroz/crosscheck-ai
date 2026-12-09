# T-015 — Golden-set verification script

- **Status:** in-progress (implementation)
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

## Review (reviewer)
