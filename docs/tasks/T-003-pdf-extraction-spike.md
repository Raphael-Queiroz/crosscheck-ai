# T-003 — PDF extraction spike on FAA candidates

- **Status:** ready-for-review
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

**What changed.**
- `spikes/pdf_extraction.py` — throwaway PEP 723 script (`pypdf==7.3.1`, `pdfplumber==0.11.11`) keeping the three official FAA candidate documents and sampled page numbers as constants, downloading to `spikes/data/` only when missing, printing the `pypdf` full-document table (1-based file positions per D-005), and saving full `pypdf` and `pdfplumber` sample outputs to `spikes/data/samples/`.
- `docs/spikes/pdf-extraction.md` — spike report with full-document numbers, reproducible sampled page table, side-by-side excerpts (at most 25 lines per side), per-library defect analysis, and recommendation confirming D-006 (keep `pypdf`; no change to `docs/decisions.md` proposed).

**Verification output.**
- `uv run spikes/pdf_extraction.py`: Not run: denied in headless mode (per Spec Headless mode; reviewer runs it).
- `spikes/.venv/Scripts/python.exe spikes/pdf_extraction.py` (exit 0, 50 s; preceded by 15 `pypdf` `fontTools` CFF Type1 warnings on `ac-43.13-1b-chg1.pdf`):
  ```
  Document                         | Pages | pypdf (s) | Median ch |  Max ch | <50 ch
  -----------------------------------------------------------------------------------
  faa-h-8083-30-amt-general.pdf    |   698 |     34.11 |    3357.0 |    9155 |     12
  ac-43.13-1b-chg1.pdf             |   646 |      8.56 |    2508.5 |    7037 |      3
  ac-43-9d.pdf                     |    24 |      0.68 |    2893.0 |    3453 |      0

  Pages with fewer than 50 characters (1-based file positions):
    faa-h-8083-30-amt-general.pdf: [4, 6, 8, 54, 89, 102, 132, 220, 336, 366, 632, 642]
    ac-43.13-1b-chg1.pdf: [504, 580, 591]
    ac-43-9d.pdf: []

  Sampled pages saved to spikes/data/samples/:
    faa-h-8083-30-amt-general.pdf [table] p.58: pypdf=4322 chars, pdfplumber=4211 chars (665 ms) -> faa-h-8083-30-amt-general-p58-table-pypdf.txt, faa-h-8083-30-amt-general-p58-table-pdfplumber.txt
    faa-h-8083-30-amt-general.pdf [two_columns] p.406: pypdf=5454 chars, pdfplumber=5359 chars (434 ms) -> faa-h-8083-30-amt-general-p406-two_columns-pypdf.txt, faa-h-8083-30-amt-general-p406-two_columns-pdfplumber.txt
    faa-h-8083-30-amt-general.pdf [plain_prose] p.5: pypdf=2465 chars, pdfplumber=2441 chars (80 ms) -> faa-h-8083-30-amt-general-p5-plain_prose-pypdf.txt, faa-h-8083-30-amt-general-p5-plain_prose-pdfplumber.txt
    ac-43.13-1b-chg1.pdf [table] p.577: pypdf=2145 chars, pdfplumber=1950 chars (408 ms) -> ac-43.13-1b-chg1-p577-table-pypdf.txt, ac-43.13-1b-chg1-p577-table-pdfplumber.txt
    ac-43.13-1b-chg1.pdf [two_columns] p.350: pypdf=3432 chars, pdfplumber=3354 chars (110 ms) -> ac-43.13-1b-chg1-p350-two_columns-pypdf.txt, ac-43.13-1b-chg1-p350-two_columns-pdfplumber.txt
    ac-43.13-1b-chg1.pdf [plain_prose] p.1: pypdf=2593 chars, pdfplumber=2549 chars (124 ms) -> ac-43.13-1b-chg1-p1-plain_prose-pypdf.txt, ac-43.13-1b-chg1-p1-plain_prose-pdfplumber.txt
    ac-43-9d.pdf [table] p.20: pypdf=2697 chars, pdfplumber=2654 chars (80 ms) -> ac-43-9d-p20-table-pypdf.txt, ac-43-9d-p20-table-pdfplumber.txt
    ac-43-9d.pdf [two_columns]: none (document has no two columns page)
    ac-43-9d.pdf [plain_prose] p.3: pypdf=3453 chars, pdfplumber=3409 chars (73 ms) -> ac-43-9d-p3-plain_prose-pypdf.txt, ac-43-9d-p3-plain_prose-pdfplumber.txt
  ```
- `git status -uall` (exit 0; no PDFs or `spikes/data/` files shown):
  ```
  On branch chore/T-003-pdf-extraction-spike
  Changes not staged for commit:
    (use "git add <file>..." to include in what will be committed)
  	modified:   docs/tasks/T-003-pdf-extraction-spike.md

  Untracked files:
    (use "git add <file>..." to include in what will be committed)
  	docs/spikes/pdf-extraction.md
  	spikes/pdf_extraction.py
  ```

**Deviations from the spec.** None.

**Notes.**
- Recommendation confirms D-006 (`pypdf`): `pdfplumber`'s default `extract_text()` merges columns on every two-column page (dominant layout across FAA-H-8083-30 and AC 43.13-1B), `use_text_flow=True` reproduces `pypdf`'s column-ordered table defects at 4–10× runtime, and `pdfplumber` exceeds `SBX_PARSE_TIMEOUT_SECONDS = 20` on 40 pages of FAA-H-8083-30.
- Character counts in `spikes/pdf_extraction.py` use `len(text.strip())` so leading whitespace-only lines emitted by `pypdf` do not distort medians or mask blank pages.
- `ac-43-9d.pdf` has no two-column page across all 24 pages (`SAMPLE_PAGES["ac-43-9d.pdf"]["two_columns"] = None`).
- Unstaged changes are left in the working tree for the orchestrator to commit (`git commit` is outside the headless allowlist).

## Review (reviewer)
