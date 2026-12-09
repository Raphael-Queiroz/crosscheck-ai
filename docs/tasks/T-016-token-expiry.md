# T-016 — Visitor token expiry

- **Status:** in-progress (implementation)
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-016-token-expiry`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A visitor token stops working `VISITOR_TOKEN_TTL_HOURS` after it was issued. Tenant-scoped routes answer `401` with `WWW-Authenticate: Bearer` to an expired token, so the widget runs Turnstile again (D-019).

**Requirements covered.**
- `R-ABU-01` — "valid token" now includes "not expired".
- `D-019` and `docs/spec/architecture.md` sections 6 and 9 (`VISITOR_TOKEN_TTL_HOURS`, default 24).

**Read first.** `docs/tasks/T-012-visitor-tokens.md` (token format and routes), `apps/api/app/visitors.py`, `apps/api/app/config.py`, `apps/api/app/main.py` (`require_visitor`).

**What to build.**
1. `Settings.visitor_token_ttl_hours: int`, required, refused when not positive.
2. `verify_token(token, secret, *, max_age_seconds: int | None = None, now: int | None = None)`. Without `max_age_seconds` it behaves as in T-012. With it, a token is valid only while `now - issued_at < max_age_seconds` (`now` defaults to the current Unix time). The signature is checked first; an expired token returns `None` like any other invalid token, and the function still never raises.
3. `require_visitor` passes `max_age_seconds = settings.visitor_token_ttl_hours * 3600`.
4. `VISITOR_TOKEN_TTL_HOURS` in `.env.example` (value `24`, with a comment), passed to `api` in `docker-compose.yml` with `:?`, and set to `24` in the CI `API` job.

**Acceptance tests.** Written by the writer in `apps/api/tests/test_visitors.py`, under "T-016":
- `test_a_token_younger_than_the_max_age_is_accepted`, `test_a_token_at_or_past_the_max_age_is_rejected[…]` (boundary: exactly the max age is expired), `test_a_forged_token_is_rejected_even_when_young` — the helper.
- `test_an_expired_token_gets_a_401_on_a_tenant_route`, `test_a_recent_token_of_the_same_visitor_still_works`, `test_the_ttl_comes_from_settings` — the route.
- `test_a_ttl_that_is_not_positive_is_refused[0, -1]` — configuration.
- The existing `Settings(...)` calls in `test_visitors.py` and `test_health.py` now pass `visitor_token_ttl_hours`; `test_env_example.py` picks up the new key by itself.

Before the change: 28 failed, 124 passed. The failures are `Extra inputs are not permitted` for `visitor_token_ttl_hours` (23) and `verify_token() got an unexpected keyword argument 'max_age_seconds'` (5). The two `not positive` cases pass for the wrong reason until the field exists (the extra-field error is also a `ValueError`); the reviewer checks them after the change.

**Verification.** From `apps/api` with a throwaway Postgres and the T-010 keys: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` — all pass.

**Out of scope.** Refreshing a token without Turnstile; storing an expiry in the database; the widget side (M3).

## Spec check (implementer, before any code)

No questions. Writer and implementer are the same agent on this critical task (`AGENTS.md`, section 2); AGY reviews.

## Handoff (implementer)

## Review (reviewer)
