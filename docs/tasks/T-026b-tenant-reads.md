# T-026b — Tenant reads name the resolved tenant id

- **Status:** in-progress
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
- `apps/api/app/migrations/0002_row_level_security.sql`: `resolve_tenant`.

**What to build.**
1. `apps/api/app/main.py:214` (`assistant_config`) and `apps/api/app/main.py:236` (`create_message`) read the tenant row with `WHERE id = %s`, bound to the id that `resolve_tenant` returned in `tenant_connection`. The routes get that id from the dependency; `resolve_tenant` runs once per request, as today. How the dependency hands the id over (a second value, a small object, a separate dependency) is the implementer's choice, as long as the order of checks stays the same: visitor token, then key, then question validation (`tests/test_messages_db.py::test_auth_and_key_and_question_validation_order`).
2. `apps/api/app/eval.py:577` (`run_eval`) reads `llm_profile` with `WHERE id = %s`, bound to the `tenant_id` it resolved a few lines above.
3. Behavior under the `app` role does not change: same responses, same `404` when the tenant row is not found after `resolve_tenant` (deleted in between), same `EvalError` message in `eval run`.
4. The comment "Row-level security leaves exactly the resolved tenant visible." above each read is removed or replaced; row-level security stays the second barrier, not the only one.
5. No new configuration key, migration or dependency.

**Acceptance tests.** In `apps/api/tests/test_tenant_reads_db.py`, committed by the writer. They connect as the superuser of the test database (`db.admin`), which bypasses row-level security even with `FORCE`; each test uses two tenants, so one "first row" cannot satisfy both. Before the change they fail on an assertion that shows the other tenant's data.
- `test_assistant_config_answers_with_the_tenant_of_the_key` — `GET /v1/assistants/{key}` returns the name, locale, suggested questions and notices of the key's tenant, for two keys.
- `test_messages_route_stores_and_answers_under_the_tenant_of_the_key` — `POST /v1/assistants/{key}/messages` stores the conversation and both messages under the key's tenant and answers in that tenant's default locale, for two keys.
- `test_eval_run_uses_the_llm_profile_of_the_key_tenant` — `run_eval` passes the slots of the key tenant's `llm_profile` to the answer model (a profile gives its slots; no profile gives `None`), for two keys.

**Verification.** From `apps/api`:
- `uv run --env-file ../../.env.test pytest tests/test_tenant_reads_db.py` — 3 passed.
- `uv run --env-file ../../.env.test pytest` — whole suite, no failure.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.

**Out of scope.**
- `docker-compose.prod.yml` and the deploy health check (item A7, in T-050).
- The document file route (`apps/api/app/main.py`, `document_file`). It already reads with the document id and the tenant id from the signed token bounds the file to `<DATA_DIR>/<tenant id>` (`tenant_file`), so with a bypass role a link signed for tenant A and pointing at a document of tenant B still gets `404`; a test could fail there only with a document row whose `file_path` points into another tenant's folder.
- Reads by slug in `app/ingest.py` and `app/seed.py` (maintenance role, named by slug on purpose).
- The open minors listed in `docs/PLAN.md` for `app/eval.py` (audit plan, decision 4).
- Any change to row-level security, roles or migrations.

## Spec check (implementer, before any code)

Questions and contradictions, or `No questions`. This task is `Critical: yes`: also list the attack and edge cases the spec does not cover.

## Handoff (implementer)

**What changed.** Files and a line on each.

**Verification output.** The tail of the real output of each command.

**Deviations from the spec.** Or `None`.

**Notes.** Ideas, risks, anything the reviewer should look at first.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-01` | pass / fail | file:line or command output |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**
- `blocker` / `major` / `minor` — description, file:line

**Verdict.** approved | changes-requested
