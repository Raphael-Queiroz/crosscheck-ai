# T-033a — Ingestion worker inside the API, paid embedding rest, shared `data/` folder

- **Status:** in-progress
- **Milestone:** M3
- **Critical:** yes
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-033a-api-worker`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The API process runs the ingestion worker in a background thread, so a document registered as `pending` (by the trial uploads of T-033) is indexed without `seed`. Only that thread uses the maintenance role. The worker no longer overwrites a document that left `processing`, `seed` indexes only its own tenants, and a paid embedding key that got no answer rests before the next paid embedding.

**Requirements covered.**
- `R-ING-04` — the worker runs in the background inside the API and picks up documents left `processing` when the API starts.
- `R-ING-06` — `seed` processes only the documents of its showcase tenants.
- `R-LLM-03` — the paid embedding key rests after a call with no answer (D-037 point 3).
- `R-TEN-05` — no route uses the maintenance role; only the worker thread does.

**Read first.**
- `docs/decisions.md`: D-021, D-025 point 7, D-026 point 6, D-027 points 4, 5 and 10, D-034, and **D-037** (owner decisions for this task: points 1, 2 and 3; points 4 to 8 are for T-033, not this task).
- `docs/spec/architecture.md` sections 4, 7, 8 and 9 (`WORKER_POLL_SECONDS` is new).
- `docs/PLAN.md`: the M2 notes "For T-033 from T-026", "For T-033 and T-041 from the T-021b spec check", and the T-027 review note on the seed's `run_once` loop.
- `apps/api/app/ingest.py` (`Ingestor`, `run_worker`), `apps/api/app/providers.py` (`_paid_embed`, `_embed_call`, the rest of answer slots in `_attempt`), `apps/api/app/main.py`, `apps/api/app/config.py`, `apps/api/app/seed.py` (`run_seed`), `docker-compose.yml`, `.env.example`.

**Freeze.** The T-029 clinic evaluation round runs today, 2026-12-11, at 18:20. Until then nothing may change in prompts, retrieval thresholds or search: do not touch `app/answer.py`, `app/search.py`, `app/pipeline.py`, `app/verify.py`, `app/eval.py`, the migrations, `RETRIEVAL_*` values or `eval/`. Nothing in this task needs them.

**What to build.**

1. **Worker settings** (`app/config.py`). A new settings class `WorkerSettings(BaseSettings)`, separate from `Settings`, with:
   - `database_url_maintenance: str`, required, rejected when empty or only whitespace;
   - `worker_poll_seconds: float = 2`, a positive finite number (reject `0`, negatives, `inf`, `nan` and booleans).
   - A cached getter `get_worker_settings()`, like `get_settings()`.
   - `Settings` must not gain a maintenance field: the settings every route receives hold no maintenance credential (`R-TEN-05`).
   - Add `WORKER_POLL_SECONDS` to `.env.example` with a one-line comment (`DATABASE_URL_MAINTENANCE` is already listed; update its comment to say the API's worker uses it too).

2. **Worker in the API process** (`app/main.py`, FastAPI lifespan).
   - On startup, resolve the settings, the worker settings and the provider layer through `app.dependency_overrides` when an override is set for `get_settings`, `get_worker_settings` or `get_providers`, otherwise by calling them. The worker uses the **same** provider layer object as the routes, so a rest of the paid embedding key started by a question also holds for indexing and the other way round.
   - Build an `Ingestor` with the maintenance URL, `Settings.database_url` (app role), `Settings.data_dir`, `Settings.chunk_chars`, `Settings.chunk_overlap`, `embed=providers.embed_documents` and `embedding_model=providers.settings.embed_model`, and no tenant limit.
   - Start `ingest.run_worker(ingestor, stop_event, worker_settings.worker_poll_seconds)` in a daemon thread named exactly `ingest-worker`. `run_worker` already calls `recover_interrupted` once, so a document left `processing` by a killed API is processed again (`R-ING-04`).
   - On shutdown, set the stop event and join the thread, so no `ingest-worker` thread is alive after the lifespan ends.
   - If the worker settings are invalid (for example `DATABASE_URL_MAINTENANCE` unset or blank) the API does not start: the startup raises the validation error, which names the field, and no thread is started. Never log or print the value of the URL.
   - Nothing in a request path may connect with the maintenance URL or read it; only the `ingest-worker` thread uses it.

3. **Writes only from `processing`** (`app/ingest.py`, the second half of the T-022 review item). From now on `seed`, the worker and a restart can touch the same documents.
   - `_process_document`: delete the old chunks, insert the new chunks and set `ready` in one transaction, and set `ready` only `WHERE ... AND status = 'processing'`. If no row matched, roll the transaction back (no chunk written, the other writer's chunks untouched) and log a warning with the document id and tenant id.
   - `_mark_failed`: set `failed` only `WHERE ... AND status = 'processing'`, and delete the document's chunks only when that update matched, in the same transaction.
   - Putting a document back to `pending` (point 4) follows the same rule.

4. **Paid embedding rest** (`app/providers.py`, D-037 point 3).
   - New exception `PaidEmbedResting(LimitReached)`.
   - When a paid embedding call gets no answer (`TransportError`, the D-034 case), the paid embedding key rests until `LLM_SLOT_COOLDOWN_SECONDS` after the **end** of that call (the clock read after the transport returns or raises, as `_attempt` does for answer slots). The call that got no answer still raises `ProviderError` and keeps its reservation (D-034).
   - While the key rests, `_paid_embed` raises `PaidEmbedResting` before reserving anything and before any transport call. This covers `embed_documents` and the paid fallback of `embed_query`; a question that falls to the resting paid key therefore gets `limit_reached` through the existing `except LimitReached` of the pipeline (no pipeline change).
   - Unchanged: a paid call refused with an HTTP status (4xx, 429, 5xx) starts no rest; the daily or per-request cap still raises a plain `LimitReached`; a successful call starts no rest; the free key of `embed_query` is not affected by the paid rest.
   - Rest state lives in the `ProviderLayer` object, as the answer-slot rests do. No new configuration key.

5. **The worker and a resting key** (`app/ingest.py`).
   - `run_once` catches `PaidEmbedResting` **before** `LimitReached`: the document goes back to `pending` with `failure_reason` unchanged (`NULL`), no chunk is written, and `run_once` returns `False`, so `run_worker` waits `poll_seconds` before claiming again (no tight loop while the key rests). Update the `run_once` docstring: `False` means nothing was processed.
   - A plain `LimitReached` (paid daily cap) still marks the document `failed` with reason `limit_reached`.

6. **Seed limited to its tenants** (`app/ingest.py`, `app/seed.py`).
   - `Ingestor` takes an optional keyword `tenant_ids` (a collection of tenant ids, default `None` = every tenant). When given, `claim_next`/`run_once` claim only `pending` documents of those tenants, and `recover_interrupted` touches only their documents.
   - `run_seed` passes the ids of the showcase tenants it seeds, so it never claims (or pays to embed) a trial's or any other tenant's document. Keep D-027 points 4 and 10 as they are.

7. **Compose and files** (`docker-compose.yml`, D-037 points 1 and 2).
   - `api` service: add `DATABASE_URL_MAINTENANCE: postgresql://maintenance:${MAINTENANCE_DB_PASSWORD:?set MAINTENANCE_DB_PASSWORD in .env}@db:5432/${POSTGRES_DB:?set POSTGRES_DB in .env}` and `WORKER_POLL_SECONDS: ${WORKER_POLL_SECONDS:-2}`.
   - `api` service: replace `files-data:/data:ro` with exactly `./data:/data` (write access), and update the comment above it (D-037 point 1).
   - Remove the `files-data` entry from the top-level `volumes`. No other service gets `DATABASE_URL_MAINTENANCE`.
   - Do not touch `docker-compose.prod.yml` (M5, owner gate).

**Acceptance tests.** Committed on the branch by the writer before implementation. Do not edit them (`AGENTS.md` section 4); write your own tests in new files.
- `apps/api/tests/test_paid_embed_rest.py`
  - `test_resting_error_is_a_limit_reached` — `PaidEmbedResting` is a `LimitReached`, not a `ProviderError`.
  - `test_paid_embedding_with_no_answer_rests_the_paid_key_without_a_call_or_a_reservation` — after a no-answer call, the next paid embedding within the rest makes no call and reserves nothing.
  - `test_paid_key_works_again_once_the_rest_is_over` — after `LLM_SLOT_COOLDOWN_SECONDS` the key is called again.
  - `test_rest_is_counted_from_the_end_of_the_call_with_no_answer` — the rest starts when the call ended, not when it started.
  - `test_paid_embedding_refused_with_an_http_status_does_not_rest_the_key` — 429, 500, 503, 400 start no rest.
  - `test_question_gets_limit_reached_while_the_paid_key_rests` — `embed_query` with the free key refused falls to the resting paid key and raises `PaidEmbedResting` without calling it.
  - `test_question_on_the_free_key_is_not_affected_by_the_paid_rest`
  - `test_daily_cap_raises_a_plain_limit_reached_not_a_rest`
  - `test_a_successful_paid_embedding_does_not_start_a_rest`
- `apps/api/tests/test_ingest_guard_db.py` (test Postgres)
  - `test_ready_is_not_written_when_the_document_left_processing` — no `ready`, no chunks.
  - `test_failed_is_not_written_and_chunks_stay_when_the_document_left_processing` — another writer's `ready` and chunks survive.
  - `test_ready_is_still_written_from_processing`
  - `test_resting_paid_key_puts_the_document_back_to_pending` — `pending`, no reason, no chunks, `run_once` returns `False`.
  - `test_resting_does_not_overwrite_a_document_that_left_processing`
  - `test_paid_daily_cap_still_marks_the_document_failed` — `failed` / `limit_reached`.
  - `test_worker_waits_between_claims_while_the_paid_key_rests` — `run_worker` claims once per wait, not in a tight loop.
  - `test_ingestor_limited_to_tenants_claims_only_their_documents`
  - `test_seed_does_not_index_another_tenants_pending_document` — a trial's `pending` document stays `pending` and its text is never embedded by `run_seed`.
- `apps/api/tests/test_api_worker_db.py` (test Postgres)
  - `test_worker_in_the_api_indexes_and_only_it_uses_the_maintenance_role` — with the API started, a `pending` and an interrupted `processing` document become `ready`; every route (`/health`, `/v1/visitors`, assistant config, allowed origins, messages, document file) works; every maintenance-role connection was opened by the `ingest-worker` thread; the thread is gone after shutdown.
  - `test_api_does_not_start_without_a_maintenance_url` — unset, empty or blank: startup fails naming the field, no worker thread, no document touched.
- `apps/api/tests/test_worker_config.py`
  - `test_the_settings_routes_receive_hold_no_maintenance_url`, `test_worker_settings_defaults`, `test_worker_settings_read_the_environment`, `test_blank_maintenance_url_is_rejected`, `test_worker_poll_seconds_must_be_a_positive_finite_number`, `test_every_worker_setting_is_listed_in_env_example`.
  - `test_api_container_gets_the_maintenance_url_and_the_poll_interval`, `test_no_other_published_service_gets_the_maintenance_url`, `test_api_mounts_the_repository_data_folder_with_write_access`.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- `uv run --env-file ../../.env.test pytest tests/test_paid_embed_rest.py tests/test_ingest_guard_db.py tests/test_api_worker_db.py tests/test_worker_config.py` — all pass.
- `uv run --env-file ../../.env.test pytest` — the whole suite passes (the Postgres test database is at `127.0.0.1:5432`). If an old test in `tests/test_ingest_unit.py` breaks only because a query changed, follow the owner rule in `docs/PLAN.md` (T-022 review finding 5).
- No paid call and no real provider call: every test uses fakes. Expected spend US$ 0.

**Out of scope.**
- The trial routes, upload validation, `python-multipart` and every `SBX_*` key (T-033, D-037 points 4 to 8).
- Rest or stop of the paid key after an HTTP error; any change to the free embedding key.
- Deleting expired trials (T-043), limits per visitor or IP (T-040), global ceilings (T-041).
- `docker-compose.prod.yml`, the deploy job, secrets (M5).
- Anything under the freeze above. No new dependency.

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
| `R-ING-04` | | |
| `R-ING-06` | | |
| `R-LLM-03` | | |
| `R-TEN-05` | | |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**

**Verdict.**
