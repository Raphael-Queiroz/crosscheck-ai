# T-016 — Visitor token expiry

- **Status:** approved
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-016-token-expiry`
- **Rework rounds:** 1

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

**What changed.**
- `apps/api/app/config.py` — `visitor_token_ttl_hours: int`, refused when not positive.
- `apps/api/app/visitors.py` — `verify_token` takes keyword-only `max_age_seconds` and `now`; the age check runs after the signature check; valid while `now - issued_at < max_age_seconds`.
- `apps/api/app/main.py` — `require_visitor` passes `max_age_seconds = visitor_token_ttl_hours * 3600`.
- `.env.example`, `docker-compose.yml` (`:?`), `.github/workflows/ci.yml` (`"24"`) — the new key.

**Verification output.** Throwaway `pgvector/pgvector:0.8.7-pg18`, the T-010 keys.
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 16 files already formatted
apps/api> uv run pytest -q             -> 152 passed in 6.53s
```
Drill: with `max_age_seconds` removed from `require_visitor`, `tests/test_visitors.py` gives `2 failed, 62 passed` (`test_an_expired_token_gets_a_401_on_a_tenant_route`, `test_the_ttl_comes_from_settings`). Restored afterwards.

**Deviations from the spec.** None.

**Notes.**
- `docker-compose.prod.yml` does not pass `SESSION_SECRET`, `TURNSTILE_SECRET` or this key yet (nor did T-012); production configuration is M5 and an owner gate.
- An `issued_at` in the future (clock moved back) counts as young; only the server can sign one.
- Reviewer, please look first at the boundary (`>=` means exactly the TTL is expired) and that the signature is checked before the age.

**Rework round 1 (implementer).** No existing test changed; two tests added in `apps/api/tests/test_visitors.py`.
- `major` (visitor lookup untested because the T-012 token with `issued_at=1` now expires) → `test_a_young_well_signed_token_for_an_unknown_visitor_is_rejected` uses a token issued now.
- `minor` (route-level forged token also expires) → `test_a_young_forged_token_is_rejected_on_a_tenant_route` forges a young token for a real visitor.

Drills, each restored with `git checkout` afterwards (the code is committed):
```
without the `exists is None` check in require_visitor -> 1 failed, 65 passed
  FAILED test_a_young_well_signed_token_for_an_unknown_visitor_is_rejected
with the compare_digest check disabled in verify_token -> 6 failed, 60 passed
  ... including test_a_young_forged_token_is_rejected_on_a_tenant_route
```
Full run (throwaway Postgres, T-010 keys):
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 22 files already formatted
apps/api> uv run pytest -q             -> 222 passed in 7.66s
```

## Review (reviewer)

Round 1, on commit `3b0f32b` (implementation `647525e`, acceptance tests `b5e517f`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-ABU-01` | fail | Token expiry itself is implemented as specified: `verify_token` (`apps/api/app/visitors.py:20-44`) verifies the HMAC signature with `hmac.compare_digest` (`:37-39`) before checking `current - int(parts[2]) >= max_age_seconds` (`:40-43`), defaults `now` to `int(time.time())`, preserves T-012 behavior when `max_age_seconds is None`, and never raises on malformed or non-ASCII inputs; `require_visitor` (`apps/api/app/main.py:82-97`) passes `max_age_seconds=settings.visitor_token_ttl_hours * 3600` and returns `401` with `WWW-Authenticate: Bearer` (`:78-79`) before opening Postgres or resolving the tenant key (`:107-120`). Fails on the `major` finding below: adding expiry to `require_visitor` caused `test_a_well_signed_token_for_an_unknown_visitor_is_rejected` (`apps/api/tests/test_visitors.py:258-265`, `issued_at=1`) to fail at `verify_token` instead of Postgres, leaving the `R-ABU-01` visitor-row existence check (`apps/api/app/main.py:98-103`) completely untested. |
| `D-019` & Architecture §6 (token expiry contract) | pass | `verify_token` (`apps/api/app/visitors.py:20-44`) accepts keyword-only `max_age_seconds` and `now`, accepts `now - issued_at < max_age_seconds` (`MAX_AGE - 1` accepted, `MAX_AGE` and above rejected), checks signature before age (confirmed by inspection and by direct probe with `time.time` monkeypatched to fail and with a 5,000-digit forged `issued_at`), and handles falsy `now=0` / `max_age_seconds=0` via `is None`. All 43 non-DB tests in `tests/test_visitors.py` passed locally; all 3 new DB route tests (`test_an_expired_token_gets_a_401_on_a_tenant_route`, `test_a_recent_token_of_the_same_visitor_still_works`, `test_the_ttl_comes_from_settings`) passed in the implementer's PG 18 run (`152 passed`), with the `require_visitor` removal drill failing the expected 2 tests. |
| `R-OPS-04` & Architecture §9 (`VISITOR_TOKEN_TTL_HOURS`, Spec items 1 & 4) | pass | `Settings.visitor_token_ttl_hours: int` (`apps/api/app/config.py:13,23-28`) is required and rejects `<= 0` via `@field_validator` `positive`. Direct `Settings` probes confirmed `0` and `-1` now fail with `value_error` (`Value error, must be positive`) rather than `extra_forbidden`, missing `VISITOR_TOKEN_TTL_HOURS` fails with `missing`, and blank / non-integer / boolean-string env values fail with `int_parsing`. Listed as `VISITOR_TOKEN_TTL_HOURS=24` with comment in `.env.example:30-31` (`test_every_setting_is_listed` passed locally), passed to `api` with `:?` in `docker-compose.yml:36`, and set to `"24"` in `.github/workflows/ci.yml:42`. `R-TEN-05` static checks in `tests/test_isolation.py` still pass locally. |

**Diff hygiene.** Checked `git diff origin/main...HEAD` and `git diff b5e517f..647525e`: the implementation commit `647525e` did not modify any acceptance tests in `apps/api/tests/`; no secrets; no new dependencies (`apps/api/pyproject.toml` and `apps/api/uv.lock` untouched); no edits to `docs/spec/*` or `docs/decisions.md`; no hard-coded limits (`* 3600` is unit conversion from `settings.visitor_token_ttl_hours`); no HTML rendering; no cookies set. The two extra doc status edits in `origin/main...HEAD` (`docs/tasks/T-015-golden-check.md` and the T-015 row in `docs/PLAN.md`, `approved` -> `done`) are orchestrator housekeeping from merge commit `3b0f32b`.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
22 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py -v
3 passed, 1 warning in 0.45s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.38s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv run --directory apps/api pytest tests/test_visitors.py -k "not (passing_challenge or failed_challenge or missing_challenge or assistant_config or unknown_visitor or before_the_key or unknown_or_expired or authorization_header or bearer_scheme or stored_ip_hash or expired_token_gets_a_401 or recent_token_of_the_same_visitor or ttl_comes_from_settings)" -v
43 passed, 21 deselected, 1 warning in 0.58s

repo root> uv run --directory apps/api pytest -q
141 passed, 1 warning, 79 errors in 2.68s
(all 79 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 141 + 79 = 220 total tests = 152 from the implementer's PG 18 run + 68 non-DB tests from T-015 merged in 3b0f32b)

# Direct probes (Settings validation, verify_token signature-before-age & boundaries, require_visitor DB-call spy):
missing: ERR -> [('missing', ('visitor_token_ttl_hours',), 'Field required')]
0: ERR -> [('value_error', ('visitor_token_ttl_hours',), 'Value error, must be positive')]
-1: ERR -> [('value_error', ('visitor_token_ttl_hours',), 'Value error, must be positive')]
empty str / spaces / abc / 1.5 / str true / str false: ERR -> int_parsing
1. Signature before age & huge-digit forged token: OK
2. Boundary & edge cases (now=0, max_age=0, future issued_at, default now=None, non-ASCII): OK
3. Keyword-only enforcement: OK
4. Expired token -> 401 before DB/key; issued_at=1 never reached DB (db_calls=[]): CONFIRMED
5. Fresh unknown-visitor token reaches DB check (db_calls=1): CONFIRMED
6. BaseSettings env loading: OK
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. The 79 database tests (`152 passed in 6.53s` on `647525e` prior to merging T-015's 68 non-DB tests in `3b0f32b`) and the `require_visitor` removal drill were judged from the implementer's handoff output; for Round 2, please paste the full `uv run pytest` output on HEAD against `pgvector/pgvector:0.8.7-pg18` plus a drill confirming the unknown-visitor DB check fails if `apps/api/app/main.py:98-103` is removed.

**Findings.**
- `major` — `test_a_well_signed_token_for_an_unknown_visitor_is_rejected` (`apps/api/tests/test_visitors.py:258-265`) now passes for the wrong reason (token expiry) and leaves the database visitor-existence check (`apps/api/app/main.py:98-103`) completely untested. That test mints `issue_token(uuid.uuid4(), SECRET, issued_at=1)` (`:259`), which is ~56 years old; with `max_age_seconds` now passed in `require_visitor` (`main.py:88-92`), `verify_token` rejects the token at `main.py:96-97` before `psycopg.connect` or `SELECT 1 FROM visitor WHERE id = %s` runs (confirmed by probe #4 above: `db_calls == []`). No other test in `apps/api/tests/` sends a young, validly signed token for an unknown or deleted visitor, so deleting `main.py:98-103` would leave all 220 tests green while breaking deleted-visitor revocation under `R-ABU-01`. Rework: ensure a well-signed, **unexpired** (`issued_at=int(datetime.now(UTC).timestamp())`) token for a non-existent visitor is tested against a tenant route (updating `issued_at` in `test_a_well_signed_token_for_an_unknown_visitor_is_rejected` as spec writer, or adding a fresh-token test under T-016 without weakening the existing one) and confirm it fails if `main.py:98-103` is bypassed.
- `minor` — Similarly, the forged-token case in `test_assistant_config_with_a_forged_or_malformed_token_is_rejected` (`apps/api/tests/test_visitors.py:244`) uses `issued_at=1`, so at the route layer a forged token would now also be rejected by expiry even if signature checking were broken (not blocking because `test_a_forged_token_is_rejected_even_when_young` at `:454-457` covers young forged tokens on `verify_token` directly, and `visitors.py:37-43` checks the signature first). Updating `:244` to a current timestamp alongside `:259` keeps that route test independent of expiry.

**Verdict.** changes-requested

---

Round 2, on commit `559d3a4`.

**Round 1 findings check.** Verified `git diff b5e517f..HEAD -- apps/api/tests/test_visitors.py` and `git diff 123b97d..HEAD`: no original acceptance test was edited, deleted, skipped, or weakened (only `now_ts()` and the two rework tests were added to `apps/api/tests/test_visitors.py`, and no production or configuration file changed since Round 1).
- `major` (unknown-visitor DB check untested because T-012's `issued_at=1` token now expires) — **resolved**: `test_a_young_well_signed_token_for_an_unknown_visitor_is_rejected` (`apps/api/tests/test_visitors.py:507-515`) mints a well-signed token with `issued_at=now_ts()` for a random UUID not in Postgres; confirmed locally by a direct stubbed-DB route probe that the request passes `verify_token`, executes `SELECT 1 FROM visitor WHERE id = %s`, and returns `401` with `WWW-Authenticate: Bearer` without calling `resolve_tenant`, and confirmed in the implementer's PG 18 run (`222 passed`) plus removal drill (bypassing `exists is None` in `apps/api/app/main.py:102-103` fails `test_a_young_well_signed_token_for_an_unknown_visitor_is_rejected`).
- `minor` (route-level forged token also expired) — **resolved**: `test_a_young_forged_token_is_rejected_on_a_tenant_route` (`apps/api/tests/test_visitors.py:518-526`) creates a real visitor via `new_token(client)` and sends a young forged token (`issued_at=now_ts()`) for that real `visitor_id`, isolating signature rejection at the route layer; confirmed locally by the direct stubbed-DB probe (returns `401` with `WWW-Authenticate: Bearer` with zero DB calls) and in the implementer's PG 18 run plus `compare_digest` drill (disabling `compare_digest` fails this test).

| Requirement | Result | Evidence |
|---|---|---|
| `R-ABU-01` | pass | `verify_token` (`apps/api/app/visitors.py:20-44`) verifies the HMAC signature with `hmac.compare_digest` (`:37-39`) before checking `current - int(parts[2]) >= max_age_seconds` (`:40-43`), defaults `now` to `int(time.time())`, preserves T-012 behavior when `max_age_seconds is None`, and never raises on malformed or non-ASCII inputs. `require_visitor` (`apps/api/app/main.py:82-104`) passes `max_age_seconds=settings.visitor_token_ttl_hours * 3600`, returns `401` with `WWW-Authenticate: Bearer` (`:78-79`) before opening Postgres on invalid/forged/expired tokens, and verifies the `visitor` row exists (`:98-103`) before `tenant_connection` (`:107-120`) resolves the tenant key. All 43 non-DB tests in `tests/test_visitors.py` and the direct stubbed-DB route probes passed locally; all 222 tests (including the 2 new rework DB tests) and both negative drills passed in the implementer's PG 18 run. |
| `D-019` & Architecture §6 (token expiry contract) | pass | No code changes in `apps/api/app/` since Round 1 (`git diff 3b0f32b..HEAD -- apps/api/app/` is empty). `verify_token` accepts keyword-only `max_age_seconds` and `now`, accepts `now - issued_at < max_age_seconds` (rejecting at `>= max_age_seconds`), checks signature before age, and handles falsy `now=0` / `max_age_seconds=0`. All 43 non-DB tests in `tests/test_visitors.py` passed locally; all 3 expiry DB route tests (`test_an_expired_token_gets_a_401_on_a_tenant_route`, `test_a_recent_token_of_the_same_visitor_still_works`, `test_the_ttl_comes_from_settings`) passed in the implementer's PG 18 run (`222 passed`). |
| `R-OPS-04` & Architecture §9 (`VISITOR_TOKEN_TTL_HOURS`, Spec items 1 & 4) | pass | No config changes since Round 1 (`git diff 3b0f32b..HEAD -- .env.example docker-compose.yml .github/` is empty). `Settings.visitor_token_ttl_hours: int` (`apps/api/app/config.py:13,23-28`) is required and rejects `<= 0` via `@field_validator` `positive`; listed as `VISITOR_TOKEN_TTL_HOURS=24` with comment in `.env.example:30-31` (`test_every_setting_is_listed` passed locally), passed to `api` with `:?` in `docker-compose.yml:36`, and set to `"24"` in `.github/workflows/ci.yml:42`. `R-TEN-05` static checks in `tests/test_isolation.py` passed locally. |

**Diff hygiene.** Checked `git diff origin/main...HEAD`, `git diff 123b97d..HEAD`, and `git diff 3b0f32b..HEAD -- apps/api/app/ .env.example docker-compose.yml .github/ docs/spec/ docs/decisions.md`: no original acceptance tests modified or weakened; no secrets; no new dependencies (`apps/api/pyproject.toml` and `apps/api/uv.lock` untouched); no edits to `docs/spec/*` or `docs/decisions.md`; no hard-coded limits (`* 3600` is unit conversion from `settings.visitor_token_ttl_hours`); no HTML rendering; no cookies set; no admin/maintenance credentials in request paths.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
22 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py -v
3 passed, 1 warning in 0.46s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.45s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv run --directory apps/api pytest tests/test_visitors.py -k "not (passing_challenge or failed_challenge or missing_challenge or assistant_config or unknown_visitor or before_the_key or unknown_or_expired or authorization_header or bearer_scheme or stored_ip_hash or expired_token_gets_a_401 or recent_token_of_the_same_visitor or ttl_comes_from_settings or young_forged_token_is_rejected_on_a_tenant_route)" -v
43 passed, 23 deselected, 1 warning in 0.51s

repo root> uv run --directory apps/api pytest -q
141 passed, 1 warning, 81 errors in 3.02s
(all 81 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 141 + 81 = 222 total tests, matching the implementer's PG 18 run)

# Direct stubbed-DB route probes on GET /v1/assistants/pk_demo:
unknown_young: 401 Bearer ['SELECT 1 FROM visitor WHERE id = %s']
forged_young_real_visitor: 401 Bearer []
valid_young_real_visitor: 200 ['SELECT 1 FROM visitor WHERE id = %s', 'SELECT resolve_tenant(%s)', 'SELECT name, default_locale, modules FROM tenant']
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. The 81 database tests (`222 passed in 7.66s` on `559d3a4`) and the two negative drills (`exists is None` removal in `require_visitor` and `compare_digest` bypass in `verify_token`) were judged from the implementer's handoff output above, corroborated locally by the stubbed-DB route probes and the exact test count (`141 + 81 = 222`); GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.** None.

**Verdict.** approved
