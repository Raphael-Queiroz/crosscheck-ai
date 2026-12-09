# T-013 — Curation: aviation sources, manifest and golden set

- **Status:** in-progress (curation)
- **Milestone:** M1
- **Critical:** no
- **Implementer:** Claude Code (master curator) with research and writer subagents, one per document
- **Reviewer:** AGY (independent review: a session that did not see the writing)
- **Branch:** `feat/T-013-aviation-curation`
- **Rework rounds:** 0

The owner set this flow for curation (it replaces the usual roles of `AGENTS.md` section 2 for T-013 and T-014): background AGY has no web access, so research and writing are done by Claude Code subagents; Claude Code chooses the corpus and the size and writes the report; AGY reviews independently. Nobody in curation uses answers from the system.

## Spec (writer)

**Goal.** The aviation showcase has a corpus of current official FAA publications, a manifest that pins each file, a golden set that passes the T-015 check, and a curation report that justifies the size with its margin of error.

**Requirements covered.**
- `R-EVL-01` — golden set with all fields; frozen at the end of M1.
- `R-EVL-02` — every answerable item passes `app.golden_check`.
- `R-ING-03` — the manifest records title, source type, URL, revision, date, SHA-256, page count and language.

**Read first.** PRD sections 9.1 and 9.2 (owner's planning file); `docs/spec/architecture.md` section 10; `D-005`, `D-012`, `D-016`; `docs/spikes/pdf-extraction.md`.

**Owner rules (2026-12-08 and 2026-12-09).**
- Only official FAA publications, 3 to 5 documents, about 1,500 pages in total. The corpus always uses the current revision. Downloads only from faa.gov.
- PDFs stay out of Git. The manifest records link, revision, date, pages and sha256.
- The T-003 extraction script is run again on the files in use, to confirm extractable text and to map blank, duplicate and image-only pages; writing avoids those pages.
- Size: the smallest set that covers every document and theme, keeps the PRD 9.2 type proportions and fits the evaluation capacity of 100 questions per day (`D-016`); 50 per showcase is the working hypothesis, closed in the report with the margin of error.
- Independent review by AGY: answer each item from the stated page only; for unanswerable items, search the whole corpus.

**What to deliver.**
1. `seed/manifest.yaml` — one entry per document.
2. `eval/golden/aviation.jsonl` — the golden set (architecture section 10 format).
3. `eval/curation/aviation-report.md` — corpus (what was kept, replaced or left out, and why), page map of pages to avoid, size and margin of error, type and document distribution, how each step was checked, independent review outcome.

**Verification.**
- From `apps/api`: `uv run python -m app.golden_check ../../eval/golden/aviation.jsonl --pdf-dir <folder with the three PDFs named by slug>` exits 0.
- Each file's sha256 equals the manifest.
- AGY's review section has a verdict for every item.

**Out of scope.** The `seed` command (T-027), the clinic showcase (T-014), any system answer.

## Spec check (implementer, before any code)

No questions; the flow and the rules are the owner's.

## Handoff (implementer)

## Review (reviewer)
