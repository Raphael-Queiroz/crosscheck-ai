# Audit action plan — 2026-12-10

**Source.** A read-only audit of the whole repository (`ponytail-audit`, run by the owner on 2026-12-10). It reported 10 findings.

**Verification.** The orchestrator checked every finding against the code on `docs/T-029-baseline` at `9f38044`. All 10 facts hold. No test or command was run. Four conclusions or proposed fixes of the audit were corrected; the corrections are in the items below.

**When.** Work started on 2026-12-10 (owner, same day; first planned for 2026-12-11). Each item goes through the task loop of `AGENTS.md`, section 3: task file, failing acceptance tests, AGY spec check, AGY implementation, review, pull request.

**Paid spend expected.** US$ 0. Every test uses fakes or the local test Postgres.

## 1. Owner decisions

The owner accepted all five recommendations on 2026-12-10. Decisions 1 and 2 are written to `docs/decisions.md` by the task that implements each (T-029b and T-021b).

| # | Decision | Recommendation (accepted) |
|---|---|---|
| 1 | Item A1: does an empty `RETRIEVAL_MIN_SIMILARITY` mean the default 0.60, and no longer "threshold off"? | Yes. `-1` turns the threshold off. New entry in `docs/decisions.md` that names D-025 point 1 and D-030. |
| 2 | Item A3: does a paid call that got no answer keep its reservation? | Yes, for every no-answer case, not only timeouts. The cap can then be reached early but never passed. New entry that names D-021. This changes a spending-cap rule (owner gate). |
| 3 | Item A7: is line 22 of `docker-compose.prod.yml` fixed now, or with the rest of the file in T-050? | With T-050. Nothing deploys before the M5 gate, and the file cannot run the API today. |
| 4 | Do these tasks also take the open minors that `docs/PLAN.md` lists "for the next task that touches" `app/eval.py`, `app/seed.py` and `app/providers.py`? | No, to keep each task reviewable in one sitting. The minors stay listed in `docs/PLAN.md`. |
| 5 | Task IDs proposed in section 2. | Accept, or rename when each task file is written. |

## 2. Work items

| Item | Audit finding | Proposed task | Crit | When |
|---|---|---|---|---|
| A2 | 1 (code half): tenant reads rely on row-level security alone | T-026b | yes | 2026-12-11, first |
| A1 | 2: evidence threshold is off unless the environment sets it | T-029b | no | 2026-12-11 |
| A3 | 3: a paid call with no answer is not counted toward the cap | T-021b | yes | 2026-12-11, after decision 2 |
| A4 | 6: an evaluation run that fails keeps no result | T-028b | no | 2026-12-11 |
| A5 | 7, 8, 9: duplicated helpers | T-027b | no | 2026-12-11 if time allows |
| A6 | 5: database transaction open during the model call | inside T-040 | — | M4 |
| A7 | 1 (compose half) and 4: production compose and deploy health check | inside T-050 | — | M5, owner gate |
| A8 | 10: `chunk_document` is used only by tests | none | — | writer's call, next task that touches `app/chunking.py` |

Order: A2 before the others because it is tenant isolation. One task per session. The dates in the table were the first plan; the order stands.

AGY's test runs (owner, 2026-12-10): since T-025 the only failures inside AGY's sandbox were the two tests of `tests/test_transport_user_agent.py`, refused by the sandbox proxy (`400 Direct IP access is not allowed`), not by a missing permission. `.env.test` now sets `NO_PROXY=127.0.0.1,localhost`; AGY's permissions are unchanged.

## 3. Items in detail

### A2 — Tenant reads name the tenant id (T-026b, critical)

- **Fact.** `apps/api/app/main.py:214`, `apps/api/app/main.py:236` and `apps/api/app/eval.py:577` run `SELECT … FROM tenant` with no `WHERE`. They return the right row only because row-level security hides the others. The audit missed the third one.
- **Why it matters.** A role that bypasses row-level security (a superuser, as in `docker-compose.prod.yml:22`) gets whichever tenant row comes first.
- **Change.** Add `WHERE id = %s` with the id that `resolve_tenant` returned.
- **Acceptance test.** With two tenants and the API connected as a role that bypasses row-level security, each route answers with the tenant of the key in the request.
- **Not in this task.** The production compose file (A7).

### A1 — Threshold default 0.60 (T-029b)

- **Fact.** `apps/api/app/config.py:48` defaults to `None` and `docker-compose.yml:60` to empty, so the check of R-RET-03 is skipped. `docs/spec/architecture.md` section 9 says 0.60 (D-030). This is a follow-up of D-030, not an implementation bug: T-026 specified `None` because the value was unknown until T-029.
- **Change.** Default 0.60 in `Settings`; `${RETRIEVAL_MIN_SIMILARITY:-0.60}` in `docker-compose.yml`.
- **Trap the audit missed.** An empty value still turns the threshold off, and `.env.example` leaves the key empty. A fresh `.env` copied from it would keep the threshold off. Decision 1 settles this.
- **Tests to rewrite (writer).** `apps/api/tests/test_messages_unit.py:127` and `apps/api/tests/test_messages_extra_unit.py:117` assert that an empty value gives `None`.
- **Stays as is.** `.env.example` keeps the key without a value (`AGENTS.md`, section 7; `test_messages_extra_unit.py:139`).

### A3 — A paid call with no answer keeps its reservation (T-021b, critical)

- **Fact.** `apps/api/app/providers.py:612-616` (answers) and `:756-758` (embeddings) give the reservation back on `TransportError`, which includes a timeout. A timeout does not show that the provider did not bill the request.
- **Size of the leak today.** After a no-answer the answer slot rests for `LLM_SLOT_COOLDOWN_SECONDS` (60), so at most one uncounted call per minute per paid slot, each at most `PAID_MAX_REQUEST_USD` (US$ 0.01). Embeddings have no rest but cost a fraction of a cent.
- **Change.** Keep the reservation on a no-answer (decision 2).
- **Tests to rewrite (writer).** `apps/api/tests/test_providers_unit.py:803` asserts the release on a `TimeoutError` for embeddings; check `:217` and `:268` too. `apps/api/tests/test_providers.py:365` (HTTP 500 releases) stays.
- **Blocked until.** Decision 2 and its entry in `docs/decisions.md`.

### A4 — A failed evaluation run keeps its finished items (T-028b)

- **Fact.** `apps/api/app/eval.py:569-683` writes the JSON and the Markdown only after the last item. A failure at item 49 of 50 loses 48 results.
- **What is lost.** Mostly the day's free quota (the Groq quota is a 24-hour window), and a few cents of `judge-gemini`.
- **Change.** On a failure, write the items finished so far with `"complete": false`.
- **Trap.** The partial file must not overwrite a complete result of the same date and tenant. The spec names a separate file for it.

### A5 — One copy of each helper (T-027b)

- **Redaction.** `apps/api/app/ingest.py:385`, `apps/api/app/migrate.py:155-173` and `apps/api/app/seed.py:1041` differ. Only `seed._redact_text` removes a password given in `key=value` form. Keep it in one shared module and delete the other two.
- **Slug rule.** `apps/api/app/golden_check.py:19` accepts a slug with spaces around it; `apps/api/app/seed.py:154` rejects it. Keep the seed version.
- **Vector literal.** `apps/api/app/ingest.py:48` and `apps/api/app/search.py:142`. Keep the search version.
- **Traps.** The search version also rejects an all-zero vector and its messages say `query_vector`; tests of `ingest` may assert the old messages. The owner rule on `tests/test_ingest_unit.py` (`docs/PLAN.md`, M2 notes) applies.

### A6 — Transaction open during the model call (for T-040)

- **Fact.** `tenant_connection` (`apps/api/app/main.py:182-195`) opens a transaction and `generate_answer` (`apps/api/app/pipeline.py:121`) runs inside it: up to about 70 s with the D-022 values.
- **Correction to the audit.** A `commit()` after `search(...)` only ends the transaction. The connection and the worker thread stay busy until the request ends, so it does not prevent the stall the audit describes. The limits of T-040 do.
- **Change, as hygiene.** `connection.commit()` after `search(...)` in `answer_question`, and `set_tenant` again before the inserts in `create_message` (`main.py:278-315`). `search` already sets the tenant itself (`apps/api/app/search.py:186`), so `eval` is not affected.

### A7 — Production compose and deploy health check (for T-050)

- **Fact 1.** `docker-compose.prod.yml:22` logs the API in as `POSTGRES_USER`, a superuser, which bypasses row-level security even with `FORCE`. `docker-compose.yml:33` uses `app`.
- **Fact 2.** The file has no `migrate` service, no files volume and none of the API settings. Not exposed today: no deploy secret exists and the API could not serve a route with this file.
- **Fact 3.** `.github/workflows/ci.yml:198` checks the web root, which returns HTTP 200 even when the page says "API is down" (`apps/web/app/page.tsx`).
- **For T-050.** The API logs in as `app`; add `migrate`, the files volume and every API setting; replace the `curl` on the web root with a health check on the `api` service and `docker compose up -d --wait`. The audit proposed `grep 'API is up'`, which ties the deploy to the text of a page that M3 replaces.

## 4. Not verified

- The audit's count of 3 to 5 extra database connections per message.
- The audit's estimate of about 65 lines removed.
- No test was run for this plan.
