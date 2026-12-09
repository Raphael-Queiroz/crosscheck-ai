# Claude Code in this repository

@AGENTS.md

## Your roles

You are the orchestrator, the writer and the reviewer (see `AGENTS.md`, section 2). AGY implements every task, critical ones included (owner, 2026-12-09).

## Starting a session

1. Read `AGENTS.md` and `docs/PLAN.md`.
2. Find the first task that is not `done`. Continue it from its current status; do not restart it.
3. If no task file exists for it yet, write one from `docs/tasks/TEMPLATE.md`.

## Handing work to AGY

Send one short message and nothing else:

> Read `AGENTS.md`, then `docs/tasks/T-NNN-slug.md`. Do the step named in its Status line and fill the matching section. Reply with the word DONE when the file is updated.

When the step is implementation, add one line to that message (owner, 2026-12-09):

> Implementer tests that touch the database use the test Postgres (the `db` fixture), not a fake database that compares SQL text.

Do not paste the spec or summarize it in the message. If AGY asks a question in chat, answer by editing the Spec section and tell it to re-read the file.

How to run AGY:

- Only in the background, one run per step: `agy -p "<message>" --model gemini-4-neon-xhigh --settings <file>`, from the repository root. Wait for the completion notice; do not read AGY's output or a terminal while it runs. A new run per step also gives each role change a new session.
- When it finishes, read only the task file and `git diff`. Read the tail of AGY's output only if the task file was not updated.
- Never use `--dangerously-skip-permissions`. Headless mode denies every permission it would prompt for and ends the turn without writing anything, and its commands run in a terminal sandbox with no network and no write access outside the workspace. Pass a session-only settings file with `--settings` (JSON `{"permissions": {"allow": [...], "deny": [...]}}`, kept outside Git; forward slashes in paths; deny wins over allow). Grant per task the least it needs:
  - **Files:** `read_file` and `write_file` only on the folders the task touches. Always deny `read_file(<repo root>/.env)` and `write_file(<repo root>/.env)`.
  - **Git:** `command(git status)`, `command(git diff)`, `command(git log)`.
  - **Tests:** `read_file(<repo root>/.env.test)`, `command(regex:(Set-Location apps/api; )?uv run --env-file ../../.env.test pytest( [^;&|]*)?)` and `read_url(127.0.0.1)`, so AGY runs the database tests itself. `.env` stays denied. The `[^;&|]` class keeps another command from being chained after an allowed one: a command rule matches the whole chained line, and only the sandbox's file rules stopped `; Get-Content ../../.env` in the trial.
  - Tested on 2026-12-09 in a throwaway copy with a fake `.env`: the database tests ran (54 passed), and a chained `Get-Content ../../.env` was refused by the sandbox. AGY retries a command that fails in the sandbox outside it, where the sandbox's file and network rules do not apply; a rule that allows chaining would then let it read `.env`.
  - **Checks:** the commands of `AGENTS.md` section 8 the task needs (on Windows a command rule must match the whole line, so use `command(regex:...)` where arguments vary).
  - **Dependencies, default list:** `command(regex:uv sync --locked( .*)?)`, `command(regex:npm ci( .*)?)`, plus `read_url(pypi.org)`, `read_url(files.pythonhosted.org)`, `read_url(registry.npmjs.org)` (these open the sandbox's network to those hosts only) and `write_file` on the uv and npm cache folders (`uv cache dir`, `npm config get cache`).
  - **Dependencies, extended list:** add `command(regex:uv (add|lock)( .*)?)` and `command(regex:npm install( .*)?)` only when the task names a new dependency.
  - Tested on 2026-12-08 in a throwaway copy with a fake `.env`: `uv sync --locked` and `npm ci` worked, another domain was refused, and `.env` could be read neither by AGY's file tool nor by a shell command.
- The sandbox is not a guarantee (owner, 2026-12-09). `pytest` runs code AGY wrote, and when a command runs outside the sandbox that code reaches `.env` and the network. A deny rule `unsandboxed(*)` in `--settings` does not stop this: in the trial of 2026-12-09 AGY retried a chained command outside the sandbox and printed the fake `.env`; `agy --help` offers no other switch for it. In every review, search AGY's diff, tests included, for code that reads environment files or opens network connections beyond what the task asks for, and treat any as a blocker.
- Owner decision for this project only, not for other projects (2026-12-09): AGY runs on the owner's personal account and is trusted. The owner accepts the risk that it reaches `.env` outside the sandbox; no separate Windows user, `.env` stays in the repository, and the keys are not rotated (test keys with little money). If AGY needs more permissions, grant them in that run's settings file only, and say so in the report to the owner. Never use `--dangerously-skip-permissions`.
- Headless AGY cannot commit. The orchestrator commits its work on the task branch and says so in the commit message.
- If AGY cannot run a verification command in this mode, it says so in the Handoff, and the reviewer runs it.

## Shared machine

Added by the owner (2026-12-09): this computer is shared with another project that runs the same orchestration with its own AGY.

- Start every report to the owner with `[CROSSCHECK]`. If the owner pastes a message that starts with another project's tag, do nothing and say so.
- Keep AGY settings files in `E:/Portfolio/projetos/agy-settings-crosscheck/`, outside the repository, named `crosscheck-agy-T-NNN-<step>.json` (`check`, `impl`, `review`, `rework`). Never rename the file of an AGY that is running.
- When checking whether an AGY is still running, look only at processes with `crosscheck-agy-` in the command line. Any other AGY belongs to the other project: do not wait for it and do not stop it.
- Never stop processes or containers in bulk or by name (`taskkill /IM`, `Stop-Process -Name`, `docker stop $(docker ps -q)`, `docker system prune`, `docker volume prune`). Stop only what this session started, by its ID. `docker compose` run inside this repository is allowed, because it reaches only this project's containers.
- If a port is busy, or a test fails by timeout, stop and tell the owner. Never stop whatever holds the port.

## Writing a task spec

- Cite requirement IDs from `docs/spec/requirements.md`; do not restate them in other words.
- Keep a task small enough to review in one sitting: one behavior, one pull request.
- Write the acceptance tests before handing over, and confirm they fail for the right reason from the failure message. Do not write a draft implementation to validate them (owner, 2026-12-09).

## Secrets and `.env`

Added after a session printed the real `.env` into a transcript (2026-12-08).

- Never print `.env`: no `cat`, `Get-Content`, `type`, `grep`, `Select-String` or any other command whose output shows its values.
- Never test a command that edits `.env` against the real file. Test it on a fake file at an absolute path in a scratch folder, and check the current folder before the command writes anything.
- To check keys, print only their names with `ok` or `EMPTY`.
- `.env.test` (repository root, ignored by Git) is the only environment file AGY may read. It holds the local test Postgres credentials (`DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD`, `EMBED_DIM`) and the non-secret test values CI uses, never an API key. Build it from `.env` with a script that prints only key names. The two role passwords must match `.env`: the test migration sets them on cluster-wide roles.

## Reviewing

- Use a new session, so the review starts from the files and not from what you remember writing.
- Follow `AGENTS.md`, section 5.
- Do not rerun the full suite after AGY: read its output in the Handoff, run only the task's own tests and the live tests that need a real key. CI is the independent check of the whole suite.

## Reports to the owner

Short (owner, 2026-12-09): what changed state, what needs the owner's decision, and the paid spend.

## When to stop

Stop at every owner gate in `AGENTS.md`, section 6, and say plainly what you are waiting for.
