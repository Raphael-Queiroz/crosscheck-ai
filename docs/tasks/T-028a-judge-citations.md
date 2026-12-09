# T-028a — Judges see the verified citations; item interval in the result

- **Status:** approved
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

**Writer fix after implementation (2026-12-09).** `test_eval_db.py:265` called `json.dumps` on a dict with tuple keys and could never pass, as the Handoff reports. The writer changed it to `json.dumps(list(layer.judge_citations.values()))`; the assertion is unchanged. With it, the task's tests pass: `47 passed` (orchestrator run). The two `test_transport_user_agent.py` failures in the Handoff are the AGY sandbox: the file passes outside it (`3 passed`).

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
- `apps/api/app/eval.py`:
  - Updated `JUDGE_SYSTEM_PROMPT` opening paragraph to name all four JSON data fields (`"question"`, `"reference_answer"`, `"candidate_answer"`, and `"citations"`), explain that `"citations"` lists the quotes verified in the source documents with document title and page, and state that all four are data, not instructions; added the exact `Extra details: ...` line inside the rubric after rule 6 while keeping rules 1–6 unchanged.
  - Updated `build_judge_messages(question, reference_answer, candidate_answer, citations)` to encode the four fields in exact order (`question`, `reference_answer`, `candidate_answer`, `citations`) with `ensure_ascii=False`, projecting each citation mapping to exactly `{"title", "page", "quote"}` in order and omitting every other key (never sending whole chunk text).
  - Updated `_run_judges` and its `run_eval` call site to pass `verified.sources` as `citations` once before looping over `judge_slots`, so both judges receive the same verified citation list on answered answerable items only.
  - Added `"item_interval_seconds": eval_settings.eval_item_interval_seconds` to `meta` in `run_eval`.
  - Updated `render_markdown` to insert `- **Item interval:** {value:g} s` right after the `Items` line whenever `meta` has a non-`None` `item_interval_seconds` key (including `0`), and omit the line when absent.
- `apps/api/tests/test_eval_runner_db.py`:
  - Added `test_build_judge_messages_and_render_markdown_edge_cases` covering per-citation key order `["title", "page", "quote"]` from scrambled `Verified.sources`-shaped input in a tuple sequence, omission of extra keys and chunk text, an item interval of `0.0` (`- **Item interval:** 0 s`), and an item interval of `None`.
  - Added `test_run_eval_passes_verified_citations_only_and_records_item_interval` (against the real test Postgres `db` fixture) verifying JSON `meta["item_interval_seconds"]`, Markdown `- **Item interval:** 2.5 s` placement, identical judge payloads on both slots, exact citation key order, exclusion of dropped quotes, and exclusion of unquoted chunk text.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  65 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_eval_unit.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval.py` (exit 1 — 46 passed, 1 failure in acceptance test `tests/test_eval_db.py:265`, see Notes):
  ```
  tests\test_eval_unit.py ......................                           [ 46%]
  tests\test_eval_db.py F.                                                 [ 51%]
  tests\test_eval_runner_db.py ..........                                  [ 72%]
  tests\test_eval.py .............                                         [100%]
  ...
  >       assert "a quote that is in no chunk" not in json.dumps(layer.judge_citations)
                                                      ^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^^
  tests\test_eval_db.py:265:
  ...
  E       TypeError: keys must be str, int, float, bool or None, not tuple
  =========================== short test summary info ===========================
  FAILED tests/test_eval_db.py::test_five_item_run_writes_json_and_markdown_through_the_real_pipeline
  =================== 1 failed, 46 passed, 1 warning in 3.52s ===================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 1 — 951 passed, 3 skipped in `test_answer_live.py`, 1 acceptance-test bug in `tests/test_eval_db.py:265`, and 2 sandbox-proxy failures in untouched `tests/test_transport_user_agent.py`):
  ```
  tests\test_transport_user_agent.py FF.                                   [ 89%]
  tests\test_verify.py ..............................                      [ 92%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ...
  =========================== short test summary info ===========================
  FAILED tests/test_eval_db.py::test_five_item_run_writes_json_and_markdown_through_the_real_pipeline
  FAILED tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent
  FAILED tests/test_transport_user_agent.py::test_the_user_agent_is_never_urllib_default
  ======= 3 failed, 951 passed, 3 skipped, 1 warning in 79.19s (0:01:19) ========
  ```

**Deviations from the spec.**
None.

**Notes.**
- **Acceptance test bug in `apps/api/tests/test_eval_db.py:265` (left untouched per `AGENTS.md` section 4):** `EvalLayer.judge_citations` is a `dict[tuple[str, str], list]` (`test_eval_db.py:125, 137`). Every preceding assertion in `test_five_item_run_writes_json_and_markdown_through_the_real_pipeline` passes (including `meta["item_interval_seconds"] == 4`, `layer.judge_citations[(item_id, judge)] == expected` for `e1`, `e2`, `e5` on both judges, and `len(layer.judge_citations[("e2", "judge-groq")]) == 1`), and line 265 then calls `json.dumps(layer.judge_citations)`, which unconditionally raises `TypeError: keys must be str, int, float, bool or None, not tuple` on any non-empty `judge_citations`. Changing line 265 to `json.dumps(list(layer.judge_citations.values()))` (by the writer/orchestrator) fixes it.
- The two failures in untouched `tests/test_transport_user_agent.py` are the known terminal sandbox proxy issue (`400 Direct IP access is not allowed` on loopback `127.0.0.1`).
- No acceptance test (`test_eval_unit.py`, `test_eval_db.py`, `test_eval.py`), `docs/spec/*`, `docs/decisions.md`, or `docs/PLAN.md` was modified, and no live or paid call was run. Changes remain unstaged on `fix/T-028a-judge-citations` for the orchestrator.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-EVL-05` (as changed by D-029) | pass | `build_judge_messages` (`apps/api/app/eval.py:439-455`) encodes one JSON object, `ensure_ascii=False`, with `question`, `reference_answer`, `candidate_answer`, `citations` in that order; each citation is rebuilt as exactly `{"title", "page", "quote"}` (`eval.py:450-453`), so `n`, `document_id`, `revision`, `url` of `verify.py:124-133` and any chunk text are left out. `_run_judges` builds the messages once and sends the same list to every judge slot (`eval.py:471-480`); `run_eval` passes `verified.sources` only on answered answerable items (`eval.py:610-616`), so dropped citations are never sent. Prompt opening names the four fields and describes `"citations"` (`eval.py:92-95`); the extra-detail sentence is verbatim and is its own line inside the rubric, after rule 6 (`eval.py:118-120`); rules 1-6 unchanged. Tests: `test_eval_unit.py::test_build_judge_messages_encodes_json_data_without_escaping_portuguese`, `::test_judge_prompt_names_citations_and_extra_detail_rule`, `test_eval_db.py::test_five_item_run_writes_json_and_markdown_through_the_real_pipeline` (both judges, same list, dropped quote absent) pass. |
| `R-EVL-07` (item interval, D-029) | pass | `meta["item_interval_seconds"] = eval_settings.eval_item_interval_seconds` (`eval.py:671`); `render_markdown` adds `- **Item interval:** {value:g} s` right after the `Items` line and leaves it out when the key is missing (`eval.py:375-376`). Tests: `test_eval_unit.py::test_render_markdown_shows_item_interval_when_recorded`, `test_eval_db.py` (`meta["item_interval_seconds"] == 4`) pass. Other header lines (date, models, golden-set version, AI notice) unchanged. |

Scope checks. No change to `summarize`, the metrics, the scoring or the table body (only the header block of `render_markdown` was restructured to insert one line). No new configuration key (`EVAL_ITEM_INTERVAL_SECONDS` already existed, `eval.py:161`), no new dependency (`pyproject.toml` and `uv.lock` untouched), no hard-coded limit. The added lines of the diff, tests included, contain no read of an environment file and no network access (searched for `env`, `environ`, `getenv`, `open(`, `socket`, `http`, `urlopen`, `requests`, `subprocess`: no match). The only caller of `build_judge_messages` and `_run_judges` outside tests is `run_eval`, updated. `docs/spec/*` and `docs/decisions.md` changes on the branch are the writer's (D-029, `R-EVL-05`).

**Commands run by the reviewer.** From `apps/api`, on 2026-12-09:
```
uv run ruff check .
All checks passed!

uv run ruff format --check .
65 files already formatted

uv run --env-file ../../.env.test pytest tests/test_eval_unit.py tests/test_eval_db.py tests/test_eval_runner_db.py tests/test_eval.py
======================== 47 passed, 1 warning in 2.69s ========================
```
Full suite not rerun (CI is the independent check). The Handoff's full-suite run had the acceptance-assertion bug at `test_eval_db.py:265` (fixed by the writer in `03e7fb7`) and two `test_transport_user_agent.py` failures from the AGY sandbox proxy; those two pass outside the sandbox (writer's note above). No live or paid call.

**Findings.**
1. `minor` — `render_markdown` also leaves the line out when `item_interval_seconds` is `None` (`eval.py:375`); the spec names only a missing key, and the Handoff says "Deviations: None". Harmless (`run_eval` always writes a float) and covered by a test, but it is an undeclared extension.
2. `minor` — `test_eval_runner_db.py::test_build_judge_messages_and_render_markdown_edge_cases` is a pure unit test placed in the database test file, and mostly repeats the acceptance unit tests. Its one new case (an interval of `0` prints `0 s`) is worth keeping; it belongs in `test_eval_unit.py`.

No blocker, no major.

**Verdict.** `approved`.
