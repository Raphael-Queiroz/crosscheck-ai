# T-005 — UI direction brief

- **Status:** done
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

No questions. The open points below are decisions for the owner, not contradictions in the spec.

## Handoff (implementer)

**What changed.** New `docs/spec/ui-brief.md`, sections 1–7 as listed in the Spec, plus a requirement map (section 8).

**Verification.**
- Every requirement of the Spec maps to a section: see the brief's section 8 (R-UI-01..06, R-WID-05, R-WID-06, R-ANS-06, R-ANS-07, R-SBX-04).
- Every outcome of `architecture.md` section 5 has a widget state: see the table at the top of the brief's section 2 (`answered`, `partially_verified`, `refused_no_evidence`, `refused_unverified`, `limit_reached`, `error`).

**Open points for the owner.**
1. **Working steps without streaming.** R-WID-06 asks for two steps, but the API returns one response at the end (D-003), so the widget cannot know when the server moves from search to verification. Proposal: the widget switches to the second step after a fixed delay, read from a new configuration key (an `architecture.md` section 9 change, owner gate). The alternative is for the server to report progress, which needs a second request or a stream.
2. **Names of the fictional sites.** The brief uses "Clínica Serra Clara" for the clinic. The flight school has no name yet. Both need a name that is clearly invented and matches no real company.
3. **Demo video.** The "limit reached" state links to a demo video that doesn't exist yet. Until it does, the link points to the home page.
4. **Per-page text cap.** R-SBX-03 lists "text extraction with the per-page cap" without saying whether a page over the cap rejects the file or is cut short. The brief assumes it rejects the file (reason `try.reason.page_chars`). If it is cut short, that string goes away.

**Deviations from the spec.** None.

**Owner decisions on the open points (2026-12-08), applied to the brief.**
1. Working steps: both steps shown together as a fixed list with a loading indicator; no timer and no new configuration key.
2. Names: "Clínica Serra Clara"; the aviation showcase is a fictional aircraft maintenance shop, "Ridgeline Aero Maintenance".
3. Demo video: the "limit reached" link goes to the home page until the video exists.
4. Per-page text cap: a page over the cap rejects the whole file, with the reason on screen.

## Review (reviewer)

**Owner, 2026-12-08: approved**, with two changes made before merge: the answer footer says "free" ("gratuito") when the cost is zero, and section 1 lists the three required kinds of suggested question for each showcase (R-UI-02).
