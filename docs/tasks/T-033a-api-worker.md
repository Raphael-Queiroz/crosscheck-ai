# T-033a — Ingestion worker inside the API, paid embedding rest, shared `data/` folder

- **Status:** approved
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

**Answers to the spec check (writer, 2026-12-11).** These are part of the spec; numbers follow the Spec check below.

1. Done by the writer on the branch: `tests/test_document_file.py::test_the_api_container_mounts_the_files_read_only` became `test_the_api_container_mounts_the_repository_data_folder`, and `tests/test_messages_unit.py::test_the_api_container_gets_no_maintenance_credentials` became `test_the_api_container_gets_no_admin_credentials` (both encoded D-025/D-026 points that D-037 replaced). Do not touch them.
2. The implementer updates `tests/test_no_answer_reservation_db.py` and `tests/test_no_answer_reservation_extra_unit.py` (implementer tests of T-021b): give each concurrent thread its own `ProviderLayer` over the shared `PgUsageStore`, keep the assertion that spend never passes the daily cap, and advance the clock past `COOLDOWN` in the cap tests so they test the cap and not the rest. Say in the Handoff which tests changed and why.
3. Keep `tests/test_isolation.py` untouched, and do not write the upper-case literal in `config.py` or `main.py`.
4. Yes: `embed_query` passes a fresh `self.now()` to `_paid_embed`. This also closes the `docs/PLAN.md` minor about a free-key call ending after 00:00 UTC; add your own test for it.
5. Yes to both: every `psycopg.connect` of `Ingestor` passes `connect_timeout=CONNECT_TIMEOUT_SECONDS` (from `app.db`); the fake in `tests/test_ingest_unit.py` may accept keyword arguments, or apply the owner rule of `docs/PLAN.md` (T-022 review finding 5). Shutdown sets the stop event, then `join()` with no timeout.
6. Yes: in `_process_document` run the `UPDATE ... SET status = 'ready' ... AND status = 'processing'` first; if it matched no row, roll back and warn; otherwise delete the old chunks and insert the new ones in the same transaction. Every writer locks `document` before `chunk`.
7. Write `WORKER_POLL_SECONDS=2` in `.env.example` (not empty), with its comment. A blank value is rejected, like the other numeric keys.
8. Both accepted as Stage 1 constraints: one API process (architecture section 8), and `seed` runs while the `api` service is stopped. The writer added that rule to the paid `seed` row of the `AGENTS.md` section 8 table. No lease column and no migration.
9. Yes to every point: `worker_settings` and the `Ingestor` stay local to the lifespan; everything is resolved and validated before the thread starts; the requeue uses the app role under `set_tenant`; `database_url_maintenance` has `repr=False` and only field validators. `run_worker` logs the exception type and its message passed through `redact_text` with both URLs of the ingestor, without the traceback. No check of the user name inside the URL.
10. Yes to the whole plan: `tenant_ids is not None`, every element validated as a UUID (a bare `str` or `bytes` rejected), stored as a tuple, an empty tuple claims and recovers nothing without a query, `ANY(%s::uuid[])` otherwise. In `run_seed`, keep the validation of `chunk_chars`, `chunk_overlap` and `embedding_model` before `_prepare_seed`. `WorkerSettings` stays in `app/config.py`, read only by `app/main.py`.
11. Yes to all: a dedicated attribute guarded by `self._lock`, extended with `max`, checked with `now < until`. The in-flight reservations at the start of an outage and the PDF re-read once per wait while the key rests are accepted (trial files are small; T-033 bounds them). `run_once` returns `False` after `PaidEmbedResting` even when the requeue matched no row.
12. `worker_poll_seconds` must also be at most `threading.TIMEOUT_MAX` (a platform constant, not a new limit), so a huge value fails at startup instead of killing the thread; add a test. `get_providers` stays as it is. The `./data` write permission on Linux goes to T-033 and M5 (noted in `docs/PLAN.md`).
13. The planned tests are welcome, in new files.

After the handoff (writer, 2026-12-11): answer 9 made `tests/test_messages_unit.py::test_the_worker_loop_survives_an_exception_and_keeps_going` (T-026) out of date, as the Handoff notes. The writer changed it to require an `ERROR` record that names the exception and carries no traceback; with that change the task's tests and `tests/test_messages_unit.py` pass (73 passed).

## Spec check (implementer, before any code)

**Contradictions and questions.**

Checked the spec against `docs/spec/requirements.md` (`R-ING-04`, `R-ING-06`, `R-LLM-03`, `R-TEN-05`), `docs/spec/architecture.md` (sections 4, 7, 8, 9), `docs/decisions.md` (D-021, D-025..027, D-034, D-037), `docs/PLAN.md`, the cited source files, and all existing tests in `apps/api/tests/`. No contradiction with the freeze (none of the frozen files or `RETRIEVAL_*` values need changes) or with the four new acceptance test files.

Three existing tests conflict with T-033a and will fail or flake during the full-suite Verification run unless updated first, plus four clarifications:

1. **Contradiction with two existing acceptance tests on `docker-compose.yml` (`AGENTS.md` section 4 forbids the implementer from editing acceptance tests):**
   - `apps/api/tests/test_document_file.py:447-454` (`test_the_api_container_mounts_the_files_read_only`, T-026a / old D-026 point 6) asserts `"      - files-data:/data:ro" in api` and `"  files-data:" in volumes`, which directly contradicts Spec point 7 and `test_worker_config.py::test_api_mounts_the_repository_data_folder_with_write_access` (D-037 point 1).
   - `apps/api/tests/test_messages_unit.py:194-198` (`test_the_api_container_gets_no_maintenance_credentials`, T-026 / old D-025 point 7) asserts `"MAINTENANCE" not in service`, which directly contradicts Spec point 7 and `test_worker_config.py::test_api_container_gets_the_maintenance_url_and_the_poll_interval` (D-037 point 2). Its second assertion (`"DATABASE_URL_ADMIN" not in service`) still holds.
   Please remove or update both tests on the branch before implementation starts.
2. **Existing concurrency test from T-021b will fail/flake under paid-embedding rest:**
   - `apps/api/tests/test_no_answer_reservation_db.py:222-267` (`test_pg_concurrent_paid_embedding_no_answers_never_exceed_daily_cap`, implementer test from T-021b) launches 6 threads against a single shared `ProviderLayer` where `handler` immediately raises `TransportError`, asserting `outcomes.count("provider_error") == 3` (`allowed`), `len(transport.calls) == 3`, and `store.paid_spent_micro_usd(T0) == 3 * reserved`. Once the first thread hits `TransportError` and starts the paid-embedding rest on that shared `ProviderLayer`, slower threads hit `PaidEmbedResting` before calling `transport` or reserving, yielding fewer than `3` calls/reservations.
   - Note also that `test_no_answer_reservation_db.py:137-139, 163-164` and `test_no_answer_reservation_extra_unit.py:264-265, 295-296` still pass (since `PaidEmbedResting` inherits from `LimitReached`), but without advancing the clock past `COOLDOWN` they now hit the rest instead of the daily cap.
   Confirm whether the implementer should update `test_no_answer_reservation_db.py` (e.g., giving each concurrent thread its own `ProviderLayer` over the shared `PgUsageStore`, matching how the sibling answer test uses separate slots, and advancing the clock in the cap tests) or whether the writer will update it.
3. **Static credential-reader check in `apps/api/tests/test_isolation.py:23, 301-312` (`R-TEN-05`):**
   `test_only_the_migration_command_reads_admin_or_maintenance_credentials` scans `apps/api/app/**/*.py` for the uppercase literals `"DATABASE_URL_ADMIN"`, `"DATABASE_URL_MAINTENANCE"`, `"MAINTENANCE_DB_PASSWORD"` and asserts `readers <= {"migrate.py", "ingest.py", "seed.py"}`. With `WorkerSettings` in `app/config.py`, `config.py` reads `DATABASE_URL_MAINTENANCE` at runtime via Pydantic's lowercase field name `database_url_maintenance`; the existing test passes only as long as neither `config.py` nor `main.py` contains the uppercase literal in a comment or docstring. Confirm keeping `test_isolation.py` untouched (and avoiding the uppercase literal in `config.py`/`main.py`), or let us know if you want to update `test_isolation.py`.
4. **Fresh `self.now()` on paid fallback in `ProviderLayer.embed_query` (`apps/api/app/providers.py:712, 727`):**
   `embed_query` currently captures `now = self.now()` once before the free-key call and passes that same `now` to `self._paid_embed([text], now)`. If the paid key's rest expires during a slow free-key call (e.g. rest ends at `t = 60`, question starts at `t = 55`, free key times out at `t = 65`), passing the stale `now = 55` into `_paid_embed` would falsely raise `PaidEmbedResting` even though the rest has already ended (and similarly triggers the `docs/PLAN.md` minor across 00:00 UTC). Confirmed no existing test passes a sequence-based `now` callable (every test uses `Clock()`). Confirm changing line 727 to `self._paid_embed([text], self.now())`.
5. **Shutdown join and `connect_timeout` in `Ingestor` (`apps/api/app/main.py`, `apps/api/app/ingest.py`):**
   - `Ingestor`'s `psycopg.connect(...)` calls (`ingest.py:133, 162, 206, 245, 285`) currently omit `connect_timeout=CONNECT_TIMEOUT_SECONDS` (unlike `main.py` and `db.py`). If Postgres stalls during shutdown, an unbounded `connect` can hang `thread.join()` for minutes. Confirm passing `connect_timeout=CONNECT_TIMEOUT_SECONDS` on `Ingestor`'s `psycopg.connect` calls (note: `tests/test_ingest_unit.py`'s `_FakeDb.connect` only accepts `(self, conninfo: str)`, so passing a keyword would trigger the `PLAN.md` T-022 finding 5 rule unless `_FakeDb.connect` or the duplicate unit tests are handled accordingly).
   - Confirm that lifespan shutdown calls `stop_event.set()` followed by `thread.join()` with no short timeout (so an in-flight document finishes cleanly and `worker_threads() == []` is guaranteed after lifespan exit, relying on `LLM_REQUEST_TIMEOUT_SECONDS` and `connect_timeout` to bound wait time; note a multi-batch large PDF could still take multiple request timeouts to finish before `join()` returns).
6. **Statement order inside `_process_document` (`apps/api/app/ingest.py:245-282`):**
   Spec point 3 describes `_process_document` as deleting old chunks, inserting new chunks, and setting `ready` only `WHERE ... AND status = 'processing'`, rolling back if 0 rows matched — whereas `_mark_failed` sets `failed` first and deletes chunks only when that matched. Running `DELETE FROM chunk` before `UPDATE document` in `_process_document` while `_mark_failed` runs `UPDATE document` before `DELETE FROM chunk` creates a lock-order inversion deadlock on Postgres when both run concurrently on a document with existing chunks. Running `UPDATE document SET status = 'ready', ... WHERE id = %s AND tenant_id = %s AND status = 'processing'` **first** inside the single transaction (and returning/rolling back with a warning if `rowcount == 0`, otherwise deleting old chunks and inserting new chunks before committing) gives identical atomic external visibility (Postgres snapshot isolation), locks `document` before `chunk` everywhere (zero deadlock), avoids wasted chunk writes/locks on lost races, and stays compatible with `tests/test_ingest_unit.py` (whose `_FakeConnection` has no `.rollback()` method). Confirm this statement order is acceptable.
7. **`WORKER_POLL_SECONDS` in `.env.example` and blank env values:**
   Confirm leaving `WORKER_POLL_SECONDS=` empty in `.env.example` (matching `CHUNK_CHARS=`, `QUESTION_MAX_CHARS=`, `EVAL_ITEM_INTERVAL_SECONDS=`) with `(default 2)` in its comment, and letting Pydantic reject blank `WORKER_POLL_SECONDS=""` (unlike `RETRIEVAL_MIN_SIMILARITY`, D-033; `docker-compose.yml` uses `${WORKER_POLL_SECONDS:-2}`).

**Attack and edge cases not covered by the spec (`Critical: yes`).**

8. **ABA race on `status = 'processing'` and live API worker racing with `seed` (`R-ING-04`, `R-ING-06`):**
   - *Live `seed` vs running API worker:* `run_seed` registers showcase documents as `pending` (`seed.py:951`) before entering `while ingestor.run_once():` (`seed.py:986`). If the API container is running at the same time (its worker has `tenant_ids=None`), the API worker can claim one or more newly inserted showcase documents (`status = 'processing'`). `run_seed`'s loop then exits when no showcase document remains `pending`, and its final check (`seed.py:1003-1021`) fails with `SeedError("... (processing)")` even though the API worker is actively indexing it.
   - *ABA race across `recover_interrupted()`:* If the API starts/restarts while `seed` (or a second process) is actively embedding a document (`status = 'processing'`), the API worker's startup `recover_interrupted()` (no tenant filter) resets that active document to `pending` and immediately claims it back to `processing`, paying to embed it a second time in parallel. Because the status returned to `'processing'`, the `WHERE status = 'processing'` guard cannot distinguish the older claim from the newer claim: if the first writer finishes or fails while the second writer owns `'processing'`, the first writer's `UPDATE ... WHERE status = 'processing'` still matches (overwriting or failing the second writer's work). Full ABA prevention would require a claim token / lease column (a schema migration, which is frozen/out of scope).
   Confirm both are accepted operational constraints in Stage 1 (single API process per architecture section 8; `seed` runs when the API is not racing it, and the `status = 'processing'` guard stops writes after a document leaves `processing` to `pending`/`ready`/`failed`).
9. **Maintenance credential exposure (`R-TEN-05`):**
   - *Lifespan isolation:* Keep `worker_settings` and `ingestor` strictly local to `lifespan` in `app/main.py` — never attach them to `app.state` or pass them to any dependency or route. Resolve `worker_settings`, `settings`, `providers`, and build `Ingestor` before creating the thread, so invalid config fails startup with zero threads started and zero maintenance connections opened. Do not call `recover_interrupted()` on the startup thread: `run_worker` calls it inside `ingest-worker`, ensuring only `ingest-worker` ever connects as `maintenance`.
   - *Requeue on `PaidEmbedResting`:* Putting a document back to `pending` runs under `self.app_conninfo` with `set_tenant(connection, tenant_id)`, never `self.maintenance_conninfo` (architecture section 4: `maintenance` is only for finding work).
   - *Secret redaction in logs/errors:* Set `Field(repr=False)` on `WorkerSettings.database_url_maintenance` and use field validators only (no `model_validator` that includes all field values in `ValidationError`), so invalid `WORKER_POLL_SECONDS` or repr logging never echoes the maintenance URL. Note: `run_worker` (`ingest.py:310-318`) currently logs `logger.exception(...)` without redacting `maintenance_conninfo` / `app_conninfo` via `app.redact.redact_text`; if a malformed URL or connection error echoes the conninfo string, it could leak into stdout logs. Confirm whether `run_worker` should log a redacted error message (via `redact_text`) instead of raw `logger.exception`, or keep `logger.exception` unchanged.
   - *Role inside `DATABASE_URL_MAINTENANCE`:* `WorkerSettings` validates non-blank only (it does not parse the URL to enforce `user=maintenance` as `migrate.py` guards `DATABASE_URL_ADMIN`), while `docker-compose.yml` fixes the user to `maintenance`. Confirm no URL-role check is wanted in `WorkerSettings`.
10. **Tenant-filter edge cases in `Ingestor` (`app/ingest.py`, `app/seed.py`):**
    - *Empty `tenant_ids=[]` vs `tenant_ids=None`:* A naive `if self.tenant_ids:` check would treat an empty collection `[]` as falsy and silently claim/recover **every** tenant's documents (including sandboxes). Implementation plan: explicitly check `tenant_ids is not None`; validate every element with `uuid.UUID(str(tid))` at `__init__` (rejecting bare `str`/`bytes` so a single UUID string cannot be iterated character-by-character), store an immutable `tuple[uuid.UUID, ...]` (defending against caller mutation), short-circuit empty `()` to return `None` / `0` without hitting Postgres (also avoiding psycopg 3 untyped-empty-array issues), and cast `ANY(%s::uuid[])` when non-empty.
    - *Early validation in `run_seed` (`seed.py:830`):* Currently `Ingestor(...)` is constructed at line 830 before `_prepare_seed` and before `tenant_ids` are upserted (`:890-922`). Moving `Ingestor` construction after the upsert requires keeping upfront validation of `chunk_chars`, `chunk_overlap`, and `embedding_model` before `_prepare_seed` so bad arguments still abort before any download or database write (D-027 point 2).
    - *`app/ingest.py` import guard:* `tests/test_ingest_unit.py:1104-1107` asserts `"app.config" not in source` of `app/ingest.py`, so `WorkerSettings` must stay in `app/config.py` and be read only from `app/main.py`.
11. **Paid-embedding rest thread safety, namespace isolation, and multi-batch / CPU behavior (`app/providers.py`, `app/ingest.py`):**
    - *Slot-name collision:* Store the paid-embedding rest timestamp in a dedicated `self._paid_embed_resting_until: datetime | None = None` attribute (not in `self._resting_until`), so no `Slot.name` from `LLM_SLOTS` can ever collide with it. Protect reads and writes with `self._lock`, extend monotonically with `max(until, current)` so concurrent `TransportError`s finishing out of order never shorten the rest, and check with strict `now < until` (so at `now == until` the rest is over, matching `test_paid_embed_rest.py:92`).
    - *In-flight concurrency during an outage:* Because `self._lock` is not held during network I/O (matching `_attempt`), concurrent calls already past the rest check when an outage begins (e.g., 1 worker batch + concurrent free-fallback queries at that instant) can each keep 1 reservation before the first `TransportError` activates the rest; all subsequent calls then raise `PaidEmbedResting` with zero reservations and zero transport calls.
    - *Multi-batch document interrupted mid-way by a concurrent query's `TransportError`:* If batch 1 of a document succeeds and a concurrent question's paid fallback triggers a rest before batch 2, batch 2 raises `PaidEmbedResting`, the document returns to `pending` with no chunks written, and batch 1's settled spend stays in `usage_counter` (retrying after the rest re-embeds the whole document, per D-027 point 4).
    - *Repeated PDF extraction while resting (CPU/disk):* While the paid key rests for `LLM_SLOT_COOLDOWN_SECONDS` (60 s), `run_worker` claims a `pending` document every `WORKER_POLL_SECONDS` (2 s), runs `extract_pages` + `chunk_pages`, hits `PaidEmbedResting` in `self.embed`, puts the document back to `pending`, and sleeps — re-parsing the PDF up to ~30 times per cooldown with zero paid spend. `test_ingest_guard_db.py:144-160` explicitly expects `embed` to be called once per wait. Confirm this trade-off is accepted (no `ProviderLayer` coupling in `Ingestor`).
    - *`PaidEmbedResting` vs `LimitReached` when document already left `processing`:* Even if the requeue `UPDATE ... WHERE status = 'processing'` matches 0 rows (another writer already moved the document), `run_once` still returns `False` so `run_worker` waits `poll_seconds` instead of spinning on the next pending document while the key rests.
    - *`PaidEmbedResting` leaves `failure_reason` unchanged and touches no chunks:* `UPDATE document SET status = 'pending' WHERE id = %s AND tenant_id = %s AND status = 'processing'` keeps `failure_reason` (`NULL`) and avoids deleting chunks from a document that was being reprocessed.
12. **Miscellaneous edge cases (`WorkerSettings`, `get_providers`, `./data:/data` permissions):**
    - *Extreme finite `WORKER_POLL_SECONDS`:* A huge finite value like `1e308` passes `gt=0, allow_inf_nan=False` but raises `OverflowError` in `threading.Event.wait()`. Confirm no upper bound is added (no new limit rule / magic number).
    - *`get_providers()` with overridden `get_settings` in lifespan:* `main.get_providers()` (`main.py:60`) calls `get_settings()` directly rather than checking `app.dependency_overrides[get_settings]`. That is pre-existing (T-026); in `lifespan` we resolve each of `get_settings`, `get_worker_settings`, and `get_providers` through `app.dependency_overrides` as specified.
    - *`./data:/data` bind-mount permissions on Linux (`Dockerfile:18, 29`):* The `api` container runs as non-root UID `10001` (`app`). On Linux hosts, if `./data` is auto-created by Docker as `root:root 0755` or created by host `seed` as host-UID `0755`, UID `10001` will be able to read seed files but may hit `PermissionError` when writing trial uploads in T-033 (Windows Docker Desktop bind mounts are permissive). Noted for awareness / T-033, no `Dockerfile` change in T-033a.
13. **Planned implementer tests (new files, real Postgres via `db` fixture for DB tests, fakes for unit tests):**
    - *Paid-embedding rest unit tests:* shared `ProviderLayer` where a question's paid-fallback `TransportError` rests `embed_documents` and vice versa; free-key `TransportError` alone starts no paid rest; paid answer-slot `TransportError` does not rest paid embeddings (and vice versa); slot named like any internal key does not collide; `embed_query` after a slow free-key call that finishes past rest expiry succeeds; `embed_documents([])` while resting returns `[]`; multi-batch `embed_documents` where batch 1 succeeds and rest starts before batch 2 raises `PaidEmbedResting` without reserving batch 2; per-request cap (`PAID_MAX_REQUEST_USD`) raises plain `LimitReached`, not `PaidEmbedResting`; thread-safe concurrent rest updates with `threading.Barrier`.
    - *Ingestor guard & tenant-filter DB tests (`db` fixture):* `tenant_ids=[]` claims nothing and recovers `0`; `tenant_ids=[mine]` `recover_interrupted()` leaves other tenants' `processing` documents untouched; invalid `tenant_ids` (`"str"`, bad UUID) rejected at init; `_process_document` warning log contains `document_id` and `tenant_id` (and `tenant_scope` is set) when row left `processing`; `_process_document` vs `_mark_failed` concurrent race on a document with existing chunks completes cleanly without deadlock; `_mark_failed` on `NoTextError` / `LimitReached` / `_FileMissingError` does not overwrite a document that left `processing` or delete its chunks; `run_seed` rejects bad `chunk_chars`/`embedding_model` before downloading or writing; `run_seed` with a resting paid key fails cleanly with `SeedError` leaving documents `pending`.
    - *API lifespan & worker DB/config tests (`db` fixture):* shared `ProviderLayer` between route and worker inside `TestClient(main.app)` — a paid-fallback `TransportError` from `POST /v1/assistants/{key}/messages` puts the worker's pending document back to `pending` (no extra paid call) and vice versa (`POST .../messages` gets `outcome="limit_reached"` while worker-triggered rest holds); invalid `WORKER_POLL_SECONDS` (`0`, `-1`, `"inf"`, `"nan"`, `False`, `"abc"`) prevents API startup with zero threads and without leaking `DATABASE_URL_MAINTENANCE` in the error or logs; `WorkerSettings` `repr()` does not expose the maintenance URL; sequential `with TestClient(main.app):` restarts cleanly.

## Handoff (implementer)

**What changed.**
- `apps/api/app/config.py`:
  - Added `WorkerSettings(BaseSettings)` separate from `Settings`, with `database_url_maintenance: str = Field(repr=False)` (non-blank field validator) and `worker_poll_seconds: float = Field(default=2, gt=0, le=threading.TIMEOUT_MAX, allow_inf_nan=False)` (rejecting booleans), plus `@lru_cache` `get_worker_settings()`. Kept `Settings` free of any maintenance field and avoided uppercase credential env literals (Answer 3).
- `apps/api/app/main.py`:
  - Added FastAPI `lifespan` resolving `get_worker_settings`, `get_settings`, and `get_providers` through `app.dependency_overrides` when set, building a local `Ingestor` over the shared `ProviderLayer` (`embed=providers.embed_documents`, `embedding_model=providers.settings.embed_model`, no tenant filter), starting `run_worker` in daemon thread `ingest-worker`, and calling `stop_event.set()` + `worker.join()` on shutdown. `worker_settings` and `ingestor` stay local to `lifespan` and no route reads or connects with the maintenance URL.
- `apps/api/app/providers.py`:
  - Added `PaidEmbedResting(LimitReached)` and lock-guarded `ProviderLayer._paid_embed_resting_until` with `_is_paid_embed_resting` (`now < until`) and `_rest_paid_embed` (`max(until, current)`).
  - Updated `_paid_embed` to raise `PaidEmbedResting` before any reservation or transport call while resting, and to start/extend the rest by `LLM_SLOT_COOLDOWN_SECONDS` from post-call `self.now()` when `error.no_answer` is true (`TransportError`), keeping the D-034 reservation; HTTP 4xx/429/5xx, plain daily/per-request caps, successful calls, and the free key are unchanged.
  - Updated `embed_query` paid fallback to pass a fresh `self.now()` to `_paid_embed` (Answer 4).
- `apps/api/app/ingest.py`:
  - Added optional `tenant_ids` keyword argument to `Ingestor.__init__`, validated via `_normalize_tenant_ids` (rejects bare `str`/`bytes` and non-UUID elements, stores an immutable `tuple[uuid.UUID, ...]`); empty `()` short-circuits `claim_next`/`run_once` (`None`/`False`) and `recover_interrupted` (`0`) without querying; non-empty filters with `AND tenant_id = ANY(%s::uuid[])`.
  - Passed `connect_timeout=CONNECT_TIMEOUT_SECONDS` on every `psycopg.connect` call in `Ingestor` (Answer 5).
  - Guarded `_process_document` (`UPDATE document SET status = 'ready' ... AND status = 'processing'` first, rolling back and logging a warning with `document_id` and `tenant_id` on `rowcount == 0`, otherwise deleting old chunks and inserting new chunks in the same transaction so every writer locks `document` before `chunk`, Answer 6), `_mark_failed` (`UPDATE ... AND status = 'processing'` first, deleting chunks only when matched), and `_requeue_pending` (`UPDATE document SET status = 'pending' ... AND status = 'processing'` under `app_conninfo` + `set_tenant`, Answer 9).
  - Updated `run_once` docstring and caught `PaidEmbedResting` before `LimitReached` to requeue to `pending` and return `False` (even when `rowcount == 0`, Answer 11).
  - Updated `run_worker` to reject `poll_seconds > threading.TIMEOUT_MAX` and log recovery/loop exceptions via `logger.error` with exception type + message redacted through `redact_text` over both ingestor URLs, without a traceback (Answer 9).
- `apps/api/app/seed.py`:
  - Kept upfront `chunk_pages` / `_require_model_name` validation before `_prepare_seed`, then built `Ingestor(..., tenant_ids=tenant_ids.values())` after upserting the showcase tenants so `run_seed` never claims or embeds another tenant's documents.
- `docker-compose.yml`:
  - Added `DATABASE_URL_MAINTENANCE` and `WORKER_POLL_SECONDS: ${WORKER_POLL_SECONDS:-2}` to `api` only, replaced `files-data:/data:ro` with `./data:/data` (updated comment), and removed top-level `files-data` volume. Left `docker-compose.prod.yml` untouched.
- `.env.example`:
  - Updated the `DATABASE_URL_MAINTENANCE` comment to mention the API's worker and added `WORKER_POLL_SECONDS=2` with a one-line comment (Answer 7).
- Updated existing implementer tests (no acceptance tests edited):
  - `apps/api/tests/test_no_answer_reservation_db.py` (Answer 2): gave each concurrent thread its own `ProviderLayer` over the shared `PgUsageStore`, and advanced the clock past `COOLDOWN` in `test_pg_paid_embedding_no_answer_keeps_reservation_while_http_error_releases` and `test_pg_embed_query_free_to_paid_no_answer_persists_and_blocks_next` (asserting plain `LimitReached`, not `PaidEmbedResting`) so they test the daily cap rather than the rest.
  - `apps/api/tests/test_no_answer_reservation_extra_unit.py` (Answer 2): advanced the clock past `COOLDOWN` in `test_embed_query_free_no_answer_blocked_by_cap_after_kept_reservation` and `test_embed_documents_reaches_daily_cap_after_kept_no_answer_reservation` (asserting plain `LimitReached`, not `PaidEmbedResting`).
  - `apps/api/tests/test_ingest_unit.py` (Answer 5): allowed keyword arguments (`**_kwargs`) on `_FakeDb.connect` for `connect_timeout`.
  - `apps/api/tests/test_messages_extra_unit.py` (Answer 9): updated `test_run_worker_survives_exception_in_recover_interrupted` to assert the redacted `ERROR` log without `exc_info`.
- New implementer tests:
  - `apps/api/tests/test_paid_embed_rest_extra_unit.py` (fakes only): route-fallback rest blocking `embed_documents`, free-key `TransportError` alone not resting paid key, independence from paid answer-slot rest and slot-name collision, fresh `self.now()` in `embed_query` across rest expiry and 00:00 UTC midnight, empty `embed_documents([])` while resting, multi-batch rest between batches, per-request cap raising plain `LimitReached`, and barrier-synchronized concurrent rest never shortening.
  - `apps/api/tests/test_worker_config_extra_unit.py` (no Postgres): `WorkerSettings` `repr=False` redaction, invalid `worker_poll_seconds` edge values (including `> threading.TIMEOUT_MAX` and `1e308`) without leaking maintenance URL, `TIMEOUT_MAX` boundary acceptance, `run_worker` rejecting `> TIMEOUT_MAX`, and `run_worker` redacting both URLs/passwords without traceback on recovery and loop exceptions.
  - `apps/api/tests/test_ingest_guard_extra_db.py` (real test Postgres via `db` fixture): `tenant_ids` validation and immutability, empty `tenant_ids=[]` short-circuiting with zero connections, `recover_interrupted` tenant scoping, `_process_document` warning log carrying `document_id`, `tenant_id`, and JSON `tenant_scope`, barrier-synchronized concurrent `_process_document` vs `_mark_failed` on existing chunks without deadlock, `_mark_failed` guards across `LimitReached`/`no_text`/`file_missing`, `_requeue_pending` using `app` role only and returning `False` when row moved, `run_seed` upfront validation before `_prepare_seed`, and `run_seed` failing cleanly with `SeedError` while leaving documents `pending` on `PaidEmbedResting`.
  - `apps/api/tests/test_api_worker_extra_db.py` (real test Postgres via `db` fixture): shared real `ProviderLayer` bidirectional rest between `POST /v1/assistants/{key}/messages` and `ingest-worker` (route -> worker and worker -> route with zero extra paid calls), invalid `WORKER_POLL_SECONDS` preventing API startup without leaking `DATABASE_URL_MAINTENANCE` or starting threads, and sequential `TestClient(main.app)` restart lifecycle.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  91 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_paid_embed_rest.py tests/test_ingest_guard_db.py tests/test_api_worker_db.py tests/test_worker_config.py` (exit 0):
  ```
  tests\test_paid_embed_rest.py ............                               [ 30%]
  tests\test_ingest_guard_db.py .........                                  [ 53%]
  tests\test_api_worker_db.py ....                                         [ 64%]
  tests\test_worker_config.py ..............                               [100%]
  ======================== 39 passed, 1 warning in 7.03s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_paid_embed_rest.py tests/test_paid_embed_rest_extra_unit.py tests/test_ingest_guard_db.py tests/test_ingest_guard_extra_db.py tests/test_api_worker_db.py tests/test_api_worker_extra_db.py tests/test_worker_config.py tests/test_worker_config_extra_unit.py tests/test_no_answer_reservation_db.py tests/test_no_answer_reservation_extra_unit.py tests/test_ingest_unit.py tests/test_messages_extra_unit.py` (exit 0):
  ```
  tests\test_paid_embed_rest.py ............                               [  7%]
  tests\test_paid_embed_rest_extra_unit.py ........                        [ 12%]
  tests\test_ingest_guard_db.py .........                                  [ 17%]
  tests\test_ingest_guard_extra_db.py ...........                          [ 24%]
  tests\test_api_worker_db.py ....                                         [ 26%]
  tests\test_api_worker_extra_db.py .........                              [ 31%]
  tests\test_worker_config.py ..............                               [ 40%]
  tests\test_worker_config_extra_unit.py ...........                       [ 46%]
  tests\test_no_answer_reservation_db.py .....                             [ 50%]
  tests\test_no_answer_reservation_extra_unit.py .............             [ 57%]
  tests\test_ingest_unit.py .................................              [ 77%]
  tests\test_messages_extra_unit.py .....................................  [100%]
  ======================= 166 passed, 1 warning in 15.14s =======================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 1 — see Notes on `tests/test_messages_unit.py:70`):
  ```
  tests\test_messages_unit.py F.................................           [ 50%]
  ...
  tests\test_worker_config.py ..............                               [ 99%]
  tests\test_worker_config_extra_unit.py ...........                       [100%]

  ================================== FAILURES ===================================
  _________ test_the_worker_loop_survives_an_exception_and_keeps_going __________
  ...
      assert ingestor.runs == 3
  >   assert any(record.exc_info for record in caplog.records)
  E   assert False
  tests\test_messages_unit.py:70: AssertionError
  ---------------------------- Captured stdout call -----------------------------
  {"time": "2026-12-11T05:23:12.085840+00:00", "level": "ERROR", "logger": "app.ingest", "message": "Ingestion worker iteration failed: RuntimeError: database went away"}
  =========================== short test summary info ===========================
  FAILED tests/test_messages_unit.py::test_the_worker_loop_survives_an_exception_and_keeps_going
  ======= 1 failed, 1189 passed, 3 skipped, 1 warning in 94.47s (0:01:34) =======
  ```

**Deviations from the spec.**
None.

**Notes.**
- **Existing T-026 acceptance test needs a writer update (`tests/test_messages_unit.py:70`):** `test_the_worker_loop_survives_an_exception_and_keeps_going` asserts `any(record.exc_info for record in caplog.records)` from when `run_worker` used `logger.exception(...)`. Spec check Answer 9 changed `run_worker` to log the redacted exception type and message **without the traceback** (`logger.error(...)`), so `record.exc_info` is now `None` (captured JSON log line shown above). Per `AGENTS.md` section 4 ("Do not edit, delete, skip or weaken an acceptance test. If a test looks wrong, stop and say so in the Handoff"), `tests/test_messages_unit.py` was left untouched for the writer to update. Every other non-live test in the suite passes (1,189 passed, 3 skipped in `tests/test_answer_live.py`).
- All frozen files (`app/answer.py`, `app/search.py`, `app/pipeline.py`, `app/verify.py`, `app/eval.py`, migrations, `RETRIEVAL_*`, `eval/`), all acceptance tests, `docker-compose.prod.yml`, `docs/spec/*`, `docs/decisions.md`, and `docs/PLAN.md` are untouched.
- No new dependency added; zero real provider calls and US$ 0 spend.
- Changes remain unstaged on `feat/T-033a-api-worker` for the orchestrator.

## Review (reviewer)

Reviewed by Claude Code on 2026-12-11, in a new session, from `git diff main...HEAD` (8 commits).

| Requirement | Result | Evidence |
|---|---|---|
| `R-ING-04` | pass | `app/main.py` `lifespan` starts `run_worker` in daemon thread `ingest-worker` and does `stop_event.set()` then `join()` on exit; `run_worker` calls `recover_interrupted` once. `test_api_worker_db.py::test_worker_in_the_api_indexes_and_only_it_uses_the_maintenance_role` (a `pending` and an interrupted `processing` document become `ready`, no thread left) passes. |
| `R-ING-06` | pass | `app/seed.py` builds `Ingestor(..., tenant_ids=tenant_ids.values())` after the tenant upsert; `app/ingest.py` filters claim and recovery with `tenant_id = ANY(%s::uuid[])`, and an empty tuple runs no query. The seed never calls `recover_interrupted`; its `--retry-failed` reset touches only its own document ids. `test_seed_does_not_index_another_tenants_pending_document` and `test_ingestor_limited_to_tenants_claims_only_their_documents` pass. |
| `R-LLM-03` | pass | `app/providers.py` `_paid_embed`: rest check before `_reserve` and before any transport call; the rest is set only when `error.no_answer`, from `self.now()` after the call, with `max` under `self._lock`. HTTP errors still release the reservation; success path unchanged. The daily cap still holds under simultaneous calls: `test_pg_concurrent_paid_embedding_no_answers_never_exceed_daily_cap` (six threads, one layer each over the shared `PgUsageStore`) passed five runs in a row, and the cap tests now advance past `COOLDOWN` and assert a plain `LimitReached`. |
| `R-TEN-05` | pass | `WorkerSettings` is a separate class with `database_url_maintenance` `repr=False`; `Settings` has no maintenance field. `worker_settings` and `ingestor` stay local to `lifespan` (not on `app.state`, not in a dependency). Worker errors are logged through `redact_text` with both URLs, without a traceback. The acceptance test records every `maintenance` connection and finds only `ingest-worker`; `tests/test_isolation.py` passes untouched. In compose only `api` gets `DATABASE_URL_MAINTENANCE`. |

D-037 points for this task: (1) `./data:/data` read-write, `files-data` removed — pass (`docker-compose.yml`); (2) worker in the API, maintenance URL for `api` only, `WORKER_POLL_SECONDS` default 2 in config, compose, `.env.example` and architecture section 9 — pass; (3) rest of `LLM_SLOT_COOLDOWN_SECONDS`, refused before reservation, question gets `limit_reached` (subclass of `LimitReached`, no pipeline change), document back to `pending`, the no-answer call keeps its reservation and its document ends `embedding_failed` — pass.

Spec check answers: 1 — writer's test changes in `75b32ca` only drop what D-037 replaced (`files-data:/data:ro`, `MAINTENANCE` in `api`); `DATA_DIR` and `DATABASE_URL_ADMIN` checks kept — pass. 2 — done as asked (see `R-LLM-03`) — pass. 3 — `test_isolation.py` untouched, no upper-case literal in `config.py`/`main.py` — pass. 4 — `embed_query` passes `self.now()` to the paid fallback; tests across rest end and 00:00 UTC in `test_paid_embed_rest_extra_unit.py` — pass. 5 — `connect_timeout=CONNECT_TIMEOUT_SECONDS` on every `Ingestor` connect; `join()` without timeout — pass. 6 — `UPDATE ... status = 'ready' ... AND status = 'processing'` first, rollback and warning on no match, then chunks — pass. 7 — `WORKER_POLL_SECONDS=2` in `.env.example` — pass. 8 — accepted constraint, written in `AGENTS.md` section 8 — pass. 9 — requeue on the app role under `set_tenant`; field validators only; redacted log without traceback (writer updated `test_messages_unit.py` in `074179a`; the new assertions still require the error record and its message) — pass. 10 — `tenant_ids is not None`, UUID validation, tuple, empty short-circuit, early validation in `run_seed` — pass. 11 — dedicated attribute under the lock, `max`, `now < until`, `run_once` returns `False` after `PaidEmbedResting` — pass. 12 — `le=threading.TIMEOUT_MAX` in `WorkerSettings` and in `run_worker`, with tests — pass. 13 — four new test files — pass.

Freeze: `git diff main...HEAD` touches none of `answer.py`, `search.py`, `pipeline.py`, `verify.py`, `eval.py`, the migrations, `RETRIEVAL_*` or `eval/`. Against the aviation round (`f7acf35`) the only change in those files is the T-027b helper move in `eval.py` already on `main` (imports only); search, prompt and threshold are the same.

What the diff should not contain: no secret, no new dependency, no hard-coded limit (`threading.TIMEOUT_MAX` is a platform constant, answer 12), no model output rendered as HTML. `docs/PLAN.md` adds only the T-033a row and the owner's T-033a note. New tests read no environment file other than `.env.example` (as text) and open no network connection beyond the test Postgres. The implementer did not edit the four acceptance test files (`git show --stat 6251aae`); its edits to its own older tests are the four the Handoff names.

**Commands run by the reviewer.** From `apps/api`, test Postgres at `127.0.0.1:5432`.
- `uv run ruff check .` — `All checks passed!`
- `uv run ruff format --check .` — `91 files already formatted`
- `uv run --env-file ../../.env.test pytest tests/test_api_worker_db.py tests/test_api_worker_extra_db.py tests/test_ingest_guard_db.py tests/test_ingest_guard_extra_db.py tests/test_paid_embed_rest.py tests/test_paid_embed_rest_extra_unit.py tests/test_worker_config.py tests/test_worker_config_extra_unit.py tests/test_no_answer_reservation_db.py tests/test_no_answer_reservation_extra_unit.py` — `96 passed, 1 warning in 13.46s`
- `uv run --env-file ../../.env.test pytest -k "ingest or seed or messages or no_answer or providers or document_file"` — `458 passed, 735 deselected, 1 warning in 74.49s`
- `uv run --env-file ../../.env.test pytest tests/test_isolation.py tests/test_messages_unit.py tests/test_document_file.py` — `109 passed, 1 warning in 12.19s`
- `pytest tests/test_no_answer_reservation_db.py -k concurrent`, five runs — `2 passed, 3 deselected` each time
- From the repository root, `docker compose build api` — `Image 01-crosscheck-ai-api Built`
- Full suite not rerun (CLAUDE.md): the Handoff run was before the writer's change of `074179a` and showed only that test failing; CI is the check of the whole suite.

**Findings.** No blocker, no major.

1. `minor` (accepted in answer 11) — While the paid key rests, the worker re-reads and re-chunks the same oldest `pending` PDF once per `WORKER_POLL_SECONDS` (about 30 times in a 60 s rest), with no paid call. T-033 bounds trial file size.
2. `minor` (accepted in answer 11) — If the rest starts between two batches of one document, the batches already paid are paid again on the next attempt, because the whole document is re-embedded (D-027 point 4). Bounded by the daily cap.
3. `minor` (accepted in answer 8) — The `status = 'processing'` guard does not stop an ABA race: a second API process, or an API started while `seed` indexes, runs an unfiltered `recover_interrupted` and can take back a document another writer is embedding. Stage 1 runs one API process and the `seed` row of `AGENTS.md` now says to stop `api` first; a claim token would need a migration.
4. `minor` — A batch over `PAID_MAX_REQUEST_USD` still ends the document `failed` with `limit_reached`, although D-037 point 3 says that reason comes only from the daily cap. Pre-existing and named as unchanged in the spec (point 4); worth a line in a later decision if the per-request cap ever matters for indexing.
5. `minor` (pre-existing) — `run_once`'s last `except Exception` still uses `logger.exception` with a traceback and no `redact_text`, unlike the `run_worker` logs this task changed. For the next task that touches `app/ingest.py`.

**Verdict.** approved
