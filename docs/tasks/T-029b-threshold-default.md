# T-029b — Evidence threshold defaults to 0.60 (audit A1)

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-029b-threshold-default`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The evidence check of `R-RET-03` runs unless it is turned off on purpose. An unset or empty `RETRIEVAL_MIN_SIMILARITY` means the default 0.60 (D-030); the value `-1` turns the check off (D-033).

**Requirements covered.**
- `R-RET-03`

**Read first.**
- `docs/decisions.md`: D-025 point 1, D-030, D-033.
- `docs/audit-2026-12-10-action-plan.md`, item A1 and decision 1 of section 1.
- `docs/spec/architecture.md`, section 5 step 3 and section 9 (`RETRIEVAL_MIN_SIMILARITY`).
- `apps/api/app/config.py` (`Settings.retrieval_min_similarity` and its validator `blank_similarity_is_none`).
- `apps/api/app/pipeline.py:108` and `apps/api/app/accent_check.py:366`: both skip the check when the value is `None`.
- `docker-compose.yml:60`.

**What to build.**
1. `Settings.retrieval_min_similarity` (`apps/api/app/config.py`):
   - Default 0.60 when the environment variable is unset.
   - An empty or whitespace-only value means the default 0.60, not "off".
   - The value `-1` (any form that parses to the number -1: `-1`, `-1.0`, ` -1 `, the int or float `-1` passed as an argument) gives `None`, which keeps meaning "check off" for `pipeline.py` and `accent_check.py`. Those two files do not change.
   - Every other number in [-1, 1] is kept as it is. Values outside [-1, 1], non-numbers, NaN, infinities and booleans are still rejected.
   - Passing `None` as an argument in Python stays allowed and means "off" (existing tests construct `Settings(..., retrieval_min_similarity=None)`).
   - The value 0.60 appears once in the code, as the field's default (`AGENTS.md` section 4). The validator does not repeat it as a literal.
2. `docker-compose.yml`, `api` service: `RETRIEVAL_MIN_SIMILARITY: ${RETRIEVAL_MIN_SIMILARITY:-0.60}`.
3. `.env.example`: the key stays without a value. Only its comment (line 36) changes, to say that empty means the default 0.60 and `-1` turns the check off (D-030, D-033). (Answer to the spec check.)
4. Update any other comment or docstring that still says an empty value turns the check off.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_threshold_default_unit.py` (new):
  - `test_unset_threshold_defaults_to_0_60`, `test_blank_threshold_env_means_the_default_0_60` — unset or blank gives 0.60.
  - `test_minus_one_in_env_turns_the_threshold_off`, `test_minus_one_as_argument_turns_the_threshold_off` — `-1` gives `None`.
  - `test_other_threshold_values_in_range_are_kept`, `test_invalid_threshold_env_is_rejected` — other values unchanged.
  - `test_compose_passes_the_0_60_default_to_the_api` — compose default.
  - `test_default_settings_refuse_below_0_60_without_a_model_call`, `test_blank_env_refuses_below_0_60_without_a_model_call` — with default settings an off-topic question is `refused_no_evidence` and the answer model is not called (`R-RET-03`).
  - `test_minus_one_sends_a_low_similarity_question_to_the_model` — with `-1` the model is called.
- Rewritten by the writer (they asserted the old behavior, empty gives `None`):
  - `apps/api/tests/test_messages_unit.py::test_question_and_threshold_settings_have_their_defaults`
  - `apps/api/tests/test_messages_extra_unit.py::test_whitespace_retrieval_min_similarity_env_means_the_default` (renamed from `..._env_is_unset`)
  - `apps/api/tests/test_messages_extra_unit.py::test_retrieval_min_similarity_accepts_boundary_values` (`-1.0` replaced by `-0.99`)
  - `apps/api/tests/test_messages_extra_unit.py::test_docker_compose_api_uses_required_defaults_and_optional_syntax` (`RETRIEVAL_MIN_SIMILARITY` moved from the optional keys to the keys with a default)

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_threshold_default_unit.py tests/test_messages_unit.py tests/test_messages_extra_unit.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes. If a test of another task fails because it relied on the threshold being off by default, do not change that test: stop and list it in the Handoff.

**Out of scope.**
- The value of `RETRIEVAL_MIN_SIMILARITY` in `.env.example` (only its comment changes, item 3), `docs/spec/*`, `docs/decisions.md` (D-033 is written by the writer).
- `pipeline.py`, `accent_check.py`, `eval.py`, `search.py`.
- `docker-compose.prod.yml` (T-050) and the other audit items.
- The open minors listed in `docs/PLAN.md`.
- Any paid or live call.

## Spec check (implementer, before any code)

One contradiction between **What to build** items 3–4 and **Out of scope**:

1. **Stale comment in `.env.example:36` vs. `.env.example` being out of scope.** Item 4 asks to "Update the comment or docstring that still says an empty value turns the check off, if one exists." Across the repository outside `docs/`, the only comment or docstring that says an empty value disables the check is `.env.example:36`:
   ```
   # Minimum cosine similarity to call the answer model (-1 to 1); empty disables the check (D-025).
   RETRIEVAL_MIN_SIMILARITY=
   ```
   (`apps/api/app/config.py:55` has only the validator method name `blank_similarity_is_none`, with no comment or docstring, which will be renamed under item 1; `pipeline.py`, `accent_check.py`, `search.py`, `eval.py`, and `main.py` have no such comment or docstring.) However, item 3 says "`.env.example` does not change: the key stays without a value" and **Out of scope** lists `.env.example`.
   - Should `.env.example:36` stay untouched (keeping `.env.example` strictly out of scope), or should the comment on line 36 be updated to describe the 0.60 default and `-1` to disable (D-030, D-033) while keeping `RETRIEVAL_MIN_SIMILARITY=` without a value?

No other questions or contradictions between the spec, `docs/spec/architecture.md`, `docs/decisions.md` (D-025, D-030, D-033), `docs/audit-2026-12-10-action-plan.md` (item A1), and the committed acceptance tests.

**Writer's answer (2026-12-10).** Update the comment on `.env.example:36`; keep the key without a value. Spec items 3 and 4 and Out of scope edited.

## Handoff (implementer)

**What changed.**
- `apps/api/app/config.py`:
  - Changed `Settings.retrieval_min_similarity` default from `None` to `0.60` (keeping `ge=-1.0, le=1.0, allow_inf_nan=False`); `0.60` appears once in code as the field's default.
  - Renamed `blank_similarity_is_none` to `blank_similarity_uses_default` (`mode="before"`), returning `cls.model_fields["retrieval_min_similarity"].default` for empty/whitespace-only strings while continuing to reject booleans and allow explicit `None`.
  - Added `minus_one_disables_similarity` (`mode="after"`), converting any parsed `-1.0` to `None` so `pipeline.py` and `accent_check.py` skip the evidence check unchanged (D-033).
- `docker-compose.yml`:
  - Updated `api` service `RETRIEVAL_MIN_SIMILARITY` to `${RETRIEVAL_MIN_SIMILARITY:-0.60}`.
- `.env.example`:
  - Updated the comment on line 36 to state that empty means the default `0.60` and `-1` turns the check off (D-030, D-033), keeping `RETRIEVAL_MIN_SIMILARITY=` without a value.
- `apps/api/tests/test_threshold_default_extra_unit.py` (new):
  - Covers branches not directly tested by the acceptance tests: explicit `retrieval_min_similarity=None` overriding unset/blank/numeric env vars, blank Python arguments using the `0.60` default, `-1e0`/`"-1"`/`Decimal("-1")` turning the check off, rejection of `"true"`/`"false"`/`"null"`/`"None"` env strings, and exact `0.60` similarity reaching `generate_answer`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  73 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_threshold_default_unit.py tests/test_messages_unit.py tests/test_messages_extra_unit.py` (exit 0):
  ```
  tests\test_threshold_default_unit.py ........................            [ 25%]
  tests\test_messages_unit.py ..................................           [ 61%]
  tests\test_messages_extra_unit.py .....................................  [100%]
  ======================== 95 passed, 1 warning in 0.85s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_threshold_default_unit.py tests/test_threshold_default_extra_unit.py tests/test_messages_unit.py tests/test_messages_extra_unit.py` (exit 0):
  ```
  tests\test_threshold_default_unit.py ........................            [ 22%]
  tests\test_threshold_default_extra_unit.py ...........                   [ 33%]
  tests\test_messages_unit.py ..................................           [ 65%]
  tests\test_messages_extra_unit.py .....................................  [100%]
  ======================= 106 passed, 1 warning in 0.98s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_threshold_default_extra_unit.py ...........                   [ 87%]
  tests\test_threshold_default_unit.py ........................            [ 89%]
  tests\test_transport_user_agent.py ...                                   [ 90%]
  tests\test_verify.py ..............................                      [ 93%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ============ 1015 passed, 3 skipped, 1 warning in 76.67s (0:01:16) ============
  ```

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`tests/test_threshold_default_unit.py`, `tests/test_messages_unit.py`, `tests/test_messages_extra_unit.py`), `pipeline.py`, `accent_check.py`, `eval.py`, `search.py`, `docs/spec/*`, `docs/decisions.md`, `docs/PLAN.md`, and `docker-compose.prod.yml` were not modified.
- No existing test from another task failed under the 0.60 default; all 1,015 non-live tests passed (the 3 skipped tests are `tests/test_answer_live.py`).
- Changes remain unstaged on `fix/T-029b-threshold-default` for the orchestrator.

## Review (reviewer)

Reviewed from `git diff main...HEAD` (3 commits, `2c3b9cf`, `c28c4d1`, `205d337`), new session, 2026-12-10.

| Requirement | Result | Evidence |
|---|---|---|
| `R-RET-03` | pass | `apps/api/app/config.py:48-49`: default 0.60 when unset; `config.py:57-59`: empty or whitespace gives the field default, not `None`; `pipeline.py:108` keeps the check unless the value is `None`. `test_default_settings_refuse_below_0_60_without_a_model_call` and `test_blank_env_refuses_below_0_60_without_a_model_call` pass (off-topic question gives `refused_no_evidence`, no answer-model call). |
| D-033: `-1` turns the check off | pass | `config.py:62-66` (`mode="after"`, so every form that parses to -1 gives `None`); `test_minus_one_in_env_turns_the_threshold_off`, `test_minus_one_as_argument_turns_the_threshold_off`, `test_minus_one_sends_a_low_similarity_question_to_the_model` pass. |
| D-033: other values, invalid input | pass | Field keeps `ge=-1.0, le=1.0, allow_inf_nan=False`; booleans still rejected (`config.py:55-56`). `test_other_threshold_values_in_range_are_kept`, `test_invalid_threshold_env_is_rejected` and the extra tests for `"true"`/`"null"` pass. |
| D-033: compose and `.env.example` | pass | `docker-compose.yml:60` is `${RETRIEVAL_MIN_SIMILARITY:-0.60}`; `.env.example:36-37` only the comment changed, key still without a value. |
| `AGENTS.md` section 4: no magic number | pass | `grep "0\.6" apps/api/app/*.py` finds only `config.py:49` (the field default); the validator reads `cls.model_fields[...].default`. |

**Commands run by the reviewer.** From `apps/api`:

- `uv run --env-file ../../.env.test pytest tests/test_threshold_default_unit.py tests/test_threshold_default_extra_unit.py tests/test_messages_unit.py tests/test_messages_extra_unit.py`
  ```
  tests\test_threshold_default_unit.py ........................            [ 22%]
  tests\test_threshold_default_extra_unit.py ...........                   [ 33%]
  tests\test_messages_unit.py ..................................           [ 65%]
  tests\test_messages_extra_unit.py .....................................  [100%]
  ======================= 106 passed, 1 warning in 0.65s ========================
  ```
  The warning is a third-party `DeprecationWarning` in `fastapi/telemetry` (`opentelemetry._logs`), not from this task.
- `uv run ruff check .`: `All checks passed!`; `uv run ruff format --check .`: `73 files already formatted`.
- `git diff 2c3b9cf 205d337 -- tests/test_threshold_default_unit.py tests/test_messages_unit.py tests/test_messages_extra_unit.py`: empty. The implementer did not touch the acceptance tests.
- Full suite not rerun (CLAUDE.md, Reviewing): the Handoff shows `1015 passed, 3 skipped`; CI is the independent check.

**What the diff should not contain.** No new dependency (no lockfile or `pyproject.toml` change), no secret, no live or paid call. The added code reads no environment file and opens no network connection; the only file read in the new tests is `docker-compose.yml` in the writer's acceptance test. `pipeline.py`, `accent_check.py`, `eval.py`, `search.py` and `docker-compose.prod.yml` are unchanged.

**Findings.**
- `minor` — Unrelated change: commit `205d337` set T-029 to `ready-for-review` in `docs/PLAN.md:62`, while `docs/tasks/T-029-baseline.md:3` says `in-progress` (its evaluation reruns are still pending). Restored to `in-progress` with this review's status update.
- `minor` — The extra test `test_none_argument_turns_threshold_off_regardless_of_env` documents that a Python `None` argument still means "off" even with a value in the environment. This is what the spec asks (existing tests rely on it); noted only because it is a second way to turn the check off, in code, besides `-1`.

**Verdict.** approved
