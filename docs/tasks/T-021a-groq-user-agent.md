# T-021a — Provider requests carry the app's own User-Agent

- **Status:** ready-for-review
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `fix/T-021a-groq-user-agent`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Every request of the provider layer leaves with the header `User-Agent: crosscheck/0.1.0`, so Groq accepts it and the `free-groq` slot works.

**Why.** Defect found in T-024 (owner approval to fix, 2026-12-09). `urllib_transport` (T-021) sends urllib's default `User-Agent: Python-urllib/3.x`. Groq's Cloudflare answers that with `403 error code: 1010`; the same key gets 200 with any other User-Agent (probe by the orchestrator). The layer treats 403 as an unusable answer, so `free-groq` has failed on every call, and the T-024 live test failed on that slot. Gemini accepts the default, so the fault went unseen.

**Requirements covered.**
- `R-LLM-01` (the free slots take turns: a slot that always fails breaks it)

**Read first.**
- `apps/api/app/providers.py`: `urllib_transport`, and its callers `ProviderLayer._attempt` and `ProviderLayer._embed_call`.
- `apps/api/tests/test_providers_unit.py`: the existing transport tests.

**What to build.**
- `apps/api/app/providers.py`: a module constant `USER_AGENT = "crosscheck/0.1.0"` (the version in `apps/api/pyproject.toml`), sent by `urllib_transport` on every request. Answers and embeddings both go through `urllib_transport`, so one change covers both. Nothing else changes.

**Acceptance tests.** `apps/api/tests/test_transport_user_agent.py` (no database; a local HTTP server on `127.0.0.1`, no outside network).
- `test_a_request_leaves_with_the_app_user_agent` — the header the server receives is `crosscheck/0.1.0`, with the authorization and JSON body intact.
- `test_the_user_agent_is_never_urllib_default` — the received header does not start with `Python-urllib`.
- `test_the_user_agent_matches_the_package_version` — `USER_AGENT` ends with the `version` of `pyproject.toml`.

**Verification.** From `apps/api`:
- `uv run --env-file ../../.env pytest` — every test passes.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- After merge, the orchestrator runs the T-024 live test (`AGENTS.md` section 8) on both free slots, US$ 0.

**Out of scope.** Any other change to the provider layer (how 403 is classified, retries, cooldown). The T-024 live test itself.

## Spec check (implementer, before any code)

No questions (the implementer wrote the spec).

## Handoff (implementer)

**What changed.**
- `apps/api/app/providers.py` — constant `USER_AGENT = "crosscheck/0.1.0"` with a one-line reason; `urllib_transport` adds `User-Agent: USER_AGENT` to every request (answers and embeddings).
- `apps/api/tests/test_transport_user_agent.py` — the acceptance tests (written before the fix; they failed with `ImportError: cannot import name 'USER_AGENT'`).

**Verification output.** From `apps/api`, Postgres up:
- `uv run --env-file ../../.env pytest -q`
  ```
  599 passed, 2 skipped, 1 warning in 17.84s
  ```
  (the 2 skipped are the T-024 live tests)
- `uv run ruff check .` and `uv run ruff format --check .`
  ```
  All checks passed!
  42 files already formatted
  ```

**Deviations from the spec.** None.

**Notes.** The header is set after the caller's headers, so a caller cannot replace it; no caller passes one today. The live check on Groq runs after merge (orchestrator, free slots, US$ 0).

## Review (reviewer)
