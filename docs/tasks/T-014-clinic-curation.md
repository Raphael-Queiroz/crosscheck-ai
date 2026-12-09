# T-014 — Curation: clinic documents and golden set

- **Status:** ready-for-review (independent review of every item, see Notes for the independent reviewer)
- **Milestone:** M1
- **Critical:** no
- **Implementer:** Claude Code (master curator) with writer subagents, one per document
- **Reviewer:** AGY (independent review: a session that did not see the writing)
- **Branch:** `feat/T-014-clinic-curation`
- **Rework rounds:** 0

Same owner flow as T-013: Claude Code subagents write, Claude Code curates and writes the report, AGY reviews independently. Nobody uses answers from the system.

## Spec (writer)

**Goal.** The clinic showcase has fictional documents of Clínica Serra Clara in Portuguese, a golden set that passes the T-015 check, and a curation report with the size and its margin of error.

**Requirements covered.**
- `R-EVL-01` — golden set with all fields; frozen at the end of M1.
- `R-EVL-02` — every answerable item passes `app.golden_check`.

**Read first.** PRD sections 9.1 and 9.2; `docs/spec/architecture.md` section 10; `docs/spec/ui-brief.md` sections 1 and 2 (the clinic examples); `D-005`, `D-016`, `D-020`.

**Owner rules.** Fictional clinic, documents in Portuguese, Markdown sources converted to PDF by `seed` later. Size as in T-013: smallest set covering every document and theme, PRD 9.2 proportions, within 100 evaluated questions per day; 50 per showcase is the working hypothesis. Independent review by AGY.

**What to deliver.**
1. `seed/clinic/<slug>.md` (five documents) and `seed/clinic/documents.yaml`.
2. `D-020` — how `seed` must turn the sources into PDFs so the cited pages hold.
3. `eval/golden/clinic.jsonl` — 50 items.
4. `eval/curation/clinic-report.md`.

**Verification.** PDFs built from the sources with the D-020 rules are in `spikes/data/clinic-check/pdf/` (not in Git; same text as the sources). From `apps/api`: `uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf` exits 0.

**Out of scope.** The `seed` command and its PDF builder (T-027); any system answer.

## Spec check (implementer, before any code)

No questions; the flow and the rules are the owner's.

## Handoff (implementer)

**What changed.**
- Five documents, 33 pages: `guia-do-paciente` (8), `convenios-e-valores` (6), `preparo-de-exames` (8), `teleconsulta` (5), `privacidade-e-prontuario` (6). A shared fact sheet kept them consistent; each fact belongs to one document and the others name that document. No document mentions any medicine, symptom triage, diagnosis or treatment.
- `eval/golden/clinic.jsonl` — 50 items: 23 `direct`, 7 `hard`, 15 `unanswerable` (3 ask for medical advice), 5 `cross_language` (English questions); 35 answerable, one source each.
- A consistency audit found no contradiction; six tensions between documents were fixed in the sources (printed results, teleconsulta payment, billing after a visit, a support laboratory, urgent-care wording) or judged harmless (the teleconsulta link is sent by WhatsApp, which the documents call scheduling and confirmations).

**Verification output.**
```
apps/api> uv run python -m app.golden_check ../../eval/golden/clinic.jsonl --pdf-dir ../../spikes/data/clinic-check/pdf
Summary: 50 items, 35 sources checked, 0 problems          (exit 0)
```

**Deviations from the spec.** None.

**Notes for the independent reviewer (AGY).** You did not see the writing; work only from these files.
- Golden set: `eval/golden/clinic.jsonl`. Page text, one file per page, from the extractor ingestion will use: `spikes/data/clinic-check/pages/<document_slug>/pNNNN.txt`. Sources: `seed/clinic/*.md`.
- For each **answerable** item: read only the stated page file. Can the question be answered from that page alone, and does it support the `reference_answer`? Is the question clear and fair for its `type`? For `cross_language`, are the English question and answer faithful to the Portuguese page? Does any other page also answer it (name it; that is a note, not a fix)?
- For each **unanswerable** item: search all page folders with several keywords and synonyms. Does any page answer it, fully or in part, including a statement that the clinic does not do something? Name the page if so.
- Check the documents themselves: contradictions between documents, medical advice, real names, companies, health plans, phone numbers or domains (all must be fictional).
- Fill the Review section with one row per item: `id` | `ok` or `fix` | evidence and, for `fix`, what is wrong. Then findings classified `blocker` / `major` / `minor` and a verdict. A `fix` on any item is at least `major`.

## Review (reviewer)
