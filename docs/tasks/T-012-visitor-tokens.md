# T-012 — Tenant resolution, visitor tokens, Turnstile

- **Status:** ready-for-review
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-012-visitor-tokens`
- **Rework rounds:** 0
- **Depends on:** T-011

## Spec (writer)

**Goal.** A visitor gets a signed token only after a Turnstile check passes. Tenant-scoped routes accept a request only with a valid token, resolve the public key to a tenant, and run their queries inside that tenant's row-level security context. The first such route, `GET /v1/assistants/{key}`, returns the assistant's public configuration.

**Requirements covered.**
- `R-ABU-01` — token only after a passing Turnstile check; calls without a token, with a forged token and with a failed challenge are rejected. The question and upload routes do not exist yet (T-026, T-033); they must use the dependency built here.
- `R-WID-03` — the API part: the token is returned in the body and read from the `Authorization` header; no response sets a cookie. The second-origin browser test is T-036.
- `R-ABU-03` — the helper only: `hash_ip` with a keyed hash whose key changes every day, because `visitor.ip_hash` is `not null`. Per-IP limits and the review check of trusted proxy headers are T-040.

**Read first.** `docs/spec/architecture.md` sections 3, 5 (step 1), 6 and 9 (`SESSION_SECRET`, `TURNSTILE_*`); `apps/api/app/main.py`, `config.py`, `tenancy.py`, `migrations/0002_row_level_security.sql`; the acceptance tests below.

**What to build.**

1. **`apps/api/app/visitors.py`**
   - `issue_token(visitor_id: UUID, secret: str, issued_at: int) -> str` returns `v1.<visitor id>.<issued at>.<signature>`; the signature is HMAC-SHA256 with `secret` over `v1.<visitor id>.<issued at>`, hex.
   - `verify_token(token: str, secret: str) -> UUID | None`: exactly four parts, version `v1`, a UUID, an integer `issued_at`, and a signature that matches under `hmac.compare_digest`. Anything else returns `None`; it never raises.
   - `hash_ip(ip: str, secret: str, day: date) -> str`: HMAC-SHA256 of `ip` under a day key derived from `secret` and the UTC date (HMAC of `ip-hash:<YYYY-MM-DD>` under `secret`), hex. The clear IP is never stored.
   - The token has no expiry: the architecture defines no TTL key, and adding one is an owner gate. Rotating `SESSION_SECRET` invalidates every token; deleting a visitor invalidates theirs (item 4).
2. **`apps/api/app/turnstile.py`**: `verify_turnstile(secret: str, token: str, remote_ip: str | None) -> bool` posts the form fields `secret`, `response` and, when given, `remoteip` to `https://challenges.cloudflare.com/turnstile/v0/siteverify` with `urllib.request` (no new dependency; the module imports `urlopen` by name so tests can replace it) and a module constant timeout, as `db.CONNECT_TIMEOUT_SECONDS` already does. It returns `True` only when the JSON answer has `"success": true`. Any network error, timeout or unreadable answer returns `False` (fail closed).
3. **Settings.** Add `session_secret: str` and `turnstile_secret: str` (both required). Add `SESSION_SECRET` and `TURNSTILE_SECRET` to `.env.example`, empty, with a comment: development and CI use Cloudflare's documented test secrets (`1x0000000000000000000000000000000AA` always passes, `2x0000000000000000000000000000000AA` always fails); the real keys come in M5. `TURNSTILE_SITE_KEY` is for the web app and is added by the task that renders the widget (T-030). `docker-compose.yml` passes both keys to `api` from `.env` with `${KEY:?…}`. The CI job `API` gets test values for both.
4. **Routes in `apps/api/app/main.py`.**
   - `POST /v1/visitors`, body `{"turnstile_token": str}` with a minimum length of 1 (an empty or missing token is a 422 and Cloudflare is not called). Calls `verify_turnstile(settings.turnstile_secret, token, client_ip)` by a name imported into `main`, so tests can replace it. On `False`: 403, no visitor created. On `True`: insert a `visitor` with `ip_hash = hash_ip(client_ip, settings.session_secret, today UTC)` and return **201** `{"visitor_token": …}` with `issued_at` = current Unix seconds. `client_ip` is `request.client.host` (shortcut: behind the proxy chain this is the proxy's address; T-040 decides which forwarded header to trust).
   - A dependency `require_visitor` reads `Authorization: Bearer <token>`, verifies it with `settings.session_secret`, and checks that the visitor row still exists. Any failure is **401** with `WWW-Authenticate: Bearer`. It runs before the key is resolved, so an unknown key without a token is 401, not 404.
   - A dependency `tenant_connection(key)` opens a connection with `settings.database_url` (the `app` role), calls `resolve_tenant(key)`, answers **404** when it returns null (unknown key or expired sandbox, no difference visible), otherwise calls `set_tenant` and yields the connection for the request. Every tenant-scoped route uses both dependencies.
   - `GET /v1/assistants/{key}` returns exactly `{"name", "locale", "suggested_questions", "notices"}`: `name` and `default_locale` from `tenant`, the two lists from `modules` (empty when absent), read through the tenant connection, so row-level security decides what it can see. Nothing else from the tenant row (`public_key`, `allowed_origins`, `llm_profile`, ids) is returned.
   - No route sets a cookie.

**Acceptance tests.** `apps/api/tests/test_visitors.py`, committed before implementation; `tests/test_health.py` is updated in the same commit to build `Settings` with the two new fields.
- Token: `test_token_round_trip`, `test_tampered_or_malformed_tokens_are_rejected[…]` (10 cases), `test_token_signed_with_another_secret_is_rejected`.
- IP hash: `test_ip_hash_is_keyed_and_changes_every_day`.
- Turnstile: `test_turnstile_passes_when_cloudflare_says_success` (URL, fields, timeout), `test_turnstile_fails_when_cloudflare_says_no`, `test_turnstile_fails_closed_when_cloudflare_cannot_be_checked[…]`.
- `R-ABU-01`: `test_a_passing_challenge_issues_a_visitor_token` (also no cookie, `R-WID-03`), `test_a_failed_challenge_issues_no_token_and_creates_no_visitor`, `test_a_missing_challenge_token_is_rejected_without_calling_cloudflare[…]`, `test_assistant_config_without_a_token_is_rejected`, `test_assistant_config_with_a_forged_or_malformed_token_is_rejected[…]`, `test_a_well_signed_token_for_an_unknown_visitor_is_rejected`, `test_the_token_is_checked_before_the_key`.
- Tenant resolution: `test_assistant_config_returns_only_public_fields`, `test_an_unknown_or_expired_key_is_not_found[…]`.

Confirmed failing for the right reason before implementation: collection stops with `ImportError: cannot import name 'turnstile' from 'app'`.

**Verification.** From `apps/api`, with Postgres and the T-010 keys: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` — all pass. With the stack up (`docker compose up --build`) and `TURNSTILE_SECRET` set to the always-pass test secret: `POST /v1/visitors` with `{"turnstile_token": "XXXX.DUMMY.TOKEN.XXXX"}` returns 201 and a token (this one call does reach Cloudflare's test endpoint); with the always-fail secret it returns 403.

**Headless mode (reviewer).** As in T-011: AGY reviews the diff, runs ruff and the non-database tests, and judges the database run the orchestrator pastes.

**Out of scope.** Limits and counters (T-040, T-041), trusted proxy headers (T-040), the messages and sandbox routes (T-026, T-033), the widget and its Turnstile rendering (T-030), the `frame-ancestors` header (T-031), the second-origin browser test (T-036), structured logs with `tenant_id` (T-026).

## Spec check (implementer, before any code)

No questions. The implementer is also the spec author on this critical task; the independent read is AGY's review.

## Handoff (implementer)

**What changed.**
- `apps/api/app/visitors.py` — `issue_token`, `verify_token` (never raises; `hmac.compare_digest`), `hash_ip` (day key derived from `SESSION_SECRET` and the UTC date).
- `apps/api/app/turnstile.py` — `verify_turnstile` over `urllib.request`, 5 s module timeout, fails closed on `OSError` (network, timeout) and `ValueError` (bad JSON), and on any answer that is not a JSON object with `success: true`. Logs no secret.
- `apps/api/app/config.py` — `session_secret`, `turnstile_secret`.
- `apps/api/app/main.py` — `POST /v1/visitors` (201 / 403 / 422), `require_visitor` (401 with `WWW-Authenticate: Bearer`; checks the visitor row exists), `tenant_connection` (depends on `require_visitor`, so the token is checked before the key; 404 for unknown or expired keys; `set_tenant`), `GET /v1/assistants/{key}` (four public fields).
- `.env.example` — `SESSION_SECRET`, `TURNSTILE_SECRET` with the test-secret comment. `docker-compose.yml` — both passed to `api`. `.github/workflows/ci.yml` — test values for both in the `API` job.
- `apps/api/tests/test_health.py` — `Settings` built with the two new fields (writer's commit).

**Verification output.** Throwaway `pgvector/pgvector:0.8.7-pg18`, the T-010 keys set.
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 16 files already formatted
apps/api> uv run pytest -q             -> 120 passed in 5.21s
```
Stack (`docker compose -p t012` with a throwaway env file and an override that moves `api` to port 18000 and unpublishes `db`, because the owner's own stack holds 5432 and 8000):
```
TURNSTILE_SECRET=1x…AA  POST /v1/visitors {"turnstile_token":"XXXX.DUMMY.TOKEN.XXXX"}
  -> {"visitor_token":"v1.577a86db-bb66-46cf-aacb-bbb937d7c462.1796780290.<sig>"} [201]
TURNSTILE_SECRET=2x…AA  same call -> {"detail":"challenge_failed"} [403]
GET /v1/assistants/pk_x without a token -> HTTP/1.1 401 Unauthorized, www-authenticate: Bearer, no set-cookie
```
These two calls reached Cloudflare's real siteverify endpoint with its public test secrets.

**Deviations from the spec.** None.

**Notes.**
- The token has no expiry (spec item 1). If the owner wants one, it needs a new configuration key (owner gate).
- `require_visitor` and `tenant_connection` each open a connection: two per tenant-scoped request. Fine at demo traffic; a pool would be a new dependency.
- `hash_ip` gets `request.client.host`, which is the proxy's address once `web` forwards to `api`; T-040 must choose the trusted forwarded header before per-IP limits mean anything.
- Reviewer, please look first at: `verify_token` (every malformed shape returns `None`; constant-time comparison), the dependency order (token before key, so key existence does not leak without a token), and fail-closed `verify_turnstile`.

## Review (reviewer)
