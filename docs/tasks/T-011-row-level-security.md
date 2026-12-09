# T-011 — Row-level security and isolation tests

- **Status:** ready-for-review
- **Milestone:** M1
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-011-row-level-security`
- **Rework rounds:** 0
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

## Review (reviewer)
