# T-033 — Free trial API: create, upload validation

- **Status:** approved
- **Milestone:** M3
- **Critical:** yes
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-033-sandbox-api`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A visitor with a valid visitor token creates a free trial (a `sandbox` tenant), uploads PDFs to it one at a time, and reads the status of its files and budgets. Every upload goes through the validation chain of `R-SBX-03` before anything is stored, the PDF is read in a child process with a time limit and one at a time in the whole API process, and an accepted file is stored as a `pending` document that the worker of T-033a indexes.

**Requirements covered.**
- `R-SBX-01` — a trial is created only with the notice accepted.
- `R-SBX-02` — every per-trial limit, one test each.
- `R-SBX-03` — the validation order, stop at the first failure, no AI call before all pass.
- `R-SBX-06` — PDF reading has a time limit and runs one file at a time.
- Also kept: `R-TEN-03` (a trial is a tenant like any other), `R-TEN-04` (files under the tenant's folder), `R-TEN-05` (no route uses the maintenance role), `R-ING-01` (`no_text`).

**Read first.**
- `docs/decisions.md`: **D-037 points 4 to 8** (owner decisions for this task), D-017, D-026 (files and `DATA_DIR`), D-018.
- `docs/spec/architecture.md` sections 3, 4, 6, 8 and 9.
- `docs/PLAN.md`: the M3 note of 2026-12-11 (split of T-033, the non-root `api` container and `data/`).
- `apps/api/app/main.py` (`require_visitor`, `tenant_connection`, `document_file`), `apps/api/app/config.py`, `apps/api/app/ingest.py` (`add_document`, `Ingestor._process_document`), `apps/api/app/pdf.py`, `apps/api/app/files.py` (`tenant_file`), `apps/api/app/providers.py` (`PgUsageStore`, `_day_start`), `apps/api/app/tenancy.py`, `docker-compose.yml`, `.env.example`, `apps/api/Dockerfile`.

**Freeze.** The T-029 clinic evaluation round runs today, 2026-12-11, at 18:20. Until then nothing may change in prompts, retrieval thresholds or search: do not touch `app/answer.py`, `app/search.py`, `app/pipeline.py`, `app/verify.py`, `app/eval.py`, the migrations, the `RETRIEVAL_*` values or `eval/`. Nothing in this task needs them.

**What to build.**

1. **Settings** (`app/config.py`, class `Settings`). New fields, defaults from architecture section 9, each a positive number (reject `0` and negatives):
   `sbx_max_files: int = 5`, `sbx_max_file_mb: int = 10`, `sbx_max_pages_per_file: int = 40`, `sbx_max_pages_total: int = 100`, `sbx_max_chars_per_page: int = 6000`, `sbx_max_chars_total: int = 300000`, `sbx_ttl_hours: int = 24`, `sbx_parse_timeout_seconds: float = 20` (also finite; reject `inf`, `nan` and booleans), `global_upload_chars_per_day: int = 5000000`.
   Add each key to `.env.example` with a one-line comment, and to the `api` service of `docker-compose.yml` with its default (`${SBX_MAX_FILES:-5}` and so on). `SBX_NEW_PER_IP_PER_DAY`, `SBX_MAX_ACTIVE` and `GLOBAL_UPLOADS_PER_DAY` are not part of this task.

2. **Dependency.** Add `python-multipart` (Apache-2.0, D-037 point 4) with `uv add python-multipart`, its current version locked in `uv.lock`. No other new dependency.

3. **`POST /v1/sandboxes`** (route in `app/main.py`).
   - Visitor token required (`require_visitor`): missing, forged or expired gives `401`.
   - Body: `{"accept_notice": true, "locale": "en" | "pt"}`, unknown fields refused. `accept_notice` must be the JSON value `true`; a missing field, `false`, `null`, a string or a number gives `422` and creates nothing (`R-SBX-01`). `locale` is optional, default `en`, and becomes the tenant's `default_locale`.
   - Creates one `tenant` row with the `app` role under row-level security (generate the id first, `set_tenant` to it, then insert): `kind = 'sandbox'`, `slug = 'sbx-' + <id hex>`, `name = 'Trial'`, `modules = '{}'`, `allowed_origins = '{}'`, `llm_profile = NULL`, `owner_visitor_id` = the visitor, `expires_at = now() + SBX_TTL_HOURS`.
   - `public_key = 'sbx_' + secrets.token_urlsafe(16)`: 128 random bits from the cryptographic generator (D-037 point 8). Keep the 16 as a named constant that cites D-037; it is a security parameter, not a limit. The key must not contain or be derived from the tenant id.
   - Answer `201` with `{"key": "<public key>", "expires_at": "<ISO 8601 with offset>"}`.

4. **Who may use a trial** (D-037 point 8). For `GET /v1/sandboxes/{key}` and `POST /v1/sandboxes/{key}/documents`: check the visitor token first (`401`), then resolve the key with `resolve_tenant` (it already hides expired tenants), set the tenant, and require `kind = 'sandbox'` and `owner_visitor_id` = the visitor. An unknown key, an expired trial, a showcase key and another visitor's trial all give the same `404` with the same body, and nothing is read or stored. Questions to a trial (`POST /v1/assistants/{key}/messages`) stay open to any valid visitor token; do not change that route.

5. **`GET /v1/sandboxes/{key}`.** Answer `200` with:
   ```json
   {
     "key": "sbx_…",
     "expires_at": "…",
     "files": [ { "id": "uuid", "title": "…", "status": "pending|processing|ready|failed", "failure_reason": null, "page_count": 2, "char_count": 812, "created_at": "…" } ],
     "budget": {
       "files": { "used": 1, "max": 5 },
       "pages": { "used": 2, "max": 100 },
       "chars": { "used": 812, "max": 300000 }
     }
   }
   ```
   `files` lists every document of the trial, oldest first. `used` counts every document the trial accepted, `failed` ones included; a file rejected by validation is never stored and never counts (D-037 point 7).

6. **`POST /v1/sandboxes/{key}/documents`** (multipart, one part named `file`). The upload logic lives in a new module `app/sandbox.py`; the route stays thin. Every refusal other than `401`/`404` answers with the JSON body `{"reason": "<code>"}`. Steps, in this order, stopping at the first failure (`R-SBX-03`):
   1. Token and trial (point 4): `401` / `404`.
   2. **File count.** The trial already has `SBX_MAX_FILES` documents: `422 too_many_files`, before reading the body.
   3. **Size, cut while receiving** (D-037 point 4). If `Content-Length` is above `SBX_MAX_FILE_MB × 1024 × 1024` bytes, answer `413 file_too_large` without reading the body. Otherwise read the request stream (`request.stream()`) and count the bytes of the **whole body**; as soon as the count passes the limit, stop reading and answer `413 file_too_large`. The multipart envelope (a few hundred bytes) counts toward the limit. Parse the multipart body in memory with `python-multipart`'s streaming parser. Never use `request.form()`, `UploadFile` or any temporary file: nothing of the upload touches the disk before step 11. A body with no `file` part, more than one `file` part, or that is not valid multipart: `422 bad_request`.
   4. **Real file type.** The file bytes must start with `%PDF-`; the multipart `Content-Type` and the file name are not trusted. Otherwise `422 not_pdf`.
   5. **One PDF at a time** (D-037 point 6, `R-SBX-06`). A module-level `threading.Lock` named `PDF_LOCK` in `app/sandbox.py` guards steps 6 to 8. Take it without waiting; if another upload holds it, answer `429 busy` with the header `Retry-After: <ceil(SBX_PARSE_TIMEOUT_SECONDS)>`. A `busy` upload stores nothing and counts toward no budget. Release the lock in every case once the child process of step 6 has ended.
   6. **Contained reading** (`R-SBX-06`). Read the PDF in a child process started with `multiprocessing.get_context("spawn")` (also on Linux: the API process has threads, so `fork` is unsafe). The child runs the module-level callable `app.sandbox.PDF_READER`, looked up at each upload, so a test can replace it with a slow reader. The child receives only the bytes and the numbers it needs (no settings object, no database URL, no secret) and returns its result through a pipe or queue. `app/sandbox.py` must import nothing from `app.main` or the database layer, so the child starts light. The parent waits at most `SBX_PARSE_TIMEOUT_SECONDS` from the start of the child; on time-out it ends the child with `kill()` and `join()`, and answers `422 parse_timeout`. A child that raises or dies without a result: `422 not_pdf`.
      Inside the child, `PDF_READER` (the real one) does, in this order:
      - opens the bytes with `pypdf.PdfReader` on a `BytesIO`; a file pypdf cannot open or that is encrypted: `not_pdf`;
      - **page count from the PDF structure** (`len(reader.pages)`), before any text extraction: more than `SBX_MAX_PAGES_PER_FILE` gives `too_many_pages`;
      - **visitor page budget**: pages already used by the trial (sent by the parent) plus this file's pages above `SBX_MAX_PAGES_TOTAL` gives `page_budget`;
      - **text extraction with the per-page cap**: `page.extract_text() or ""` page by page, exactly as `app/pdf.py` does, so the worker later counts the same characters; the first page whose text is longer than `SBX_MAX_CHARS_PER_PAGE` characters stops the reading with `page_too_long`. The page is not cut (D-037 point 5).
   7. **No text.** Every page empty or only whitespace: `422 no_text` (`R-ING-01`).
   8. **Visitor text budget.** Characters already used by the trial plus this file's characters (the sum of the page text lengths) above `SBX_MAX_CHARS_TOTAL`: `422 text_budget`.
   9. **One transaction for the rest.** Steps 10 and 11 run in **one transaction** of the `app` role, with the trial's tenant set, that starts with `SELECT … FROM tenant WHERE id = %s FOR UPDATE`. In it, the file count (step 2), the page budget (step 6) and the text budget (step 8) are checked again against the documents stored now, so two uploads to one trial (even from two API processes) cannot both pass a budget; a failure here gives the same reason as the first check.
   10. **Global daily text budget** (last check). Reserve this file's characters in `usage_counter` with `scope = 'upload_chars'`, `key = 'day'`, `window_start` = the start of the current UTC day, in one statement that refuses to pass `GLOBAL_UPLOAD_CHARS_PER_DAY` (the pattern of `PgUsageStore.reserve_paid`). Refused: `429 limit_reached`. Because it is inside the transaction, a later failure or rollback undoes the reservation.
   11. **Store.** Inside that transaction: write the file with exclusive create to `<DATA_DIR>/<tenant id>/<document id>.pdf` (create the folder if needed), then insert the `document` row: `status = 'pending'`, `title` (below), `source_type = 'pdf'`, `sha256` of the bytes, `page_count`, `char_count`, `file_path = '<tenant id>/<document id>.pdf'`, `source_url`, `revision`, `effective_date` and `language` `NULL`. Commit before answering. If the folder or the file cannot be written (any `OSError`), roll back (no document, no global reservation), remove a partly written file, log one error line naming the reason and the trial's tenant id (not the file name), and answer `503 storage_unavailable`. If the commit fails, remove the written file.
   12. Answer `201` with `{"id", "title", "status": "pending", "page_count", "char_count"}`. No provider is called by this route; the worker of T-033a indexes the document later on the paid key.
   - **Title**: the file name of the `file` part, with anything up to the last `/` or `\` removed, control characters (Unicode category `Cc`) removed and outer whitespace trimmed; empty gives `document.pdf`. Its length is bounded by the size limit of step 3. It is stored as text, never as HTML.
   - **Logs**: one line per refusal with the reason, the tenant id and no file name or file content; the visitor's file name may hold personal data.

7. **`data/` written by a non-root container** (PLAN note of 2026-12-11). The `api` image runs as `app`, uid 10001 (`apps/api/Dockerfile`), and the development compose file bind-mounts `./data` at `/data` (D-037 point 1). On Docker Desktop (the owner's Windows machine) the mount is writable by that user. On a Linux host it is writable only if the host folder lets uid 10001 write. This task does not change the image user or the mount. It does: (a) answer `503 storage_unavailable` and store nothing when the folder cannot be written (step 11), so a wrong mount is visible and costs nothing; (b) add one comment line next to `./data:/data` in `docker-compose.yml` saying that on a Linux host the folder must be writable by uid 10001, and that production is decided in M5 (T-050).

8. **When the owner's visitor token expires during the trial.** A visitor token lives `VISITOR_TOKEN_TTL_HOURS` from its issue, and `POST /v1/visitors` always creates a new visitor. A trial belongs to the visitor that created it (`owner_visitor_id`), so once that token expires: the old token gets `401` on every route; a new token is another visitor and gets `404` on the trial's status and upload routes; the trial, its files and its documents stay until `expires_at` and the worker still indexes accepted files; questions to the trial keep working with any valid token as long as the page keeps the trial key (D-037 point 8). No route renews ownership. With the default values (24 h each) a trial created with a fresh token stays owned for its whole life; the `/try` page (T-034) should therefore ask for a new visitor token just before it creates a trial. Do not build any renewal here.

**Acceptance tests.** Committed on the branch by the writer before implementation. All in `apps/api/tests/test_sandbox_db.py` (test Postgres, `db` fixture, fake providers, no paid call), plus the helper `apps/api/tests/sandbox_readers.py` (a slow reader that records its process id).
- `test_a_trial_needs_the_notice_accepted` — `R-SBX-01`: missing, `false`, `null`, `"true"`, `1` give `422` and create nothing; `true` creates one `sandbox` tenant owned by the visitor, expiring `SBX_TTL_HOURS` later.
- `test_creating_a_trial_needs_a_visitor_token` — no token and a forged token give `401`.
- `test_trial_keys_are_random_and_not_the_tenant_id` — D-037 point 8: format `sbx_` + at least 22 URL-safe characters, two keys differ, neither contains the tenant id.
- `test_an_accepted_pdf_is_stored_pending_in_the_trial_folder` — `201`, document `pending` with page count, character count and SHA-256, file under `<DATA_DIR>/<tenant id>/`, global counter raised, status route shows file and budgets, zero provider calls.
- `test_limit_sbx_max_files` — `R-SBX-02`.
- `test_limit_sbx_max_file_mb[declared|streamed]` — `R-SBX-02`, `R-SBX-03`: over the size with and without `Content-Length` gives `413 file_too_large`, nothing stored, zero provider calls.
- `test_limit_sbx_max_pages_per_file` — `R-SBX-02`.
- `test_limit_sbx_max_pages_total` — `R-SBX-02`.
- `test_limit_sbx_max_chars_per_page` — `R-SBX-02`, D-037 point 5: rejected, not cut.
- `test_limit_sbx_max_chars_total` — `R-SBX-02`.
- `test_limit_global_upload_chars_per_day` — `R-SBX-03` last step: `429 limit_reached`, counter unchanged.
- `test_validation_stops_at_the_first_failure_in_order` — `R-SBX-03`: each file fails several checks and gets the first reason; zero provider calls.
- `test_rejected_files_do_not_count_and_failed_files_do` — D-037 point 7.
- `test_only_the_creator_uploads_and_reads_status` — D-037 point 8: other visitor, unknown key, showcase key and expired trial all give the same `404`; no token gives `401`.
- `test_questions_to_a_trial_stay_open_to_any_visitor` — D-037 point 8.
- `test_an_upload_while_a_pdf_is_read_gets_busy` — D-037 point 6: `429 busy` with `Retry-After`, nothing counted; the same file passes once the lock is free.
- `test_a_pdf_that_reads_too_long_is_stopped` — `R-SBX-06`: slow reader in a child process, `422 parse_timeout` near the limit, child ended, lock free, next upload passes.
- `test_an_unwritable_data_folder_stores_nothing` — point 7: `503 storage_unavailable`, no document, counter unchanged.
- `test_uploads_write_no_temporary_file` — D-037 point 4: no spooled temporary file, for a refused and an accepted upload.
- `test_sandbox_routes_never_use_the_maintenance_role` — `R-TEN-05`.

**Verification.** From `apps/api`:
- `uv sync --locked` — clean after `uv add python-multipart`.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- `uv run --env-file ../../.env.test pytest tests/test_sandbox_db.py` — all pass.
- `uv run --env-file ../../.env.test pytest` — the full suite passes (`test_env_example.py` checks the new keys are in `.env.example`).
- `git diff main...HEAD -- apps/api/tests/test_sandbox_db.py apps/api/tests/sandbox_readers.py` shows only the writer's commit.

**Out of scope.**
- `SBX_NEW_PER_IP_PER_DAY` and the per-IP limit (T-040), `SBX_MAX_ACTIVE` and `GLOBAL_UPLOADS_PER_DAY` (T-041), cleanup of expired trials (T-043), the `/try` page and its browser test (T-034, `R-SBX-04`).
- Any change to the worker or to how it reads PDFs (T-033a, done); any change to the messages route or the pipeline (freeze above).
- Renewing a trial's owner (point 8), memory limits of the child process or the container (T-050).
- Starting the `api` service of the compose file: its worker would index pending documents on the paid key.

**Answers to the spec check (writer, 2026-12-11).** These are part of the spec; numbers follow the Spec check below.

1. Follow `AGENTS.md` section 7 and the other limit keys: each new key is listed empty (`SBX_MAX_FILES=`) with its default in the one-line comment. The defaults live in `Settings` and in `docker-compose.yml` (`${SBX_MAX_FILES:-5}`). A blank environment value gets no special handling: Pydantic rejects it, as it does for the other numeric keys.
2. (a) Reject: a body with any part other than the single `file` part gives `422 bad_request`, and reading stops at that part. (b) Accept: a `file` part without `filename` gets the title `document.pdf`. (c) Yes: a valid RFC 5987 `filename*` wins over `filename`; `filename` is decoded as strict UTF-8 with a Latin-1 fallback, never `surrogateescape`.
3. A `Content-Length` that is present but not one non-negative integer (non-numeric, negative, several values) gives `422 bad_request` before reading; an all-digit value too long to convert counts as oversized (`413`). Order inside step 3 as you wrote it: `Content-Length` over the limit (`413`), then `Content-Type` must be `multipart/form-data` with a boundary (`422 bad_request`), then stream, adding each chunk's length and comparing **before** the chunk reaches the parser.
4. Confirmed. `app/sandbox.py` has no top-level import of `app.main`, `psycopg`, `app.db`, `app.tenancy`, `app.providers` or `fastapi`; `pypdf` is imported inside the real reader. Its database helpers take an open connection from `app/main.py`, which opens the `app`-role connection, calls `set_tenant` and enters `tenant_scope`.
5. Confirmed: one line for every `{"reason": …}` answer (steps 2 to 11), inside `tenant_scope`, `INFO` for steps 2 to 10 and `ERROR` for `storage_unavailable`. Nothing is logged for `401` and `404`.
6. (a) Yes, `le=threading.TIMEOUT_MAX`. (b) Yes, reject booleans on every new field. (c) Yes: `le=2_147_483_647`, the `bigint` comparison in the upsert, and the up-front `char_count > limit` guard for the first row of the day. (d) Yes: no cross-field check.
7. Confirmed. The upload route is `async def`; it does not use the `TenantConnection` dependency; it uses one short transaction for steps 1 and 2, closed before the body is read, and one fresh transaction for steps 9 to 11; every blocking database call, the child process wait and the disk write run through `anyio.to_thread.run_sync` (default `abandon_on_cancel=False`), so a client that disconnects still leaves the child ended and `PDF_LOCK` released. `GET /v1/sandboxes/{key}` and `POST /v1/sandboxes` may stay plain `def` routes.
8. Confirmed, all four points. The child returns only a small tuple (page count, character count, whether any page has text, or a reason), never the page texts. The parent closes its copy of the write end after `start()`, so a dead child gives `not_pdf` at once. The inherited environment is accepted for Stage 1 (memory and OS isolation of the child are M5, T-050). Silence the `pypdf` logger in the child.
9. All confirmed as written. NUL characters in extracted text: `PDF_READER` stays identical to `app/pdf.py` here; no new reason. The writer records it in `docs/PLAN.md` for the next task that touches `app/ingest.py` (strip NUL before chunking, so such a file is not embedded and then dropped).
10. All confirmed, including the same `404` at step 9 when the trial expired, was deleted or lost its owner during the upload (no reservation, no file), the `404` before Postgres for a NUL in `{key}` on the two sandbox routes only, `ForeignKeyViolation` → `401` on `POST /v1/sandboxes`, `COALESCE` on the sums, and `ORDER BY created_at, id`.
11. All confirmed, including the lock order `tenant` → `usage_counter` → `document`, closing the file before the insert, and cleanup on a failed insert or commit. The error line names the exception type, never the file name or the full path.
12. All confirmed: `finalize()` with both end callbacks required, only `Content-Disposition` kept, duplicate or non-`form-data` disposition rejected, strict body model, `expires_at` computed in Postgres, timestamps in UTC ISO 8601 with offset.
13. Agreed, in new files only. Keep each concurrency test bounded by an explicit timeout so a regression fails instead of hanging, and keep the whole new set fast (no test waits for the default 20 s parse limit).

## Spec check (implementer, before any code)

**Contradictions and questions.**

Checked the spec against `docs/spec/requirements.md` (`R-SBX-01..03`, `R-SBX-06`, `R-TEN-03..05`, `R-ING-01`, `R-OPS-02`, `R-OPS-04`), `docs/spec/architecture.md` (sections 3, 4, 6, 8, 9), `docs/decisions.md` (D-017, D-018, D-026, D-037 points 4–8), `docs/PLAN.md`, the schema migrations, the cited source files, `apps/api/tests/test_sandbox_db.py`, `apps/api/tests/sandbox_readers.py`, and existing tests (`test_env_example.py`, `test_isolation.py`, `test_document_file.py`, `test_worker_config.py`, `test_messages_unit.py`, `test_messages_extra_unit.py`, `test_tenant_reads_db.py`, `test_api_worker_db.py`). No contradiction with the T-029 freeze (none of the frozen files or `RETRIEVAL_*` values need changes) and no conflict with existing tests.

Six clarifications before coding:

1. **Values for the 9 new keys in `.env.example`:**
   `AGENTS.md` section 7 states `.env.example` lists every key without values (matching `CHUNK_CHARS=`, `QUESTION_MAX_CHARS=`, `RETRIEVAL_TOP_K=`), while `VISITOR_TOKEN_TTL_HOURS=24`, `DATA_DIR=/data`, and `WORKER_POLL_SECONDS=2` (T-033a answer 7) include defaults. Confirm whether the 9 new keys (`SBX_MAX_FILES`, `SBX_MAX_FILE_MB`, `SBX_MAX_PAGES_PER_FILE`, `SBX_MAX_PAGES_TOTAL`, `SBX_MAX_CHARS_PER_PAGE`, `SBX_MAX_CHARS_TOTAL`, `SBX_TTL_HOURS`, `SBX_PARSE_TIMEOUT_SECONDS`, `GLOBAL_UPLOAD_CHARS_PER_DAY`) should carry their default values in `.env.example` (`SBX_MAX_FILES=5`, etc.) or stay empty (`SBX_MAX_FILES=`) with the default in the one-line comment; and confirm blank env values (`SBX_MAX_FILES=""`) are rejected by Pydantic like the other numeric keys.
2. **Multipart part and filename strictness (Step 3 & Title):**
   - *(a) Extra non-`file` parts:* Spec point 6 says "(multipart, one part named `file`)" and "A body with no `file` part, more than one `file` part, or that is not valid multipart: `422 bad_request`." Confirm whether a multipart body containing one `file` part **plus** an extra form part (e.g. `name="notes"`) should be rejected with `422 bad_request` (stricter, and stops multi-part CPU amplification inside the size cap) or ignored.
   - *(b) Missing `filename` parameter on the `file` part:* If a `file` part carries `Content-Disposition: form-data; name="file"` with no `filename`, confirm whether it is accepted with fallback title `document.pdf` (matching the Title rule) or rejected with `422 bad_request`.
   - *(c) Non-ASCII filenames:* Confirm decoding RFC 5987 `filename*` (e.g. `UTF-8''...`, when valid) ahead of `filename`, and decoding `filename` as UTF-8 with Latin-1 fallback (never `surrogateescape`, so lone surrogates never reach Postgres) so accented Portuguese filenames stay intact.
3. **Malformed `Content-Length` and check order inside Step 3:**
   - Confirm how Step 3 handles a malformed `Content-Length` header (non-numeric, negative, or multiple disagreeing `Content-Length` values in ASGI/proxy calls): reject with `422 bad_request` before reading the body, or ignore and rely on the streaming byte counter. (A digit-only value larger than `sys.get_int_max_str_digits()` will be treated as oversized -> `413 file_too_large`.)
   - Confirm order inside Step 3 when `Content-Length` is oversized AND `Content-Type` is not `multipart/form-data`: check `Content-Length` first (`413 file_too_large`), then `Content-Type: multipart/form-data; boundary=...` (`422 bad_request`), then stream while checking `total_bytes > max_bytes` **before** feeding each chunk to `MultipartParser` (so an oversized chunk always yields `413 file_too_large` and peak RAM stays bounded by `SBX_MAX_FILE_MB`).
4. **Module boundary of `app/sandbox.py` (Point 6 & Step 6):**
   Point 6 places upload logic in `app/sandbox.py` while Step 6 requires `app/sandbox.py` to import nothing from `app.main` or the database layer so the spawned child starts light. Confirm keeping `app/sandbox.py` completely free of top-level imports of `app.main`, `psycopg`, `app.db`, `app.tenancy`, `app.providers`, `fastapi`, and `pypdf` (importing `pypdf` only inside the real `PDF_READER` function), with DB helpers in `app/sandbox.py` operating on a duck-typed open `connection` passed from thin routes in `app/main.py` (where `app/main.py` opens the `app`-role connection, calls `set_tenant`, and enters `tenant_scope`).
5. **Scope and level of refusal logs (Point 6, Logs):**
   Confirm that "one line per refusal with the reason, the tenant id and no file name or file content" applies to every authorized upload refusal in steps 2–11 (every `{"reason": "..."}` response, logged inside `tenant_scope(tenant_id)`: `INFO` or `WARNING` for steps 2–10 and `ERROR` for step 11 `storage_unavailable`), and does **not** log on `401` (no tenant) or `404` (unknown/expired/showcase/other visitor — avoids logging another tenant's id or leaking existence, consistent with `tests/test_tenant_reads_db.py:270-274`).
6. **Numeric bounds and boolean rejection in `Settings` (Point 1):**
   Confirm:
   - *(a)* `sbx_parse_timeout_seconds` also enforces `le=threading.TIMEOUT_MAX` (matching `WorkerSettings.worker_poll_seconds` from T-033a answer 12, avoiding `OverflowError` in `Pipe.poll` / `Process.join`);
   - *(b)* all 8 new `int` fields also reject `bool` (`True`/`False`, which Pydantic v2 otherwise coerces to `1`/`0`);
   - *(c)* `global_upload_chars_per_day` enforces `le=2_147_483_647` (Postgres `int4` max of `usage_counter.count`, `0001_initial.sql:102`), and Step 10 uses `WHERE usage_counter.count::bigint + EXCLUDED.count::bigint <= %s::bigint` plus an upfront `if char_count > limit:` guard (necessary because `ON CONFLICT DO UPDATE ... WHERE` does not execute on the first row of the UTC day) so `int4` overflow can never cause a `500`;
   - *(d)* no cross-field check requiring `sbx_max_pages_per_file <= sbx_max_pages_total` or `sbx_max_chars_per_page <= sbx_max_chars_total` (`test_sandbox_db.py:361, 390` deliberately lowers one total limit while keeping the other defaults).

**Attack and edge cases not covered by the spec (`Critical: yes`).**

7. **Event-loop blocking and DB connection lifetime in `POST /v1/sandboxes/{key}/documents` (`R-SBX-06`, D-037 point 6):**
   - Step 3 requires `async for chunk in request.stream():`, so the upload endpoint must be `async def`. Running synchronous `psycopg` queries, `Process.join(SBX_PARSE_TIMEOUT_SECONDS)` (up to 20 s), or disk writes directly on the asyncio event loop would freeze the entire uvicorn process — stalling `/health`, showcase questions, and concurrent uploads (which would queue on the loop instead of immediately receiving `429 busy`).
   - Likewise, using the yield dependency `TenantConnection` would hold a Postgres connection and open transaction across slow upload streaming and the 20 s PDF parse.
   - Plan: use two short DB transactions (Steps 1–2 before reading the stream, closed immediately; Steps 9–11 in one fresh `FOR UPDATE` transaction after parsing) and run all blocking DB, child-process, and disk work via `anyio.to_thread.run_sync` (with default `abandon_on_cancel=False`, so client disconnects still wait for child kill/join and `PDF_LOCK.release()`). Confirm this approach.
8. **Spawned child process: `PDF_READER` lookup, pipe EOF/deadlock, `os.environ` inheritance, and `pypdf` logs (`R-SBX-06`):**
   - *`spawn` + `PDF_READER` monkeypatch:* Under `multiprocessing.get_context("spawn")`, `monkeypatch.setattr(sandbox, "PDF_READER", ...)` only mutates the parent process (`test_sandbox_db.py:585`). The parent must read `reader = PDF_READER` on each upload and pass `reader` as a picklable top-level callable to the child target so both the real reader and `tests.sandbox_readers.slow_reader` run inside the child.
   - *Small pipe payload & immediate EOF on crash:* Return only a tiny fixed tuple (`("ok", page_count, char_count, has_text)` or `("error", reason)`) over `Pipe(duplex=False)` — never extracted page strings — so OS pipe buffers cannot deadlock on 240k+ chars. Close the parent's copy of the write end right after `process.start()` so a child crash/OOM/`os._exit` triggers immediate `EOFError` -> `422 not_pdf` rather than hanging until `SBX_PARSE_TIMEOUT_SECONDS` and falsely returning `parse_timeout`. Always `kill()` (if alive) + `join()` + `close()` and close pipe handles in `finally:` before releasing `PDF_LOCK`, ensuring `multiprocessing.active_children() == []` and zero leaked locks/handles even if `process.start()` fails.
   - *`os.environ` inheritance:* `multiprocessing.Process` passes only `(reader, pdf_bytes, pages_used, max_pages_per_file, max_pages_total, max_chars_per_page)` as arguments (no settings, DB URL, or secret), but `spawn` still inherits `os.environ` (which `tests/sandbox_readers.py:15` relies on for `CROSSCHECK_TEST_READER_PID_FILE`). Child process containment therefore bounds crashes, timeouts, and parsing concurrency rather than providing OS-level secret/memory sandboxing (M5 / out of scope). Confirm accepted.
   - *`pypdf` warning logs:* In the child process, `pypdf` can log malformed-PDF warnings (potentially echoing PDF fragments) as plain text to stderr. Plan to silence the `pypdf` logger inside the child (`logging.getLogger("pypdf").setLevel(logging.CRITICAL)`) so visitor PDF content never leaks into container logs.
9. **PDF structure and text-extraction edge cases (`R-SBX-02`, `R-SBX-03`, `R-ING-01`):**
   - *Encrypted PDFs with empty password:* Checking `reader.is_encrypted` immediately after `PdfReader(BytesIO(data))` rejects both password-locked and empty-password (permissions-only) encrypted PDFs with `not_pdf` (matching `app/pdf.py`, which never calls `decrypt`).
   - *0-page PDFs (`len(reader.pages) == 0`):* Passes page counts and is rejected at Step 7 (`no_text`).
   - *Corrupt/hostile PDFs raising `PdfReadError`, `RecursionError`, `KeyError`, `ValueError`, etc.:* Caught inside the child and mapped to `not_pdf`; OOM/signal termination produces no pipe result -> `not_pdf`.
   - *Order of `page_too_long` vs `no_text` vs `text_budget`:* Check `len(text) > sbx_max_chars_per_page` on every page in order without short-circuiting on total chars, so a multi-page PDF exceeding both `sbx_max_chars_per_page` (e.g. on page 2) and `sbx_max_chars_total` still fails with `page_too_long` (Step 6 before Step 8), and a page with `> sbx_max_chars_per_page` whitespace characters fails with `page_too_long` before `no_text` (Step 7).
   - *NUL (`\x00`) or lone surrogates in extracted PDF text:* A crafted PDF whose `page.extract_text()` emits `\x00` passes upload validation as specified, is saved `pending`, and later makes the ingestion worker (`app/ingest.py`, out of scope) pay to embed its chunks before `INSERT INTO chunk` fails with Postgres `DataError` (`failed` / `internal_error`). Because failed documents still count toward the trial's budgets (D-037 point 7), trial caps cannot be bypassed, though one document's paid embedding spend is wasted. Confirm whether T-033 leaves `PDF_READER` identical to `app/pdf.py` (out of scope) or rejects extracted text containing `\x00` (and with which reason).
10. **TOCTOU, expiry/deletion during upload, and tenant-read isolation (`R-TEN-03`, `R-TEN-04`, D-037 point 8, audit A2):**
    - *Explicit tenant filters everywhere:* Every `tenant` and `document` query names `WHERE id = %s` / `WHERE tenant_id = %s` alongside `set_tenant` + RLS (matching T-026b / `test_tenant_reads_db.py`).
    - *Expiry or deletion during streaming/parsing:* A trial may expire, be deleted (future T-043), or have `owner_visitor_id` set `NULL` (`ON DELETE SET NULL`, `0001_initial.sql:17`) while Step 3 streams or Step 6 parses. Re-checking `WHERE id = %s AND kind = 'sandbox' AND owner_visitor_id = %s AND expires_at > now() FOR UPDATE` in Step 9 (and `AND expires_at > now()` in Step 1) returns the exact same `404` before reserving `usage_counter` or writing to disk.
    - *NUL byte in `{key}` path parameter (`GET /v1/sandboxes/{key}`, `POST /v1/sandboxes/{key}/documents`):* Per the T-026b note in `docs/PLAN.md`, `\x00` in `{key}` makes `resolve_tenant(%s)` raise Postgres `DataError` (`500`). Plan to return the same `404` before hitting Postgres when `"\x00" in key` on the new sandbox routes (leaving `/v1/assistants/*` untouched for T-040).
    - *Visitor deleted between `require_visitor` and `INSERT INTO tenant` on `POST /v1/sandboxes`:* Catch `psycopg.errors.ForeignKeyViolation` and answer `401` rather than `500`.
    - *Nullable `page_count` / `char_count` (`0001_initial.sql:32-33`):* Sum with `COALESCE(SUM(page_count), 0)` and `COALESCE(SUM(char_count), 0)` so empty trials or nullable rows never yield `None`.
    - *`GET /v1/sandboxes/{key}` tie-breaking:* Order `files` by `ORDER BY created_at, id` so documents created within the same timestamp stay deterministic.
11. **Storage confinement, partial-write cleanup, commit failure, and lock ordering (Step 11, `R-TEN-04`):**
    - *Path confinement before writing:* Verify `<DATA_DIR>/<tenant id>/<document id>.pdf` stays inside `<DATA_DIR>/<tenant id>` via `tenant_file` and that `(data_dir / str(tenant_id)).resolve().is_relative_to(data_dir.resolve())` (blocking escape via a symlinked tenant folder), mapping any `ValueError` or `OSError` to `503 storage_unavailable`.
    - *Exclusive create & worker visibility:* Write with `"xb"` (`O_CREAT | O_EXCL`) and close the file before `INSERT INTO document` and `connection.commit()` so the concurrent `ingest-worker` thread never claims a `pending` row whose PDF is incomplete on disk. Track `created = True` upon `open("xb")`: on any `OSError`, unlink any partial file (ignoring secondary `OSError`), `connection.rollback()`, log one `ERROR` line with `reason="storage_unavailable"`, `tenant_id`, and exception type (never the visitor's filename or full OS path), and answer `503 storage_unavailable`. On any failure during `INSERT INTO document` or `connection.commit()`, unlink the written file (ignoring `OSError`) and roll back.
    - *Lock ordering:* Step 9 locks `tenant` -> Step 10 locks `usage_counter` -> Step 11 inserts into `document`, always in the same order (no cross-transaction deadlocks). Holding the `usage_counter` row lock across the local disk write briefly serializes concurrent uploads from different trials at Step 10 (accepted in Stage 1 for local disk and `<= 10 MB`, and required so rollback undoes the reservation).
12. **Truncated multipart, header memory hygiene, and `POST /v1/sandboxes` strictness:**
    - *Truncated multipart:* Call `parser.finalize()` and require both `on_part_end` (for `file`) and `on_end` (closing `--boundary--`) to have fired; otherwise return `422 bad_request` (prevents accepting truncated bodies).
    - *Header hygiene:* Only accumulate `Content-Disposition` header values (discard other part headers immediately), reject duplicate `Content-Disposition` headers in one part or `disposition != "form-data"` with `422 bad_request`, and stop reading as soon as a second `file` part (or disallowed extra part) is encountered.
    - *Strict `POST /v1/sandboxes` body and timestamps:* Use `ConfigDict(extra="forbid")`, `accept_notice: Annotated[Literal[True], Field(strict=True)]`, `locale: Literal["en", "pt"] = "en"`; compute `expires_at` in Postgres (`now() + make_interval(hours => %s)`) so it matches `resolve_tenant`'s DB clock, and format `expires_at` / `created_at` in UTC ISO 8601 with explicit offset (`.astimezone(UTC).isoformat()`).
13. **Planned implementer tests (new files, leaving `test_sandbox_db.py` and `sandbox_readers.py` untouched):**
    - *Unit tests (no Postgres):* `Settings` validation for all 9 new keys (defaults, env overrides, `0`, negatives, `bool`, `inf`/`nan`/`> TIMEOUT_MAX`, `> POSTGRES_INT_MAX` on daily chars); `docker-compose.yml` env defaults and `./data:/data` uid 10001 comment; `.env.example` presence; title sanitization matrix (Unix/Windows paths, trailing slash, `Cc` controls including `\x00`/`\r`/`\n`/`\x7f`/`\x9f`, whitespace-only, empty, RFC 5987 `filename*`, Latin-1 fallback, HTML metacharacters kept as plain text); streaming multipart edge cases (missing/bad `Content-Type`, empty/invalid boundary, 0 parts, 2 `file` parts, extra non-`file` part, duplicate `Content-Disposition`, truncated stream missing `--boundary--`, exact `SBX_MAX_FILE_MB` boundary vs +1 byte, proving streamed upload stops pulling chunks once over limit, malformed `Content-Length`); `app/sandbox.py` import check (no `app.main`, `psycopg`, `app.db`, `app.tenancy`, `app.providers`); child reader edge cases (password-encrypted and empty-password-encrypted PDF, corrupt PDF, 0-page PDF, child crash/`os._exit` returning `not_pdf` promptly without waiting for timeout, `page_too_long` on page 2 beating `text_budget`).
    - *DB integration tests (`db` fixture, fakes only):* `POST /v1/sandboxes` with `locale="pt"`, invalid `locale`, unknown fields, expired visitor token (`401`); `GET /v1/sandboxes/{key}` oldest-first ordering and empty trial budgets; NUL in `{key}` returning identical `404`; superuser RLS-bypass test (`db.admin`, matching `test_tenant_reads_db.py`); barrier-synchronized concurrent uploads to one trial verifying Step 9 `FOR UPDATE` enforces `SBX_MAX_FILES`, `SBX_MAX_PAGES_TOTAL`, and `SBX_MAX_CHARS_TOTAL`; concurrent upload + `/health` during a slow parse proving the event loop stays responsive and the second upload gets `429 busy` immediately; trial expiring mid-parse returning `404` at Step 9 with no reservation or file written; partial write `OSError` and commit failure cleaning up the written file and rolling back `usage_counter`; refusal and `storage_unavailable` log assertions confirming `tenant_id` and `reason` are logged and the visitor's filename never appears.

## Handoff (implementer)

**What changed.**
- `apps/api/pyproject.toml`, `apps/api/uv.lock`:
  - Added `python-multipart` (`0.0.34`, Apache-2.0, D-037 point 4) via `uv add python-multipart` and locked in `uv.lock`. No other dependency added.
- `apps/api/app/config.py`:
  - Added the 9 sandbox settings to `Settings` with architecture section 9 defaults (`sbx_max_files=5`, `sbx_max_file_mb=10`, `sbx_max_pages_per_file=40`, `sbx_max_pages_total=100`, `sbx_max_chars_per_page=6000`, `sbx_max_chars_total=300000`, `sbx_ttl_hours=24`, `sbx_parse_timeout_seconds=20`, `global_upload_chars_per_day=5_000_000`), positive validation on every field, boolean rejection on all 9 fields, finite + `le=threading.TIMEOUT_MAX` on `sbx_parse_timeout_seconds`, and `le=POSTGRES_INT_MAX` (`2_147_483_647`) on `global_upload_chars_per_day` (Answer 6). No cross-field check.
- `.env.example`, `docker-compose.yml`:
  - Listed all 9 new keys empty (`KEY=`) in `.env.example` with defaults in their one-line comments (Answer 1).
  - Passed all 9 keys with `${KEY:-default}` to `services.api.environment` in `docker-compose.yml`, and added the Linux uid `10001` / M5 (`T-050`) comment next to `./data:/data` (Spec point 7).
- `apps/api/app/sandbox.py` (new):
  - Kept completely free of top-level imports of `app.main`, `psycopg`, `app.db`, `app.tenancy`, `app.providers`, `fastapi`, `pypdf` and `python_multipart` (Answer 4).
  - Implemented streaming Step 3 (`parse_multipart_upload`): validates single non-negative integer `Content-Length` (or `413` on oversized / int-overflow digit string), checks `multipart/form-data` with valid boundary, counts whole-body bytes before feeding each chunk to `python_multipart.multipart.MultipartParser` strictly in memory (no `UploadFile` or temporary file), rejects extra/missing/duplicate parts or headers, stops reading immediately on disallowed parts or size overflow, requires `finalize()` plus `on_part_end` and `on_end`, parses `Content-Disposition` with valid RFC 5987 `filename*` winning over UTF-8/Latin-1 `filename`, and sanitizes titles (`sanitize_title`, fallback `document.pdf`; Answers 2, 3, 12).
  - Implemented contained PDF reading (`PDF_LOCK`, `PDF_READER`, `read_pdf`, `read_pdf_contained`, `validate_pdf_bytes`): non-blocking `PDF_LOCK` returning `429 busy` + `Retry-After: ceil(SBX_PARSE_TIMEOUT_SECONDS)`; `multiprocessing.get_context("spawn")` child passing only bytes and numeric limits, silencing `pypdf` logs, checking encrypted/corrupt (`not_pdf`), `len(reader.pages)` (`too_many_pages`), page budget (`page_budget`), and page-by-page `page.extract_text() or ""` (`page_too_long`) in `R-SBX-03` order; parent closes its write pipe copy after `start()` so a dead child gives `not_pdf` immediately, kills and joins on timeout (`parse_timeout`), and checks `no_text` and `text_budget` before releasing `PDF_LOCK` (Answers 8, 9).
  - Implemented `app`-role DB and storage helpers (`create_sandbox` with `PUBLIC_KEY_RANDOM_BYTES = 16` from `secrets.token_urlsafe`, `get_sandbox_status` ordered by `created_at, id` with `COALESCE` totals, `load_sandbox_budget`, and transactional `store_sandbox_document` doing Step 9 `SELECT ... FOR UPDATE` + budget re-checks, Step 10 atomic `usage_counter` `bigint` reservation with upfront guard, and Step 11 confinement-checked `"xb"` exclusive file write closed before `INSERT INTO document` and `commit()`, with partial-write and insert/commit cleanup and `503 storage_unavailable` on `OSError`/`ValueError`; Answers 6, 10, 11).
- `apps/api/app/main.py`:
  - Added `POST /v1/sandboxes` (`def`, strict `accept_notice: Literal[True]` rejecting non-`True` values, optional `locale: "en" | "pt" = "en"`, `ForeignKeyViolation` -> `401`), `GET /v1/sandboxes/{key}` (`def`, `404` on NUL / unknown / expired / showcase / other visitor), and `POST /v1/sandboxes/{key}/documents` (`async def`, two short `app`-role transactions via `anyio.to_thread.run_sync(..., abandon_on_cancel=False)`, non-blocking streaming and child wait, one refusal log line per authorized refusal inside `tenant_scope` at `INFO` for steps 2–10 and `ERROR` with exception type only for `storage_unavailable`, never logging visitor filenames, file content, paths, `401` or `404`; Answers 5, 7, 10, 11).
- New implementer tests (leaving `tests/test_sandbox_db.py` and `tests/sandbox_readers.py` untouched):
  - `apps/api/tests/sandbox_extra_readers.py`: lightweight spawnable child readers (`crashing_reader`, `raising_reader`, `bad_return_reader`, `lingering_reader`).
  - `apps/api/tests/test_sandbox_extra_unit.py`: 111 unit tests covering all 9 `Settings` fields/validators, `.env.example`, `docker-compose.yml`, `app/sandbox.py` AST import hygiene, title sanitization & RFC 5987 / Latin-1 / Windows path parsing, streaming multipart and `Content-Length` edge cases, and contained child reader edge cases (encrypted with password and empty password, corrupt, 0-page, `page_too_long` on page 2 beating `text_budget`, immediate `os._exit` EOF).
  - `apps/api/tests/test_sandbox_extra_db.py`: 15 DB integration tests against real test Postgres (`db` fixture, fakes only) covering `locale="pt"`/custom TTL/strict body/expired token/`ForeignKeyViolation`, empty status & same-timestamp tie-break ordering, NUL in `{key}` identical `404`, superuser RLS-bypass isolation (`db.admin`), barrier-synchronized Step 9 `FOR UPDATE` concurrency (`too_many_files`, `page_budget`, `text_budget`) and Step 10 cross-trial global cap concurrency, non-blocking event loop (`/health` + immediate `429 busy` during active parse), mid-parse trial expiry `404` at Step 9, partial-write `OSError` and commit-failure cleanup/rollback, refusal log JSON/`tenant_id`/no-filename assertions, and end-to-end title storage.

**Verification output.**
- `Set-Location apps/api; uv sync --locked` (exit 0):
  ```
  Resolved 38 packages in 0.66ms
  Checked 35 packages in 4ms
  ```
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  97 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_sandbox_db.py` (exit 0):
  ```
  tests\test_sandbox_db.py .....................                           [100%]
  ======================= 21 passed, 1 warning in 19.72s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_sandbox_extra_unit.py tests/test_sandbox_extra_db.py` (exit 0):
  ```
  tests\test_sandbox_extra_unit.py ....................................... [ 30%]
  ........................................................................ [ 88%]
  tests\test_sandbox_extra_db.py ...............                           [100%]
  ======================= 126 passed, 1 warning in 12.41s =======================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_sandbox_db.py .....................                           [ 63%]
  tests\test_sandbox_extra_db.py ...............                           [ 64%]
  tests\test_sandbox_extra_unit.py ....................................... [ 67%]
  ........................................................................ [ 72%]
  ...
  tests\test_worker_config.py ..............                               [ 99%]
  tests\test_worker_config_extra_unit.py ...........                       [100%]
  =========== 1337 passed, 3 skipped, 1 warning in 138.78s (0:02:18) ============
  ```
- `git diff -- apps/api/tests/test_sandbox_db.py apps/api/tests/sandbox_readers.py` (exit 0, empty output) and `git diff --stat main...HEAD -- apps/api/tests/test_sandbox_db.py apps/api/tests/sandbox_readers.py` (exit 0):
  ```
   apps/api/tests/sandbox_readers.py |  19 ++
   apps/api/tests/test_sandbox_db.py | 668 ++++++++++++++++++++++++++++++++++++++
   2 files changed, 687 insertions(+)
  ```

**Deviations from the spec.**
None.

**Notes.**
- All frozen files (`app/answer.py`, `app/search.py`, `app/pipeline.py`, `app/verify.py`, `app/eval.py`, migrations, `RETRIEVAL_*`, `eval/`), acceptance tests (`tests/test_sandbox_db.py`, `tests/sandbox_readers.py`), `docker-compose.prod.yml`, `docs/spec/*`, `docs/decisions.md`, and `docs/PLAN.md` are untouched.
- Zero real or paid provider calls were made (US$ 0 spend); the 3 skipped tests in the full run are the opt-in live tests in `tests/test_answer_live.py`.
- `uv add python-multipart` needed to run outside the Windows terminal sandbox because `uv` failed with `os error 5` (Access Denied) creating its atomic temp file in `apps/api/`; all subsequent `uv sync --locked`, `ruff`, and `pytest` runs executed inside the sandbox.
- Changes remain unstaged on `feat/T-033-sandbox-api` for the orchestrator.

## Review (reviewer)

Reviewed on 2026-12-11 from `git diff main...HEAD` (commits `00b396c..08ab00d`), not from the Handoff text.

| Requirement | Result | Evidence |
|---|---|---|
| `R-SBX-01` | pass | `main.py` `CreateSandboxRequest`: `extra="forbid"`, `strict=True`, `accept_notice: Literal[True]` plus a `mode="before"` validator that accepts only `value is True`; checked on the server before any database call. `test_a_trial_needs_the_notice_accepted` passes. |
| `R-SBX-02` | pass | Every limit is a `Settings` field (`config.py`), defaults equal to architecture section 9 (5, 10, 40, 100, 6000, 300000, 24, 20, 5000000); positive, no booleans, timeout finite and `≤ TIMEOUT_MAX`, daily chars `≤ int4`. One acceptance test per limit, all pass. |
| `R-SBX-03` | pass | Order in `upload_sandbox_document` (`main.py`) and `sandbox.py`: token → trial (`404`) → file count (before the body) → size while streaming → `%PDF-` → lock → child (pages from structure, page budget, per-page cap) → `no_text` → `text_budget` → one `FOR UPDATE` transaction with re-checks → global reservation → write → insert → commit. No provider is imported or called by these routes. `test_validation_stops_at_the_first_failure_in_order` passes. |
| `R-SBX-06` | pass | `read_pdf_contained`: `spawn` child, deadline from `start()`, `kill()` + `join()` on timeout and in `finally`; `PDF_LOCK` taken without waiting and released in `finally` of `validate_pdf_bytes`. `test_a_pdf_that_reads_too_long_is_stopped` and `test_an_upload_while_a_pdf_is_read_gets_busy` pass. |
| `R-TEN-03`, `R-TEN-04`, `R-TEN-05`, `R-ING-01` | pass | Tenant row with `kind='sandbox'`; file at `<DATA_DIR>/<tenant id>/<uuid4>.pdf` through `tenant_file` plus a confinement check; routes use `settings.database_url` (role `app`), the maintenance URL stays in the worker only (`main.py` lifespan); `no_text` at step 7. |

**Owner's questions, case by case.**

1. **Size.** Pass. `_check_content_length` (`sandbox.py:265`) refuses a declared length over the limit before reading (`413`), several or malformed values (`422 bad_request`), and an over-long digit string as oversized. Then `parse_multipart_upload` (`sandbox.py:388-396`) adds each chunk's length and compares **before** `parser.write`, counting the whole body. The parser is the low-level `MultipartParser` with callbacks that append to a `bytearray`; `request.form()`, `UploadFile` and `FormParser` are not used, so nothing is spooled to a temporary file (`test_uploads_write_no_temporary_file` passes). A false `Content-Length` smaller than the body truncates the stream at the server, so `finalize()` without `on_end` gives `422 bad_request` (`sandbox.py:401`); a chunked body without `Content-Length` is cut by the counter (`test_limit_sbx_max_file_mb[streamed]`). More than one part stops reading at the second part (`on_part_begin`, `sandbox.py:320`); every part header except `Content-Disposition` is discarded at once (`sandbox.py:332-335`). A huge header or file name is bounded only by `SBX_MAX_FILE_MB`, as the spec allows (minor 3).
2. **Real type.** Pass. `upload.data.startswith(sandbox.PDF_MAGIC)` (`main.py`, upload route) on the bytes; the part's `Content-Type` is discarded and the file name is used only for the title. pypdf then refuses anything it cannot open or that is encrypted (`not_pdf`).
3. **File name.** Pass. The path is `f"{tenant_id}/{document_id}.pdf"` with `document_id = uuid.uuid4()` (`sandbox.py:795-796`), checked again by `tenant_file` and by `is_relative_to(root)` before and after `mkdir` (`sandbox.py:802-809`), written with `"xb"`. The client name (`filename*` decoded, else `filename` as UTF-8 with Latin-1 fallback, `sandbox.py:212-249`) goes only through `sanitize_title` (`sandbox.py:252`: everything up to the last `/` or `\` removed, `Cc` removed, trimmed, empty → `document.pdf`) into the `title` column. Neither decoder can produce lone surrogates.
4. **Child process.** Pass. Timeout: `kill()` + `join()` (`sandbox.py:516-519`); any exception, including a cancelled request, reaches the `finally` that kills a live child and joins it (`sandbox.py:530-537`); the call runs in `anyio.to_thread.run_sync(..., abandon_on_cancel=False)`, so a client that disconnects does not skip it. Page count is `len(reader.pages)` before any `extract_text` (`sandbox.py:428-432`). The child sends a fixed tuple of ints/bool or a reason string; the parent checks the shape and types before using it (`sandbox.py:539-555`). Not covered: if the API process itself dies, a running child is not killed (minor 4).
5. **One PDF at a time.** Pass. `PDF_LOCK.acquire(blocking=False)` and `release()` in `finally` (`sandbox.py:570-587`); `429 busy` with `Retry-After: ceil(SBX_PARSE_TIMEOUT_SECONDS)` (`main.py` `_log_and_reply_sandbox_refusal`); `busy` happens before the storing transaction, so nothing is reserved or counted (acceptance test checks the status budgets after `busy`).
6. **Budget race.** Pass. `store_sandbox_document` locks the tenant row `FOR UPDATE` and re-counts files, pages and characters from `document` before reserving (`sandbox.py:740-772`). The global budget is one `INSERT … ON CONFLICT DO UPDATE … WHERE count + EXCLUDED.count <= limit` plus the up-front guard for the first row of the day (`sandbox.py:775-792`), so two transactions cannot pass it together. Barrier-synchronised concurrency tests in `test_sandbox_extra_db.py` cover files, pages, text and the global cap.
7. **Owner of the trial.** Pass. `load_sandbox_budget` and `get_sandbox_status` require `kind = 'sandbox' AND owner_visitor_id = %s AND expires_at > now()`; `resolve_tenant` already hides expired tenants; unknown key, other visitor, showcase key (`pk_clinic_demo`, `pk_aviation_demo` have `kind` ≠ `sandbox`) and expired trial all raise the same `HTTPException(404)`. Token is a dependency, so `401` comes first. `test_only_the_creator_uploads_and_reads_status` passes.
8. **Isolation.** Pass. All three routes open `psycopg.connect(settings.database_url)` (role `app`) and call `set_tenant` before reading or writing; every query also names the tenant id. `database_url_maintenance` is used only by the worker started in `lifespan`. `test_sandbox_routes_never_use_the_maintenance_role` passes, and the superuser-bypass test in `test_sandbox_extra_db.py` shows RLS covers the reads.
9. **Trial key.** Pass, with minor 1. `secrets.token_urlsafe(PUBLIC_KEY_RANDOM_BYTES)` with the constant `16` citing D-037 (`sandbox.py:27-29`, `606`): 128 bits from the CSPRNG, independent of the tenant id. The application's own log lines carry `tenant_id` and the reason, never the key. The uvicorn access log, however, prints the request path, which holds the key (minor 1).
10. **No AI call, pending last, cleanup.** Pass. The upload route imports and calls no provider; the row is inserted `pending` only after every check and the write. An `OSError`/`ValueError` while writing removes a partly written file and rolls back the reservation (`sandbox.py:813-824`); a failed insert or commit removes the written file and rolls back (`sandbox.py:851-860`). `503 storage_unavailable` stores nothing (`test_an_unwritable_data_folder_stores_nothing`).
11. **Notice accepted on the server.** Pass (see `R-SBX-01`).
12. **Error answers and logs.** Pass. Refusals answer only `{"reason": "<code>"}`; `404` is FastAPI's default body; the `ERROR` line for `storage_unavailable` carries the exception type name, never the message, path or file name; `_BadMultipart` messages are never logged; pypdf's logger is silenced in the child. `redact_text` is not needed because no exception message is logged. An unexpected exception (for example the database going down mid-upload) still ends in Starlette's plain `500` with a uvicorn traceback, as on every other route; tracebacks hold code lines, not file data.
13. **Limits from configuration.** Pass. No number in `sandbox.py` or the routes besides `BYTES_PER_MIB`, the `%PDF-` magic and the key-length constant; defaults equal architecture section 9.
14. **Swappable reader.** Pass. `PDF_READER` is a module attribute set once to `read_pdf` (`sandbox.py:448`); the parent reads it at each upload and passes it to the child by reference. No environment variable, setting or request field touches it, and only tests replace it with `monkeypatch`.
15. **`SBX_NEW_PER_IP_PER_DAY`, `SBX_MAX_ACTIVE`.** Recorded only indirectly: the task file's Out of scope names T-040 and T-041, and the PLAN rows of T-040 (`R-ABU-02`, "new trials per day") and T-041 (`R-ABU-04`, "active trials") cover them through the requirement IDs, but the PLAN does not name the keys (minor 2). Until then, creating trials is limited only by the need for a valid visitor token (Turnstile at `POST /v1/visitors`): one token can create any number of trials. Paid spend stays bounded by `GLOBAL_UPLOAD_CHARS_PER_DAY` (checked at every upload) and the paid daily cap of the worker; table rows and `data/` folders are not bounded. Nothing is deployed yet (no deploy secrets), so this is acceptable until T-040/T-041, which must land before M5.

**Other checks.**
- `python-multipart` 0.0.34 installed: `License-Expression: Apache-2.0`, `LICENSE.txt` is the Apache License 2.0. `git diff main...HEAD -- apps/api/uv.lock` adds only the `python-multipart` package.
- Acceptance tests unchanged: `git diff 00b396c HEAD -- apps/api/tests/test_sandbox_db.py apps/api/tests/sandbox_readers.py` is empty; `git log` shows only `00b396c` for both files.
- `docs/PLAN.md`: the diff changes only the T-033 row and adds one note (from the spec check).
- Environment files and network: the diff, tests included, reads no `.env`; the only file reads in tests are `.env.example`, `docker-compose.yml`, `app/sandbox.py` and PDFs written in `tmp_path`; the only environment variables read are the PID/marker paths of the test readers. No socket or HTTP client is opened.
- Frozen files (`answer.py`, `search.py`, `pipeline.py`, `verify.py`, `eval.py`, migrations, `RETRIEVAL_*`, `eval/`): untouched.
- Writing to `/data` as uid 10001: not verified by anyone, as the spec allows. It is recorded for M5 in the `docker-compose.yml` comment next to `./data:/data` (names T-050) and in the PLAN M3 note of 2026-12-11 ("For T-033 and M5").

**Commands run by the reviewer.** From `apps/api`, Postgres from `docker compose up -d db`:
```
uv sync --locked
Resolved 38 packages in 0.78ms
Checked 35 packages in 4ms
uv run ruff check .
All checks passed!
uv run ruff format --check .
97 files already formatted
uv run --env-file ../../.env.test pytest tests/test_sandbox_db.py tests/test_sandbox_extra_db.py tests/test_sandbox_extra_unit.py -q -p no:cacheprovider
147 passed, 1 warning in 26.84s
```
The full suite was not rerun (`CLAUDE.md`); the Handoff shows `1337 passed, 3 skipped`, and CI is the independent check. No live test, no paid call (US$ 0).

**Findings.** No blocker, no major.
1. `minor` — The trial key appears in the uvicorn access log, because it is part of the path (`/v1/sandboxes/{key}`, `/v1/sandboxes/{key}/documents`, `/v1/assistants/{key}/messages`). `RedactFileTokens` redacts only the `t` query parameter. The key opens questions to the trial, not its uploads or status, and logs are operator-only, so the risk is low. For T-040 or T-050: redact `sbx_…` path segments in the access log as `t` is.
2. `minor` — `docs/PLAN.md` does not name `SBX_NEW_PER_IP_PER_DAY` and `SBX_MAX_ACTIVE` under T-040 and T-041; only the requirement IDs cover them. Add a note so they are not missed (done by the orchestrator when it marks T-033 done).
3. `minor` — For T-040/T-050: the `busy` check comes after the body is streamed (spec order), so many concurrent uploads each hold up to `SBX_MAX_FILE_MB` (about twice that while the body is copied) before any of them is refused; and a file name can be almost `SBX_MAX_FILE_MB` long and is stored whole as the title. Bound concurrent uploads and the title length when the abuse limits are built.
4. `minor` — For T-050: if the API process dies while a child reads a PDF, the child is not killed and runs until pypdf ends. The parent also does not check the child's reason against the list of known codes (only the shape), which matters only for test readers today.

**Verdict.** `approved`.
