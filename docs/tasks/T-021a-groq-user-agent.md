# T-021a — Provider requests carry the app's own User-Agent

- **Status:** approved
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

Round 1, on commit `e48d6a0` (spec and acceptance tests `c5735bc`, base `6c91f0e`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-01` (and T-021a spec) | pass | `USER_AGENT = "crosscheck/0.1.0"` is defined at `apps/api/app/providers.py:31-32` matching `version = "0.1.0"` in `apps/api/pyproject.toml:3` (`test_the_user_agent_matches_the_package_version` passed locally). `urllib_transport` (`apps/api/app/providers.py:127-133`) merges `"User-Agent": USER_AGENT` after caller `headers` on every request, with no provider-specific branching or hard-coded provider URLs. Both answer generation (`ProviderLayer._attempt`, `:446-451`) and embeddings (`ProviderLayer._embed_call`, `:554-559`) call `self.transport`, which defaults to `urllib_transport` (`:329`), and no other HTTP calls exist in `app/providers.py`. Offline `urllib.request.build_opener()` + `HTTPHandler.do_request_()` probes confirmed `User-Agent: crosscheck/0.1.0` suppresses urllib's default `Python-urllib/3.12` on `/chat/completions` and `/embeddings` (both direct `urllib_transport` and `ProviderLayer.generate` / `embed_query` / `embed_documents`), preserves `Authorization`, `Content-Type: application/json`, and the JSON body, and overrides caller-supplied `user-agent` / `USER-AGENT` keys regardless of case. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git show --stat c5735bc e48d6a0`, and `git diff c5735bc..HEAD -- apps/api/tests/ docs/spec/ docs/decisions.md apps/api/pyproject.toml apps/api/uv.lock .env.example` (empty): implementation commit `e48d6a0` changed only `apps/api/app/providers.py` (+3/-1 lines), `docs/PLAN.md` (status), and this task file; no acceptance test was edited, deleted, skipped, or weakened; no secrets; no new dependencies; no changes to `docs/spec/*`, `docs/decisions.md`, or `.env.example`; no hard-coded limits; no HTML rendering; and all out-of-scope items (403 classification, retries, cooldown, `tests/test_answer_live.py`, `app/turnstile.py`) are untouched. The T-024 status update (`approved` -> `done` in `docs/PLAN.md` and `docs/tasks/T-024-answer-contract.md`) is orchestrator housekeeping in `c5735bc`.

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
42 files already formatted

repo root> uv --directory apps/api run pytest tests/test_transport_user_agent.py tests/test_providers.py tests/test_providers_unit.py -v
FAILED tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent
FAILED tests/test_transport_user_agent.py::test_the_user_agent_is_never_urllib_default
2 failed, 90 passed in 1.45s
(test_the_user_agent_matches_the_package_version and all 89 tests in test_providers.py and test_providers_unit.py passed; the 2 failures hit the sandbox HTTP proxy on 127.0.0.1 with 400 "Direct IP access is not allowed")

repo root> uv --directory apps/api run pytest -q
2 failed, 461 passed, 2 skipped, 1 warning, 136 errors in 6.09s
(2 failed are the same 127.0.0.1 proxy-blocked tests above; 2 skipped are test_answer_live.py; all 136 errors are db fixture setup failures for missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 461 + 2 + 136 = 599, plus 2 skipped = 601 total, matching the implementer's run)

# Offline urllib.request.build_opener() + HTTPHandler.do_request_() probes (zero sockets):
Probe 1: ('https://api.groq.com/openai/v1/chat/completions', 'POST', {'Content-Length': '14', 'Host': 'api.groq.com', 'Authorization': 'Bearer test-key', 'Content-Type': 'application/json', 'User-Agent': 'crosscheck/0.1.0'}, {'model': 'm'})
Probe 2: ('https://generativelanguage.googleapis.com/v1beta/openai/embeddings', 'POST', {'Content-Length': '51', 'Host': 'generativelanguage.googleapis.com', 'Content-Type': 'application/json', 'User-Agent': 'crosscheck/0.1.0'}, {'input': ['Qual o horário da clínica?']})
Probe 3: ('https://example.com/v1', 'POST', {'Content-Length': '2', 'Host': 'example.com', 'User-Agent': 'crosscheck/0.1.0', 'Content-Type': 'application/json'}, {})
ALL PROBES OK

# ProviderLayer default-transport probe (generate, embed_query, embed_documents):
OK https://a.example/v1/chat/completions -> User-Agent=crosscheck/0.1.0
OK https://embed.example/v1/embeddings -> User-Agent=crosscheck/0.1.0
OK https://embed.example/v1/embeddings -> User-Agent=crosscheck/0.1.0
```

**Checks not run directly by the reviewer (headless mode).** AGY's sandbox routes `urllib.request.urlopen` through an HTTP proxy that rejects `http://127.0.0.1:<port>` with `400 Direct IP access is not allowed`, and cannot start Postgres or read `.env`. The 2 local-HTTP-server tests in `apps/api/tests/test_transport_user_agent.py` and the 136 Postgres tests (`599 passed, 2 skipped, 1 warning in 17.84s` in the handoff) were judged from the implementer's output, corroborated locally by the exact test count (`461 + 2 + 136 = 599`) and the offline `build_opener()` + `HTTPHandler.do_request_()` probes above. GitHub Actions CI job `API` provides the independent unproxied and live-Postgres execution gate before merge, and the orchestrator runs the post-merge live T-024 check on both free slots (US$ 0).

**Findings.** None.

**Verdict.** approved

## Live check after the fix (orchestrator, 2026-12-09)

T-024 live test on commit `e48d6a0` plus review, free slots only, US$ 0 (`CROSSCHECK_LIVE_TESTS=1 uv run --env-file ../../.env pytest tests/test_answer_live.py -v`):

```
test_injection_in_chunk_does_not_override_rules[free-gemini] PASSED
test_injection_in_chunk_does_not_override_rules[free-groq] PASSED
test_cross_language_question_uses_question_language[free-gemini] PASSED
test_cross_language_question_uses_question_language[free-groq] PASSED
4 passed in 4.78s
```

`free-groq` answers again (before the fix: `error`, HTTP 403 on every call). The cross-language case did not fail on either slot in this run, so there is no failed answer to keep (owner rule: keep it here if it fails).
