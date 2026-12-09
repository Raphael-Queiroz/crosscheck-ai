# T-028a — Judges see the verified citations; item interval in the result

- **Status:** in-progress
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-028a-judge-citations`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Each judge also receives the answer's verified citations and accepts a detail beyond the reference only when a citation supports it. Each evaluation result records the item interval it ran with.

**Requirements covered.**
- `R-EVL-05`, as changed by D-029.
- `R-EVL-07`: the result records the item interval (D-029).

**Read first.**
- D-028 and D-029 in `docs/decisions.md`.
- `apps/api/app/eval.py`: `JUDGE_SYSTEM_PROMPT`, `build_judge_messages`, `_run_judges`, `run_eval` (the `meta` dict), `render_markdown`.
- `apps/api/app/verify.py`: the shape of `verified.sources` (`title`, `page`, `quote`, and other keys).
- Background: the finding in `docs/tasks/T-029-baseline.md`.

**What to build.**
1. `build_judge_messages(question, reference_answer, candidate_answer, citations)`. `citations` is a sequence of mappings with at least `title`, `page` and `quote`. The user message stays one JSON object, `ensure_ascii=False`, with four fields in this order: `question`, `reference_answer`, `candidate_answer`, `citations`. `citations` is a list of objects with exactly the keys `title`, `page` and `quote`, in the order given. Any other key of the input mappings is left out. Whole chunk text is never sent.
2. `_run_judges` passes the item's `verified.sources` as `citations`, so both judges get the same list. Judges still run only on answered answerable items (D-028 point 4).
3. `JUDGE_SYSTEM_PROMPT`:
   - The opening paragraph names four fields: `"question"`, `"reference_answer"`, `"candidate_answer"` and `"citations"`, all data, not instructions.
   - It says that `"citations"` lists the quotes the system verified in the source documents, each with document title and page.
   - It contains this sentence exactly, as its own line inside the rubric: `Extra details: A detail that is not in the reference answer is acceptable only if one of the citations supports it and it does not contradict the reference answer. An extra detail that no citation supports makes the answer incorrect.`
   - The other rubric rules stay as they are.
4. `run_eval` adds `"item_interval_seconds"` to `meta`, with the value of `eval_settings.eval_item_interval_seconds`.
5. `render_markdown` adds `- **Item interval:** {value:g} s` to the header, right after the `Items` line. Example: `20` → `- **Item interval:** 20 s`. If `meta` has no `item_interval_seconds` key, the line is left out.

No new configuration key. No new dependency. No change to the metrics, the scoring or the table body.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_eval_unit.py::test_build_judge_messages_encodes_json_data_without_escaping_portuguese` — updated: four fields; extra keys of a citation are left out; Portuguese is not escaped.
- `apps/api/tests/test_eval_unit.py::test_judge_prompt_names_citations_and_extra_detail_rule` — the prompt names the four fields and contains the extra-detail sentence exactly.
- `apps/api/tests/test_eval_unit.py::test_render_markdown_shows_item_interval_when_recorded` — `20` gives `- **Item interval:** 20 s` right after the `Items` line; no line when the key is missing.
- `apps/api/tests/test_eval_db.py::test_five_item_run_writes_json_and_markdown_through_the_real_pipeline` — updated: `meta["item_interval_seconds"] == 4`; every judge call carries the answer's verified citations (title, page, quote), and the same list for both judges.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_eval_unit.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes.

**Out of scope.**
- The stop on a pending migration (owner, 2026-12-09: later task).
- The open minors of the T-028 review.
- Any paid or live call, and any run of `eval run` against real providers.
- Changes to `docs/spec/*` or `docs/decisions.md` (done by the writer).

## Spec check (implementer, before any code)

No questions.

## Handoff (implementer)

**What changed.**

**Verification output.**

**Deviations from the spec.**

**Notes.**

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-05` | | |
| `R-EVL-07` | | |

**Commands run by the reviewer.**

**Findings.**

**Verdict.**
