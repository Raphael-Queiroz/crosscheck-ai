# T-022 — Ingestion worker and document states

- **Status:** in-progress (spec check)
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
- `docs/spec/architecture.md`: section 3 (data model, roles: the worker uses the `maintenance` role), the "Ingestion" paragraph, section 9 (`CHUNK_CHARS`, `CHUNK_OVERLAP`, `DATA_DIR`, `EMBED_MODEL`).
- `apps/api/app/chunking.py` (`chunk_document`, `NoTextError`), `apps/api/app/pdf.py` (`extract_pages`).
- `apps/api/app/providers.py`: `ProviderLayer.embed_documents(texts) -> list[list[float]]` (paid key, batched), and the exceptions `LimitReached` and `ProviderError`.
- `apps/api/app/migrations/0001_initial.sql`: tables `document` and `chunk`.

**What to build.** A new module `apps/api/app/ingest.py`. No migration, no new dependency, no new configuration key.

1. `DocumentMeta`: a frozen dataclass with `title: str` and the optional `source_url`, `revision`, `effective_date: date`, `language` (all default `None`).
2. `add_document(conninfo, data_dir, tenant_id, pdf_path, meta) -> uuid.UUID`:
   - inserts one `document` row with `source_type = 'pdf'`, the metadata, `sha256` (hex SHA-256 of the file bytes) and `status = 'pending'`;
   - copies the file to `<data_dir>/<tenant_id>/<document_id>.pdf`, creating the folder;
   - stores `file_path` relative to `data_dir`, with forward slashes: `<tenant_id>/<document_id>.pdf`;
   - the row and the file exist together: if the copy fails, the row is not committed.
3. `Ingestor(conninfo, *, data_dir, embed, embedding_model, chunk_chars, chunk_overlap)`. `embed` is any callable `list[str] -> list[list[float]]` (in production `ProviderLayer.embed_documents`).
   - `claim_next() -> uuid.UUID | None`: in one short transaction, takes the oldest `pending` document (`created_at`, then `id`) with `FOR UPDATE SKIP LOCKED`, sets it to `processing`, commits, returns its id. Two concurrent calls never return the same document.
   - `run_once() -> bool`: claims one document and processes it; returns `False` when nothing was pending, else `True` (also when the document failed).
   - Processing reads the file, chunks it with `chunk_document`, embeds every chunk text in chunk order with one call to `embed`, then in one transaction deletes any existing chunks of that document, inserts the new chunks (`tenant_id`, `document_id`, `page`, `ordinal`, `text`, `embedding`, `embedding_model`) and sets the document to `ready` with `page_count` (pages extracted) and `char_count` (sum of the lengths of the extracted page texts), `failure_reason = NULL`. The embedding call happens outside any open transaction.
   - Failures set `status = 'failed'` and `failure_reason`, and store no chunk:

     | Cause | `failure_reason` |
     |---|---|
     | `NoTextError` | `no_text` (no embedding call) |
     | `LimitReached` from `embed` | `limit_reached` |
     | `ProviderError` from `embed` | `embedding_failed` |
     | the stored file does not exist | `file_missing` |
     | any other exception | `internal_error` (logged with the document id, never re-raised, so the worker goes on) |
   - `recover_interrupted() -> int`: sets every `processing` document back to `pending` and returns how many. It is meant to run once when the single worker starts, before its loop (`R-ING-04`: a document left in `processing` by a killed worker is picked up again).
4. `reembed_tenant(conninfo, tenant_id, embed, embedding_model) -> int`: embeds the text of every chunk of the tenant (one call to `embed`, ordered by document and ordinal) and, in one transaction, writes the new vectors and `embedding_model`; returns the number of chunks. If `embed` raises, no chunk changes and the exception propagates.
5. A command `uv run python -m app.ingest reembed <tenant-slug>`: loads `Settings` and `ProviderSettings`, builds a `ProviderLayer` with `PgUsageStore`, resolves the tenant by slug through the `maintenance` role, and calls `reembed_tenant` with `embed_documents` and `EMBED_MODEL`; prints only the number of chunks re-embedded. Add its row to `AGENTS.md` section 8. Add a unit test for the argument handling (unknown slug exits non-zero with a message, no provider call); do not call a real provider.

All database work uses the `conninfo` it is given (the `maintenance` role in production, which bypasses row-level security); every insert of a chunk sets the document's own `tenant_id`.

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

## Handoff (implementer)

## Review (reviewer)
