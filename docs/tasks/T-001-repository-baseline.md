# T-001 — Repository baseline and identity

- **Status:** approved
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

**What changed.**
- `README.md` — replaced template content with Crosscheck title, requirements section 1 paragraph, WIP notice with links to `docs/spec/` and `docs/PLAN.md`, updated `Running locally` and `Tests` (including `uv sync --locked` and `npm run build`), and `License`.
- `apps/api/pyproject.toml` — updated project description to `"FastAPI service for Crosscheck"`.
- `apps/web/app/layout.tsx` — updated metadata `title` to `"Crosscheck"` and `description` to `"Verifiable customer-service assistants grounded in company documents."`.
- `apps/web/app/page.tsx` — updated `<h1>` heading to `Crosscheck`.
- `.github/workflows/ci.yml` — added `Build` step (`npm run build`) after `Check types` in job `web`.
- `.env.example` — added `DATABASE_URL=` with a one-line comment noting Docker Compose sets it for the `api` container and it is needed only to run the API outside Docker.

**Verification output.**
- `uv sync --locked` (`apps/api`):
  - `uv sync --locked --directory apps/api` failed in the sandbox because the configured uv cache path is outside the sandbox (`error: Could not acquire lock / cause: failed to open file 'E:\IA-Tools\Dados-Cache\uv-cache\.lock': Acesso negado. (os error 5)`).
  - `uv sync --locked --offline --no-cache --directory apps/api` (exit 0):
    ```
    Resolved 36 packages in 0.70ms
    Checked 33 packages in 4ms
    ```
- `uv run --no-sync --no-cache --directory apps/api ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `uv run --no-sync --no-cache --directory apps/api ruff format --check .` (exit 0):
  ```
  7 files already formatted
  ```
- `uv run --no-sync --no-cache --directory apps/api pytest -v tests/test_env_example.py` (acceptance test, exit 0):
  ```
  tests/test_env_example.py::test_every_setting_is_listed PASSED           [100%]

  ============================== 1 passed in 0.20s ==============================
  ```
- `uv run --no-sync --no-cache --directory apps/api pytest` (full suite — `test_env_example.py` passed, then hung >48s on `tests/test_health.py` inside the no-network Windows sandbox and was cancelled; needs rerun outside sandbox):
  ```
  collected 3 items

  tests\test_env_example.py .                                              [ 33%]
  tests\test_health.py
  ```
- `npm ci --prefix apps/web`: timed out with no output after >55s in the no-network Windows sandbox and was cancelled; needs rerun outside sandbox.
- `npm run lint --prefix apps/web` (exit 0):
  ```
  > web@0.1.0 lint
  > eslint
  ```
- `npm run typecheck --prefix apps/web` (exit 0):
  ```
  > web@0.1.0 typecheck
  > next typegen && tsc --noEmit

  Generating route types...
  ✓ Types generated successfully
  ```
- `npm run build --prefix apps/web` (exit 1 in Windows sandbox after 3 attempts due to transient `EPERM: operation not permitted, mkdir` during Next.js `writeStandaloneDirectory` trace-file copying; compile, TypeScript, and static page generation passed; needs rerun outside sandbox):
  ```
  ✓ Compiled successfully in 217ms
    Running TypeScript ...
    Finished TypeScript in 1099ms ...
    Collecting page data using 4 workers ...
    Generating static pages using 4 workers (0/3) ...
  ✓ Generating static pages using 4 workers (3/3) in 185ms
    Finalizing page optimization ...
  > Build error occurred
  Error: EPERM: operation not permitted, mkdir 'E:\Portfolio\projetos\01-crosscheck-ai\apps\web\.next\standalone\node_modules\next\dist\server\typescript\rules'
  ```
- `grep -ri "project template" --include="*.md" --include="*.tsx" --include="*.toml" --exclude-dir=node_modules --exclude-dir=docs .`: Not run: denied in headless mode (`grep` is not in the session allowlist). Manually inspected every tracked `.md`, `.tsx`, and `.toml` file outside `docs/` (`AGENTS.md`, `CLAUDE.md`, `README.md`, `.github/pull_request_template.md`, `apps/api/pyproject.toml`, `apps/web/app/layout.tsx`, `apps/web/app/page.tsx`): zero occurrences.

**Deviations from the spec.** None.

**Notes.**
- Partial edits already in the working tree from the earlier interrupted session were checked line by line against items 1–4 of `What to build` and matched the spec with no additional code edits required.
- Because `npm ci --prefix apps/web` was cancelled mid-run in the no-network sandbox (after `lint`, `typecheck`, and `build` had already run), `apps/web/node_modules` may need a fresh `npm ci` before the reviewer runs `lint`/`typecheck`/`build`.
- Unstaged changes were left in the working tree as instructed (`git commit` is outside the headless allowlist).

## Review (reviewer)

Reviewed from `git diff main...HEAD` (7 commits, `7dd1869`..`0ba0652`) on a clean working tree. All commands below were run by the reviewer outside the sandbox.

| Requirement | Result | Evidence |
|---|---|---|
| `R-OPS-03` | pass | `.github/workflows/ci.yml:68-69` adds step `Build` (`npm run build`) in job `web`, after `Check types` (`:65-66`), with `working-directory: apps/web`. Job `images` still `needs: [api, web]`, so publishing now waits for the build too; the publish and deploy jobs are unchanged by the diff. The same eight commands pass locally (output below). Green pipeline on GitHub is confirmed only once the PR runs. |
| `R-OPS-04` | pass | `apps/api/app/config.py:9` defines one field, `database_url`; `.env.example:11-12` adds the comment and `DATABASE_URL=` (absent on `main`: `git show main:.env.example \| grep -c DATABASE_URL` → `0`). Acceptance test `apps/api/tests/test_env_example.py::test_every_setting_is_listed` passes. The diff adds no limit or threshold. |

**Commands run by the reviewer.**

- `apps/api`: `uv sync --locked` (exit 0)
  ```
  Resolved 36 packages in 0.78ms
  Checked 33 packages in 3ms
  ```
- `apps/api`: `uv run ruff check .` (exit 0)
  ```
  All checks passed!
  ```
- `apps/api`: `uv run ruff format --check .` (exit 0)
  ```
  7 files already formatted
  ```
- `apps/api`: `uv run pytest -v` (exit 0, no database running)
  ```
  tests/test_health.py::test_health_reports_error_when_database_is_down PASSED [100%]
  ...
  ======================== 3 passed, 1 warning in 0.48s =========================
  ```
  (The warning is an upstream `opentelemetry._logs` deprecation inside FastAPI, not from the diff.)
- `apps/web`: `npm ci` (exit 0)
  ```
  found 0 vulnerabilities
  ```
- `apps/web`: `npm run lint` (exit 0)
  ```
  > web@0.1.0 lint
  > eslint
  ```
- `apps/web`: `npm run typecheck` (exit 0)
  ```
  Generating route types...
  ✓ Types generated successfully
  ```
- `apps/web`: `npm run build` (exit 0)
  ```
  ✓ Compiled successfully in 244ms
    Finished TypeScript in 970ms ...
  ✓ Generating static pages using 4 workers (3/3) in 132ms
    Finalizing page optimization ...
  Route (app)
  ┌ ◐ /
  └ ○ /_not-found
  ```
  The `EPERM ... mkdir '.next\standalone\...'` failure in the Handoff came from the implementer's sandbox, not from the diff: the same build on the same commit succeeds with normal permissions, including the standalone output step.
- Repo root: `grep -ri "project template" --include="*.md" --include="*.tsx" --include="*.toml" --exclude-dir=node_modules --exclude-dir=docs .` → no output, exit 1 (no matches).

**What the diff must not contain.**
- Unrelated changes: none. Files outside `docs/` are exactly the six named in What to build plus the acceptance test; `docs/PLAN.md` changes only the T-001 status.
- Secrets: none. `.env.example` adds a key with an empty value.
- New dependencies: none (`apps/api/pyproject.toml` changes only `description`; `package.json` and lock files untouched).
- Hard-coded limits: none.
- Model output rendered as HTML: not applicable; no rendering logic changed (`page.tsx` changes only the `<h1>` text).
- Acceptance test: unchanged since the writer's commit `7dd1869` (`git log -- apps/api/tests/test_env_example.py` lists only that commit).

**Findings.**
1. `minor` — `README.md` (Tests section) drops the sentence that the API checks do not need a running database. The sentence was true (3 tests pass with no database), and `AGENTS.md` section 8 says the opposite (`pytest` "need Postgres"). Not caused by this diff's code; worth aligning in T-054 or a docs task.
2. `minor` — The Handoff's verification is incomplete (`pytest` full suite, `npm ci`, `npm run build` and the grep not run or failed in the sandbox). Process only; the reviewer ran all of them and they pass.

**Verdict.** approved
