# T-026a — Document file route and its isolation tests

- **Status:** approved
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-026a-document-file`
- **Rework rounds:** 1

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

**Rework round 1 (AGY review, three majors and two minors).**
- Major 1: `read_file_token` now parses the expiry inside the `try`, so an expiry longer than `sys.get_int_max_str_digits()` gives `None` (and `404`), never `500`. Test: `test_an_expiry_too_long_for_int_is_refused_without_raising`.
- Major 2: `RedactFileTokens` decodes each query parameter name with `unquote_plus`, as Starlette does. It redacts `t` and `%74` alike and leaves `%2574` alone, because that decodes to `%74`, a different parameter. Test: `test_the_log_filter_redacts_a_percent_encoded_t` (parametrized).
- Major 3: `test_a_blank_data_dir_is_refused` covers `""`, `"   "`, `"."`, `Path("")` and `DATA_DIR=""`.
- Minor 1: the validator also refuses `Path("")` and `"."`.
- Minor 2: `document_file` now sets `tenant_scope` before the database query.
- With the old `files.py`, the two new token and filter tests fail (`2 failed, 19 passed`). With the fix, they pass.
- Not changed: minors 3 and 4. The expiry is read from `Settings` at `main.py` and covered by the signed-link tests, and non-canonical forms cannot carry a valid signature.

**Verification output (rework round 1).**
- `apps/api`: `uv run ruff check .` gives `All checks passed!`, and `uv run ruff format --check .` gives `53 files already formatted`.
- `apps/api`: `uv run --env-file ../../.env pytest -q -p no:cacheprovider`:
  ```
  787 passed, 2 skipped, 1 warning in 38.99s
  ```

## Review (reviewer)

Round 1, on commit `0d351b0` (implementation `8d4f307`, writer fixes `bb3707a`, spec/D-026/R-TEN-04/acceptance tests `3488879`, T-026 housekeeping `b576c6f`, base `8ea2e59`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-04` (file layout, signed links, `D-026` points 1–2) | fail | Domain-separated HMAC-SHA256 tokens (`file\|{tenant_id}\|{document_id}\|{expires_at}`, `apps/api/app/files.py:10-26`), constant-time `hmac.compare_digest` and `now < expires_at` check (`:42-45`), `tenant_file` folder containment (`:56-65`, shared with `Ingestor._resolve_document_path` in `apps/api/app/ingest.py:206-207`), and `document_file` (`apps/api/app/main.py:419-456`) with `set_tenant` + RLS `document JOIN tenant` checking `status = 'ready'` and `(tenant.expires_at IS NULL OR tenant.expires_at > now())` + `path.is_file()` + uniform `404` body all check out (non-DB unit tests and route probes pass locally; DB acceptance tests `tests/test_document_file.py:252-319, 351-383` passed in the implementer's PG 18 run). Fails on **Finding 1 (`major`)**: `int(parts[2])` at `apps/api/app/files.py:41` is outside `try ... except ValueError`, so an expiry field with >4,300 ASCII digits raises `ValueError` and causes `GET /v1/documents/{id}/file` to return HTTP `500` instead of `404` (violating Spec items 2–3 and `D-026` point 2). |
| `R-TEN-03` (API and file-URL parts) | pass | `document_file` (`apps/api/app/main.py:425-440`) enforces the same `app`-role RLS and `tenant.expires_at > now()` check on sandboxes as on showcases, and `create_message` (`:249-409`) runs under `TenantConnection` (`resolve_tenant` + `set_tenant`). Acceptance tests `test_a_sandbox_link_opens_neither_another_sandbox_nor_a_showcase_file` and `test_a_question_through_one_sandbox_never_sees_another_sandbox` (`tests/test_document_file.py:324-346`) passed in the implementer's PG 18 run and are corroborated by SQL/route inspection and local probes. |
| `R-ANS-07` (link part, `D-026` points 3–4) | pass | `create_message` (`apps/api/app/main.py:360-361, 372, 386-402`) stores unsigned `verified.sources` in `message`, commits, and signs every `url` in response `sources` and `related` via `signed_url` (`apps/api/app/files.py:48-53`) with expiry `int(time.time()) + settings.visitor_token_ttl_hours * 3600`; `apps/api/app/verify.py` is untouched. `document_file` (`apps/api/app/main.py:412-416, 450-456`) returns `FileResponse` with `media_type="application/pdf"`, `content_disposition_type="inline"`, `filename=f"{document_id}.pdf"` (no user text), `Range` / `206`, and `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: private, no-store` on both `200` and `206` (verified locally via Route Probe 2; acceptance tests `tests/test_document_file.py:190-247` and `tests/test_messages.py:305-320, 359-362` passed in the implementer's PG 18 run). |
| `D-026` point 5 (no token in logs) | fail | `document_file` (`apps/api/app/main.py:445, 448`) logs only `document_id` (inside `tenant_scope`), never `t`, and `RedactFileTokens` (`apps/api/app/files.py:68-77`, installed at `apps/api/app/main.py:38-39`) survives `uvicorn`'s `dictConfig` and redacts `?t=` / `&t=` cleanly for `AccessFormatter` (verified in Probes 4–5). Fails on **Finding 2 (`major`)**: FastAPI/Starlette decodes percent-encoded `%74` as query parameter `t` and serves `200 OK` with the PDF for `GET /v1/documents/{id}/file?%74=<valid_token>`, while `uvicorn` logs raw `scope["query_string"]` (`?%74=<valid_token>`) and `_TOKEN_IN_QUERY` (`apps/api/app/files.py:13`) leaves the live token unredacted in `uvicorn.access` (Probes 3, 6 and Route Probe 1). |
| `D-026` point 6 & `R-OPS-04` (`DATA_DIR`, `.env.example`, compose) | fail | `Settings.data_dir` defaults to `Path("/data")` (`apps/api/app/config.py:25`), `.env.example:49-51` lists `DATA_DIR=/data` with a comment, `docker-compose.yml:37, 69-71, 84` adds volume `files-data` and mounts `files-data:/data:ro` with `DATA_DIR: /data` on `api`, and `docker-compose.prod.yml` is untouched (`test_every_setting_is_listed`, `test_the_data_dir_setting_defaults_to_slash_data`, and `test_the_api_container_mounts_the_files_read_only` pass locally). Fails on **Finding 3 (`major`)**: the new `Settings.data_dir_not_blank` validator branch (`apps/api/app/config.py:36-42`) has no test. |
| `R-TEN-05` (no maintenance credentials on request path) | pass | `document_file` (`apps/api/app/main.py:425-438`) connects only with `settings.database_url` (`app` role) and reads `tenant` under `tenant_isolation` RLS without any migration or maintenance role; `docker-compose.yml:30-72` gives `api` only the `app`-role `DATABASE_URL`; static checks in `tests/test_isolation.py` pass locally. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git log --stat main..HEAD`, and `git diff bb3707a..HEAD -- apps/api/tests/test_document_file.py apps/api/tests/test_messages.py docs/spec/ docs/decisions.md apps/api/app/verify.py apps/api/app/answer.py apps/api/app/search.py apps/api/app/providers.py docker-compose.prod.yml apps/api/pyproject.toml apps/api/uv.lock` (empty): implementation commit `8d4f307` touched only `.env.example`, `apps/api/app/config.py`, `apps/api/app/files.py`, `apps/api/app/ingest.py`, `apps/api/app/main.py`, `apps/api/tests/test_files_unit.py`, and `docker-compose.yml`. Writer fix commit `bb3707a` legitimately excluded client-side `httpx` logs in `test_the_file_route_logs_no_token` and updated `test_an_english_question_gets_a_verified_answer_with_sources_and_usage` for signed source URLs (recorded in Spec and Handoff). No secrets, no new dependencies, no changes to `verify.py`/`answer.py`/`search.py`/`providers.py`/`docker-compose.prod.yml`, no hard-coded TTL or folder limits, no HTML rendering, and `Ingestor._resolve_document_path` delegates unchanged to `tenant_file` (all 33 tests in `tests/test_ingest_unit.py` pass).

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
53 files already formatted

repo root> uv --directory apps/api run pytest tests/test_files_unit.py tests/test_env_example.py -v
14 passed in 0.26s

repo root> uv --directory apps/api run pytest tests/test_document_file.py -k "data_dir or read_only" -v
2 passed, 23 deselected, 1 warning in 0.60s

repo root> uv --directory apps/api run pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.42s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv --directory apps/api run pytest tests/test_ingest_unit.py -v
33 passed in 1.42s

repo root> uv --directory apps/api run pytest -q -p no:cacheprovider
2 failed, 582 passed, 2 skipped, 1 warning, 195 errors in 7.01s
(2 failed are tests/test_transport_user_agent.py hitting the sandbox proxy; 2 skipped are tests/test_answer_live.py; all 195 errors are db fixture setup failures for missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 582 + 2 + 195 = 779, plus 2 skipped = 781 total, matching the implementer's run)

# Reviewer security & edge-case probes against app.files, app.config, app.main, and uvicorn 0.55.0:
Probe 1: read_file_token(4301 digits) -> RAISED ValueError (Exceeds the limit (4300 digits) for integer string conversion)
Probe 2: GET /v1/documents/{id}/file?t=f1.<uuid>.<4301 digits>.00 -> 500 Internal Server Error
Probe 3: RedactFileTokens on ?%74=<valid_token> and &%74=<valid_token> -> token_leaked=True
Probe 4–5: AccessFormatter + RedactFileTokens on ?t=<token> -> token_leaked=False; filter persists across dictConfig(LOGGING_CONFIG)
Probe 6 & Route Probe 1: GET /v1/documents/{id}/file?%74=<valid_token> against main.app -> 200 OK, full PDF returned
Route Probe 2: GET with Range: bytes=0-19 -> 206 Partial Content with all five D-026 point 3 headers preserved
Route Probe 3: GET with Authorization: Bearer <visitor_token> and no ?t= -> 404 without touching DB
Route Probe 4–5: Identical {"detail":"Not Found"} body across all refusal paths; warning JSON logs carry tenant_id and document_id, never token
Probe 7: tenant_file rejects sibling-prefix dir, .., absolute/drive/UNC paths, empty, dot, NUL byte; tenant dir itself returns is_file=False -> 404
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres, access Docker config (`C:\Users\Kyro PC\.docker\config.json` denied in sandbox, so `docker compose config --quiet` could not run), or read `.env`. The 23 DB-backed acceptance tests in `tests/test_document_file.py` and the updated DB tests in `tests/test_messages.py` (195 DB tests total; `779 passed, 2 skipped` in the handoff) and `docker compose config --quiet` were judged from the implementer's run, corroborated locally by exact test counts (`582 + 2 + 195 = 779`), static compose inspection (`test_the_api_container_mounts_the_files_read_only`), and stubbed route probes; GitHub Actions CI job `API` provides the independent live-Postgres gate before merge.

**Findings.**
- `major` — `read_file_token` raises an unhandled `ValueError` (HTTP `500`) when the expiry segment has more than 4,300 ASCII digits (`apps/api/app/files.py:41`). `int(parts[2])` sits outside the `try ... except ValueError:` block, so in Python 3.12 (`sys.get_int_max_str_digits() == 4300`) a malformed token like `f1.<valid-uuid>.<4301 digits>.00` raises `ValueError: Exceeds the limit (4300 digits) for integer string conversion` instead of returning `None` (Probes 1–2: `GET /v1/documents/{id}/file?t=...` returns HTTP `500` on an unauthenticated endpoint). This violates Spec item 2 ("Otherwise it returns `None` and never raises") and Spec item 3 / `D-026` point 2 ("a missing, malformed, altered or expired token" -> "same `404`"). Rework: parse `int(parts[2])` inside `try ... except ValueError:` (or reject overlong expiry strings before `int()`), and add a test in `apps/api/tests/test_files_unit.py`.
- `major` — `RedactFileTokens` fails to redact percent-encoded `?%74=` / `&%74=`, leaking valid signed tokens to `uvicorn.access` (`apps/api/app/files.py:13, 68-77`). Both `uvicorn` HTTP protocols (`h11_impl` and `httptools_impl` via `uvicorn.protocols.utils.get_path_with_query_string`) log the raw `scope["query_string"]` without percent-decoding, while FastAPI/Starlette (`QueryParams`) decodes `%74` to `t`. Requesting `GET /v1/documents/{id}/file?%74=<valid_token>` therefore authenticates and returns `200 OK` with the PDF (Route Probe 1), while `_TOKEN_IN_QUERY = re.compile(r"([?&]t=)[^&#\s]*")` leaves the live token in clear in the access log (Probe 3), violating `D-026` point 5 ("The token never reaches a log"). Rework: match percent-encoded `t` as well (`r"([?&](?:t|%74)=)[^&#\s]*"`), and add a unit test in `apps/api/tests/test_files_unit.py`.
- `major` — Missing unit test for the new `Settings.data_dir_not_blank` validator (`apps/api/app/config.py:36-42`). `test_the_data_dir_setting_defaults_to_slash_data` (`tests/test_document_file.py:437-445`) only tests `data_dir=None` (rejected by pydantic's `Path` type, not by `data_dir_not_blank`), and `tests/test_files_unit.py` has no test for blank `data_dir` (`""`, `"   "`, or `DATA_DIR=""`). Deleting `data_dir_not_blank` currently leaves every test green (`AGENTS.md` section 4 & section 5: missing test for new logic). Rework: add unit tests in `apps/api/tests/test_files_unit.py` verifying blank `data_dir` / `DATA_DIR=""` is rejected with `ValidationError`.
- `minor` — `Settings.data_dir_not_blank` (`apps/api/app/config.py:36-42`) only checks `isinstance(value, str)`, so `Settings(..., data_dir=Path(""))` passed from Python still resolves to `Path(".")` (harmless for environment variables, which are always strings).
- `minor` — `document_file` (`apps/api/app/main.py:425-449`) enters `with tenant_scope(tenant_id):` only after the database query; wrapping lines 425–449 would also attach `tenant_id` to any unexpected DB error logs (`R-OPS-02`).
- `minor` — No test verifies that the expiry timestamp in signed links returned by `POST /v1/assistants/{key}/messages` changes with `VISITOR_TOKEN_TTL_HOURS` (`apps/api/app/main.py:386` reads `settings.visitor_token_ttl_hours * 3600` directly, so the code is correct).
- `minor` — `read_file_token` (`apps/api/app/files.py:38-41`) accepts non-canonical UUID forms (`{uuid}`, uppercase, 32-hex) and leading zeros on the expiry if paired with a valid signature for that tenant, document, and expiry (no security bypass because `_sign` hashes canonical `str(tenant_id)` and integer `expires_at`).

**Verdict.** changes-requested

---

Round 2, on commit `88bcc0d` (rework round 1 over Round 1 `0d351b0` / `9d2c37f`, base `8ea2e59`).

**Round 1 findings check.** Verified `git diff 0d351b0..HEAD --stat` and `git diff bb3707a..HEAD -- apps/api/tests/test_document_file.py apps/api/tests/test_messages.py docs/spec/ docs/decisions.md apps/api/app/verify.py apps/api/app/answer.py apps/api/app/search.py apps/api/app/providers.py docker-compose.prod.yml apps/api/pyproject.toml apps/api/uv.lock` (empty): no acceptance test or protected file was altered.
- `major` (overlong expiry raising `ValueError` / HTTP 500 in `read_file_token`) — **resolved**: `apps/api/app/files.py:38-42` moves `expires_at = int(parts[2])` inside `try ... except ValueError: return None`. `test_an_expiry_too_long_for_int_is_refused_without_raising` (`apps/api/tests/test_files_unit.py:88-92`) passes locally, and direct probes confirmed `read_file_token` returns `None` for 4,301- and 5,000-digit expiries and `GET /v1/documents/{id}/file?t=f1.<uuid>.<5000 digits>.00` returns HTTP `404` (`{"detail": "Not Found"}`).
- `major` (percent-encoded `t` leaking to `uvicorn.access` in `RedactFileTokens`) — **resolved**: `apps/api/app/files.py:14, 69-86` parses query parameters via `_QUERY_PARAMETER = re.compile(r"([?&])([^=&#\s]*)=([^&#\s]*)")` and decodes parameter names with `urllib.parse.unquote_plus` (matching Starlette's `QueryParams` / `parse_qsl`), redacting any parameter whose decoded name is `"t"`. `test_the_log_filter_redacts_a_percent_encoded_t` (`apps/api/tests/test_files_unit.py:95-106`, parametrized over `t`, `%74`, `%2574`) passes locally, and a 23-case reviewer probe comparing Starlette `QueryParams` against `RedactFileTokens` + `uvicorn.logging.AccessFormatter` found zero leaks on any query string that Starlette accepts as `t` (including `?%74=`, `&%74=`, `?a&%74=`, `&&t=`, duplicate `t`, `#frag&%74=`, and percent-encoded token values `f1%2E...`).
- `major` (missing test for `Settings.data_dir_not_blank`) — **resolved**: `test_a_blank_data_dir_is_refused` (`apps/api/tests/test_files_unit.py:109-115`) covers `""`, `"   "`, `"."`, `Path("")` and env `DATA_DIR=""`, all raising `ValidationError` (passed locally).
- `minor` (`Settings.data_dir_not_blank` accepting `Path("")`) — **resolved**: `apps/api/app/config.py:36-42` validates `isinstance(value, str | Path) and str(value).strip() in ("", ".")`, refusing `""`, `"   "`, `"."`, `" . "`, `Path("")`, `Path(".")`, and `Path("   ")` (verified locally).
- `minor` (`tenant_scope` entering after DB query in `document_file`) — **resolved**: `apps/api/app/main.py:425-449` now enters `with tenant_scope(tenant_id):` before `psycopg.connect(...)`; verified via probe that `_tenant_id` is set to `str(tenant_id)` during DB connect/failure (`R-OPS-02`).
- `minor` (Round 1 minors 3 and 4: `VISITOR_TOKEN_TTL_HOURS` variation test on messages route, and non-canonical UUID/leading-zero expiry inputs paired with a valid signature) — intentionally left unchanged (non-blocking).

| Requirement | Result | Evidence |
|---|---|---|
| `R-TEN-04` (file layout, signed links, `D-026` points 1–2) | pass | Domain-separated HMAC-SHA256 tokens (`file\|{tenant_id}\|{document_id}\|{expires_at}`, `apps/api/app/files.py:11-27`), ASCII guard, `try ... except ValueError` around `uuid.UUID` and `int(parts[2])`, constant-time `hmac.compare_digest`, and `now < expires_at` check (`:30-46`); shared `tenant_file` containment (`:57-66`, used by `Ingestor._resolve_document_path` in `apps/api/app/ingest.py:206-207`); `document_file` (`apps/api/app/main.py:419-456`) checks token, enters `tenant_scope`, runs `set_tenant` + RLS `document JOIN tenant` requiring `status = 'ready'` and `(tenant.expires_at IS NULL OR tenant.expires_at > now())`, validates `tenant_file` and `path.is_file()`, and returns uniform `404` on every refusal. All 21 unit tests in `tests/test_files_unit.py` and reviewer probes (overlong expiry -> `404`, edge tokens, non-ASCII secret) pass locally; all DB acceptance tests (`tests/test_document_file.py:252-319, 351-383`) passed in the implementer's PG 18 run (`787 passed, 2 skipped`). |
| `R-TEN-03` (API and file-URL parts) | pass | `document_file` (`apps/api/app/main.py:425-441`) enforces the same `app`-role RLS and `tenant.expires_at > now()` check for sandboxes and showcases; `create_message` (`:249-409`) runs under `TenantConnection` (`resolve_tenant` + `set_tenant`). Acceptance tests `test_a_sandbox_link_opens_neither_another_sandbox_nor_a_showcase_file` and `test_a_question_through_one_sandbox_never_sees_another_sandbox` (`tests/test_document_file.py:324-346`) passed in the implementer's PG 18 run and are corroborated by code/SQL inspection. |
| `R-ANS-07` (link part, `D-026` points 3–4) | pass | `create_message` (`apps/api/app/main.py:360-361, 372, 386-402`) stores unsigned `verified.sources`, commits, and signs every `url` in response `sources` and `related` via `signed_url` (`apps/api/app/files.py:49-54`) using `settings.visitor_token_ttl_hours * 3600`; `apps/api/app/verify.py` is untouched. `document_file` (`apps/api/app/main.py:412-416, 450-456`) returns `FileResponse` with `media_type="application/pdf"`, `content_disposition_type="inline"`, `filename=f"{document_id}.pdf"`, `Range` / `206`, and `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`, `Cache-Control: private, no-store` on `200` and `206` (verified locally via Probe 5; acceptance tests `tests/test_document_file.py:190-247` and `tests/test_messages.py:305-310, 359-362` passed in the implementer's PG 18 run). |
| `D-026` point 5 (no token in logs) | pass | `document_file` (`apps/api/app/main.py:445, 448`) logs only `document_id` (inside `tenant_scope`), never `t`; `RedactFileTokens` (`apps/api/app/files.py:14, 69-86`, installed on `uvicorn.access` at `apps/api/app/main.py:38-39`) decodes query parameter names with `unquote_plus` and redacts both raw `t` and percent-encoded `%74` while preserving all other log content. Verified locally by `tests/test_files_unit.py:69-82, 95-106`, the 23-case `QueryParams`/`AccessFormatter` probe, and uvicorn `h11_impl`/`httptools_impl` inspection; acceptance tests (`tests/test_document_file.py:388-425`) passed in the implementer's PG 18 run. |
| `D-026` point 6 & `R-OPS-04` (`DATA_DIR`, `.env.example`, compose) | pass | `Settings.data_dir` defaults to `Path("/data")` (`apps/api/app/config.py:25`) and rejects blank / `Path("")` / `"."` (`:36-42`), `.env.example:49-51` lists `DATA_DIR=/data` with comment, `docker-compose.yml:37, 69-71, 84` adds `files-data` and mounts `files-data:/data:ro` with `DATA_DIR: /data` on `api`, and `docker-compose.prod.yml` is untouched. `test_a_blank_data_dir_is_refused`, `test_every_setting_is_listed`, `test_the_data_dir_setting_defaults_to_slash_data`, and `test_the_api_container_mounts_the_files_read_only` all pass locally. |
| `R-TEN-05` (no maintenance credentials on request path) | pass | `document_file` (`apps/api/app/main.py:426-439`) connects only with `settings.database_url` (`app` role) and queries `document JOIN tenant` under RLS with no migration or maintenance role; `docker-compose.yml:30-71` gives `api` only the `app`-role `DATABASE_URL`; static checks in `tests/test_isolation.py` pass locally. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git log --stat main..HEAD`, and `git diff 0d351b0..HEAD`: rework commit `88bcc0d` touched only `apps/api/app/config.py`, `apps/api/app/files.py`, `apps/api/app/main.py`, `apps/api/tests/test_files_unit.py`, `docs/PLAN.md`, and `docs/tasks/T-026a-document-file.md`. No acceptance test changed since writer commit `bb3707a`; no secrets, no new dependencies, no hard-coded limits, no HTML rendering, and no changes to `verify.py`, `answer.py`, `search.py`, `providers.py`, `docker-compose.prod.yml`, or `Ingestor` behavior (all 33 tests in `tests/test_ingest_unit.py` pass).

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
53 files already formatted

repo root> uv --directory apps/api run pytest tests/test_files_unit.py tests/test_env_example.py tests/test_ingest_unit.py -v -p no:cacheprovider
55 passed in 1.50s

repo root> uv --directory apps/api run pytest tests/test_document_file.py -k "data_dir or read_only" -v -p no:cacheprovider
2 passed, 23 deselected, 1 warning in 0.60s

repo root> uv --directory apps/api run pytest tests/test_isolation.py -k "settings or credential or migrate" -v -p no:cacheprovider
5 passed, 44 deselected, 1 error in 0.43s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv --directory apps/api run pytest -q -p no:cacheprovider
2 failed, 590 passed, 2 skipped, 1 warning, 195 errors in 7.15s
(2 failed are tests/test_transport_user_agent.py hitting the sandbox proxy; 2 skipped are tests/test_answer_live.py; all 195 errors are db fixture setup failures for missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 590 + 2 + 195 = 787, plus 2 skipped = 789 total, matching the implementer's rework run)

# Reviewer security & edge-case probes against app.files, app.config, app.main, Starlette QueryParams, and uvicorn:
Probe 1-2 (read_file_token): OK (4301- and 5000-digit expiries, NULs, long signatures, signs/underscores, Unicode digits, non-ASCII secret)
Probe 3 (QueryParams vs RedactFileTokens): OK (23 query-string cases vs Starlette QueryParams & AccessFormatter; zero leaks on any input Starlette parses as `t`, including `?%74=`, `&%74=`, `?a&%74=`, `&&t=`, duplicate `t`, `#frag&%74=`, and `f1%2E...`)
Probe 4 (uvicorn h11_impl/httptools_impl): access_logger.info passes raw path+query via get_path_with_query_string in record.args tuple
Probe 5 (HTTP route & tenant_scope): OK (overlong expiry -> 404 {"detail":"Not Found"}; `?%74=` -> 200; Range -> 206 with all D-026 point 3 headers; tenant_scope sets tenant_id before psycopg.connect)
Probe 6 (Settings.data_dir_not_blank): OK ("", "   ", ".", " . ", Path(""), Path("."), Path("   ") all rejected)
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres, access Docker config (`C:\Users\Kyro PC\.docker\config.json` denied in sandbox, so `docker compose config --quiet` failed before parsing), or read `.env`. The 195 DB-backed tests (including the 23 DB tests in `tests/test_document_file.py` and the updated DB tests in `tests/test_messages.py`; `787 passed, 2 skipped` in the handoff) and `docker compose config --quiet` (unchanged since Round 1) were judged from the implementer's run, corroborated locally by exact test counts (`590 + 2 + 195 = 787`), static compose inspection, and stubbed route probes; GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.** None (Round 1 minors 3 and 4 remain open as non-blocking notes).

**Verdict.** approved
