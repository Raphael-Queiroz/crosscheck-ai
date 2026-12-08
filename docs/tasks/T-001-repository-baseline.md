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
1. README: title "Crosscheck", one paragraph from `docs/spec/requirements.md` section 1, a "Work in progress" notice, and links to `docs/spec/` and `docs/PLAN.md`. No feature claims. Keep `Running locally` and `Tests`, updated (`Tests` also lists `npm run build`), and `License`. Remove the other template sections (problem, what it does, architecture, security, tech stack, roadmap); T-054 writes the full README.
2. Rename template leftovers: project description in `apps/api/pyproject.toml`, page title and text in `apps/web/app/layout.tsx` and `apps/web/app/page.tsx`.
3. CI, job `Web`: add a `Build` step running `npm run build` after `Check types`.
4. Make the acceptance test below pass. The writer commits it first; the implementer adds whatever keys are missing from `.env.example`. Today that is only `DATABASE_URL`: do not pre-list the keys of `architecture.md` section 9; each later task adds its keys to `Settings` and `.env.example` together. Add a one-line comment above `DATABASE_URL` saying Docker Compose sets it for the `api` container and it is needed only to run the API outside Docker.

**Acceptance tests.**
- `apps/api/tests/test_env_example.py::test_every_setting_is_listed` — every settings field appears as a key in the root `.env.example`.

**Verification.** The eight check commands of `AGENTS.md` section 8 for `apps/api` and `apps/web` pass (`uv sync --locked`, `ruff check`, `ruff format --check`, `pytest`, `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build`). `docker compose up --build` is not required for this task. `grep -ri "project template" --include="*.md" --include="*.tsx" --include="*.toml" --exclude-dir=node_modules --exclude-dir=docs .` returns nothing (`docs/` is excluded: it quotes the phrase in D-001 and in this file).

**Headless mode.** AGY runs with `agy -p` and a session allowlist: read and write inside this repository, `git status`, `git diff`, `git log`, and the check commands of `AGENTS.md` section 8. Any other command is denied and ends the turn, so do not try others (no `cd` chains, no `git commit`). If a check command is denied, write `Not run: denied in headless mode` under Verification output and list it; the reviewer runs it. The working tree already holds partial edits from an earlier interrupted session: check them against this spec and finish them.

**Out of scope.** Any product feature, new dependency, database change, or change to the deploy job.

## Spec check (implementer, before any code)

1. **Contradiction in Verification grep:** `grep -ri "project template" --include="*.md" --include="*.tsx" --include="*.toml" .` also matches `docs/decisions.md:8` (D-001, which `AGENTS.md` section 4 and `docs/decisions.md` forbid editing) and `docs/tasks/T-001-repository-baseline.md:30` (the verification command itself). Should `docs/` be excluded alongside `node_modules`?
2. **`.env.example` scope (`What to build` #4 vs `architecture.md` section 9):** `apps/api/app/config.py` currently defines only `database_url`, so `test_every_setting_is_listed` fails only on `DATABASE_URL`. Should T-001 add only `DATABASE_URL=` to `.env.example` (adding future keys as later tasks add them to `Settings`), or also pre-list the keys from `docs/spec/architecture.md` section 9 now?
3. **`README.md` scope (`What to build` #1):** Should the existing template sections (`Running locally`, `Tests`, etc.) be removed so `README.md` is a minimal stub (title, requirements paragraph, WIP notice, links to `docs/spec/` and `docs/PLAN.md`, and `License`) until T-054, or should `Running locally` and `Tests` be kept and updated?
4. **Verification commands (`AGENTS.md` section 8):** Does "All commands in `AGENTS.md` section 8 pass" cover the 8 CI check commands (`apps/api` and `apps/web`), or should `docker compose up --build` (which requires a local `.env` and runs in the foreground) also be run?

Answered in the Spec section by the writer (items 1–4 of What to build and Verification). Spec check closed.

## Handoff (implementer)

## Review (reviewer)
