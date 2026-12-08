# T-003 — PDF extraction spike on FAA candidates

- **Status:** spec-ready
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-003-pdf-extraction-spike`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Know, with numbers, whether `pypdf` extracts FAA documents well enough page by page, before the ingestion pipeline is built on it.

**Requirements covered.**
- `R-ING-01`
- `R-ING-02`

**Read first.** `docs/decisions.md` D-005 and D-006.

**What to build.** A throwaway script, `spikes/pdf_extraction.py`, run with `uv run`. It is not product code and gets no tests.

1. The writer lists three or four candidate documents in this section before handing over, each with its official `faa.gov` URL. Suggested: Aviation Maintenance Technician Handbook – General (FAA-H-8083-30), AC 43.13-1B, AC 43-9C. Only FAA publications; nothing from manufacturers.
2. For each document the script downloads the file to a directory ignored by Git and reports: page count, extraction time, median and maximum characters per page, number of pages with fewer than 50 characters.
3. For each document, pick one page with a table, one with two columns and one with plain prose. Extract each with `pypdf` and with `pdfplumber`, and save both outputs side by side.
4. Write `docs/spikes/pdf-extraction.md`: the numbers, the side-by-side samples, and a recommendation that confirms or revises D-006.

**Acceptance tests.** None; this is a spike.

**Verification.** `uv run python spikes/pdf_extraction.py` runs end to end and prints the table. No PDF is committed (`git status` shows none). The report states which pages were sampled so the result can be reproduced.

**Out of scope.** Chunking, embeddings, any change under `apps/`. Adding `pdfplumber` to the product dependencies: it is installed for the spike only.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
