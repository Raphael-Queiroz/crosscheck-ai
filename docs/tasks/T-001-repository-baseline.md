# T-001 — Repository baseline and identity

- **Status:** in-progress
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-001-repository-baseline`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The repository created from the template is identified as Crosscheck, CI also builds the web app, and a test guarantees that `.env.example` lists every setting.

**Requirements covered.**
- `R-OPS-03`
- `R-OPS-04`

**Read first.** `AGENTS.md`; `docs/spec/architecture.md` sections 1, 2 and 9; `.github/workflows/ci.yml`; `apps/api/app/config.py`.

**What to build.**
1. README: title "Crosscheck", one paragraph from `docs/spec/requirements.md` section 1, a "Work in progress" notice, and links to `docs/spec/` and `docs/PLAN.md`. No feature claims.
2. Rename template leftovers: project description in `apps/api/pyproject.toml`, page title and text in `apps/web/app/layout.tsx` and `apps/web/app/page.tsx`.
3. CI, job `Web`: add a `Build` step running `npm run build` after `Check types`.
4. Make the acceptance test below pass. The writer commits it first; the implementer adds whatever keys are missing from `.env.example`.

**Acceptance tests.**
- `apps/api/tests/test_env_example.py::test_every_setting_is_listed` — every settings field appears as a key in the root `.env.example`.

**Verification.** All commands in `AGENTS.md` section 8 pass. `grep -ri "project template" --include="*.md" --include="*.tsx" --include="*.toml" .` returns nothing outside `node_modules`.

**Out of scope.** Any product feature, new dependency, database change, or change to the deploy job.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
