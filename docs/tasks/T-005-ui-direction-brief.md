# T-005 — UI direction brief

- **Status:** spec-ready
- **Milestone:** M0
- **Critical:** no
- **Implementer:** Claude Code
- **Reviewer:** Owner
- **Branch:** `docs/T-005-ui-direction-brief`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** One document that fixes what each screen shows and in which states, so the interface tasks of M3 are built against something the owner already approved.

**Requirements covered.**
- `R-UI-01` to `R-UI-06`
- `R-WID-05`, `R-WID-06`
- `R-ANS-06`, `R-ANS-07`
- `R-SBX-04`

**Owner gate.** The owner approves the direction before any interface task starts.

**What to write.** `docs/spec/ui-brief.md` with:
1. The page list and what each one is for.
2. Every state of the widget, each with a text wireframe: closed, open and empty with suggested questions, working (the two steps), answered with numbered sources, partially verified, refused with "possibly related", limit reached, error.
3. The source card: title, page, original quote, revision, link.
4. The trial page: notice and acceptance, upload, per-file status with rejection reasons, page budget meter.
5. The quality page: table, date, models, sample sizes, and the statement required by R-EVL-07.
6. Visual direction in a few lines (tone, density, type, color use), in light and dark, at 360 px and 1440 px.
7. Every user-facing string in English and Portuguese, as a table.

**Acceptance tests.** None; this is a document.

**Verification.** Every requirement listed above maps to a section of the brief. Every outcome value of `architecture.md` section 5 has a widget state.

**Out of scope.** Code, component choice beyond "shadcn/ui", final copy for the case study.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
