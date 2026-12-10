# T-029b — Evidence threshold defaults to 0.60 (audit A1)

- **Status:** spec-ready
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
3. `.env.example` does not change: the key stays without a value.
4. Update the comment or docstring that still says an empty value turns the check off, if one exists.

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
- `.env.example`, `docs/spec/*`, `docs/decisions.md` (D-033 is written by the writer).
- `pipeline.py`, `accent_check.py`, `eval.py`, `search.py`.
- `docker-compose.prod.yml` (T-050) and the other audit items.
- The open minors listed in `docs/PLAN.md`.
- Any paid or live call.

## Spec check (implementer, before any code)

Questions and contradictions, or `No questions`.

## Handoff (implementer)

**What changed.** Files and a line on each.

**Verification output.** The tail of the real output of each command.

**Deviations from the spec.** Or `None`.

**Notes.** Ideas, risks, anything the reviewer should look at first.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-RET-03` | pass / fail | file:line or command output |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**
- `blocker` / `major` / `minor` — description, file:line

**Verdict.** approved | changes-requested
