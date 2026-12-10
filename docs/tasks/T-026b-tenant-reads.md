# T-026b — Tenant reads name the resolved tenant id

- **Status:** approved
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-026b-tenant-reads`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Every read of the `tenant` table in the API routes and in `eval run` names the id that `resolve_tenant` returned, so the right tenant is read even on a connection that row-level security does not bind. Item A2 of `docs/audit-2026-12-10-action-plan.md`.

**Requirements covered.** Defense in depth for these; their own tests do not change.
- `R-TEN-01`
- `R-TEN-02`
- `R-TEN-03` (API half)

**Read first.**
- `docs/audit-2026-12-10-action-plan.md`, item A2.
- `docs/spec/architecture.md`, sections 4 (database roles) and 6 (API routes).
- `apps/api/app/main.py`: `tenant_connection`, `assistant_config`, `create_message`.
- `apps/api/app/eval.py`: `run_eval`, the `SELECT llm_profile FROM tenant` read.
- `apps/api/app/main.py`: `document_file`; `apps/api/app/files.py`: `tenant_file`.
- `apps/api/app/migrations/0002_row_level_security.sql`: `resolve_tenant`.

**What to build.**
1. `apps/api/app/main.py:214` (`assistant_config`) and `apps/api/app/main.py:236` (`create_message`) read the tenant row with `WHERE id = %s`, bound to the id that `resolve_tenant` returned in `tenant_connection`. The routes get that id from the dependency; `resolve_tenant` runs once per request, as today. How the dependency hands the id over (a second value, a small object, a separate dependency) is the implementer's choice, as long as the order of checks stays the same: visitor token, then key, then question validation (`tests/test_messages_db.py::test_auth_and_key_and_question_validation_order`).
2. `apps/api/app/eval.py:577` (`run_eval`) reads `llm_profile` with `WHERE id = %s`, bound to the `tenant_id` it resolved a few lines above.
3. `document_file` (`apps/api/app/main.py`, the `SELECT document.file_path` query) adds `AND document.tenant_id = %s`, bound to the tenant id of the signed token, so a link signed for tenant A never reads a document row of tenant B, and the warning `document file_path outside its tenant folder` cannot fire for another tenant's document (answer to spec check item 3). The tenant join and its `expires_at` check stay.
4. Behavior under the `app` role does not change: same responses, same `404` when the tenant row is not found after `resolve_tenant` (deleted in between), same `EvalError` message in `eval run`.
5. The comment "Row-level security leaves exactly the resolved tenant visible." above each read is removed or replaced; row-level security stays the second barrier, not the only one. The same goes for the comment above the `document_file` query.
6. In `create_message` and `run_eval`, enter `tenant_scope(tenant_id)` before the tenant read, now that the id is known before it; `assistant_config` also reads inside `tenant_scope`. `tenant_scope` stays in the route handlers and `run_eval`, not inside the `tenant_connection` dependency (answer to spec check item 1).
7. No new configuration key, migration or dependency.

**Acceptance tests.** In `apps/api/tests/test_tenant_reads_db.py`, committed by the writer. They connect as the superuser of the test database (`db.admin`), which bypasses row-level security even with `FORCE`; each test uses two tenants, so one "first row" cannot satisfy both. Before the change they fail on an assertion that shows the other tenant's data.
- `test_assistant_config_answers_with_the_tenant_of_the_key` — `GET /v1/assistants/{key}` returns the name, locale, suggested questions and notices of the key's tenant, for two keys.
- `test_messages_route_stores_and_answers_under_the_tenant_of_the_key` — `POST /v1/assistants/{key}/messages` stores the conversation and both messages under the key's tenant and answers in that tenant's default locale, for two keys.
- `test_eval_run_uses_the_llm_profile_of_the_key_tenant` — `run_eval` passes the slots of the key tenant's `llm_profile` to the answer model (a profile gives its slots; no profile gives `None`), for two keys.
- `test_file_link_signed_for_one_tenant_does_not_reach_a_document_of_another` — a file link signed for tenant A that names a ready document of tenant B gets `404` and logs no warning (added after the spec check, item 3).

**Verification.** From `apps/api`:
- `uv run --env-file ../../.env.test pytest tests/test_tenant_reads_db.py` — 4 passed.
- `uv run --env-file ../../.env.test pytest` — whole suite, no failure.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.

**Out of scope.**
- `docker-compose.prod.yml` and the deploy health check (item A7, in T-050).
- An `expires_at` re-check in the `WHERE id = %s` reads, and the window between `resolve_tenant` and the tenant read (spec check item 4). `resolve_tenant` already refuses an expired tenant; a concurrent change of `expires_at` or `public_key` inside that window is not handled, as today under row-level security.
- A NUL character in the public key of the path (spec check item 5): pre-existing `500` from `resolve_tenant`; recorded in `docs/PLAN.md` for T-040, with the NUL and lone-surrogate checks of the question.
- Reads by slug in `app/ingest.py` and `app/seed.py` (maintenance role, named by slug on purpose).
- The open minors listed in `docs/PLAN.md` for `app/eval.py` (audit plan, decision 4).
- Any change to row-level security, roles or migrations.

**Answers to the spec check (writer, 2026-12-10).**
1. Move `tenant_scope` above the tenant read; see What to build, point 6.
2. `WHERE id = %s` alone; no `expires_at` re-check and no change to how `key` is handled (Out of scope).
3. Taken: What to build, point 3, and a fourth acceptance test.
4. Not handled in this task (Out of scope).
5. Not handled in this task; recorded for T-040 (Out of scope).
6. Agreed: one object from `tenant_connection` holding the connection and the tenant id, one connection and one `resolve_tenant` per request.
7. Add the first bullet (two tenants with distinct chunks and profiles under `db.admin`) and the expired-sandbox bullet as implementer tests on the `db` fixture. Skip the concurrent-deletion race unless it can be built without a fake database or patching psycopg; the single `resolve_tenant` call is a review check, no test needed.

## Spec check (implementer, before any code)

**Contradictions and questions.**

No contradictions between the spec, `docs/spec/architecture.md`, `docs/audit-2026-12-10-action-plan.md` (item A2), and the committed acceptance tests (`apps/api/tests/test_tenant_reads_db.py`). Every other query on tenant-scoped tables in `apps/api/app/main.py` (`conversation` lookup/inserts, `message` inserts), `apps/api/app/search.py` (`chunk` and `document` in every CTE and final join), and `apps/api/app/accent_check.py` (delegates to `search`, no direct `tenant` read) already binds `tenant_id` explicitly, except `document_file` noted below.

Two small clarifications before implementation:

1. **`tenant_scope(tenant_id)` around the `tenant` read (`R-OPS-02`).** In `create_message` (`apps/api/app/main.py:236-241`), `with tenant_scope(tenant_id):` currently starts *after* reading `tenant` only because `tenant_id` was previously read from that row; `assistant_config` (`:212-223`) does not enter `tenant_scope`, and `run_eval` (`apps/api/app/eval.py:577-582`) enters `tenant_scope` after reading `llm_profile`. Now that `tenant_id` is available from `tenant_connection` (and at `eval.py:573`), should `with tenant_scope(tenant_id):` stay where it is today, or move above the `SELECT ... FROM tenant WHERE id = %s` read in `create_message` (and optionally `assistant_config` / `run_eval`) so any unexpected DB error during that read also carries `tenant_id` (matching `document_file` at `main.py:370`)? *(Note: `tenant_scope` should stay in the route handlers, not inside the sync `yield` dependency `tenant_connection`, to avoid FastAPI/AnyIO threadpool `ContextVar` cleanup issues.)*
2. **Keep `WHERE id = %s` exact vs. re-checking `expires_at` / rejecting NUL in `key`.** See items 4 and 5 below; please confirm whether `WHERE id = %s` alone and existing `key` handling stay unchanged (strictly preserving `app`-role behavior per Spec point 3).

**Attack and edge cases not covered by the spec (`Critical: yes`).**

3. **`document_file` (`apps/api/app/main.py:375-391`, currently Out of scope) leaks a bypass-RLS log/status discrepancy and checks the wrong tenant's `expires_at`.** The route runs `SELECT document.file_path FROM document JOIN tenant ON tenant.id = document.tenant_id WHERE document.id = %s AND document.status = 'ready' AND (tenant.expires_at IS NULL OR tenant.expires_at > now())` with `# Row-level security limits both tables to the signed tenant.` and no `AND document.tenant_id = %s`. Under a bypass-RLS role, if a link signed for `(tenant_A, doc_B)` targets a `ready` document of an active `tenant_B`:
   - the SQL joins and checks `tenant_B.expires_at` rather than `tenant_A.expires_at` (succeeding at the DB layer even when `tenant_A` is expired or deleted);
   - `tenant_file` (`:388-391`) rejects the mismatched folder with `404`, **but** emits `WARNING: document file_path outside its tenant folder: <doc_B>`, which does not fire if `doc_B` is missing, not `ready`, or `tenant_B` is expired (diverging from `app`-role behavior, which returns `404` silently at `:386`, and creating a server-log existence/status signal across tenants);
   - if `doc_B.file_path` were ever corrupted to point inside `<DATA_DIR>/<tenant_A>`, it would also bypass `tenant_A`'s expiry check.
   Adding `AND document.tenant_id = %s` (binding `(document_id, tenant_id)`) is a one-line fix that removes the last RLS-only query in `main.py`. Please confirm whether `document_file` stays out of scope as written or should take that clause here.
4. **TOCTOU window between `resolve_tenant(key)` and `SELECT ... FROM tenant WHERE id = %s` under `READ COMMITTED`.** In both `main.py` (`tenant_connection` -> route read) and `eval.py:572-577`, statement 1 (`resolve_tenant`) and statement 3 (`SELECT ... FROM tenant WHERE id = %s`) each take a fresh `READ COMMITTED` snapshot:
   - *Concurrent deletion:* previously, under a bypass-RLS role, deleting the resolved tenant between statements 1 and 3 silently returned another tenant's row; `WHERE id = %s` closes this and returns `404` / `EvalError` consistently with `app` role.
   - *Concurrent expiry shortening or `public_key` rotation:* natural clock passage cannot trigger this within one transaction because `now()` is `transaction_timestamp()`, but a concurrent `UPDATE tenant SET expires_at = ...` (or `public_key = ...`) between statements 1 and 3 is not re-checked by `WHERE id = %s` alone (matching current RLS `tenant_isolation`, which only checks `id = current_tenant_id()`). Confirm `WHERE id = %s` alone is intended rather than adding `AND (expires_at IS NULL OR expires_at > now())`.
5. **NUL byte (`\x00`) in path parameter `key` / `public_key` (`main.py:191`, `eval.py:572`).** A request to `/v1/assistants/pk_%00x` (or `/messages`) with a valid visitor token decodes `%00` to `"\x00"` in `key`, causing `resolve_tenant(%s)` to raise `psycopg.DataError` (HTTP `500` instead of `404`; in `run_eval`, `DataError` instead of `EvalError`). Pre-existing from T-012; confirm leaving it out of scope here (preserving Spec point 3) rather than short-circuiting `"\x00" in key` to `404`.
6. **Implementation trap if using a separate dependency.** Spec point 1 allows a separate dependency to pass `tenant_id`, but resolving `key` in a second dependency on its own connection would open an extra DB connection per request and split `resolve_tenant` from `set_tenant`. Implementation plan: yield a small frozen context object (holding `connection` and `tenant_id`) from `tenant_connection` so `resolve_tenant`, `set_tenant`, and the route read share one connection and one transaction, `resolve_tenant` runs once per request, `create_message` uses the resolved `tenant_id` directly (never overwritten from the query result), and the check order (visitor token, then public key, then question validation) is unchanged.
7. **Bypass-RLS edge cases not covered by the three acceptance tests (planned for implementer DB tests using `db`):**
   - `POST /v1/assistants/{key}/messages` under `db.admin` with two tenants that each have distinct chunks and distinct `llm_profile`s: verifying each key searches only its own chunks, passes its own `llm_profile` slots to the answer model, signs source/related URLs with its own `tenant_id`, and rejects another tenant's `conversation_id` with `404`.
   - Tenant deleted between `resolve_tenant` and the `SELECT ... FROM tenant WHERE id = %s` read under `db.admin` while another tenant exists: verifying `404` on both routes and `EvalError("Tenant row not visible ...")` in `run_eval`.
   - Expired sandbox key under `db.admin`: verifying `404` on both routes and `EvalError("Tenant not found ...")` in `run_eval`.
   - Verifying `resolve_tenant` runs once per request on both `assistant_config` and `create_message`.

## Handoff (implementer)

**What changed.**
- `apps/api/app/main.py`:
  - Added frozen dataclass `TenantContext(connection, tenant_id)` and updated `tenant_connection` / `TenantConnection` to yield `TenantContext` so `resolve_tenant` runs once per request on one connection, keeping the exact check order (visitor token, then public key, then question validation).
  - Updated `assistant_config` to read `SELECT name, default_locale, modules FROM tenant WHERE id = %s` bound to `tenant.tenant_id` inside `with tenant_scope(tenant.tenant_id):`, removing the RLS-only comment.
  - Updated `create_message` to enter `with tenant_scope(tenant_id):` before reading `SELECT default_locale, llm_profile FROM tenant WHERE id = %s` bound to `tenant.tenant_id` (using the resolved `tenant_id` directly), removing the RLS-only comment.
  - Updated `document_file` to add `AND document.tenant_id = %s` bound to `(document_id, tenant_id)` on the `document JOIN tenant` query, keeping the tenant join and `expires_at` check and removing the RLS-only comment.
- `apps/api/app/eval.py`:
  - Updated `run_eval` to enter `with tenant_scope(tenant_id):` before reading `SELECT llm_profile FROM tenant WHERE id = %s` bound to `(tenant_id,)`.
- `apps/api/tests/test_tenant_reads_extra_db.py` (new, real test Postgres via `db` fixture, no fake database or psycopg patching):
  - `test_messages_under_bypass_rls_isolates_chunks_profiles_signed_urls_and_conversations`: two tenants with distinct chunks, distinct `llm_profile`s, and PDFs under `db.admin`; verifies each key retrieves only its own chunks, passes its own `llm_profile` slots (`[FREE_GROQ]` vs `None`), signs source and refusal `related` URLs with its own `tenant_id` (opening each tenant's PDF), rejects the other tenant's `conversation_id` with `404` in both directions before any provider call, logs `question handled` under each key's `tenant_id`, and leaves `tenant_scope` clean after exit.
  - `test_expired_sandbox_is_refused_across_routes_and_eval_under_bypass_rls`: with an active showcase tenant present as the first row, verifies an expired sandbox gets `404` on `assistant_config`, `create_message` (no provider calls), and `document_file` (both its own document and the active tenant's document, with no warning), and raises `EvalError("Tenant not found ...")` in `run_eval`.
  - `test_document_file_under_bypass_rls_rejects_cross_tenant_row_even_in_same_folder`: verifies `AND document.tenant_id = %s` blocks a token signed for tenant A targeting tenant B's ready document with `404` and no warning even when `file_path` lies under tenant A's folder.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  71 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_tenant_reads_db.py` (exit 0):
  ```
  tests\test_tenant_reads_db.py ....                                       [100%]
  ======================== 4 passed, 1 warning in 2.00s =========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_tenant_reads_db.py tests/test_tenant_reads_extra_db.py` (exit 0):
  ```
  tests\test_tenant_reads_db.py ....                                       [ 57%]
  tests\test_tenant_reads_extra_db.py ...                                  [100%]
  ======================== 7 passed, 1 warning in 2.77s =========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_tenant_reads_db.py ....                                       [ 89%]
  tests\test_tenant_reads_extra_db.py ...                                  [ 89%]
  tests\test_transport_user_agent.py ...                                   [ 89%]
  tests\test_verify.py ..............................                      [ 92%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ============ 980 passed, 3 skipped, 1 warning in 76.09s (0:01:16) =============
  ```

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`apps/api/tests/test_tenant_reads_db.py`), `docs/spec/*`, `docs/decisions.md`, `docs/PLAN.md`, migrations, roles, and dependencies were not modified.
- `tests/test_transport_user_agent.py` now passes inside the sandbox with `NO_PROXY=127.0.0.1,localhost` in `.env.test`; all 980 non-live tests passed (the 3 skipped tests are `tests/test_answer_live.py`).
- Changes remain unstaged on `fix/T-026b-tenant-reads` for the orchestrator.

## Review (reviewer)

Reviewed on 2026-12-10 in a new session, from `git diff origin/main...HEAD` (local `main` is behind `origin/main`; the diff against `origin/main` holds only this task's six files).

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-01` | pass | `apps/api/app/main.py:219-232` (`assistant_config`) and `apps/api/app/main.py:248-254` (`create_message`) read `tenant` with `WHERE id = %s` bound to the id from `tenant_connection`; `apps/api/app/eval.py:577-583` does the same in `run_eval`. `test_assistant_config_answers_with_the_tenant_of_the_key`, `test_eval_run_uses_the_llm_profile_of_the_key_tenant` pass under `db.admin`. |
| `R-TEN-02` | pass | `create_message` takes `tenant_id` from `resolve_tenant` (`main.py:246`), never from the row; every later query and insert binds it (`main.py:262-319`). `test_messages_route_stores_and_answers_under_the_tenant_of_the_key` and `test_messages_under_bypass_rls_isolates_chunks_profiles_signed_urls_and_conversations` pass. |
| `R-TEN-03` (API) | pass | `document_file` adds `AND document.tenant_id = %s` (`main.py:394-397`), tenant join and `expires_at` check kept. `test_file_link_signed_for_one_tenant_does_not_reach_a_document_of_another` and `test_document_file_under_bypass_rls_rejects_cross_tenant_row_even_in_same_folder` pass with no warning logged. |
| Spec points 4-7 | pass | `404` / `EvalError` paths unchanged (`main.py:226-227`, `main.py:253-254`, `eval.py:581-582`); RLS-only comments removed; `tenant_scope` entered before each tenant read and kept out of the dependency; `resolve_tenant` called once per request (`main.py:198`); check order unchanged (`test_messages_db.py::test_auth_and_key_and_question_validation_order` passes). No configuration key, migration or dependency added. |

**Commands run by the reviewer.** From `apps/api`:

- `uv run --env-file ../../.env.test pytest tests/test_tenant_reads_db.py tests/test_tenant_reads_extra_db.py tests/test_messages_db.py -q`
  ```
  19 passed, 1 warning in 7.17s
  ```
- `uv run ruff check .` — `All checks passed!`
- `uv run ruff format --check .` — `71 files already formatted`
- `git diff b1741a3 HEAD -- apps/api/tests/test_tenant_reads_db.py` — empty: the acceptance tests were not changed by the implementation commit.

Full suite not rerun: the Handoff shows `980 passed, 3 skipped`; CI is the independent check.

**What the diff should not contain.** No unrelated changes, secrets, new dependencies or hard-coded limits. The new tests open no network connection and read no environment file (`grep` for `environ`, `getenv`, `.env`, `socket`, `httpx`, `requests`, `urlopen`, `subprocess`, `open(`: only `urllib.parse` for URL parsing).

**Findings.**
- `minor` — the implementer test imports the private context variable `_tenant_id` from `app.logs` to check that `tenant_scope` is left clean (`apps/api/tests/test_tenant_reads_extra_db.py:19`, `:236`). Acceptable in a test; a public accessor would be cleaner if `app/logs.py` is touched again.

**Verdict.** approved
