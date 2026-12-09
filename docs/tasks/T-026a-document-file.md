# T-026a — Document file route and its isolation tests

- **Status:** ready-for-review
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-026a-document-file`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A source link in an answer opens the cited PDF at its page in a new browser tab. The link is signed for one tenant and one document, and it expires. No link reaches a file of another tenant or of an expired sandbox.

**Requirements covered.**
- `R-TEN-04`, as changed by D-026 (owner, 2026-12-09).
- `R-TEN-03`, the API and file-URL parts. The SQL part is in T-011.
- `R-ANS-07`, the link part. The browser test is in T-030.

**Read first.**
- `docs/decisions.md` D-026. It defines the token, the checks, the headers, the logs and `DATA_DIR`.
- `docs/decisions.md` D-024 (the `url` of sources and related) and D-025.
- `docs/spec/architecture.md` sections 3, 5, 6 and 9.
- `apps/api/app/main.py`: `create_message` and `tenant_connection`.
- `apps/api/app/visitors.py`: the HMAC and comparison style to follow.
- `apps/api/app/ingest.py`: `add_document` (the `file_path` layout) and `Ingestor._resolve_document_path`.
- `apps/api/app/logs.py`.
- `apps/api/app/migrations/0002_row_level_security.sql`: the `tenant` policy and `resolve_tenant`.

**What to build.**

1. **`Settings`.** Add `data_dir: Path = Path("/data")`. `.env.example` already lists `DATA_DIR`; check it, and add it with a comment if it is missing.
2. **New module `apps/api/app/files.py`.**
   - `sign_file_token(tenant_id: UUID, document_id: UUID, secret: str, expires_at: int) -> str` builds the token of D-026 point 1.
   - `read_file_token(token: str, document_id: UUID, secret: str, now: int) -> UUID | None` returns the tenant id when the token is well formed, the signature matches (constant-time comparison) and `now < expires_at`. Otherwise it returns `None` and never raises.
   - `signed_url(url: str, tenant_id: UUID, secret: str, expires_at: int) -> str` turns `/v1/documents/{id}/file#page=N` into `/v1/documents/{id}/file?t=<token>#page=N`.
   - A shared helper that checks a `file_path` lies inside `<data_dir>/<tenant id>`. The route uses it. `Ingestor._resolve_document_path` may move to it, but its behavior must not change.
3. **Route `GET /v1/documents/{document_id}/file`, with an optional query `t`.**
   - Follow D-026 point 2.
   - These all give the same `404`, with no detail: a missing, malformed, altered or expired token; a token for another document; a tenant that is missing or past `expires_at`; a document that is missing (row-level security hides other tenants) or not `ready`; a `file_path` outside the tenant directory; a missing file.
   - The tenant check reads `tenant` with the `app` role after `set_tenant`, which the `tenant_isolation` policy allows. It needs no migration and no maintenance role (`R-TEN-05`).
   - Respond with `FileResponse`, which answers `Range` with `206`, and the headers of D-026 point 3.
4. **Messages route (D-026 point 4).**
   - The response signs every `url` in `sources` and `related` with `signed_url`. The expiry is now plus `VISITOR_TOKEN_TTL_HOURS`.
   - The stored `message.sources` keeps the unsigned `url`.
   - Do not touch `verify.py`.
5. **Logs (D-026 point 5).** Install a filter on the `uvicorn.access` logger when `main` loads. For a request line that carries a `t` query parameter, it replaces the value with `[redacted]`. Every other part of the line stays as it was. The file route logs no token.
6. **`docker-compose.yml`.**
   - Add a named volume `files-data`.
   - The `api` service mounts it at `/data` read-only and gets `DATA_DIR: /data`.
   - Do not touch `docker-compose.prod.yml` (M5, owner gate).

No other new key. Nothing is hard-coded: the expiry comes from `VISITOR_TOKEN_TTL_HOURS`, the folder from `DATA_DIR`.

**Acceptance tests.** The writer commits them on the branch before implementation. The route tests use the test Postgres (`db` fixture) and real files in a temporary `DATA_DIR`.

`apps/api/tests/test_document_file.py`:

- `R-ANS-07`, D-026 points 3 and 4:
  - `test_a_source_link_from_an_answer_opens_the_pdf_without_any_header`
  - `test_related_links_of_a_refusal_are_signed_too`
  - `test_the_stored_message_keeps_unsigned_urls`
  - `test_a_range_request_gets_only_the_asked_bytes`
- `R-TEN-04`:
  - `test_a_link_signed_for_one_tenant_does_not_open_a_document_of_another`
  - `test_an_expired_link_is_not_found`
  - `test_an_altered_link_is_not_found` (parametrized)
  - `test_a_link_for_one_document_does_not_open_another_of_the_same_tenant`
  - `test_a_valid_link_of_an_expired_sandbox_is_not_found`
- `R-TEN-03`, file URL:
  - `test_a_sandbox_link_opens_neither_another_sandbox_nor_a_showcase_file`
- `R-TEN-03`, API:
  - `test_a_question_through_one_sandbox_never_sees_another_sandbox`
- D-026 point 2:
  - `test_a_document_that_is_not_ready_is_not_served`
  - `test_a_missing_file_is_not_found`
  - `test_a_file_path_outside_the_tenant_directory_is_not_served`
- D-026 point 5:
  - `test_the_access_log_line_hides_the_token`
  - `test_the_file_route_logs_no_token`
- D-026 point 6:
  - `test_the_data_dir_setting_defaults_to_slash_data`
  - `test_the_api_container_mounts_the_files_read_only`

`apps/api/tests/test_messages.py`: the writer changes `test_an_english_question_gets_a_verified_answer_with_sources_and_usage` (the source `url` is signed) and one line of `test_the_exchange_is_stored_with_its_usage`. The stored sources are compared with the response sources after the signature is removed, because D-026 point 4 stores unsigned urls.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env pytest`: every test passes.
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- From the repository root: `docker compose config --quiet`.

**Out of scope.**
- The widget opening the link (T-030).
- Uploads and the trial routes (T-033).
- The production compose file and the reverse proxy logs (M5; see the note in `docs/PLAN.md`).
- Any change to `verify.py`, `answer.py`, `search.py`, `providers.py` or `Ingestor` behavior.
- A link revocation list: links expire on their own.

## Spec check (implementer, before any code)

No questions (the implementer wrote the spec and D-026).

## Handoff (implementer)

**What changed.**
- `apps/api/app/files.py` (new):
  - `sign_file_token`, `read_file_token` and `signed_url` implement D-026 point 1. The signature is HMAC-SHA256 over `file|tenant|document|expiry`. Reading a token never raises, and the signature comparison takes constant time.
  - `tenant_file` is the folder check, moved out of `Ingestor._resolve_document_path`, which now calls it unchanged.
  - `RedactFileTokens` replaces the value of `t` in `uvicorn.access` lines.
- `apps/api/app/main.py`:
  - The filter is installed on `uvicorn.access` at load.
  - `create_message` signs the `url` of `sources` and `related` in the response only. The expiry is now plus `VISITOR_TOKEN_TTL_HOURS`. The stored message is unchanged.
  - New route `document_file`: token check, then one query under row-level security (`document JOIN tenant`, `ready`, tenant not past `expires_at`) with the `app` role, then the folder check and the file check. It returns `FileResponse` (inline PDF, Range and `206`) with the D-026 headers. Every refusal is the same `404`. Log lines carry the document id, never the token.
- `apps/api/app/config.py`: `data_dir: Path = Path("/data")`. A blank value is refused, because `Path("")` would be the working directory.
- `.env.example`: `DATA_DIR=/data` with a comment.
- `docker-compose.yml`:
  - New volume `files-data`.
  - The `api` service gets `files-data:/data:ro` and `DATA_DIR: /data`.
  - `docker-compose.prod.yml` is untouched.
- `apps/api/tests/test_files_unit.py` (implementer tests): token round trip and expiry, eight malformed tokens (non-ASCII digits included), a visitor token refused as a file token, `signed_url` with and without a fragment, and the log filter on other lines.

**Writer changes during implementation (commit `bb3707a`).**
- `test_the_file_route_logs_no_token` now ignores the test client's own `httpx` request log. That log line is client side; the server never logs the token.
- `test_an_english_question_gets_a_verified_answer_with_sources_and_usage` (T-026) now expects the signed `url`. The spec section was updated to say so.

**Verification output.**
- `apps/api`: `uv run ruff check .` gives `All checks passed!`, and `uv run ruff format --check .` gives `53 files already formatted`.
- `apps/api`: `uv run --env-file ../../.env pytest -q -p no:cacheprovider`:
  ```
  779 passed, 2 skipped, 1 warning in 37.34s
  ```
- Repository root: `docker compose config --quiet` gives `compose-ok` (exit 0).

**Deviations from the spec.** None.

**Notes.**
- `FileResponse` sends `Content-Disposition: inline; filename="<document id>.pdf"`. The document title is not used, so no user text enters a header.
- Nothing writes to `files-data` yet. The seed (T-027) must write there, either through a service that mounts the volume read-write or by running `ingest` inside such a container. That choice belongs to T-027.
- A request with an invalid document id in the path gets FastAPI's `422`, not `404`. It reveals nothing about any tenant.

## Review (reviewer)
