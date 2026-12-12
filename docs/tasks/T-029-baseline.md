# T-029 — Baseline evaluation and evidence threshold

- **Status:** done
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
| 2026-12-10 | aviation | 20 (command line only) | `eval/results/2026-12-10-aviation.md`; new judge rule (T-028a), threshold 0.60; 50 items, 0 errors, 0 unavailable judges; run 18:00 to 18:20 local; aviation baseline | 0.0151 |
| 2026-12-12 | clinic | 20 (command line only) | `eval/results/2026-12-12-clinic.md`; new judge rule (T-028a), threshold 0.60; 50 items, 0 errors, 1 unavailable judge (`judge-groq` HTTP 400 on `cl-guia-08`); run 11:47 to 12:06 local, planned for 2026-12-11; commit `7663d89` (`main` after T-034): since the aviation run only `eval.py` function renames (T-027b) and the paid embedding rest in `providers.py` (T-033a, D-037, acts only when that key does not answer), no prompt, threshold or search change; clinic baseline | 0.0143 |

The first aviation attempt aborted at item 1 because migration `0003_search.sql` was missing from the local database. The owner approved applying it; the attempt had no paid spend.

**Aviation rerun (owner, 2026-12-09).**
- Approved for 2026-12-10, once the Groq daily quota renews, with `EVAL_ITEM_INTERVAL_SECONDS=20` on the command line only. Cost up to US$ 0.03.
- The result is saved under that day's date. The 2026-12-09 run at 4 s stays as a record only; the 20 s run becomes the aviation baseline.
- Up to 5 items with an unavailable judge: record both readings of answer correct and go on to the closing report. More than 5: stop and report. Never run a third time without the owner's approval.

**Finding: `judge-groq` rejects correct answers that add a true detail (2026-12-09, clinic run).**
- The judge sees only the question, the reference answer and the candidate answer (`build_judge_messages` in `apps/api/app/eval.py`). `judge-groq` marks any detail missing from the reference as wrong; `judge-gemini` accepted the same answers in 3 of the 4 cases and was unavailable in the fourth.
- All four details are in the source documents:

| Item | Extra detail in the answer | Source | In the accepted quote? |
|---|---|---|---|
| `cl-guia-06` | donated or discarded after 30 days | `seed/clinic/guia-do-paciente.md`, line 183 | yes |
| `cl-exam-03` | bottle kept in the fridge within the 2 hours | `seed/clinic/preparo-de-exames.md`, line 81 | yes |
| `cl-tele-04` | PDF with a QR code | `seed/clinic/teleconsulta.md`, line 92 | yes |
| `cl-conv-05` | R$ 280 and R$ 120 | `seed/clinic/convenios-e-valores.md`, lines 59 and 62 (R$ 280 also on line 103, next to the quoted sentence) | no (the quote has only R$ 400) |

- Effect: clinic answer correct is understated by up to 4 items (3 if `cl-conv-05` stays without a `judge-gemini` verdict). The judge rule is to be settled before the aviation rerun, so both baselines use the same judge.

**Reruns with the new judge rule (owner, 2026-12-09).** This replaces the aviation rerun plan above where they differ.
- The judge rule changes first, in T-028a: each judge also receives the answer's verified citations, and a detail beyond the reference counts only if a citation supports it (option b, quotes only, not whole chunks).
- Aviation runs on 2026-12-10, clinic on 2026-12-11, both with `EVAL_ITEM_INTERVAL_SECONDS=20` on the command line only. One tenant per day: both at 20 s would need about 200,000 Groq tokens, the whole daily quota.
- Neither runs before T-028a is on `main` with CI green. If it is not, wait; never run with the old judge.
- Paid cap: up to US$ 0.03 for aviation, up to US$ 0.02 for clinic.
- Same stop rules: up to 5 items with an unavailable judge, record both readings and go on; more than 5, stop and report. No extra run without the owner's approval.
- The 2026-12-09 results stay as a record only. The new runs are the baseline.
- Timing (owner, 2026-12-09): unless it is certain that the Groq daily quota resets at a fixed time, treat it as a rolling 24-hour window. Aviation starts on 2026-12-10 no earlier than 17:40 local time (24 hours after the clinic run of 2026-12-09 ended). Clinic starts no earlier than 24 hours after the aviation run ends. The owner starts each run session.
- AGY pause (owner, 2026-12-09, corrects the rule given to the T-030 session): no `crosscheck-agy-` process may run during an evaluation; between the two evaluations AGY may run. Before starting each evaluation, check that no process with `crosscheck-agy-` in its command line is running; if one is, wait for it to end and never stop it. The owner tells the T-030 session to pause before and resume after each run.
- After the aviation run, report the numbers for the decisions that do not depend on the judge (evidence threshold, minimum quote length, third slot, accents) without waiting for clinic.

## Decisions (owner)

- `RETRIEVAL_MIN_SIMILARITY` = 0.60 (2026-12-09, D-030), on the 2026-12-09 numbers, set in `.env` before the aviation rerun. Lowest answerable best similarity: 0.643 aviation, 0.663 clinic; unanswerable cut by the threshold: 3/15 clinic, 0/15 aviation; the model refused 15/15 in both.
- Accents, evidence (2026-12-10, T-029a, `eval/results/2026-12-10-clinic-accents.md` on PR #42): clinic questions without accents keep the reference page in the top 8 in 35/35 answerable items, as with accents; ranks move within the top 8 in 6 items (4 better, 2 worse, worst 1 to 4 on `cl-priv-04`); no item crosses the 0.60 threshold either way; 89 free embeddings, US$ 0. Owner decision (2026-12-10, D-032): no change to the search for accents.
- Closing decisions (2026-12-12, D-039), on the aviation (2026-12-10) and clinic (2026-12-12) baselines:
  1. Minimum quote length: 20 characters, counted as the evaluation counts it. A shorter citation is dropped like one that fails verification; the value comes from configuration. Built in T-025a (critical, before M5). Smallest accepted quote: 22 (aviation), 29 (clinic); no answer has a citation under 20, so no new run is needed.
  2. Third slot (`free-openrouter-muse`): not added; `LLM_SLOTS` and `GLOBAL_LLM_CALLS_PER_DAY` stay. 100 items, 0 errors, no answer on `paid-gemini`. Per slot, both tenants together: `free-gemini` 30/32 correct, 0 undue refusals, 0 dropped citations; `free-groq` 33/38 correct, 3 undue refusals, 6 dropped citations (checked against both result files by the orchestrator).
  3. `av-4313-10`: citation correct 28/29 measured, 29/29 real (the citation points to another document that also states the answer). The golden set is corrected in T-013a, before the next evaluation.
  4. Judges: the D-029 rule stays (both must accept) and the reports keep showing both readings. Clinic by the rule is 25/30 (25/29 among the items with a defined result); `cl-guia-08` counts as wrong only because `judge-groq` was unavailable. Aviation is 28/30.
  5. New small task T-028c: the evaluation result keeps the text of the dropped citations, so the next run shows why `free-groq` loses citations. Before the next evaluation.
- Closed. The aviation baseline is `eval/results/2026-12-10-aviation.md` and the clinic baseline is `eval/results/2026-12-12-clinic.md`; the 2026-12-09 results are records only.
