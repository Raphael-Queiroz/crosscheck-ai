# T-003 — PDF extraction spike on FAA candidates

- **Status:** in-progress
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

**What to build.** A throwaway script, `spikes/pdf_extraction.py`, run with `uv run spikes/pdf_extraction.py`. It declares its dependencies inline (PEP 723 script metadata): `pypdf==7.3.1` and `pdfplumber==0.11.11`. It is not product code and gets no tests.

1. Candidate documents (official FAA publications only; nothing from manufacturers). The script keeps this list as a constant:
   - `faa-h-8083-30-amt-general.pdf` — Aviation Maintenance Technician Handbook – General (FAA-H-8083-30): `https://www.faa.gov/sites/faa.gov/files/regulations_policies/handbooks_manuals/aviation/amt_general_handbook.pdf`
   - `ac-43.13-1b-chg1.pdf` — AC 43.13-1B with Change 1, Acceptable Methods, Techniques, and Practices: `https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_43.13-1B_w-chg1.pdf`
   - `ac-43-9d.pdf` — AC 43-9D, Maintenance Records (replaces AC 43-9C, which is cancelled): `https://www.faa.gov/documentLibrary/media/Advisory_Circular/AC_43-9D.pdf`
2. For each document the script downloads the file to `spikes/data/` (ignored by Git) **only if it is not already there**, and reports in a printed table: page count, `pypdf` extraction time for the whole file, median and maximum characters per page, number of pages with fewer than 50 characters. Page numbers are positions in the file starting at 1 (D-005).
3. For each document, pick one page with a table, one with two columns and one with plain prose (if a document has no two-column page, say so). Extract each with `pypdf` and with `pdfplumber`, and save both full outputs to `spikes/data/samples/`. The chosen page numbers are constants in the script.
4. Write `docs/spikes/pdf-extraction.md`: the numbers, side-by-side excerpts of the samples (at most about 25 lines per side), what each library got wrong (merged columns, broken table rows, lost characters), and a recommendation that confirms or revises D-006. The report proposes the D-006 change if any; it does not edit `docs/decisions.md`.

**Acceptance tests.** None; this is a spike.

**Verification.** `uv run spikes/pdf_extraction.py` runs end to end and prints the table. No PDF is committed (`git status` shows none). The report states which pages were sampled so the result can be reproduced.

**Headless mode.** AGY runs with `agy -p`, without network and without the `uv` cache. The writer has already downloaded the three PDFs to `spikes/data/` and created `spikes/.venv` with the two pinned libraries (both ignored by Git). Run the script with `spikes/.venv/Scripts/python.exe spikes/pdf_extraction.py`; that is the only command besides `git status`, `git diff` and `git log` that the session allows. The reviewer runs `uv run spikes/pdf_extraction.py`. If a command is denied, write `Not run: denied in headless mode` in the Handoff.

**Out of scope.** Chunking, embeddings, any change under `apps/`. Adding `pdfplumber` to the product dependencies: it is installed for the spike only.

## Spec check (implementer, before any code)

No questions.

## Handoff (implementer)

## Review (reviewer)
