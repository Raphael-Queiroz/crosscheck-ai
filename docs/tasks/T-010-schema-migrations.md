# T-010 — Schema, migrations and database roles

- **Status:** approved
- **Milestone:** M1
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-010-schema-migrations`
- **Rework rounds:** 1

## Spec (writer)

**Goal.** The database has every table of the data model, owned by a role the application cannot use, and a migration command builds it from an empty database. CI runs the tests against a real Postgres.

**Requirements covered.**
- `R-TEN-01` — the first half only: every row of tenant data carries `tenant_id`. Row-level security is T-011.
- `R-TEN-02` — the first half only: the application role does not own the tables. "No tenant row visible without a tenant" is T-011.

**Read first.** `docs/spec/architecture.md` sections 1, 3, 4 and 9 (`EMBED_DIM`). Existing files: `apps/api/app/config.py`, `apps/api/app/db.py`, `apps/api/Dockerfile`, `docker-compose.yml`, `.env.example`, `.github/workflows/ci.yml`, and the acceptance tests below, including `apps/api/tests/conftest.py`.

**Which tables carry `tenant_id`.** Architecture section 3 says "all tables except `usage_counter` and `block_log`", but its own rows say `visitor` is not tenant-scoped and `tenant` is scoped by its `id`. The rows win: `document`, `chunk`, `conversation` and `message` carry `tenant_id uuid not null`; `tenant` uses `id`; `visitor`, `usage_counter` and `block_log` have no `tenant_id`.

**What to build.**

1. **Migration files.** `apps/api/app/migrations/0001_initial.sql` (inside `app/`, so the Docker image already copies it). Plain SQL. Files are applied in name order.
2. **Tables** (architecture section 3, columns exactly as listed there). Every table has `id uuid primary key default gen_random_uuid()` and `created_at timestamptz not null default now()`.
   - Enumerated columns get a `check`: `tenant.kind` (`showcase`, `sandbox`), `document.source_type` (`pdf`), `document.status` (`pending`, `processing`, `ready`, `failed`, default `pending`), `conversation.channel` (`web_widget`), `message.role` (`user`, `assistant`), `message.outcome` (the six outcomes of architecture section 5, nullable).
   - `tenant`: `slug` and `public_key` unique; `allowed_origins text[] not null default '{}'`; `modules jsonb not null default '{}'`; a sandbox must have `expires_at` (`check (kind <> 'sandbox' or expires_at is not null)`, `R-TEN-03`); `owner_visitor_id` references `visitor`.
   - Each tenant-scoped table has a foreign key from `tenant_id` to `tenant(id)`.
   - A child row cannot belong to another tenant than its parent: `document` and `conversation` get `unique (id, tenant_id)`, and `chunk (document_id, tenant_id)` and `message (conversation_id, tenant_id)` reference them as composite foreign keys.
   - `chunk.page int not null` with `check (page >= 1)` (D-005). `chunk.tsv tsvector` stays a plain nullable column; T-020/T-023 fill it. `chunk.embedding vector(N)` where N is the `embed_dim` passed to the migration command (no literal 768 in the SQL; use a placeholder that the runner replaces with the integer).
   - `usage_counter`: `unique (scope, key, window_start)`, `count int not null default 0`.
   - Deleting a tenant deletes its rows (`on delete cascade` on the tenant-scoped foreign keys).
   - **Types and nullability (answers spec check 1 and 2).** Not null: `tenant.slug`, `name`, `kind`, `default_locale`, `public_key`; `visitor.ip_hash`; `document.title`, `source_type`, `sha256`, `status`; `chunk.page`, `ordinal`, `text`; `conversation.visitor_id`, `channel`; `message.role`, `text` (an assistant message stores the text shown to the visitor, including refusals); `usage_counter.scope`, `key`, `window_start`, `count`; `block_log.reason`, `scope`. Every other column is nullable. `document.effective_date` is `date` (the manifest gives a full date). `message.cost_usd` is unconstrained `numeric`, so amounts like 0.000005 are kept exactly. Counts and token figures are `int`. `conversation.visitor_id` references `visitor(id) on delete cascade`; `tenant.owner_visitor_id` references `visitor(id) on delete set null`.
   - No row-level security, no policies, no `resolve_tenant` function (T-011). No vector index (D-008).
3. **Roles** (architecture section 4), created by the migration command, idempotently:
   - `owner`: `NOLOGIN`, owns every table.
   - `app`: `LOGIN`, password from the command's input, not superuser, no `BYPASSRLS`, not a member of `owner`.
   - `maintenance`: `LOGIN`, password from input, `BYPASSRLS`, not superuser, not a member of `owner`.
   - On every run the passwords are set again from the input, so changing them in `.env` takes effect.
   - `app` and `maintenance` get `USAGE` on schema `public` and `SELECT, INSERT, UPDATE, DELETE` on each data table, granted table by table (not `ALL TABLES`). They get nothing on the migration bookkeeping table.
4. **Migration command** `apps/api/app/migrate.py`:
   - `migrate(admin_url: str, *, app_password: str, maintenance_password: str, embed_dim: int) -> list[str]` connects with a superuser URL, creates the `vector` extension if missing, creates or updates the three roles, creates the bookkeeping table `schema_migrations (name text primary key, applied_at timestamptz not null default now())` owned by `owner`, then applies each migration file not yet recorded, each in its own transaction with `SET LOCAL ROLE owner`, so `owner` owns what it creates. Returns the file names applied in this run (empty list when there is nothing new).
   - `python -m app.migrate` reads `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD` and `EMBED_DIM` from the environment, fails with a clear message naming any missing key, calls `migrate` and prints the applied names. It never prints a URL or a password.
   - Role names in SQL are fixed identifiers; passwords are passed safely (`psycopg.sql.Literal`, never string formatting).
   - These keys are read only by this command, not by `Settings`: the API process must not hold the admin URL.
5. **Compose (development only).** In `docker-compose.yml`: a one-shot `migrate` service built from `./apps/api` with command `python -m app.migrate`, its admin URL built from `POSTGRES_*` on host `db`, the two passwords and `EMBED_DIM` from `.env` (`${KEY:?…}` like the existing keys), depending on `db` being healthy. `api` connects as `app` (`postgresql://app:${APP_DB_PASSWORD}@db:5432/${POSTGRES_DB}`) and depends on `migrate` with `condition: service_completed_successfully`. `db` publishes `127.0.0.1:5432:5432` so tests on the host can reach it. Do not touch `docker-compose.prod.yml` (T-050, owner gate).
6. **`.env.example`.** Add `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD` and `EMBED_DIM`, empty, each with a one-line comment (host view, as `DATABASE_URL` already is; passwords use only letters, digits, `-` and `_`; `EMBED_DIM` is 768 per architecture section 9). Update the comment on `DATABASE_URL`: it is now the `app` role.
7. **CI.** The `API` job gets a `pgvector/pgvector:0.8.7-pg18` service with a health check, port 5432, and job-level `env` with `DATABASE_URL_ADMIN` pointing at it, throwaway values for the two passwords and `EMBED_DIM: "768"`. `uv run pytest` then runs the database tests. Nothing else in the workflow changes (the deploy job is an owner gate).
8. **`AGENTS.md` section 8.** Add a row for `uv run python -m app.migrate` (apply migrations), and change the pytest row's note to say the database tests read `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD` and `EMBED_DIM` from the environment (locally: `uv run --env-file ../../.env pytest`).

No new dependency: `psycopg` is already installed; vectors are inserted as text literals.

**Acceptance tests.** Committed on the branch before implementation. They need a Postgres reachable through `DATABASE_URL_ADMIN`; the `db` fixture drops and creates the database `crosscheck_test` and runs `migrate` on it.
- `tests/test_schema.py::test_migrations_apply_on_an_empty_database` — the first file applied is `0001_initial.sql`.
- `::test_migrate_is_idempotent` — a second run applies nothing and does not fail.
- `::test_every_table_exists_and_is_owned_by_the_owner_role` — the eight tables exist; every table in `public` is owned by `owner`.
- `::test_tenant_scoped_tables_have_a_not_null_tenant_id_referencing_tenant` — `R-TEN-01` (first half).
- `::test_app_role_does_not_own_tables_and_cannot_bypass_rls` — `R-TEN-02` (first half).
- `::test_maintenance_role_bypasses_rls_without_owning_tables` — architecture section 4.
- `::test_owner_role_cannot_log_in`
- `::test_app_role_reads_and_writes_every_tenant_table` — grants are enough for the app; sets `app.tenant_id` first so it still holds after T-011.
- `::test_app_role_cannot_read_the_migration_table`
- `::test_chunk_cannot_point_to_a_document_of_another_tenant` and `::test_message_cannot_point_to_a_conversation_of_another_tenant` — composite foreign keys.
- `::test_embedding_dimension_comes_from_configuration` — a vector of `EMBED_DIM + 1` is refused.
- `::test_sandbox_tenant_requires_an_expiry` — `R-TEN-03` constraint.

Confirmed failing for the right reason before hand-off: collection stops with `ModuleNotFoundError: No module named 'app.migrate'`. (Ruff also flags the import order in `test_schema.py` until `app/migrate.py` exists, because it cannot tell `app.migrate` is first-party yet; do not edit the test for that, it clears once the module exists.)

**Verification.** From `apps/api`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run pytest` (all pass, with Postgres and the four keys set). From the repository root: `docker compose up --build` starts `db`, runs `migrate` to completion, and `api` answers `GET /health` with `{"status": "ok", "database": "ok"}` connected as `app`.

**Headless mode.** AGY cannot start Postgres or Docker in its sandbox. It runs ruff and `uv run pytest` (the non-database tests pass; the database tests fail at the `db` fixture without the keys) and says so in the Handoff. The reviewer runs the database tests and the compose check.

**Out of scope.** Row-level security, policies, `resolve_tenant`, `SET LOCAL app.tenant_id` in request code (T-011). Any new route or `Settings` field. `docker-compose.prod.yml`, the deploy job, `docs/spec/*`, `docs/decisions.md`.

## Spec check (implementer, before any code)

1. **Unspecified column types and nullability (`architecture.md` section 3 vs. `What to build` #2):**
   - `document.effective_date`: should this be `date` (nullable, requiring full `YYYY-MM-DD`) or `text` (nullable, allowing partial publication dates such as a year or month-year on FAA handbooks)?
   - `message.text`: should this be nullable (since `architecture.md` section 5 stores assistant answers in `statements` and refusals carry no answer text) or `not null`?
   - `message.cost_usd`: confirm unconstrained `numeric` (nullable), so small per-call amounts like `$0.000005` (D-017) and `$0.0012551` (T-004) are stored exactly without truncation.
2. **Foreign key on `conversation.visitor_id` (`What to build` #2 vs. `tests/test_schema.py:182-183, 224`):** `What to build` #2 names `owner_visitor_id` as referencing `visitor` on `tenant` but does not mention an FK on `conversation.visitor_id`, while `test_schema.py` always inserts a `visitor` first. Confirm `conversation.visitor_id` should be `uuid not null references visitor(id)` (with default `ON DELETE NO ACTION`).

Answered in the Spec section by the writer (What to build, item 2, "Types and nullability"). Spec check closed.

## Handoff (implementer)

**What changed.**
- `apps/api/app/migrations/0001_initial.sql` — initial plain-SQL migration creating all eight data tables (`visitor`, `tenant`, `document`, `chunk`, `conversation`, `message`, `usage_counter`, `block_log`) with the columns, types, nullability, check constraints, `UNIQUE (id, tenant_id)` composite foreign keys, `ON DELETE CASCADE` / `ON DELETE SET NULL` actions, `vector({{EMBED_DIM}})` placeholder (no literal `768`), and explicit per-table `GRANT SELECT, INSERT, UPDATE, DELETE` to `app` and `maintenance` (nothing on `schema_migrations`).
- `apps/api/app/migrate.py` — `migrate(admin_url, *, app_password, maintenance_password, embed_dim) -> list[str]` and `python -m app.migrate` CLI: installs the `vector` extension, idempotently creates/updates `owner` (`NOLOGIN`), `app` (`LOGIN NOBYPASSRLS`), and `maintenance` (`LOGIN BYPASSRLS`) using `psycopg.sql.Literal` for passwords and refreshing passwords on every run, grants `USAGE, CREATE` on `public` to `owner` and `USAGE` to `app, maintenance`, creates `public.schema_migrations` owned by `owner` (revoking access from `PUBLIC, app, maintenance`), and applies pending `*.sql` migrations in name order, each in its own transaction under `SET LOCAL ROLE owner`. CLI checks `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD`, and `EMBED_DIM`, fails naming missing keys, prints applied file names, and redacts URLs/passwords from error output.
- `apps/api/tests/test_migrate.py` *(rework round 1)* — unit tests (no database required) covering `render_migration` placeholder substitution and invalid `embed_dim` validation (`0`, `-1`, `bool`, non-int), `migrate()` upfront argument validation, `main(env=...)` with all/partial/blank missing keys, invalid `EMBED_DIM` values, applied/empty migration output, and stderr redaction of the admin URL (including URL-encoded, decoded, and malformed URL cases) and both role passwords when `app.migrate.migrate` raises an error.
- `docker-compose.yml` — publishes `127.0.0.1:5432:5432` on `db`, adds one-shot `migrate` service (`python -m app.migrate`, waiting on healthy `db`), switches `api` to connect as role `app` (`APP_DB_PASSWORD`) and wait on `migrate` (`service_completed_successfully`) and healthy `db`.
- `.env.example` — adds empty `APP_DB_PASSWORD`, `MAINTENANCE_DB_PASSWORD`, `DATABASE_URL_ADMIN`, and `EMBED_DIM` with one-line comments, and updates the `DATABASE_URL` comment to note the `app` role.
- `.github/workflows/ci.yml` — adds the `pgvector/pgvector:0.8.7-pg18` service with health check and port `5432:5432` plus job-level `env` (`DATABASE_URL_ADMIN`, throwaway passwords, `EMBED_DIM: "768"`) to the `api` job only.
- `AGENTS.md` — section 8 adds `uv run python -m app.migrate` and updates the `uv run pytest` note with the four env vars and `uv run --env-file ../../.env pytest`.

**Verification output (rework round 1).**
- `uv run --directory apps/api ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `uv run --directory apps/api ruff format --check .` (exit 0):
  ```
  11 files already formatted
  ```
- `uv run --directory apps/api pytest tests/test_migrate.py -v` (exit 0):
  ```
  tests/test_migrate.py::test_render_migration_replaces_embed_dim_placeholder PASSED [  4%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[0] PASSED [  9%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[-1] PASSED [ 13%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[True] PASSED [ 18%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[False] PASSED [ 22%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[768] PASSED [ 27%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[768.0] PASSED [ 31%]
  tests/test_migrate.py::test_render_migration_rejects_invalid_embed_dim[None] PASSED [ 36%]
  tests/test_migrate.py::test_migrate_rejects_invalid_arguments[kwargs0-admin_url] PASSED [ 40%]
  tests/test_migrate.py::test_migrate_rejects_invalid_arguments[kwargs1-app_password] PASSED [ 45%]
  tests/test_migrate.py::test_migrate_rejects_invalid_arguments[kwargs2-maintenance_password] PASSED [ 50%]
  tests/test_migrate.py::test_migrate_rejects_invalid_arguments[kwargs3-positive integer] PASSED [ 54%]
  tests/test_migrate.py::test_main_reports_all_missing_env_keys PASSED     [ 59%]
  tests/test_migrate.py::test_main_reports_only_missing_or_blank_env_keys PASSED [ 63%]
  tests/test_migrate.py::test_main_rejects_invalid_embed_dim[abc] PASSED   [ 68%]
  tests/test_migrate.py::test_main_rejects_invalid_embed_dim[0] PASSED     [ 72%]
  tests/test_migrate.py::test_main_rejects_invalid_embed_dim[-8] PASSED    [ 77%]
  tests/test_migrate.py::test_main_rejects_invalid_embed_dim[768.5] PASSED [ 81%]
  tests/test_migrate.py::test_main_prints_applied_migrations PASSED        [ 86%]
  tests/test_migrate.py::test_main_prints_notice_when_no_new_migrations PASSED [ 90%]
  tests/test_migrate.py::test_main_redacts_admin_url_and_passwords_on_failure PASSED [ 95%]
  tests/test_migrate.py::test_main_redacts_secrets_when_admin_url_is_malformed PASSED [100%]

  ============================= 22 passed in 0.05s ==============================
  ```
- `uv run --directory apps/api pytest` (exit 1 in headless sandbox — all 25 non-database tests pass; the 13 database tests in `tests/test_schema.py` fail at the `db` fixture without Postgres and the four env keys, as expected under Headless mode):
  ```
  tests\test_env_example.py .                                              [  2%]
  tests\test_health.py ..                                                  [  7%]
  tests\test_migrate.py ......................                             [ 65%]
  tests\test_schema.py EEEEEEEEEEEEE                                       [100%]
  ...
  E           Failed: Database tests need these environment variables: ['DATABASE_URL_ADMIN', 'APP_DB_PASSWORD', 'MAINTENANCE_DB_PASSWORD', 'EMBED_DIM']
  ...
  ================== 25 passed, 1 warning, 13 errors in 0.91s ===================
  ```
- Database tests against real Postgres (`uv run --env-file ../../.env pytest` in `apps/api`) and `docker compose up --build` + `GET /health`: Not run in headless sandbox (cannot start Postgres or Docker; for the reviewer to re-verify).

**Deviations from the spec.** None.

**Notes.**
- Postgres 15+ (including Postgres 18) does not grant `CREATE` on schema `public` to `PUBLIC`; `_ensure_roles` explicitly grants `USAGE, CREATE ON SCHEMA public TO owner` so `SET LOCAL ROLE owner` can create `schema_migrations` and the application tables in `public`, while `app` and `maintenance` receive `USAGE` only.
- `chunk.document_id` and `message.conversation_id` are `uuid NOT NULL` so Postgres `MATCH SIMPLE` composite foreign keys cannot be bypassed with a NULL parent ID.
- Rework round 1 added `apps/api/tests/test_migrate.py` only; no existing test files or application files were modified.
- Unstaged changes are left in the working tree on `feat/T-010-schema-migrations` for the orchestrator to commit and review.

## Review (reviewer)

Round 1, on commit `d75ad70`.

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-01` (first half) | pass | `0001_initial.sql:25,46,60,69` (`tenant_id uuid NOT NULL REFERENCES tenant(id)`); composite keys `:41,55,64,94`; `test_tenant_scoped_tables_have_a_not_null_tenant_id_referencing_tenant`, `test_chunk_cannot_point_…`, `test_message_cannot_point_…` pass |
| `R-TEN-02` (first half) | pass | `migrate.py:55-63` (`app` LOGIN NOBYPASSRLS, not in `owner`); `test_app_role_does_not_own_tables_and_cannot_bypass_rls` passes; `docker-compose.yml` `api` connects as `app` and `/health` answers ok |
| Architecture §4 roles | pass | `owner` NOLOGIN, `maintenance` BYPASSRLS; tests pass |
| `EMBED_DIM` from configuration | pass | `0001_initial.sql:52` placeholder, `migrate.py:26-29`; `test_embedding_dimension_comes_from_configuration` passes |

**Commands run by the reviewer.** Against a throwaway `pgvector/pgvector:0.8.7-pg18` on port 55432:
```
apps/api> uv run ruff check .          -> All checks passed!
apps/api> uv run ruff format --check . -> 10 files already formatted
apps/api> uv run pytest -q             -> 16 passed in 0.87s
apps/api> uv run python -m app.migrate -> 0001_initial.sql   (second run: No new migrations.)
EMBED_DIM=abc                          -> EMBED_DIM must be a positive integer, exit 1
wrong admin password                   -> Migration failed: OperationalError: … password authentication failed for user "postgres", exit 1 (no password printed)
docker compose -p t010 --env-file <throwaway> up --build -d api
  migrate-1 | 0001_initial.sql
  curl localhost:8000/health -> {"status":"ok","database":"ok"}
```

**Findings.**
- `major` — No unit tests for the branches `migrate.py` adds outside the acceptance tests: `main()` with missing keys, with an invalid `EMBED_DIM`, and the redaction of the admin URL and passwords in the failure message (`migrate.py:144-205`); `render_migration` validation (`:20-29`). `AGENTS.md` section 4 requires them. Cause: the orchestrator's sandbox denied writes to `apps/api/tests/` (Handoff, Notes), not the implementer. Rework: add `apps/api/tests/test_migrate.py` covering those branches without a database (call `main(env={...})` with a mapping; for redaction, monkeypatch `app.migrate.migrate` to raise an error whose text contains the URL and passwords, and assert none of them reach stderr). Do not change the existing test files.
- `minor` — `_secrets_to_redact` also redacts the URL-decoded password; fine, just more than needed.

**Verdict.** changes-requested

Round 2, on commit `85dcc6d`.

The `major` finding is closed: `apps/api/tests/test_migrate.py` covers missing and blank keys, invalid `EMBED_DIM`, the applied and empty outputs, `render_migration` validation, and redaction of the admin URL and both passwords. No other file changed since round 1.

```
apps/api> uv sync --locked; uv run ruff check .  -> All checks passed!
apps/api> uv run ruff format --check .           -> 11 files already formatted
apps/api> uv run pytest -q                       -> 38 passed in 0.93s   (throwaway pgvector 0.8.7-pg18)
```

**Verdict.** approved
