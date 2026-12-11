# T-033 — Free trial API: create, upload validation

- **Status:** in-progress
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

## Spec check (implementer, before any code)

## Handoff (implementer)

**What changed.**

**Verification output.**

**Deviations from the spec.**

**Notes.**

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-SBX-01` | | |
| `R-SBX-02` | | |
| `R-SBX-03` | | |
| `R-SBX-06` | | |

**Commands run by the reviewer.**

**Findings.**

**Verdict.**
