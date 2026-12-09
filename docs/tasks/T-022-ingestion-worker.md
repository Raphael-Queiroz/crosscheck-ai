# T-022 — Ingestion worker and document states

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-022-ingestion-worker`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A document can be registered for a tenant and a worker turns it into embedded chunks in the background, moving it through `pending → processing → ready` or `failed`, safe to restart. A function re-embeds all chunks of a tenant with a new model name.

**Requirements covered.**
- `R-ING-03`
- `R-ING-04`
- `R-ING-05`

**Read first.**
- `docs/spec/architecture.md`: section 3 (data model), section 4 (database roles: the worker uses `maintenance` only to find work and processes each document with the `app` role inside its tenant), the "Ingestion" paragraph, section 9 (`CHUNK_CHARS`, `CHUNK_OVERLAP`, `DATABASE_URL`, `DATABASE_URL_MAINTENANCE`, `EMBED_MODEL`).
- `apps/api/app/chunking.py` (`chunk_pages`, `NoTextError`), `apps/api/app/pdf.py` (`extract_pages`), `apps/api/app/tenancy.py` (`set_tenant`).
- `apps/api/app/providers.py`: `ProviderLayer.embed_documents(texts) -> list[list[float]]` (paid key, batched), and the exceptions `LimitReached` and `ProviderError`.
- `apps/api/app/migrations/0001_initial.sql`: tables `document` and `chunk`.

**What to build.** A new module `apps/api/app/ingest.py`. No migration, no new dependency, no new configuration key (`DATA_DIR` stays a parameter in this task; `DATABASE_URL_MAINTENANCE` already exists in section 9 and is only added to `.env.example`).

1. `DocumentMeta`: a frozen dataclass with `title: str` and the optional `source_url`, `revision`, `effective_date: date`, `language` (all default `None`).
2. `add_document(conninfo, data_dir, tenant_id, pdf_path, meta) -> uuid.UUID` (the seed calls it with the `maintenance` role; it calls `set_tenant` in its transaction so it also works with the `app` role):
   - inserts one `document` row with `source_type = 'pdf'`, the metadata, `sha256` (hex SHA-256 of the file bytes) and `status = 'pending'`;
   - copies the file to `<data_dir>/<tenant_id>/<document_id>.pdf`, creating the folder;
   - stores `file_path` relative to `data_dir`, with forward slashes: `<tenant_id>/<document_id>.pdf`;
   - the row and the file exist together: if the copy fails, the row is not committed.
3. `Ingestor(maintenance_conninfo, app_conninfo, *, data_dir, embed, embedding_model, chunk_chars, chunk_overlap)`. Following architecture section 4, `claim_next` and `recover_interrupted` use `maintenance_conninfo`; everything else (reading the document row, writing chunks, setting `ready` or `failed`) uses `app_conninfo` inside a transaction scoped with `set_tenant` to the document's tenant. `embed` is any callable `list[str] -> list[list[float]]` (in production `ProviderLayer.embed_documents`).
   - `claim_next() -> uuid.UUID | None`: in one short transaction, takes the oldest `pending` document (`created_at`, then `id`) with `FOR UPDATE SKIP LOCKED`, sets it to `processing`, commits, returns its id. Two concurrent calls never return the same document.
   - `run_once() -> bool`: claims one document and processes it; returns `False` when nothing was pending, else `True` (also when the document failed).
   - Processing calls `extract_pages` once, raises `NoTextError` when no page has text (the same check as `chunk_document`), takes `page_count` and `char_count` from those pages, chunks them with `chunk_pages`, embeds every chunk text in chunk order with one call to `embed`, then in one transaction deletes any existing chunks of that document, inserts the new chunks (`tenant_id`, `document_id`, `page`, `ordinal`, `text`, `embedding`, `embedding_model`) and sets the document to `ready` with `page_count` (pages extracted) and `char_count` (sum of the lengths of the extracted page texts), `failure_reason = NULL`. The embedding call happens outside any open transaction.
   - Failures set `status = 'failed'` and `failure_reason`, and store no chunk:

     | Cause | `failure_reason` |
     |---|---|
     | `NoTextError` | `no_text` (no embedding call) |
     | `LimitReached` from `embed` | `limit_reached` |
     | `ProviderError` from `embed` | `embedding_failed` |
     | the stored file does not exist | `file_missing` |
     | any other exception | `internal_error` (logged with the document id, never re-raised, so the worker goes on) |
   - `recover_interrupted() -> int`: sets every `processing` document back to `pending` and returns how many. It is meant to run once when the single worker starts, before its loop (`R-ING-04`: a document left in `processing` by a killed worker is picked up again).
4. `reembed_tenant(app_conninfo, tenant_id, embed, embedding_model) -> int`: inside transactions scoped with `set_tenant` to that tenant, embeds the text of every chunk of the tenant (one call to `embed`, ordered by document and ordinal) and, in one transaction, writes the new vectors and `embedding_model`; returns the number of chunks. If `embed` raises, no chunk changes and the exception propagates.
5. A command `uv run python -m app.ingest reembed <tenant-slug>`: loads `ProviderSettings` only (not `Settings`), reads `DATABASE_URL` and `DATABASE_URL_MAINTENANCE` from the environment, builds a `ProviderLayer` with a `PgUsageStore` on the `app` connection, resolves the tenant by slug through the `maintenance` role, and calls `reembed_tenant` on the `app` connection with `embed_documents` and `EMBED_MODEL`; add `DATABASE_URL_MAINTENANCE=` with a comment to `.env.example`; prints only the number of chunks re-embedded. Add its row to `AGENTS.md` section 8. Add a unit test for the argument handling (unknown slug exits non-zero with a message, no provider call); do not call a real provider.

Every insert of a chunk sets the document's own `tenant_id`. `ingest.py` is the worker module, so it is allowed to read the maintenance credentials (`R-TEN-05`): the writer added it to `CREDENTIAL_READERS` in `tests/test_isolation.py`.

**Acceptance tests.** Committed on the branch by the writer before implementation: `apps/api/tests/test_ingest.py` (Postgres).
- `test_add_document_copies_the_file_and_records_metadata_and_hash`, `test_file_path_is_relative_to_the_data_directory` — `R-ING-03`.
- `test_worker_turns_a_pending_document_into_ready_chunks`, `test_chunks_belong_to_the_documents_tenant`, `test_document_is_processing_while_it_is_embedded`, `test_run_once_returns_false_when_nothing_is_pending`, `test_documents_are_taken_oldest_first_one_at_a_time`, `test_concurrent_claims_never_take_the_same_document` — `R-ING-04`, states and claiming.
- `test_document_left_processing_by_a_killed_worker_is_picked_up_again`, `test_reprocessing_replaces_partial_chunks` — `R-ING-04`, restart.
- `test_document_without_text_fails_with_reason_no_text`, `test_embedding_failure_fails_the_document_and_stores_no_chunk` (two cases), `test_missing_file_fails_the_document`, `test_unexpected_error_fails_the_document_and_the_worker_goes_on` — `R-ING-04`, failures.
- `test_reembedding_a_tenant_leaves_no_chunk_with_the_old_model`, `test_failed_reembedding_keeps_every_old_vector` — `R-ING-05`.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env pytest` — every test passes, including `tests/test_ingest.py`.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
If headless mode cannot reach Postgres, say so in the Handoff with the non-database results; the reviewer runs the database tests.

**Out of scope.**
- Starting the worker loop inside the API process (FastAPI lifespan, polling interval) and passing the provider keys to the API container in `docker-compose.yml`: T-026, the first task that serves AI calls from the API. Until then the seed (T-027) drives `Ingestor.run_once` directly.
- Filling `chunk.tsv`: T-023 decides the text-search configuration.
- Sandbox upload validation (`R-SBX-03`) and the hourly deletion of expired sandboxes: M3.
- Any paid call. Tests use a fake `embed`.

## Spec check (implementer, before any code)

1. **`R-TEN-05` static test in `apps/api/tests/test_isolation.py:22-23, 301-311` blocks `apps/api/app/ingest.py` from reading maintenance credentials.** `CREDENTIAL_READERS` is currently `{"migrate.py"}`, and `test_only_the_migration_command_reads_admin_or_maintenance_credentials` fails if any other `.py` file under `apps/api/app/` contains `"DATABASE_URL_ADMIN"`, `"DATABASE_URL_MAINTENANCE"`, or `"MAINTENANCE_DB_PASSWORD"`. Item 5 requires `python -m app.ingest reembed <tenant-slug>` to resolve the tenant through the `maintenance` role, so `ingest.py` cannot read `DATABASE_URL_MAINTENANCE` (or `MAINTENANCE_DB_PASSWORD`) without failing that test. Because `AGENTS.md` section 4 forbids editing acceptance tests, please update `CREDENTIAL_READERS` in `apps/api/tests/test_isolation.py` to allow `"ingest.py"` (matching `R-TEN-05`: "Only the background worker and the seed command do"), or specify how `reembed` should obtain the maintenance `conninfo` without failing that test.
2. **CLI environment variables and `Settings` usage for `reembed` (item 5 vs line 26, `apps/api/app/config.py`, `.env.example`).**
   - **Maintenance connection env var:** `docs/spec/architecture.md` section 9 names `DATABASE_URL_MAINTENANCE`, but `.env.example` does not currently list it (only `DATABASE_URL`, `DATABASE_URL_ADMIN`, `APP_DB_PASSWORD`, and `MAINTENANCE_DB_PASSWORD`). Should `reembed` read `DATABASE_URL_MAINTENANCE` directly (and should `.env.example` add `DATABASE_URL_MAINTENANCE=` per `R-OPS-04`), or build the maintenance URL from `DATABASE_URL` / `DATABASE_URL_ADMIN` + `MAINTENANCE_DB_PASSWORD`?
   - **Loading `Settings`:** `app.config.Settings` (`apps/api/app/config.py:8-17`) holds only `database_url`, `session_secret`, `turnstile_secret`, `visitor_token_ttl_hours`, `chunk_chars`, and `chunk_overlap`, and `tests/test_isolation.py:295-298` forbids it from holding admin or maintenance credentials. `ProviderSettings` already carries `embed_model`. Loading `Settings()` in `reembed` would require unrelated API variables (`SESSION_SECRET`, `TURNSTILE_SECRET`, `VISITOR_TOKEN_TTL_HOURS`, `DATABASE_URL`) just to re-embed a tenant. Should `reembed` load only `ProviderSettings` plus the maintenance connection (passing that maintenance `conninfo` to `PgUsageStore` as well, consistent with line 51: "All database work uses the `conninfo` it is given"), or is `PgUsageStore` intended to connect via `Settings().database_url`?
   - **`DATA_DIR`:** "Read first" cites `DATA_DIR` from architecture section 9, which is not yet in `Settings` or `.env.example`. Assuming `DATA_DIR` stays a parameter to `add_document` and `Ingestor` and is not added to `Settings` or `.env.example` in T-022 (per line 26, "no new configuration key", and Out of scope).
3. **Contradiction between `docs/spec/architecture.md` section 4 (`:62`) and T-022 (`:34, :51`) / `apps/api/tests/test_ingest.py:78` on the worker's database role.** `docs/spec/architecture.md:62` (section 4, "Database roles"; line 21 of T-022 cites section 3) says: *"The worker uses `maintenance` only to find work. It processes each document inside that document's tenant context with the `app` role."* In contrast, T-022 (`:34`, `:51`) and `apps/api/tests/test_ingest.py:78` pass only one `conninfo` (`db.maintenance`) to `Ingestor` and specify that all database work uses that `conninfo` (`maintenance` role, bypassing RLS). Under `AGENTS.md` section 1, `architecture.md` outranks the task file (and amending it requires a `docs/decisions.md` entry per `architecture.md:3`). Please confirm whether T-022 stays single-`conninfo` (`maintenance` throughout, with a decision/architecture update by the writer) or whether `Ingestor` and `tests/test_ingest.py` should take both `maintenance` and `app` connections and process each document under `app.tenancy.set_tenant` with the `app` role.
4. **Avoiding double PDF extraction in `Ingestor` (`chunk_document` vs `extract_pages` + `chunk_pages`, item 3, line 37).** Item 3 says *"Processing reads the file, chunks it with `chunk_document`, ... and sets the document to `ready` with `page_count` (pages extracted) and `char_count` (sum of the lengths of the extracted page texts)"*. `app.chunking.chunk_document(path, ...)` (`apps/api/app/chunking.py:105-111`) calls `extract_pages(path)` internally and returns only `list[Chunk]`, discarding `pages`, so neither `page_count` (e.g., with trailing blank pages) nor `char_count` (raw extracted length before stripping and overlap) can be derived from `list[Chunk]` alone. Calling both `chunk_document` and `extract_pages` would parse every PDF twice (about 70 s instead of 35 s on the 698-page FAA handbook, `docs/PLAN.md:60`). Please confirm `Ingestor` may call `extract_pages(path)` once, check `not any(page.strip() for page in pages)` to raise `NoTextError` (same check as `chunk_document`), compute `page_count` and `char_count` from `pages`, and then call `chunk_pages(pages, chunk_chars, chunk_overlap)`.

No other questions.

## Handoff (implementer)

**What changed.**
- `apps/api/app/ingest.py` — new module implementing:
  - `DocumentMeta` frozen dataclass (`title`, optional `source_url`, `revision`, `effective_date`, `language`).
  - `add_document(conninfo, data_dir, tenant_id, pdf_path, meta) -> uuid.UUID`: validates `tenant_id`, streams the PDF while computing SHA-256 into `<data_dir>/<tenant_id>/<document_id>.pdf` (creating the folder), inserts the `pending` document row with forward-slash relative `file_path` inside a `set_tenant`-scoped transaction (works with both `maintenance` and `app` roles), and cleans up the copied file on any failure so the row and file exist together.
  - `Ingestor(maintenance_conninfo, app_conninfo, *, data_dir, embed, embedding_model, chunk_chars, chunk_overlap)`: uses `maintenance_conninfo` only for `claim_next()` (`FOR UPDATE SKIP LOCKED`, oldest `created_at, id`) and `recover_interrupted()`; `run_once()` claims via `maintenance_conninfo` and executes all document reads, chunk deletes/inserts, and `ready`/`failed` updates via `app_conninfo` scoped with `set_tenant`. Calls `extract_pages` once, raises `NoTextError` when no page has text, computes `page_count`/`char_count`, chunks with `chunk_pages`, calls `embed` outside any open transaction, and records chunks + `ready` atomically (or sets `failed` with `no_text` / `limit_reached` / `embedding_failed` / `file_missing` / `internal_error` and zero chunks, logging `internal_error` with `document_id` and `tenant_id`).
  - `reembed_tenant(app_conninfo, tenant_id, embed, embedding_model) -> int`: reads all tenant chunks ordered by `(document_id, ordinal, id)` under `set_tenant`, calls `embed` outside any transaction, and updates vectors + `embedding_model` in one `set_tenant`-scoped transaction; leaves all chunks unchanged if `embed` fails.
  - CLI `python -m app.ingest reembed <tenant-slug>`: reads `DATABASE_URL` and `DATABASE_URL_MAINTENANCE`, resolves the slug through `maintenance` (exiting non-zero with a stderr message and zero provider calls when unknown), loads `ProviderSettings` only (not `Settings`), wires `ProviderLayer` with `PgUsageStore` on `DATABASE_URL`, calls `reembed_tenant` with `embed_documents` and `EMBED_MODEL`, and prints only the re-embedded chunk count.
- `.env.example` — added `DATABASE_URL_MAINTENANCE=` with a one-line comment and no value.
- `AGENTS.md` — added the `uv run python -m app.ingest reembed <tenant-slug>` row to section 8.
- `apps/api/tests/test_ingest_unit.py` — 33 unit tests (no Postgres, real network blocked) covering `DocumentMeta`, `_vector_literal`, `add_document` (both roles, copy failure, mid-copy failure, DB insert failure cleanup, invalid UUID), `Ingestor` (role separation, single `extract_pages` call, `embed` outside open connections, all failure reasons, path traversal / cross-tenant `file_path` rejection, deleted-after-claim, reprocessing stale chunk replacement), `reembed_tenant` (empty tenant, isolation, failure rollback, validation), CLI argument handling (unknown slug with zero provider calls, missing DB env vars, bad/blank args, `ProviderSettings`-only loading, `PgUsageStore` on `app` URL, count-only stdout, password redaction on error), and `.env.example` presence.

**Verification output.**
- `uv run --directory apps/api ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `uv run --directory apps/api ruff format --check .` (exit 0):
  ```
  33 files already formatted
  ```
- `uv run --directory apps/api pytest tests/test_ingest.py --collect-only` (exit 0):
  ```
  ========================= 17 tests collected in 0.30s =========================
  ```
- `uv run --directory apps/api pytest tests/test_ingest_unit.py tests/test_env_example.py tests/test_chunking.py tests/test_chunking_unit.py tests/test_golden_check.py tests/test_golden_check_unit.py tests/test_providers.py tests/test_providers_unit.py tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role` (exit 0):
  ```
  tests\test_ingest_unit.py .................................              [ 12%]
  tests\test_env_example.py .                                              [ 12%]
  tests\test_chunking.py .....................                             [ 20%]
  tests\test_chunking_unit.py ............................................ [ 36%]
  ......                                                                   [ 39%]
  tests\test_golden_check.py .....................................         [ 52%]
  tests\test_golden_check_unit.py ...............................          [ 64%]
  tests\test_providers.py ...........................................      [ 80%]
  tests\test_providers_unit.py ........................................... [ 96%]
  ...                                                                      [ 97%]
  tests\test_providers_db.py .                                             [ 98%]
  tests\test_isolation.py .....                                            [100%]

  ============================= 268 passed in 2.33s =============================
  ```

**Deviations from the spec.**
None.

**Notes.**
- Headless sandbox mode cannot access `.env` or Postgres, so the database acceptance suite (`uv run --env-file ../../.env pytest`, including `tests/test_ingest.py`) could not be executed in this session and is left for the reviewer to run against Postgres.
- `reembed_tenant` uses `UPDATE chunk AS c ... FROM unnest(%s::uuid[], %s::text[]) AS v(id, embedding) WHERE c.id = v.id AND c.tenant_id = %s` to update all chunks in one round-trip with exact `rowcount` and explicit `::uuid[]` / `::text[]` casts; reviewer should verify it on Postgres 18 via `tests/test_ingest.py`.
- `Ingestor._resolve_document_path` ensures `document.file_path` stays relative and resolves inside `<data_dir>/<tenant_id>`, rejecting absolute or escaping paths as `internal_error` before opening the file.
- `Ingestor._mark_failed` also deletes any stale chunks for that document inside the tenant-scoped transaction so a failed document never retains partial chunks.
- No acceptance tests, `docs/spec/*`, or `docs/decisions.md` were modified; changes are unstaged on `feat/T-022-ingestion-worker` for the orchestrator to commit.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-ING-03` | pass | `app/ingest.py:65-115`: SHA-256 computed while streaming the copy (`:79-88`), row inserted with title, `source_type='pdf'`, source URL, revision, effective date, hash, language, `pending`, relative `file_path` `<tenant>/<doc>.pdf` (`:76`, `:91-110`); copy happens before the insert and the file is removed if the insert or commit fails (`:111-114`), so row and file exist together. `page_count`/`char_count` written at `ready` (`:282-290`). `tests/test_ingest.py::test_add_document_copies_the_file_and_records_metadata_and_hash`, `::test_file_path_is_relative_to_the_data_directory` pass. |
| `R-ING-04` | pass | Claim: one statement with `ORDER BY created_at, id FOR UPDATE SKIP LOCKED LIMIT 1` + `UPDATE ... RETURNING`, committed on connection exit, `maintenance` role (`:142-163`); `recover_interrupted` on `maintenance` (`:170-176`). Processing: document read under `app` + `set_tenant`, connection closed before extraction and embedding (`:215-220`); `extract_pages` once, `NoTextError` check, `page_count`/`char_count` from the pages (`:237-247`); one `embed` call with no open connection (`:249`); delete old chunks + insert new chunks with the document's `tenant_id` + `ready` in one `app` transaction (`:254-291`). Failures: `no_text`, `limit_reached`, `embedding_failed`, `file_missing` (missing `file_path`, missing file, or `FileNotFoundError` during extraction), `internal_error` logged with document and tenant id and not re-raised (`:184-202`, `:231-240`); `_mark_failed` deletes chunks and sets `failed` in one `app` transaction (`:293-304`). File path resolved and confined to `<data_dir>/<tenant_id>` (`:204-212`). All 14 R-ING-04 acceptance tests in `tests/test_ingest.py` pass, including `test_concurrent_claims_never_take_the_same_document` and `test_document_left_processing_by_a_killed_worker_is_picked_up_again`. |
| `R-ING-05` | pass | Every chunk insert sets `embedding_model` (`:263-277`). `reembed_tenant` reads the tenant's chunks under `app` + `set_tenant` ordered by `document_id, ordinal, id`, embeds outside any transaction with one call, then writes every vector and the model name in one `UPDATE ... FROM unnest(...)` statement scoped by `tenant_id` and RLS (`:307-346`); an `embed` exception propagates before any write. CLI `python -m app.ingest reembed <slug>` (`:374-449`): resolves the slug on `maintenance` and exits 1 with `Unknown tenant slug` before `ProviderSettings` is loaded or a provider is built (`:417-426`); loads `ProviderSettings` only, `PgUsageStore` on `DATABASE_URL` (`:428-442`); stdout is only the count (`:448`); errors redact both URLs and their passwords (`:355-371`, `:419-422`, `:443-446`); `ProviderSettings` holds no key values (`app/providers.py:70-86`), so its validation message carries no secret. `.env.example` gains `DATABASE_URL_MAINTENANCE=` without a value; `AGENTS.md` section 8 row added. `tests/test_ingest.py::test_reembedding_a_tenant_leaves_no_chunk_with_the_old_model`, `::test_failed_reembedding_keeps_every_old_vector`, and `tests/test_ingest_unit.py::test_cli_unknown_slug_exits_nonzero_with_message_and_no_provider_call` pass. |
| `R-TEN-05` | pass | Only `app/ingest.py` (worker module, allowed by the writer in `tests/test_isolation.py:23`) reads `DATABASE_URL_MAINTENANCE`, and only inside the CLI `main` (`:401`); `Ingestor` and `reembed_tenant` take connection strings as parameters. No route imports it. `tests/test_isolation.py` passes. |

**Commands run by the reviewer.** From `apps/api`, Postgres running via `docker compose`.

- `uv run --env-file ../../.env pytest -q` (exit 0):
  ```
  ........................................................................ [ 98%]
  ........                                                                 [100%]
  ============================== warnings summary ===============================
  .venv\Lib\site-packages\fastapi\telemetry\_api.py:10
    ... DeprecationWarning: The opentelemetry._logs module is deprecated since version 1.46.0 ...
  440 passed, 1 warning in 12.87s
  ```
- `uv run --env-file ../../.env pytest tests/test_ingest.py tests/test_ingest_unit.py tests/test_isolation.py -q` (exit 0):
  ```
  100 passed in 8.15s
  ```
- `uv run ruff check .` (exit 0): `All checks passed!`
- `uv run ruff format --check .` (exit 0): `33 files already formatted`
- `git diff a167667 HEAD -- apps/api/tests/test_ingest.py apps/api/tests/test_isolation.py`: empty (the implementer did not touch the acceptance tests). `git diff main...HEAD --name-only`: no `pyproject.toml`, `uv.lock` or `package*.json` change, so no new dependency.

Other checks: no hard-coded limit (chunk sizes, model name and data folder are parameters; `shutil.COPY_BUFSIZE` is the stdlib copy buffer); no secret in the diff; no unrelated change (`docs/PLAN.md` status line only); no model output rendered.

**Findings.**
- `minor` — `Ingestor.__init__` validates the chunk parameters by calling `chunk_pages([], chunk_chars, chunk_overlap)` for its side effect; it reads as dead code. A direct call to the validation would say what it does. `app/ingest.py:132`
- `minor` — The `ready` and `failed` updates do not check `status = 'processing'`. That is safe for the single worker the spec assumes. If T-026 ever runs `recover_interrupted` while a worker is busy, or runs two workers, the same document can be processed twice. Note for T-026. `app/ingest.py:282-290`, `:300-304`
- `minor` — If `_mark_failed` itself raises (for example, the database is unreachable), the exception leaves `run_once` and the document stays `processing` until the next `recover_interrupted`. The T-026 loop must catch exceptions from `run_once`. `app/ingest.py:184-202`
- `minor` — `reembed_tenant` does not lock the tenant's chunks between the read and the write. If a document is re-ingested in that window, its new chunks are skipped and keep the worker's model name. The return value is the real `rowcount`. This is harmless while the worker and the command both use `EMBED_MODEL`. `app/ingest.py:317-346`
- `minor` — `tests/test_ingest_unit.py` stubs Postgres with a fake of about 300 lines that matches exact SQL strings. Reformatting any query in `ingest.py` breaks those tests without a behavior change. The real behavior is already covered by `tests/test_ingest.py`. `tests/test_ingest_unit.py:41-330`

**Verdict.** approved
