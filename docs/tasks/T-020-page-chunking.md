# T-020 — PDF text extraction and page-bound chunking

- **Status:** ready-for-review
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-020-page-chunking`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A function turns a PDF file into page-bound chunks ready for embedding, and refuses a PDF that has no extractable text. The ingestion worker (T-022), `seed` (T-027) and trial uploads (T-033) will call it.

**Requirements covered.**
- `R-ING-01` — the whole requirement (`no_text` rejection, page-by-page extraction).
- `R-ING-02` — the whole requirement.

**Read first.**
- `docs/spec/architecture.md` section 3 (`chunk` row), section 8 (ingestion pipeline) and section 9 (`CHUNK_CHARS`, `CHUNK_OVERLAP`).
- `docs/decisions.md` `D-005` (page = position in the file, from 1) and `D-006` (`pypdf`).
- `docs/spikes/pdf-extraction.md` section 1: how `pypdf` text looks on the FAA files.
- Existing code to reuse, not rewrite: `apps/api/app/pdf.py` (`extract_pages`, from T-015) and `apps/api/app/text.py` (`normalize`). The golden set was checked with `extract_pages`; chunks must come from the same text.
- `apps/api/app/config.py` and `apps/api/tests/test_env_example.py`.
- The acceptance tests below and `apps/api/tests/pdf_fixtures.py` (`write_pdf`, and `write_image_pdf` added for this task).

**What to build.**

1. **`apps/api/app/chunking.py`** (new):
   - `Chunk`: a frozen dataclass with `page: int`, `ordinal: int`, `text: str`. `Chunk(page=1, ordinal=0, text="…")` must compare equal by value.
   - `NoTextError(Exception)` with the attribute `reason = "no_text"`.
   - `chunk_pages(pages: list[str], chunk_chars: int, chunk_overlap: int) -> list[Chunk]`. `pages[0]` is page 1.
     - Raises `ValueError` unless `chunk_chars > 0` and `0 <= chunk_overlap < chunk_chars`.
     - Each page is split on its own; a chunk never holds text from two pages. A page that is empty or only whitespace gives no chunk, but the page numbers of later pages do not shift.
     - Every chunk's `text` is a contiguous slice of its page's extracted text, with leading and trailing whitespace stripped, so it can be found on that page. It is never empty and never longer than `chunk_chars`.
     - Prefer to end a chunk at whitespace so no word is cut. Only when a window of `chunk_chars` holds no whitespace, cut at `chunk_chars`.
     - The next chunk of the same page starts about `chunk_overlap` characters before the previous one ended, moved forward to the start of a word. Each chunk must start after the previous one started, so the loop always ends.
     - Together, the chunks of a page cover every word of the page.
     - `ordinal` is the position of the chunk in the whole document, from 0, consecutive, in page order.
   - `chunk_document(path: Path, chunk_chars: int, chunk_overlap: int) -> list[Chunk]`: calls `extract_pages(path)`; raises `NoTextError` if no page has any non-whitespace text; otherwise returns `chunk_pages(...)`.
2. **`apps/api/app/config.py`**: add `chunk_chars: int = 1000` and `chunk_overlap: int = 150` to `Settings` (the defaults are the values of architecture section 9). A validator refuses `chunk_chars <= 0`, `chunk_overlap < 0` and `chunk_overlap >= chunk_chars`.
3. **`.env.example`**: add `CHUNK_CHARS` and `CHUNK_OVERLAP` with a one-line comment each, no values, in the style of the existing keys (`test_env_example.py` requires every setting to be listed).

No new dependency. No database code: storing chunks is T-022.

**Acceptance tests.** Committed on the branch before implementation. All of them are in `apps/api/tests/test_chunking.py`; none needs Postgres.
- `test_scanned_pdf_is_rejected_with_reason_no_text` — an image-only PDF raises `NoTextError` with `reason == "no_text"` (`R-ING-01`).
- `test_pdf_whose_pages_are_only_whitespace_is_rejected` — empty or blank pages count as no text (`R-ING-01`).
- `test_pdf_with_text_on_some_pages_is_accepted` — one page with text is enough; its chunk keeps page 2 (`R-ING-01`, `R-ING-02`).
- `test_every_chunk_has_one_page_and_its_text_is_on_that_page` — the `R-ING-02` acceptance test.
- `test_page_number_is_the_position_in_the_file_including_empty_pages` — an empty page in the middle does not shift numbering (`D-005`).
- `test_chunk_never_mixes_text_of_two_pages` — no chunk crosses a page (`R-ING-02`).
- `test_ordinals_are_consecutive_from_zero_in_reading_order`
- `test_chunks_respect_the_size_limit`, `test_consecutive_chunks_of_a_page_overlap`, `test_no_word_of_a_page_is_lost_or_cut`, `test_short_page_gives_one_stripped_chunk`, `test_text_without_spaces_is_cut_at_the_limit_and_terminates`, `test_invalid_size_or_overlap_is_refused` — size, overlap and termination (architecture section 8).
- `test_chunk_settings_default_to_architecture_values`, `test_invalid_chunk_settings_are_refused` — configuration (architecture section 9).

Answer to spec check 1: the writer moved the `app.chunking` import into the first-party block of `test_chunking.py`; `ruff check` passes with the module present.

The writer ran them before handing over: collection fails with `ModuleNotFoundError: No module named 'app.chunking'`, the expected reason.

**Verification.** From `apps/api`:
- `uv run pytest tests/test_chunking.py tests/test_env_example.py tests/test_golden_check.py tests/test_golden_check_unit.py` — all pass.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- The reviewer also runs the full `uv run --env-file ../../.env pytest` with Postgres up.

**Out of scope.**
- Trial limits: the per-page character cap, page caps and the parse timeout (`R-SBX-03`, `R-SBX-06`) belong to T-033.
- Storing chunks, `tsv`, embeddings and document states (T-022).
- Dropping pages that hold only a page number or a header; any text cleanup beyond stripping chunk ends.
- Changing `extract_pages` or `normalize`, or the golden sets.

## Spec check (implementer, before any code)

1. **Import order in `apps/api/tests/test_chunking.py:3-9` (`ruff` `I001` once `app/chunking.py` exists).** Line 4 puts `from app.chunking import Chunk, NoTextError, chunk_document, chunk_pages` inside the third-party import block (between `import pytest` and `from pydantic import ValidationError`) instead of the first-party `app.*` block on lines 7–9. `ruff check` passes right now only because `apps/api/app/chunking.py` does not exist yet; as soon as `app/chunking.py` is created, Ruff will treat `app.chunking` as first-party and `uv run ruff check .` will fail with `I001` on `tests/test_chunking.py`. Since `AGENTS.md` section 4 forbids editing acceptance tests, please move line 4 above `from app.config import Settings` before implementation (matching `tests/test_golden_check.py:5-7`), or confirm whether the implementer may fix that import line.

No other questions.

Answered in the Spec section by the writer (Acceptance tests, answer to spec check 1). Spec check closed.

## Handoff (implementer)

**What changed.**
- `apps/api/app/chunking.py` — new module defining frozen dataclass `Chunk(page, ordinal, text)`, `NoTextError` (`reason = "no_text"`), `chunk_pages(pages, chunk_chars, chunk_overlap)` (per-page word-boundary chunking with overlap, hard-cut fallback when a window holds no whitespace, stripped contiguous slices, 1-based page numbers preserved across empty pages, 0-based document ordinals), and `chunk_document(path, chunk_chars, chunk_overlap)` reusing `app.pdf.extract_pages`.
- `apps/api/app/config.py` — added `chunk_chars: int = 1000` and `chunk_overlap: int = 150` to `Settings`, with field/model validators rejecting `chunk_chars <= 0`, `chunk_overlap < 0`, and `chunk_overlap >= chunk_chars`.
- `.env.example` — added `CHUNK_CHARS=` and `CHUNK_OVERLAP=` with one-line comments documenting their architecture section 9 defaults and no values.
- `apps/api/tests/test_chunking_unit.py` — 50 unit tests covering branches beyond the acceptance tests: frozen/hashable `Chunk`, empty/whitespace page lists, zero-page PDFs, parameter validation before reading the PDF (including rejecting `bool`), `chunk_overlap=0`, `chunk_chars=1`, words ending exactly at `chunk_chars`, overlong words before/after prose and large whitespace gaps without redundant suffix chunks, `pypdf`-style leading blank lines, `chunk_overlap = chunk_chars - 1`, Unicode/NBSP preservation, a monotonic full-coverage invariant check across tricky inputs, and extra `Settings` validation/env-override cases.

**Verification output.**
- `uv run --directory apps/api pytest tests/test_chunking.py tests/test_env_example.py tests/test_golden_check.py tests/test_golden_check_unit.py` (exit 0):
  ```
  tests\test_chunking.py .....................                             [ 23%]
  tests\test_env_example.py .                                              [ 24%]
  tests\test_golden_check.py .....................................         [ 65%]
  tests\test_golden_check_unit.py ...............................          [100%]

  ============================= 90 passed in 0.98s ==============================
  ```
- `uv run --directory apps/api pytest tests/test_chunking_unit.py` (exit 0):
  ```
  tests\test_chunking_unit.py ............................................ [ 88%]
  ......                                                                   [100%]

  ============================= 50 passed in 0.38s ==============================
  ```
- `uv run --directory apps/api ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `uv run --directory apps/api ruff format --check .` (exit 0):
  ```
  25 files already formatted
  ```

**Deviations from the spec.**
None.

**Notes.**
- `_validate_chunk_params` also rejects `bool` values (`True`/`False`) with `ValueError` so booleans cannot slip past `int` range checks.
- When advancing to the next chunk after a whitespace break, `min_progress = min(after_chunk, next_word_end - chunk_chars)` prevents emitting redundant suffix chunks before an overlong word or a whitespace run wider than `chunk_chars`, while preserving full overlap on normal prose.
- Full database test suite (`uv run --env-file ../../.env pytest`) was not run here (Postgres and `.env` are not available in this session); left for the reviewer as noted under Verification.
- No acceptance tests, `app/pdf.py`, `app/text.py`, `docs/spec/*`, or `docs/decisions.md` were modified; changes are unstaged on `feat/T-020-page-chunking` for the orchestrator to commit.

## Review (reviewer)
