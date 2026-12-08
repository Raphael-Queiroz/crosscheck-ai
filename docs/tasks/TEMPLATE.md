# T-NNN — Title

- **Status:** spec-ready | in-progress | ready-for-review | changes-requested | approved | done | blocked
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-NNN-slug`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** One or two sentences: what exists after this task that did not exist before.

**Requirements covered.** IDs from `docs/spec/requirements.md`.
- `R-XXX-00`

**Read first.** Sections of `docs/spec/architecture.md` and existing files the implementer needs.

**What to build.** The behavior, the files expected to change, the configuration keys involved.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_xxx.py::test_name` — what it proves

**Verification.** Commands to run, and what a correct result looks like.

**Out of scope.** What must not be done in this task.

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
| `R-XXX-00` | pass / fail | file:line or command output |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**
- `blocker` / `major` / `minor` — description, file:line

**Verdict.** approved | changes-requested
