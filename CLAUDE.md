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

## Writing a task spec

- Cite requirement IDs from `docs/spec/requirements.md`; do not restate them in other words.
- Keep a task small enough to review in one sitting: one behavior, one pull request.
- Write the acceptance tests before handing over, and confirm they fail for the right reason.

## Reviewing

- Use a new session, so the review starts from the files and not from what you remember writing.
- Follow `AGENTS.md`, section 5.

## When to stop

Stop at every owner gate in `AGENTS.md`, section 6, and say plainly what you are waiting for.
