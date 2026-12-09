# T-011 — Row-level security and isolation tests

- **Status:** approved
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-011-row-level-security`
- **Rework rounds:** 1
- **Depends on:** T-010

## Spec (writer)

**Goal.** Postgres itself keeps tenants apart: the `app` role sees and writes only the rows of the tenant set in its transaction, and nothing when no tenant is set. A public key resolves to a tenant id without opening the tenant table. The isolation tests run in CI.

**Requirements covered.**
- `R-TEN-01` — row-level security with `FORCE` on every tenant table (the `tenant_id` columns came in T-010).
- `R-TEN-02` — with no tenant set, no tenant row is visible.
- `R-TEN-03` — the SQL part: a sandbox cannot read another sandbox or a showcase. The API and file-URL parts need routes that do not exist yet (see Out of scope).
- `R-TEN-05` — the API process holds no maintenance or admin credentials.
- `R-TEN-06` — the isolation tests run in the CI job `API` (already wired by T-010) and fail if a policy is removed.

**Read first.** `docs/spec/architecture.md` sections 3 and 4 (D-018 for which tables carry `tenant_id`); `apps/api/app/migrate.py` and `apps/api/app/migrations/0001_initial.sql` (T-010); `apps/api/tests/conftest.py`; the acceptance tests below.

**What to build.**

1. **Migration `apps/api/app/migrations/0002_row_level_security.sql`.**
   - A function `current_tenant_id() returns uuid`, `STABLE`, that reads `current_setting('app.tenant_id', true)` and returns null when it is unset or empty. (After a transaction that used `SET LOCAL`, the setting reads as an empty string, which must not raise.)
   - `ENABLE` and `FORCE ROW LEVEL SECURITY` on `tenant`, `document`, `chunk`, `conversation`, `message`.
   - One policy per table for all commands, `USING` and `WITH CHECK` both: `tenant_id = current_tenant_id()`, and `id = current_tenant_id()` on `tenant`. Policies apply to every role; `maintenance` passes through `BYPASSRLS`, the superuser always does.
   - `resolve_tenant(public_key text) returns uuid`: `SECURITY DEFINER`, owned by `owner`, `SET search_path = public, pg_temp`. Returns the id of the tenant with that key, or null when there is none or when `expires_at` is in the past. Because `owner` is also bound by `FORCE`, add a second policy on `tenant`, `FOR SELECT TO owner USING (true)`; `app` is not a member of `owner`, so this does not widen what `app` sees. `REVOKE EXECUTE … FROM PUBLIC`, `GRANT EXECUTE … TO app`.
   - No other `SECURITY DEFINER` function.
2. **`apps/api/app/tenancy.py`** with `set_tenant(connection, tenant_id) -> None`: validates `tenant_id` as a UUID (`uuid.UUID`, or a string that parses; otherwise `ValueError`), refuses a connection in autocommit mode (`ValueError`: the setting would end with the statement), then runs `SELECT set_config('app.tenant_id', %s, true)` with the id as a bound parameter. This is the only way request code sets the tenant.
3. **Guard in `migrate()`.** Before connecting, read the user of `admin_url` (`psycopg.conninfo.conninfo_to_dict`). If it is `app`, `owner` or `maintenance`, raise `ValueError` naming it: the run would demote the admin or leave the application role as superuser, which ends isolation. (Found in T-010 review: the owner's local `POSTGRES_USER` was `app`.)
4. **No change to routes or `Settings`.** `Settings` keeps only `database_url` (the `app` role).

**Acceptance tests.** `apps/api/tests/test_isolation.py`, committed before implementation. Rows are created through the admin connection (superuser, bypasses RLS) and read or written through `app`.
- `test_no_tenant_context_sees_no_rows[table]` — `R-TEN-02`, every tenant table.
- `test_tenant_a_sees_only_its_own_rows[table]` — `R-TEN-01`, reads.
- `test_insert_with_another_tenants_id_is_rejected[table]` — `R-TEN-01`, writes (`InsufficientPrivilege`, the RLS error).
- `test_insert_in_the_current_tenant_is_allowed[table]` — the policies do not block normal writes; a new `tenant` row is created under its own id.
- `test_update_and_delete_cannot_reach_another_tenant[table]` — zero rows affected.
- `test_a_row_cannot_be_moved_to_another_tenant` — `WITH CHECK` on update.
- `test_sandbox_sees_neither_another_sandbox_nor_a_showcase[table]` — `R-TEN-03`, SQL part.
- `test_tenant_context_ends_with_the_transaction` — after commit, nothing is visible.
- `test_set_tenant_refuses_a_value_that_is_not_a_uuid`, `test_set_tenant_refuses_an_autocommit_connection`.
- `test_row_level_security_is_enabled_and_forced_on_every_tenant_table` — `R-TEN-06` guard: removing `FORCE` or every policy fails here even if no behavior test catches it.
- `test_resolve_tenant_returns_only_the_id_for_a_public_key`, `…_returns_null_for_an_unknown_key`, `…_returns_null_for_an_expired_sandbox`, `test_resolve_tenant_is_the_only_definer_function`.
- `test_maintenance_role_sees_every_tenant` — architecture section 4.
- `test_settings_hold_no_admin_or_maintenance_credentials`, `test_only_the_migration_command_reads_admin_or_maintenance_credentials` — `R-TEN-05`.
- `test_migrate_refuses_an_admin_url_that_uses_an_application_role[role]` — the guard in item 3.

The T-010 tests in `test_schema.py` must keep passing (`test_app_role_reads_and_writes_every_tenant_table` already sets the tenant first).

Confirmed failing for the right reason before hand-off: collection stops with `ModuleNotFoundError: No module named 'app.tenancy'` (ruff's import-order note on the test clears once the module exists, as in T-010).

**Verification.** From `apps/api`, with Postgres and the four keys of T-010: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` — all pass. Then the `R-TEN-06` drill, recorded in the Handoff: drop one policy in the test database (or comment it out of the migration) and show that `uv run pytest tests/test_isolation.py` fails; restore it and show it passes.

**Headless mode (reviewer).** AGY cannot start Postgres. It reviews the diff against this spec and the requirement IDs, runs ruff and the non-database tests, and lists any check it could not run; the orchestrator runs the database tests and pastes them in the Review section for AGY to judge.

**Out of scope.** The API and file-URL parts of `R-TEN-03` and all of `R-TEN-04`: they need `GET /v1/documents/{id}/file` and the tenant-scoped routes, which no task builds yet (flagged to the owner in `docs/PLAN.md`). Tenant resolution from a request, visitor tokens, Turnstile (T-012). Logs carrying `tenant_id` (`R-OPS-02`, T-026).

## Spec check (implementer, before any code)

No questions. The implementer is also the spec author on this critical task, so this check catches little; the independent read is AGY's review.

## Handoff (implementer)

**What changed.**
- `apps/api/app/migrations/0002_row_level_security.sql` — `current_tenant_id()`; `ENABLE` and `FORCE` RLS on the five tenant tables; one `tenant_isolation` policy per table (`USING` and `WITH CHECK`); `owner_resolves_keys` (`FOR SELECT TO owner`) on `tenant`; `resolve_tenant(key)` as `SECURITY DEFINER` with a fixed `search_path`, execute granted to `app` only.
- `apps/api/app/tenancy.py` — `set_tenant(connection, tenant_id)`: UUID check, refuses autocommit, `set_config('app.tenant_id', $1, true)` with a bound parameter.
- `apps/api/app/migrate.py` — `APPLICATION_ROLES` and the guard that refuses an admin URL logging in as `app`, `owner` or `maintenance`, before connecting.

**Verification output.** Throwaway `pgvector/pgvector:0.8.7-pg18` on port 55432, the four T-010 keys set.
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 13 files already formatted
apps/api> uv run pytest -q             -> 83 passed in 4.22s
```
`R-TEN-06` drill (`uv run pytest tests/test_isolation.py -q`; the `db` fixture rebuilds the test database from the migration files each run, so the drill edits the migration and restores it):
```
== policy on document removed
FAILED tests/test_isolation.py::test_tenant_a_sees_only_its_own_rows[document]
FAILED tests/test_isolation.py::test_insert_in_the_current_tenant_is_allowed[document]
FAILED tests/test_isolation.py::test_a_row_cannot_be_moved_to_another_tenant
FAILED tests/test_isolation.py::test_sandbox_sees_neither_another_sandbox_nor_a_showcase[document]
FAILED tests/test_isolation.py::test_tenant_context_ends_with_the_transaction
FAILED tests/test_isolation.py::test_row_level_security_is_enabled_and_forced_on_every_tenant_table
6 failed, 39 passed in 3.57s
== RLS not enabled on chunk
FAILED tests/test_isolation.py::test_no_tenant_context_sees_no_rows[chunk]
FAILED tests/test_isolation.py::test_tenant_a_sees_only_its_own_rows[chunk]
FAILED tests/test_isolation.py::test_insert_with_another_tenants_id_is_rejected[chunk]
FAILED tests/test_isolation.py::test_update_and_delete_cannot_reach_another_tenant[chunk]
FAILED tests/test_isolation.py::test_sandbox_sees_neither_another_sandbox_nor_a_showcase[chunk]
FAILED tests/test_isolation.py::test_row_level_security_is_enabled_and_forced_on_every_tenant_table
6 failed, 39 passed in 3.52s
== restored
45 passed in 3.42s
```

**Deviations from the spec.** None.

**Notes.**
- With a policy removed, `FORCE` plus no policy means "deny all", so the drill fails by hiding rows rather than leaking them; the catalog test catches it either way. Removing only `FORCE` changes nothing for `app` (it does not own the tables) and is caught by the catalog test alone.
- A policy weakened to `USING (true)` would be caught by the behavior tests (`…_sees_only_its_own_rows`), not by the catalog test.
- Reviewer, please look first at: the `owner_resolves_keys` policy (does it widen anything for `app`?), `resolve_tenant` (definer rights, `search_path`, expired sandboxes), and `set_tenant` (no string formatting into SQL).

**Rework round 1 (implementer).** Answers each finding of the round-1 review; no existing test was changed.
- `major` active sandbox → `test_resolve_tenant_returns_the_id_for_an_active_sandbox`.
- `major` definer hardening → `test_resolve_tenant_is_owned_by_owner_with_a_fixed_search_path_and_app_only` (owner is `owner`, `proconfig` is `search_path=public, pg_temp`, `app` may execute, `maintenance` may not, no `PUBLIC` entry in the ACL).
- `minor` `PGUSER` → `migrate.py` also checks `conn.info.user` right after connecting; `test_migrate_refuses_an_application_role_reached_through_pguser` (it failed before the fix).
- `minor` → `test_set_tenant_accepts_a_uuid_string`, `test_insert_with_no_tenant_context_is_rejected`.

Database run for the reviewer (throwaway `pgvector/pgvector:0.8.7-pg18`, the four T-010 keys):
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 13 files already formatted
apps/api> uv run pytest -q             -> 88 passed in 4.35s
== drill: "OR expires_at > now()" removed from resolve_tenant
FAILED tests/test_isolation.py::test_resolve_tenant_returns_the_id_for_an_active_sandbox
1 failed, 49 passed in 3.89s
== drill: "SET search_path" and "REVOKE EXECUTE ... FROM PUBLIC" removed
FAILED tests/test_isolation.py::test_resolve_tenant_is_owned_by_owner_with_a_fixed_search_path_and_app_only
1 failed, 49 passed in 3.53s
== migration restored (git diff shows no change to 0002_row_level_security.sql)
```
The policy-removal and RLS-disabled drills of round 0 are above and still apply (the policies did not change).

## Review (reviewer)

Round 1, on commit `7420d5b`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-01` | fail (pending DB run) | Code matches: `apps/api/app/migrations/0002_row_level_security.sql:7-27` enables and forces RLS on all five tenant tables (`tenant`, `document`, `chunk`, `conversation`, `message`) with `USING` and `WITH CHECK` policies; `apps/api/app/tenancy.py:6-11` validates UUID, refuses autocommit, and uses bound parameter `set_config('app.tenant_id', %s, true)`. `owner_resolves_keys` (`0002_row_level_security.sql:30`) is `FOR SELECT TO owner` only (`owner` is `NOLOGIN`, `app` is not a member of `owner`), so it does not widen `app` access. Database tests could not run in headless mode (see below). |
| `R-TEN-02` | fail (pending DB run) | Code matches: `current_tenant_id()` (`0002_row_level_security.sql:3-5`) uses `nullif(current_setting('app.tenant_id', true), '')::uuid` so unset and post-`SET LOCAL` empty values yield `NULL` and match zero rows; `app` does not own tables and has `NOBYPASSRLS`. Database tests (`test_no_tenant_context_sees_no_rows`, `test_tenant_context_ends_with_the_transaction`) could not run in headless mode. |
| `R-TEN-03` (SQL part) | fail | SQL isolates sandboxes identically to showcases (`0002_row_level_security.sql:18-27`) and `resolve_tenant` filters `expires_at IS NULL OR expires_at > now()` (`:37`); out-of-scope API/file-URL gap is logged in `docs/PLAN.md:35`. Fails on major finding 1 (the `expires_at > now()` active-sandbox branch of `resolve_tenant` has no test) and pending DB test execution. |
| `R-TEN-05` | pass | `apps/api/app/config.py:6-10` holds only `database_url`; no request-path module reads admin/maintenance credentials; `docker-compose.yml:30-35` passes only the `app`-role URL to `api`; `test_settings_hold_no_admin_or_maintenance_credentials` and `test_only_the_migration_command_reads_admin_or_maintenance_credentials` passed locally. |
| `R-TEN-06` | fail (pending DB run) | `.github/workflows/ci.yml:17-62` runs `uv run pytest` against `pgvector/pgvector:0.8.7-pg18` in job `API`, which collects `tests/test_isolation.py`. Catalog and behavior tests (`test_isolation.py:144-243`) will catch dropped policies or disabled/unforced RLS, but the live DB suite and policy-removal drill could not run in headless mode. |
| Architecture §3 (`resolve_tenant`) | fail | SQL implementation (`0002_row_level_security.sql:32-41`) is sound: created under `SET LOCAL ROLE owner` (`migrate.py:139`), `STABLE SECURITY DEFINER`, `SET search_path = public, pg_temp` (`pg_catalog` implicit first, `pg_temp` last), parameter `key` avoids shadowing column `public_key`, `REVOKE EXECUTE ... FROM PUBLIC`, `GRANT EXECUTE ... TO app`. Fails on major findings 1 and 2 (missing tests for active-sandbox resolution and for definer ownership, `search_path`, and `PUBLIC` execute revocation) plus pending DB run. |
| Spec item 3 (`migrate()` role guard) | pass | `apps/api/app/migrate.py:13,100-102` rejects `app`, `owner`, `maintenance` before connecting via `conninfo_to_dict(admin_url).get("user")`; all 3 parametrized `test_migrate_refuses_an_admin_url_that_uses_an_application_role` tests passed locally. |

**Diff hygiene.** Checked `git diff main...HEAD`: no unrelated changes, no secrets, no new dependencies (`pyproject.toml` and `uv.lock` untouched), no hard-coded limits, no HTML rendering.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
13 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py tests/test_migrate.py -q
25 passed, 1 warning in 0.46s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials PASSED [ 20%]
tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials PASSED [ 40%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[app] PASSED [ 60%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[owner] PASSED [ 80%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[maintenance] PASSED [100%]
5 passed, 40 deselected in 0.17s

repo root> uv run --directory apps/api pytest -q
30 passed, 1 warning, 53 errors in 1.37s
(all 53 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM)
```

**Checks not run by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. For Round 2, the orchestrator should run these against a real `pgvector/pgvector:0.8.7-pg18` instance and paste the output in this Review section for AGY to judge:
1. Full `uv run pytest` (all existing DB tests in `tests/test_isolation.py` and `tests/test_schema.py` plus the rework tests below).
2. The `R-TEN-06` drill (remove a policy / disable RLS in `0002_row_level_security.sql`, confirm `uv run pytest tests/test_isolation.py` fails, restore and confirm it passes).

**Findings.**
- `major` — Untested `expires_at > now()` branch in `resolve_tenant` (`apps/api/app/migrations/0002_row_level_security.sql:37`, `apps/api/tests/test_isolation.py:247-272`). `test_resolve_tenant_returns_only_the_id_for_a_public_key` tests a showcase (`expires_at IS NULL`) and `test_resolve_tenant_returns_null_for_an_expired_sandbox` expires `seeded["x"]` before calling `resolve_tenant`. No test calls `resolve_tenant` on an active, unexpired sandbox (`expires_at > now()`): dropping `OR expires_at > now()` would leave every test green while breaking all free trials. Rework: add a test (without editing or weakening any existing acceptance test) verifying `resolve_tenant` returns the tenant id for an unexpired sandbox.
- `major` — Missing catalog and privilege tests for `resolve_tenant`'s `SECURITY DEFINER` hardening (`apps/api/app/migrations/0002_row_level_security.sql:32-41`, `apps/api/tests/test_isolation.py:274-282`). `test_resolve_tenant_is_the_only_definer_function` checks `prosecdef`, but no test asserts that `resolve_tenant` is owned by `owner` (not a superuser), pins `search_path` (`pg_proc.proconfig` sets `search_path` to `public, pg_temp`), revokes `EXECUTE` from `PUBLIC` (`has_function_privilege('public', 'resolve_tenant(text)', 'EXECUTE')` is `False`), and grants `EXECUTE` to `app` (`True`). Deleting `SET search_path` or `REVOKE EXECUTE ... FROM PUBLIC` currently passes every test. Rework: add a test asserting those properties on `resolve_tenant`.
- `minor` — `migrate()` admin-role guard only checks `conninfo_to_dict(admin_url).get("user")` (`apps/api/app/migrate.py:100-102`). If `admin_url` omits `user` and `PGUSER` is set to `app`, `owner`, or `maintenance`, `conninfo_to_dict` returns `None` and bypasses the pre-connect guard. Falling back to `os.environ.get("PGUSER")` (or also checking `conn.info.user` right after connecting) closes that edge case.
- `minor` — `set_tenant` tests (`apps/api/tests/test_isolation.py:217-226`) never pass a valid UUID `str` (all valid calls pass `uuid.UUID`, though `tenancy.py:8` parses via `str()` either way), and no test explicitly asserts that `INSERT` with no tenant context raises `InsufficientPrivilege`.

**Verdict.** changes-requested

---

Round 2, on commit `3fcc902`.

**Round 1 findings check.** Verified `git diff a9b041f..3fcc902 -- apps/api/tests/test_isolation.py`: no original acceptance test was edited, skipped, or weakened.
- `major` (active sandbox branch in `resolve_tenant`) — **resolved**: `test_resolve_tenant_returns_the_id_for_an_active_sandbox` (`apps/api/tests/test_isolation.py:328-333`) calls `resolve_tenant` on `seeded["x"]` (`expires_at = now + 1h`, `:48,52`) through `app_conn`; the orchestrator's drill confirmed removing `OR expires_at > now()` fails this test.
- `major` (`resolve_tenant` `SECURITY DEFINER` hardening) — **resolved**: `test_resolve_tenant_is_owned_by_owner_with_a_fixed_search_path_and_app_only` (`apps/api/tests/test_isolation.py:336-359`) asserts owner is `owner`, `proconfig == ["search_path=public, pg_temp"]`, `EXECUTE` is `True` for `app` and `False` for `maintenance`, and `PUBLIC` has zero ACL entries (`grantee = 0`). Even if `proacl` were `NULL` (default `PUBLIC` execute), `maintenance` would inherit `EXECUTE` and fail `can_execute`, so no default-ACL bypass is possible; the orchestrator's drill confirmed removing `SET search_path` and `REVOKE EXECUTE ... FROM PUBLIC` fails this test.
- `minor` (`PGUSER` bypass in `migrate()`) — **resolved**: `apps/api/app/migrate.py:108-111` checks `conn.info.user in APPLICATION_ROLES` immediately after connecting and before any SQL executes, covering `PGUSER` and any other libpq user fallback; `test_migrate_refuses_an_application_role_reached_through_pguser` (`apps/api/tests/test_isolation.py:373-387`) exercises it.
- `minor` (`set_tenant` UUID `str` and `INSERT` with no tenant context) — **resolved**: `test_set_tenant_accepts_a_uuid_string` (`apps/api/tests/test_isolation.py:362-365`) and `test_insert_with_no_tenant_context_is_rejected` (`apps/api/tests/test_isolation.py:368-370`) cover both cases.

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-01` | pass | `apps/api/app/migrations/0002_row_level_security.sql:7-27` enables and forces RLS on all five tenant tables (`tenant`, `document`, `chunk`, `conversation`, `message`) with `USING` and `WITH CHECK`; `apps/api/app/tenancy.py:6-11` validates UUID, refuses autocommit, and binds `set_config('app.tenant_id', %s, true)`; `owner_resolves_keys` (`:30`) applies only `TO owner` (`NOLOGIN`, `app` not a member). All 88 tests (including all 50 in `test_isolation.py` and 13 in `test_schema.py`) passed in the orchestrator's `pgvector/pgvector:0.8.7-pg18` run. |
| `R-TEN-02` | pass | `current_tenant_id()` (`0002_row_level_security.sql:3-5`) maps unset and post-`SET LOCAL` empty values to `NULL`; reads return zero rows and inserts raise `InsufficientPrivilege` (`test_no_tenant_context_sees_no_rows`, `test_tenant_context_ends_with_the_transaction`, `test_insert_with_no_tenant_context_is_rejected` at `test_isolation.py:145-147,209-215,368-370`; passed in the PG 18 run). |
| `R-TEN-03` (SQL part) | pass | Sandboxes share the same RLS policies (`0002_row_level_security.sql:18-27`); active-sandbox resolution (`test_isolation.py:328-333`), expired-sandbox rejection (`:261-272`), and cross-tenant isolation (`:202-206`) all passed in the PG 18 run, with the active-sandbox drill verified. Out-of-scope API/file-URL gap is logged in `docs/PLAN.md:35`. |
| `R-TEN-05` | pass | `apps/api/app/config.py:6-10` holds only `database_url`; only `migrate.py` references admin/maintenance env keys; `docker-compose.yml:30-35` gives `api` only the `app`-role URL; both static tests in `test_isolation.py:295-311` passed locally. |
| `R-TEN-06` | pass | `.github/workflows/ci.yml:17-62` runs `uv run pytest` against `pgvector/pgvector:0.8.7-pg18` in job `API`, collecting all 50 tests in `tests/test_isolation.py`. Round-0 drills proved removing a policy or disabling RLS fails 6 tests each (`0002_row_level_security.sql` unchanged since round 0); Round-1 drills proved weakening `resolve_tenant` fails the new tests. |
| Architecture §3 (`resolve_tenant`) | pass | `0002_row_level_security.sql:32-41` defines `resolve_tenant(key text)` as `STABLE SECURITY DEFINER` under `SET LOCAL ROLE owner` (`migrate.py:144`), with `SET search_path = public, pg_temp`, `REVOKE EXECUTE ... FROM PUBLIC`, and `GRANT EXECUTE ... TO app`. Verified by `test_isolation.py:248-283,328-359` and Round-1 drills in the PG 18 run. |
| Spec item 3 (`migrate()` role guard) | pass | `apps/api/app/migrate.py:13,100-111` refuses `app`, `owner`, `maintenance` both pre-connect (`conninfo_to_dict`) and post-connect before any SQL (`conn.info.user`); the 3 pre-connect tests (`test_isolation.py:316-324`) passed locally and `test_migrate_refuses_an_application_role_reached_through_pguser` (`:373-387`) passed in the PG 18 run. |

**Diff hygiene.** Checked `git diff main...HEAD` and `git show 3fcc902`: no unrelated changes, no secrets, no new dependencies (`pyproject.toml` and `uv.lock` untouched), no hard-coded limits, no HTML rendering, no edits to `docs/spec/*`, `docs/decisions.md`, routes, or `Settings`.

**Commands run by the reviewer.**
```
repo root> uv run --directory apps/api ruff check .
All checks passed!

repo root> uv run --directory apps/api ruff format --check .
13 files already formatted

repo root> uv run --directory apps/api pytest tests/test_env_example.py tests/test_health.py tests/test_migrate.py -q
25 passed, 1 warning in 0.48s

repo root> uv run --directory apps/api pytest tests/test_isolation.py -k "settings or credential or migrate" -v
tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials PASSED [ 16%]
tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials PASSED [ 33%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[app] PASSED [ 50%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[owner] PASSED [ 66%]
tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role[maintenance] PASSED [ 83%]
tests/test_isolation.py::test_migrate_refuses_an_application_role_reached_through_pguser ERROR [100%]
5 passed, 44 deselected, 1 error in 0.36s

repo root> uv run --directory apps/api pytest -q
30 passed, 1 warning, 58 errors in 1.44s
(all 58 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 30 + 58 = 88 total tests, matching the orchestrator's PG 18 run)
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. The 58 database tests and mutation drills were judged from the orchestrator's `pgvector/pgvector:0.8.7-pg18` output above (`88 passed in 4.35s`, Round-0 policy/RLS drills, Round-1 `resolve_tenant` drills); GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.** None.

**Verdict.** approved
