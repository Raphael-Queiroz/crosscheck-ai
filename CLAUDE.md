# Working rules for Claude Code

These rules apply to this repository and to every project created from it.

## Language

- Everything is in English: code, comments, commits, pull requests, README and docs.

## Branches and commits

- Never work directly on `main`. Use one branch per pull request, with a short name (`chore/baseline`, `feat/api-health`).
- Keep commits small and follow Conventional Commits (`feat:`, `fix:`, `docs:`, `test:`, `chore:`).

## Pull requests

- Describe each pull request in three lines: what, why, how to test.
- Merge with squash, and only when CI is green.

## Secrets

- No secrets in Git or in container images. Secrets live only in `.env` (ignored by Git) and in the server's environment variables.
- `.env.example` lists the keys without values. Add a key there whenever the code starts reading a new one.
- Run `pre-commit install` once after cloning. The gitleaks hook then blocks commits that contain secrets. Never bypass it with `--no-verify`.

## Scope

- Do only what the pull request asks for. A new idea becomes a note, not code.
- Stop at the end of each pull request and wait for review.
