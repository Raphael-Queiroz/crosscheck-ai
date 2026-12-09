# T-012 — Tenant resolution, visitor tokens, Turnstile

- **Status:** approved
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-012-visitor-tokens`
- **Rework rounds:** 1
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

**Rework round 1 (implementer).** Answers each round-1 finding; no existing test was changed. The 8 new tests that cover a defect failed before the fix.
- `major` non-ASCII token → `verify_token` returns `None` for any non-ASCII token before parsing (`visitors.py`); `test_non_ascii_tokens_are_rejected_without_raising[…]` (non-ASCII signature, `²` and `٣` as `issued_at`, non-ASCII id), `test_a_non_ascii_authorization_header_is_a_401`.
- `major` broken HTTP answer → `verify_turnstile` also catches `http.client.HTTPException`; `test_turnstile_fails_closed_on_a_broken_http_answer[IncompleteRead, BadStatusLine]`.
- `major` blank secrets → `Settings` refuses empty or whitespace-only `session_secret` and `turnstile_secret`; `test_blank_secrets_are_refused[…]`.
- `major` stored IP hash → `test_the_stored_ip_hash_is_the_keyed_hash_not_the_ip` reads `visitor.ip_hash` from Postgres.
- `major` untested branches → `test_turnstile_sends_remoteip_only_when_given`, `test_turnstile_requires_success_to_be_literally_true[[] , true, null, {}, 1, "true"]`, `test_turnstile_fails_closed_on_an_unreadable_answer`, `test_assistant_config_of_an_active_sandbox_has_empty_lists`.
- `minor` → `assistant_config` answers 404 when the row is gone and treats JSON `null` lists as empty; the Bearer scheme is case-insensitive (`test_the_bearer_scheme_is_case_insensitive`); every `psycopg.connect` in `main.py` passes `connect_timeout=CONNECT_TIMEOUT_SECONDS`.

Database run for the reviewer (throwaway `pgvector/pgvector:0.8.7-pg18`, the T-010 keys):
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 16 files already formatted
apps/api> uv run pytest -q             -> 142 passed in 6.18s
before the fixes, tests/test_visitors.py -> 8 failed, 46 passed:
  test_non_ascii_tokens_are_rejected_without_raising[<lambda>0]
  test_the_bearer_scheme_is_case_insensitive
  test_blank_secrets_are_refused[-session_secret], [-turnstile_secret], [   -session_secret], [   -turnstile_secret]
  test_turnstile_fails_closed_on_a_broken_http_answer[error0], [error1]
```

## Review (reviewer)

Round 1, on commit `c90217f`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-ABU-01` | fail | Core flow matches spec: `POST /v1/visitors` (`apps/api/app/main.py:58-73`), `require_visitor` (`:80-92`), and `tenant_connection` depending on `require_visitor` (`:95-98`) so the token is verified before key resolution; 120 tests and the live Cloudflare test-secret checks (`1x…AA` -> 201, `2x…AA` -> 403) passed in the implementer's PG 18 / stack runs. Fails on `major` findings 1–3: `verify_token` raises `TypeError` (HTTP 500 instead of 401) on non-ASCII signature bytes (`apps/api/app/visitors.py:29`), `verify_turnstile` does not fail closed on `http.client.HTTPException` (`apps/api/app/turnstile.py:21`), and `Settings` accepts blank `SESSION_SECRET=""` / `TURNSTILE_SECRET=""` (`apps/api/app/config.py:10-11`). |
| `R-WID-03` (API part) | pass | `POST /v1/visitors` returns `{"visitor_token": ...}` in the JSON body (`main.py:73`), `require_visitor` reads `Authorization: Bearer <token>` (`main.py:81,84-85`), and no file under `apps/api/app/` sets a cookie (verified across `apps/api/app/*.py`, `test_a_passing_challenge_issues_a_visitor_token` and `test_assistant_config_returns_only_public_fields` in the PG 18 run, and the stack check). |
| `R-ABU-03` (helper & storage) | fail | `hash_ip` (`visitors.py:34-37`) derives a daily key from `SESSION_SECRET` and `ip-hash:<YYYY-MM-DD>` and HMAC-SHA256 hashes the IP (`test_ip_hash_is_keyed_and_changes_every_day` passed locally); `create_visitor` (`main.py:70`) writes `hash_ip(client_ip, settings.session_secret, now.date())`. Fails on `major` finding 4: no test inspects `visitor.ip_hash` in Postgres after `POST /v1/visitors`, so storing the clear IP would still pass every test. |
| `R-OPS-04` / Settings & config (Spec item 3) | fail | `SESSION_SECRET` and `TURNSTILE_SECRET` are listed empty in `.env.example:24-29` with the Cloudflare test-secret comment (`test_every_setting_is_listed` passed locally), required via `${KEY:?…}` in `docker-compose.yml:34-35`, and set with test values in `.github/workflows/ci.yml:39-41`; `R-TEN-05` static checks (`test_isolation.py`) still pass locally. Fails on `major` finding 3 (`config.py:10-11` accepts empty strings outside Docker Compose). |
| Tenant resolution & `GET /v1/assistants/{key}` (Arch §3, §6; Spec item 4) | fail | `tenant_connection` (`main.py:95-106`) connects as `app`, calls `resolve_tenant(key)` returning uniform 404 for unknown/expired keys, calls `set_tenant`, and yields the transactional connection; `assistant_config` (`main.py:112-123`) queries only `name, default_locale, modules` under RLS and serializes only the four public fields (`AssistantConfig`, `:51-55`). Fails on `major` finding 5 (untested empty-`modules` default / active-sandbox route path and untested `turnstile.py` branches). |

**Diff hygiene.** Checked `git diff origin/main...HEAD` and `git diff 78910d4..c90217f`: acceptance tests in `apps/api/tests/` were not modified during implementation; no real secrets (only Cloudflare's public documented test keys and dummy test strings); no new dependencies (`pyproject.toml` and `uv.lock` untouched); no edits to `docs/spec/*` or `docs/decisions.md`; no hard-coded limits (`TIMEOUT_SECONDS = 5` is a module constant per spec item 2); no HTML rendering; no cookies set.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
16 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py tests/test_migrate.py -v
25 passed, 1 warning in 0.48s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.37s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv run --directory apps/api pytest tests/test_visitors.py -k "round_trip or tampered or another_secret or ip_hash or turnstile" -v
18 passed, 14 deselected, 1 warning in 0.45s

repo root> uv run --directory apps/api pytest -q
48 passed, 1 warning, 72 errors in 1.59s
(all 72 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 48 + 72 = 120 total tests, matching the implementer's PG 18 run)

# Reproducer for Finding 1 (non-ASCII signature in verify_token and ASGI Latin-1 Bearer header):
repo root> verify_token(f"v1.{uuid.uuid4()}.1.\xe9", "secret")
TypeError: comparing strings with non-ASCII characters is not supported

repo root> ASGI GET /v1/assistants/pk_x with header (b"authorization", b"Bearer v1.<uuid>.1.\xe9")
EXCEPTION: TypeError comparing strings with non-ASCII characters is not supported
status: 500, body: b'Internal Server Error'

# Reproducer for Finding 2 (http.client.HTTPException in verify_turnstile):
repo root> verify_turnstile with urlopen raising IncompleteRead / BadStatusLine
BOOM IncompleteRead -> IncompleteRead: IncompleteRead(5 bytes read)
BOOM BadStatusLine -> BadStatusLine: garbage

# Reproducer for Finding 3 (blank secrets accepted by Settings):
repo root> Settings(database_url="postgresql://x/y", session_secret="", turnstile_secret="")
Settings(database_url='postgresql://x/y', session_secret='', turnstile_secret='')
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres, reach Cloudflare, or read `.env` in this sandbox. The 72 database tests (`120 passed in 5.21s`) and the two live Cloudflare `siteverify` stack calls were judged from the implementer's handoff output above; for Round 2, please paste the full `uv run pytest` output (including all new rework tests) against `pgvector/pgvector:0.8.7-pg18`.

**Findings.**
- `major` — `verify_token` raises `TypeError` on non-ASCII signature strings, returning HTTP 500 instead of 401 (`apps/api/app/visitors.py:22,29`, `apps/api/app/main.py:85`). Spec item 1 requires `verify_token` to return `None` and never raise on any malformed input, and `R-ABU-01` / spec item 4 require malformed `Authorization: Bearer` tokens to return 401 with `WWW-Authenticate: Bearer`. Because Python's `hmac.compare_digest` rejects non-ASCII `str` values with `TypeError`, passing `v1.<uuid>.1.é` (or sending valid HTTP/1.1 Latin-1 obs-text bytes like `0xe9` in an `Authorization` header, which ASGI/Starlette decodes as `latin-1`) crashes with `TypeError` and yields HTTP 500. Relatedly, `parts[2].isdigit()` (`:22`) accepts non-ASCII Unicode digits such as `"²"` and `"٣"` (`int("²")` raises `ValueError`). Rework: enforce ASCII on `parts[2]` and `parts[3]` (e.g. `parts[2].isascii() and parts[2].isdigit()` and `parts[3].isascii()`, or compare encoded bytes) so `verify_token` never raises on any `str`, and add tests for non-ASCII signatures (unit and route/ASGI) and Unicode digits in `issued_at`.
- `major` — `verify_turnstile` does not fail closed on `http.client.HTTPException` (`apps/api/app/turnstile.py:21`). Spec item 2 requires any network error, timeout, or unreadable answer to return `False`. `urlopen` (`AbstractHTTPHandler.do_open` calls `h.getresponse()` outside its `except OSError`) and `response.read()` raise `http.client.HTTPException` subclasses — notably `IncompleteRead` (truncated response body) and `BadStatusLine` — which inherit from `Exception`, not `OSError` or `ValueError`, causing an unhandled 500 on `POST /v1/visitors`. Rework: catch `http.client.HTTPException` alongside `(OSError, ValueError)` and add tests for `IncompleteRead` / `BadStatusLine`.
- `major` — `Settings` accepts blank `SESSION_SECRET=""` and `TURNSTILE_SECRET=""` (`apps/api/app/config.py:10-11`). `.env.example:25,29` leaves both keys empty, and `AGENTS.md` §8 runs the API/tests locally with `--env-file ../../.env`. While `docker-compose.yml:34-35` guards against empty values with `${KEY:?…}`, running outside Docker Compose with an unfilled `SESSION_SECRET=` succeeds silently and signs/verifies every visitor token with an empty HMAC key `b""` (trivial forgery) and hashes IPs with an empty master key. Rework: reject empty or whitespace-only `session_secret` and `turnstile_secret` in `Settings` (matching `migrate.py:178`) and add a unit test confirming blank values fail validation.
- `major` — Untested `R-ABU-03` storage wiring in `POST /v1/visitors` (`apps/api/app/main.py:70`, `apps/api/tests/test_visitors.py:196-209`). `test_a_passing_challenge_issues_a_visitor_token` checks only `visitor_count(db) == before + 1` and never reads the stored `visitor.ip_hash` column. Writing the clear `client_ip` directly into `visitor.ip_hash` would violate `R-ABU-03` while passing all 120 tests. Rework: add a test (without editing existing acceptance tests) asserting that the inserted `visitor` row's `ip_hash` equals `hash_ip(client_ip, SECRET, today_utc)` and does not contain the clear client IP.
- `major` — Untested branches introduced by this task (`AGENTS.md` §4):
  1. `apps/api/app/turnstile.py:15-16,20,25`: no test asserts that `remoteip` is included in the POST body when given and omitted when `None` (deleting lines 15–16 leaves every test green); no test passes unreadable bytes through `response.read()` -> `json.loads` or checks non-dict JSON (`[]`, `true`, `null`) and non-bool truthy `"success"` (`{"success": 1}`, `{"success": "true"}`, `{}`).
  2. `apps/api/app/main.py:113-123`: no test exercises `GET /v1/assistants/{key}` when `modules` omits `suggested_questions` / `notices` (the spec's "empty when absent" requirement) or for an active sandbox tenant (which uses the schema default `modules = '{}'`).
  Rework: add targeted tests for these branches without editing or weakening existing acceptance tests.
- `minor` — `assistant_config` (`apps/api/app/main.py:115-123`) unpacks `connection.execute(...).fetchone()` without a `None` guard (under `READ COMMITTED`, a sandbox deleted between `resolve_tenant` and `SELECT ... FROM tenant` would raise `TypeError` / 500 instead of 404) and uses `modules.get("suggested_questions", [])` (an explicit JSON `null` would fail Pydantic `list[str]` validation with 500 instead of falling back via `or []`).
- `minor` — `require_visitor` (`apps/api/app/main.py:85`) checks `scheme == "Bearer"` case-sensitively, whereas RFC 9110 §11.1 / RFC 6750 defines HTTP authentication schemes as case-insensitive (`scheme.lower() == "bearer"`).
- `minor` — `main.py:67,88,101` calls `psycopg.connect(settings.database_url)` without `connect_timeout=CONNECT_TIMEOUT_SECONDS` (unlike `apps/api/app/db.py:8`).

**Verdict.** changes-requested

---

Round 2, on commit `e991f74`.

**Round 1 findings check.** Verified `git diff 78910d4..HEAD -- apps/api/tests/`: no original acceptance test was edited, deleted, skipped, or weakened (only `import http.client` and the appended rework tests were added to `apps/api/tests/test_visitors.py`).
- `major` (non-ASCII token / Unicode digits in `verify_token`) — **resolved**: `apps/api/app/visitors.py:21-26` rejects any non-ASCII token up front (`if not token.isascii(): return None`), so `parts[2].isdigit()` accepts only ASCII digits and `hmac.compare_digest` never raises `TypeError`; `test_non_ascii_tokens_are_rejected_without_raising[…]` (`apps/api/tests/test_visitors.py:303-315`) passed locally (and `[<lambda>0]` failed before the fix), `test_a_non_ascii_authorization_header_is_a_401` (`:318-324`) passed in the PG 18 run, and direct reviewer probes over `TestClient` and raw ASGI with `Bearer v1.<valid-uuid>.1.\xe9` returned HTTP 401 with `WWW-Authenticate: Bearer`.
- `major` (`verify_turnstile` `http.client.HTTPException`) — **resolved**: `apps/api/app/turnstile.py:22` catches `(OSError, ValueError, http.client.HTTPException)` and fails closed without logging the secret; `test_turnstile_fails_closed_on_a_broken_http_answer[IncompleteRead, BadStatusLine]` (`apps/api/tests/test_visitors.py:385-394`) failed before the fix and passed locally.
- `major` (blank secrets accepted by `Settings`) — **resolved**: `apps/api/app/config.py:14-20` validates `session_secret` and `turnstile_secret` via `@field_validator` `not_blank` (`if not value.strip(): raise ValueError(...)`); `test_blank_secrets_are_refused[…]` (`apps/api/tests/test_visitors.py:337-344`) failed before the fix and passed locally (also verified directly via `BaseSettings` env-var loading).
- `major` (`R-ABU-03` stored `visitor.ip_hash` wiring) — **resolved**: `test_the_stored_ip_hash_is_the_keyed_hash_not_the_ip` (`apps/api/tests/test_visitors.py:347-358`) reads `visitor.ip_hash` directly from Postgres after `POST /v1/visitors` and asserts it equals `hash_ip("testclient", SECRET, datetime.now(UTC).date())` and excludes the clear client address (passed in the PG 18 run).
- `major` (untested `turnstile.py` and `assistant_config` branches) — **resolved**: `test_turnstile_sends_remoteip_only_when_given` (`:361-369`), `test_turnstile_requires_success_to_be_literally_true[…]` (`:372-376`), and `test_turnstile_fails_closed_on_an_unreadable_answer` (`:379-382`) all passed locally; `test_assistant_config_of_an_active_sandbox_has_empty_lists` (`:397-422`) covers an active sandbox with default empty `modules` and passed in the PG 18 run.
- `minor` (missing-row 404 & JSON `null` lists in `assistant_config`, case-insensitive `Bearer`, `connect_timeout` on `psycopg.connect`) — **resolved**: `apps/api/app/main.py:123-132` guards `row is None` with 404 and uses `modules.get(...) or []` (verified directly via probe), `:88` checks `scheme.lower() == "bearer"` (`test_the_bearer_scheme_is_case_insensitive`, `:327-334`, passed in the PG 18 run), and `:67-69,92-94,107-109` pass `connect_timeout=CONNECT_TIMEOUT_SECONDS`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-ABU-01` | pass | `POST /v1/visitors` (`apps/api/app/main.py:58-75`) issues a signed token only after `verify_turnstile` succeeds (fail-closed on `OSError`, `ValueError`, `http.client.HTTPException`, non-dict / non-`True` `"success"`, `apps/api/app/turnstile.py:13-27`); `require_visitor` (`main.py:82-98`) validates `Authorization: Bearer` (case-insensitive) via ASCII-checked constant-time `verify_token` (`apps/api/app/visitors.py:19-34`) and checks the `visitor` row exists before `tenant_connection` (`main.py:101-114`) resolves the key. `Settings` refuses blank secrets (`apps/api/app/config.py:14-20`). All 36 non-DB tests in `tests/test_visitors.py` and the non-ASCII ASGI probe passed locally; all 142 tests passed in the implementer's PG 18 run, alongside the Round-1 live Cloudflare test-secret stack checks (`1x…AA` -> 201, `2x…AA` -> 403). |
| `R-WID-03` (API part) | pass | `POST /v1/visitors` returns `{"visitor_token": ...}` in the JSON body (`main.py:75`), `require_visitor` reads `Authorization: Bearer <token>` (`main.py:83,86-89`), and no file under `apps/api/app/` sets a cookie (verified by search across `apps/api/app/*.py`, `test_a_passing_challenge_issues_a_visitor_token` and `test_assistant_config_returns_only_public_fields` in the PG 18 run, and the stack check). |
| `R-ABU-03` (helper & storage) | pass | `hash_ip` (`apps/api/app/visitors.py:37-40`) derives a daily key via HMAC-SHA256 of `ip-hash:<YYYY-MM-DD>` under `SESSION_SECRET` and hashes the IP (`test_ip_hash_is_keyed_and_changes_every_day` passed locally); `create_visitor` (`main.py:72`) stores the hash, verified against Postgres by `test_the_stored_ip_hash_is_the_keyed_hash_not_the_ip` (`test_visitors.py:347-358`, passed in the PG 18 run). |
| `R-OPS-04` / Settings & config (Spec item 3) | pass | `SESSION_SECRET` and `TURNSTILE_SECRET` are required and rejected when blank in `apps/api/app/config.py:11-20` (`test_blank_secrets_are_refused` and env-var probe passed locally), listed empty in `.env.example:24-29` with the Cloudflare test-secret comment (`test_every_setting_is_listed` passed locally), passed via `${KEY:?…}` in `docker-compose.yml:34-35`, and set with test values in `.github/workflows/ci.yml:39-41`; `R-TEN-05` static checks (`test_isolation.py`) passed locally. |
| Tenant resolution & `GET /v1/assistants/{key}` (Arch §3, §6; Spec item 4) | pass | `tenant_connection` (`main.py:101-114`) connects as `app` with `connect_timeout=CONNECT_TIMEOUT_SECONDS`, calls `resolve_tenant(key)` (uniform 404 for unknown/expired keys), calls `set_tenant`, and yields the transactional connection; `assistant_config` (`main.py:120-132`) queries `name, default_locale, modules` under RLS, returns 404 if the row vanished, defaults missing/`null` lists to `[]`, and serializes only the four public fields (`AssistantConfig`, `:51-55`). Covered by `test_assistant_config_returns_only_public_fields`, `test_an_unknown_or_expired_key_is_not_found`, and `test_assistant_config_of_an_active_sandbox_has_empty_lists` in the PG 18 run. |

**Diff hygiene.** Checked `git diff b6147fe...HEAD` and `git show e991f74`: no original acceptance tests modified or weakened; no real secrets; no new dependencies (`apps/api/pyproject.toml` and `apps/api/uv.lock` untouched); no edits to `docs/spec/*` or `docs/decisions.md`; no hard-coded limits (`TIMEOUT_SECONDS = 5` is a module constant per spec item 2); no HTML rendering; no cookies set; no admin/maintenance credentials in request paths.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
16 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py tests/test_migrate.py -v
25 passed, 1 warning in 0.52s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.38s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv run --directory apps/api pytest tests/test_visitors.py -k "not (passing_challenge or failed_challenge or missing_challenge or assistant_config or unknown_visitor or before_the_key or unknown_or_expired or authorization_header or bearer_scheme or stored_ip_hash)" -v
36 passed, 18 deselected, 1 warning in 0.51s

repo root> uv run --directory apps/api pytest -q
66 passed, 1 warning, 76 errors in 1.69s
(all 76 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 66 + 76 = 142 total tests, matching the implementer's PG 18 run)

# Direct probes (valid UUID + non-ASCII signature over TestClient & raw ASGI, blank env vars, assistant_config guards):
TestClient valid-uuid non-ascii: 401 Bearer
ASGI valid-uuid non-ascii: 401 {b'www-authenticate': b'Bearer', b'content-length': b'25', b'content-type': b'application/json'}
Empty SESSION_SECRET env rejected: ValidationError
Blank TURNSTILE_SECRET env rejected: ValidationError
Missing row -> 404 OK
Null lists -> [] OK
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres, reach Cloudflare, or read `.env` in this sandbox. The 76 database tests (`142 passed in 6.18s`, including all 4 new DB rework tests and the pre-fix failure check `8 failed, 46 passed`) and the Round-1 live Cloudflare `siteverify` stack calls were judged from the implementer's handoff output above; GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.**
- `minor` — `test_a_non_ascii_authorization_header_is_a_401` (`apps/api/tests/test_visitors.py:318-324`) sends `b"Bearer v1.x.1.\xe9"` with `"x"` instead of a valid UUID, so it exercises header parsing into `verify_token` but would still pass via `uuid.UUID("x")` if `isascii()` were removed (not blocking: `test_non_ascii_tokens_are_rejected_without_raising[<lambda>0]` covers the valid-UUID `compare_digest` regression, and direct ASGI verification confirmed `Bearer v1.<valid-uuid>.1.\xe9` returns 401).

**Verdict.** approved
