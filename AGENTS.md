# Working rules for all agents

These rules apply to every agent working in this repository: Claude Code, AGY, and any other.
Read this file at the start of every session. `CLAUDE.md` only adds role notes on top of it.

## 1. Sources of truth

State lives in files, never in chat memory. When two sources disagree, the higher one wins.

| Order | File | What it holds |
|---|---|---|
| 1 | `docs/spec/requirements.md` | What the product must do. Every requirement has an ID (`R-ANS-03`). |
| 2 | `docs/spec/architecture.md` | How it is built: stack, data model, API contract, configuration keys. |
| 3 | `docs/decisions.md` | Decisions that changed or completed the two files above. |
| 4 | `docs/PLAN.md` | Milestones, task list and the status of each task. |
| 5 | `docs/tasks/T-NNN-*.md` | One file per task: spec, spec check, handoff, review. |

A change to a decision already recorded in `docs/decisions.md` goes in as a new entry that names the decision it changes; the old entry is never edited (owner, 2026-12-09).

Agents exchange file paths, not summaries. A message to another agent is short: which task file to read and which section to fill.

## 2. Roles

| Role | Default agent | Does |
|---|---|---|
| Orchestrator | Claude Code | Picks the next task from `docs/PLAN.md`, starts each step, updates status. |
| Writer | Claude Code | Writes the task spec and the acceptance tests. |
| Implementer | AGY | Checks the spec, writes the code, runs every test (database tests included), writes the handoff. |
| Reviewer | Claude Code | Reviews the diff against the requirements, runs the task's own tests, writes the review. |
| Owner | Raphael (human) | Approves the gates in section 6. |

The implementer and the reviewer of a task are never the same agent.

AGY implements every task, critical ones included (owner, 2026-12-09). **Critical tasks** (`Critical: yes` in the task file) are the ones where a gap in the spec would be most costly: tenant isolation, citation verification, upload validation, usage limits and spending caps, visitor tokens. On these, the spec check also lists the attack and edge cases the spec does not cover, and the writer answers each one by editing the Spec section before implementation starts.

## 3. The task loop

Each task goes through these steps in order. The status in `docs/PLAN.md` and in the task file changes at each step.

1. **Spec** (`spec-ready`). The writer copies `docs/tasks/TEMPLATE.md` to `docs/tasks/T-NNN-slug.md` and fills the Spec section. The writer creates the branch and commits the acceptance tests first. They must fail for the right reason, judged from the failure message (a missing module or name, or a failed assertion). The writer does not write a draft implementation to make them pass.
2. **Spec check** (`in-progress`). The implementer reads this file, the task file and the spec sections it cites, then fills the Spec check section: questions, contradictions, or `No questions`. On a `Critical: yes` task it also lists the attack and edge cases the spec does not cover. The writer answers by editing the Spec section, not in chat. No code is written before this step is closed.
3. **Implementation** (`ready-for-review`). The implementer writes the code on the task branch, runs every command listed under Verification, and fills the Handoff section with the real output.
4. **Review** (`approved` or `changes-requested`). The reviewer works from the files, not from the handoff text: reads `git diff main...HEAD`, checks the command output in the Handoff, runs the task's own tests and any live test that needs a real key, and fills the Review section requirement by requirement.
5. **Rework**. At most two rounds. If the task is not approved after the second round, set status `blocked`, write why in the task file, and stop for the owner.
6. **Merge** (`done`). The orchestrator opens the pull request. It is merged with squash when CI is green and the gates in section 6 allow it.

One task per session. Start a new session for each step that changes role, and re-read the task file instead of relying on what was said before.

## 4. Rules for the implementer

- Build exactly what the task asks for. A new idea goes in the Handoff under Notes, not in the code.
- Do not edit, delete, skip or weaken an acceptance test. If a test looks wrong, stop and say so in the Handoff.
- Do not change `docs/spec/*` or `docs/decisions.md`. Propose the change in the Handoff.
- Add tests for any branch, parser or limit you introduce that the acceptance tests do not cover.
- Every limit and threshold is read from configuration (`docs/spec/architecture.md`, section 9). No magic numbers in code.
- Paste the tail of the real command output in the Handoff. "All tests pass" without output is not a handoff.

## 5. Rules for the reviewer

- Review against requirement IDs. For each one: `pass` or `fail`, with the evidence (file and line, or command output).
- Run the task's own tests and its live tests yourself, and read the full-suite output in the Handoff. CI is the independent check of the whole suite: do not merge without it green.
- Classify each finding: `blocker` (requirement not met, security or data-isolation risk, failing check), `major` (wrong on an edge case, missing test for new logic), `minor` (style, naming). Only blockers and majors send the task back.
- Check what the diff should not contain: unrelated changes, secrets, new dependencies not named in the task, hard-coded limits, model output rendered as HTML.
- Do not fix the code yourself. Write the finding and send it back.

## 6. Owner gates

Stop and wait for the owner before any of these:

- Closing a milestone. Write the milestone summary in `docs/PLAN.md` first.
- Any change to `docs/spec/requirements.md`, to a limit or a spending cap.
- Anything involving secrets, API keys, paid providers, DNS, the VPS, or the deploy job in CI.
- Adding a dependency whose license is not MIT, BSD, Apache-2.0, ISC or PostgreSQL, when it is a direct dependency or reaches the runtime image; a transitive build-only dependency under MPL-2.0, BlueOak-1.0.0, CC0 or CC-BY needs no gate but is listed in a decision.
- Deleting data, rewriting Git history, or force-pushing.
- Every merge to `main` once the deploy secrets exist in the repository, because a merge then deploys to production.
- A task that is `blocked`.

Before the deploy secrets exist, an approved task with green CI may be merged without waiting.

## 7. Repository conventions

- Everything is in English: code, comments, commits, pull requests and docs.
- Never work on `main`. One branch per task: `feat/T-012-hybrid-search`, `fix/T-020-upload-limit`, `docs/...`, `chore/...`.
- Small commits, Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`). Put the task ID in the pull request title: `feat: hybrid search (T-012)`.
- Pull request body in three lines: what, why, how to test.
- No secrets in Git or in images. `.env` is ignored; `.env.example` lists every key without values. Never bypass the gitleaks hook with `--no-verify`.
- `apps/web/AGENTS.md` is generated by Next.js. Follow it and commit it as it is.

## 8. Commands

Run from the directory shown. These are the same checks CI runs.

| Where | Command | Purpose |
|---|---|---|
| `apps/api` | `uv sync --locked` | Install dependencies |
| `apps/api` | `uv run ruff check .` | Lint |
| `apps/api` | `uv run ruff format --check .` | Formatting |
| `apps/api` | `uv run python -m app.migrate` | Apply migrations |
| `apps/api` | `uv run python -m app.ingest reembed <tenant-slug>` | Re-embed all chunks of a tenant (`R-ING-05`) |
| `apps/api` | `uv run python -m app.golden_check ../../eval/golden/<tenant>.jsonl --pdf-dir <dir>` | Check a golden set (`R-EVL-02`) |
| `apps/api` | `uv run --env-file ../../.env python -m app.seed --estimate` | Prepare showcase PDFs, run `golden_check`, and estimate paid indexing cost (`R-ING-06`, D-027; downloads ~123 MB from faa.gov, US$ 0, touches no database) |
| `apps/api` | `uv run --env-file ../../.env python -m app.seed --data-dir ../../data` | **Paid** — seed both showcase tenants and index on the paid embedding key (`R-ING-06`, D-017; on Windows `DATA_DIR` comes from `--data-dir`; orchestrator runs only after the owner approves `--estimate`; pass `--retry-failed` to retry failed/processing documents; stop the `api` service first, `docker compose stop api`, because its worker also indexes pending documents, D-037) |
| `apps/api` | `uv run --env-file ../../.env python -m app.eval run <tenant> [--limit N]` | **Paid** — run a showcase tenant's golden set through the pipeline and two judges, writing `eval/results/<date>-<tenant>.json` and `.md`; a run that fails after some items writes them to `<date>-<tenant>-partial.json` and `.md` instead (`R-EVL-03..07`, D-028; uses paid `judge-gemini`, and the paid answer slot when free slots rest; orchestrator runs only with the owner's approval) |
| `apps/api` | `uv run --env-file ../../.env python -m app.accent_check <tenant> --max-paid-usd <USD> --interval-seconds <S>` | Diagnostic — compare retrieval rank and similarity with and without accents on a showcase golden set, writing `eval/results/<date>-<tenant>-accents.json` and `.md` (`R-RET-01`, `R-RET-03`; uses the free embedding key first and stops before the next call at `--max-paid-usd`; no answer model or judge) |
| `apps/api` | `uv run pytest` | Tests (database tests need Postgres via `docker compose up -d db` and read `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD` and `EMBED_DIM` from the environment; locally: `uv run --env-file ../../.env.test pytest`; `.env.test` holds only the local test Postgres credentials and no API key, and is ignored by Git) |
| `apps/api` | `CROSSCHECK_LIVE_TESTS=1 uv run --env-file ../../.env pytest tests/test_answer_live.py` | Live answer-contract tests on free slots only (`R-ANS-08`, `R-LNG-01`) and the embedding-order test on the free embedding key (`R-LLM-05`; on Windows set `CROSSCHECK_LIVE_TESTS=1` first; ~4 to 8 answer calls + 3 embedding calls, US$ 0; not run by CI) |
| `apps/web` | `npm ci` | Install dependencies |
| `apps/web` | `npm run lint` | Lint |
| `apps/web` | `npm run typecheck` | Types |
| `apps/web` | `npm run build` | Production build |
| `apps/web` | `npm run test:e2e` | Browser tests with Playwright (T-030): starts `next dev` on port 3100 and a fake API on 3101; every `/v1` call is answered in the browser or by the fake API, US$ 0. Needs Chromium once: `npx playwright install chromium` |
| repo root | `docker compose up --build` | Run the whole stack locally |

When a task adds a command (seed, eval, browser test), it also adds a row here.
