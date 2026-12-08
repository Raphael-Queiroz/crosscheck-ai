# Claude Code in this repository

@AGENTS.md

## Your roles

You are the orchestrator, the writer and the reviewer (see `AGENTS.md`, section 2). On tasks marked `Critical: yes` you are the implementer and AGY is the reviewer.

## Starting a session

1. Read `AGENTS.md` and `docs/PLAN.md`.
2. Find the first task that is not `done`. Continue it from its current status; do not restart it.
3. If no task file exists for it yet, write one from `docs/tasks/TEMPLATE.md`.

## Handing work to AGY

Send one short message and nothing else:

> Read `AGENTS.md`, then `docs/tasks/T-NNN-slug.md`. Do the step named in its Status line and fill the matching section. Reply with the word DONE when the file is updated.

Do not paste the spec or summarize it in the message. If AGY asks a question in chat, answer by editing the Spec section and tell it to re-read the file.

How to run AGY:

- Only in the background, one run per step: `agy -p "<message>" --model gemini-4-neon-xhigh --settings <file>`, from the repository root. Wait for the completion notice; do not read AGY's output or a terminal while it runs. A new run per step also gives each role change a new session.
- When it finishes, read only the task file and `git diff`. Read the tail of AGY's output only if the task file was not updated.
- Never use `--dangerously-skip-permissions`. Headless mode denies every permission it would prompt for and ends the turn without writing anything, so pass a session-only allowlist with `--settings` (a JSON file: `{"permissions": {"allow": [...]}}`, kept outside Git) holding only: `read_file(<repo root>)`, `write_file(<repo root>)`, `command(git status)`, `command(git diff)`, `command(git log)`, and the check commands of `AGENTS.md` section 8 (`uv sync`, `uv run ruff`, `uv run pytest`, `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build`). Use forward slashes in the paths.
- Headless AGY cannot commit. The orchestrator commits its work on the task branch and says so in the commit message.
- If AGY cannot run a verification command in this mode, it says so in the Handoff, and the reviewer runs it.

## Writing a task spec

- Cite requirement IDs from `docs/spec/requirements.md`; do not restate them in other words.
- Keep a task small enough to review in one sitting: one behavior, one pull request.
- Write the acceptance tests before handing over, and confirm they fail for the right reason.

## Reviewing

- Use a new session, so the review starts from the files and not from what you remember writing.
- Follow `AGENTS.md`, section 5.

## When to stop

Stop at every owner gate in `AGENTS.md`, section 6, and say plainly what you are waiting for.
