# T-003 — PDF extraction spike on FAA candidates

- **Status:** approved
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

| Requirement | Result | Evidence |
|---|---|---|
| `R-ING-01` | pass | The spike measures extractable text per page for all three documents (`spikes/pdf_extraction.py:24`, `:143-147`). The reviewer's run reproduces the <50-character page lists exactly (FAA-H-8083-30: 12 pages, AC 43.13-1B: 3, AC 43-9D: 0). The report explains each one as a blank verso, a header-only page or an image page (`docs/spikes/pdf-extraction.md:21-25`), and says `no_text` must be judged per document, not per page (`:509`). Text is extracted page by page (`spikes/pdf_extraction.py:99`). |
| `R-ING-02` | pass | All page numbers are 1-based positions in the file (`spikes/pdf_extraction.py:58`, `:117`, `:119`; report `docs/spikes/pdf-extraction.md:9`). The report records file page and printed label for every sample (`docs/spikes/pdf-extraction.md:36-46`), so the samples can be reproduced and the D-005 counting is confirmed on real documents. |

**Commands run by the reviewer.**

`git diff main...HEAD --name-only` — `.gitignore`, `docs/PLAN.md`, `docs/spikes/pdf-extraction.md`, `docs/tasks/T-003-pdf-extraction-spike.md`, `spikes/pdf_extraction.py`. Nothing under `apps/`, no change to `docs/spec/*` or `docs/decisions.md`, no lockfile or product dependency, no secrets (grep for key/secret/token/password: no hits).

`time uv run spikes/pdf_extraction.py` from the repo root (exit 0, 47.6 s; `uv` installed 9 packages from the inline metadata; 15 `fontTools` CFF Type1 warnings on AC 43.13-1B, as reported in the Handoff):
```
Document                         | Pages | pypdf (s) | Median ch |  Max ch | <50 ch
-----------------------------------------------------------------------------------
faa-h-8083-30-amt-general.pdf    |   698 |     35.20 |    3357.0 |    9155 |     12
ac-43.13-1b-chg1.pdf             |   646 |      8.72 |    2508.5 |    7037 |      3
ac-43-9d.pdf                     |    24 |      0.66 |    2893.0 |    3453 |      0

Pages with fewer than 50 characters (1-based file positions):
  faa-h-8083-30-amt-general.pdf: [4, 6, 8, 54, 89, 102, 132, 220, 336, 366, 632, 642]
  ac-43.13-1b-chg1.pdf: [504, 580, 591]
  ac-43-9d.pdf: []
...
  ac-43-9d.pdf [two_columns]: none (document has no two columns page)
  ac-43-9d.pdf [plain_prose] p.3: pypdf=3453 chars, pdfplumber=3409 chars (77 ms) -> ...
```
Page counts, medians, maxima, low-page lists and every sample character count match the report and the Handoff exactly. Timings differ by run noise only (pypdf 35.20 s against 34.11 s on FAA-H-8083-30).

`git status --short --untracked-files=all` — empty. `git ls-files | grep -i "\.pdf$"` — no output (exit 1). No PDF is committed; `spikes/data/` is ignored (`.gitignore:46`).

Sample pairs checked in `spikes/data/samples/`:
- `ac-43.13-1b-chg1-p577-table-*`: pypdf prints Table 11-19 column by column (lines 31-50) and splits the footnote mid-word, `setti` / `for special applications.` / `ngs are ...` (lines 151-153). pdfplumber keeps the rows (`0.035 0.080 22 1.75 0.020 0.093`) and runs the multi-line headers together. Matches the report (section 3.4).
- `faa-h-8083-30-amt-general-p406-two_columns-*`: pypdf keeps the left column whole (lines 43-90), then the right. pdfplumber joins left and right on every line from line 1. Matches the report (section 3.2).
- `faa-h-8083-30-amt-general-p58-table-*` and `ac-43.13-1b-chg1-p350-two_columns-*`: both libraries produce `e˜ective` and `Air Tra°c`; pdfplumber merges the prose under the table (`...those regulations Title 14 CFR Part 3—General Requirements`, line 34) and both columns of p.350. Matches sections 3.1 and 3.5.

Check of the timeout claim. The 40-page pdfplumber figure (22.29 s) does not come from the script, and the report does not say which 40 pages it used. The reviewer timed 40 pages of FAA-H-8083-30 with both libraries (`uv run --no-project --with pypdf==7.3.1 --with pdfplumber==0.11.11`, scratch script outside the repository):
```
pages 1-40: pdfplumber 11.72s  pypdf 3.43s
pages 381-420: pdfplumber 46.54s  pypdf 4.83s
```

**Findings.**
- `minor` — The claim that pdfplumber goes over `SBX_PARSE_TIMEOUT_SECONDS` on 40 pages rests on a one-off timing that is not in the script, and the report does not say which pages it used (`docs/spikes/pdf-extraction.md:30`, `:503`). The reviewer's own run supports the conclusion: 46.5 s on pages 381-420 of the body, but only 11.7 s on pages 1-40 of front matter. So the result depends on which pages are read, and the report should give the page range. The recommendation does not depend on this point: column merging alone (checked above) is enough to keep `pypdf`.
- `minor` — The report says pypdf reads 40 pages in "~1–3 s" (`docs/spikes/pdf-extraction.md:30`, `:503`). That figure is worked out from the average per page, not measured. The reviewer measured 3.4-4.8 s, which includes opening the 68 MB file. This is still well under 20 s.
- `minor` — The report does not say what pypdf's whole-file time means for the limit. FAA-H-8083-30 takes 34-35 s with pypdf, which is over `SBX_PARSE_TIMEOUT_SECONDS = 20`. This causes no problem in the sandbox: `SBX_MAX_PAGES_PER_FILE = 40` and `SBX_MAX_FILE_MB = 10` keep that file out, and the 40-page time is under 5 s. It does mean the timeout must apply only to sandbox uploads (R-SBX-06) and not to `seed` (R-ING-06), or the showcase handbook will fail to ingest. T-020 should be told this.
- `minor` — Several numbers in the report come from exploration outside the script and cannot be reproduced from it: "over 1,300 of the 1,368 pages" are two-column (`:501`), 64 pages with garbled glyphs, 642/698 pages with leading blank lines, and the 4–10× runtime of `use_text_flow=True` (`:489-492`). These are acceptable for a spike, but they are not evidence anyone can check.

**Verdict.** approved

**Writer follow-up.** Finding 3 (parse timeout versus `seed`) is recorded for T-020 in `docs/PLAN.md` under M2. Findings 1, 2 and 4 are accepted as limits of a spike.
