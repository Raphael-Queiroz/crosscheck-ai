# T-029 — Baseline evaluation and evidence threshold

- **Status:** in-progress
- **Milestone:** M2
- **Critical:** no
- **Implementer:** orchestrator (paid runs, owner-approved; no code)
- **Reviewer:** owner
- **Branch:** `docs/T-029-baseline`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Run `python -m app.eval run` on both showcase tenants, show the owner the numbers, and record the owner's decisions:
- `RETRIEVAL_MIN_SIMILARITY`;
- the minimum quote length;
- the muse slot;
- accents in search.

**Requirements covered.** `R-RET-03`, with `R-EVL-03..07` used as built in T-028.

**Rules (owner, 2026-12-09).**
- One tenant per day, because of the Groq daily quota.
- No prompt or threshold change between the two tenants.
- Stop and report if a run aborts, or if any item ends in error, `limit_reached` or an unavailable judge.
- Each report gives:
  - the table;
  - the numbers per answering slot;
  - the dropped citations;
  - the short-quote answers;
  - answer correct both by the rule and among the items with a defined result.

**Runs.**

| Date | Tenant | `EVAL_ITEM_INTERVAL_SECONDS` | Result | Paid (USD) |
|---|---|---:|---|---:|
| 2026-12-09 | aviation | 4 | `eval/results/2026-12-09-aviation.md`; 10 items without a `judge-groq` verdict | 0.0337 |
| 2026-12-09 | clinic | 20 (this run only) | `eval/results/2026-12-09-clinic.md`; 4 items with an unavailable judge (3 `judge-gemini` timeouts, 1 `judge-groq` HTTP 400) | 0.0110 |

The first aviation attempt aborted at item 1 because migration `0003_search.sql` was missing from the local database. The owner approved applying it; the attempt had no paid spend.

**Aviation rerun (owner, 2026-12-09).**
- Approved for 2026-12-10, once the Groq daily quota renews, with `EVAL_ITEM_INTERVAL_SECONDS=20` on the command line only. Cost up to US$ 0.03.
- The result is saved under that day's date. The 2026-12-09 run at 4 s stays as a record only; the 20 s run becomes the aviation baseline.
- Up to 5 items with an unavailable judge: record both readings of answer correct and go on to the closing report. More than 5: stop and report. Never run a third time without the owner's approval.

## Decisions (owner)

Pending: they come after both results.
