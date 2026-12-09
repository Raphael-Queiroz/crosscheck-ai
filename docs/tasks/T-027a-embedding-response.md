# T-027a — Embedding answers without `index`, charges after HTTP 200, failure reasons

- **Status:** approved
- **Milestone:** M2
- **Critical:** yes (touches the paid spending cap)
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-027a-embedding-response`
- **Rework rounds:** 0 (one spec correction after the live test; not counted as a rework round)

## Spec (writer)

**Goal.** The paid seed of 2026-12-09 failed on all 8 documents (`embedding_failed`, nothing indexed). Diagnosis through the provider layer:
- the provider answered HTTP 200 in about 1 s;
- `_embed_call` then failed with `KeyError: 'index'`, because the Gemini OpenAI-compatible endpoint sends no `index` field;
- the layer gave the reservation back, so the paid counter showed US$ 0 for calls the provider billed.

A free-key probe sent the same two texts in both orders and confirmed that the answer keeps the order sent (owner, 2026-12-09).

This task fixes three things:
- reading the answer;
- charging after an HTTP 200;
- showing the reason of a failure.

**Requirements covered.** `R-LLM-05` (embeddings work with the configured model), `R-LLM-03` and `R-ABU-05` (the paid cap counts what the provider billed), `R-ING-06` (the seed can index).

**Read first.** `apps/api/app/providers.py` (`_embed_call`, `_paid_embed`, `embed_query`, `embed_documents`, `_attempt`); `apps/api/app/ingest.py` (`Ingestor.run_once`); `apps/api/app/seed.py` (`main`); `apps/api/app/logs.py` (`configure_logging`); `apps/api/tests/provider_fakes.py`; D-017 and D-021 in `docs/decisions.md`.

**What to build.**

1. **Reading the vectors (`_embed_call`).** Changed after the live test (2026-12-09, review B1). The real Gemini answer has no `index` on its first item and `index` 1, 2, ... on the others: proto3 leaves out the default 0.
   - A missing `index` counts as `0`. `"index": null`, a `bool` or a non-integer value is still a `ProviderError`.
   - The indexes must form a permutation of `0..len(texts)-1`; vectors are placed by index. A duplicate (including two items without `index`) or an index out of range is a `ProviderError`.
   - The existing count and size checks stay.
2. **Charges after HTTP 200.** A reservation goes back to the counter only when the provider did not answer 200: a transport error, 429, 5xx or any other non-200 status. After a 200, the call stays charged:
   - at the cost from `usage` when `usage` can be read;
   - otherwise at the reservation.

   This applies to both paths:
   - `_paid_embed`, for documents, and questions on the paid key;
   - `_attempt` on a paid slot, for answers. A 200 whose content cannot be used still returns a failure, but keeps the charge.
3. **Failure reasons.** Every `ProviderError` raised for an embedding says:
   - `HTTP <status>`, or the transport error's type;
   - the reason: the provider's `error.message` when the body is JSON and has one, kept on one line, or what could not be read in a 200 answer (for example `no data`).

   The same text is logged at WARNING (logger `app.providers`). Neither the message nor the log contains:
   - the key;
   - a URL with credentials;
   - the request body.
4. **Ingestor.** On `ProviderError`, `run_once` logs a WARNING with the document id, the tenant id and the error text. The stored `failure_reason` stays `embedding_failed`.
5. **Seed.** `app.seed.main` calls `configure_logging()`, so that the reason from point 4 appears in the command's output.
6. **`AGENTS.md` section 8.** In the live-tests row, add that the same command also runs the embedding-order test on the free embedding key (US$ 0).

Every limit stays in configuration. No new dependency.

**Acceptance tests.** Committed by the writer before implementation.
- `apps/api/tests/test_embedding_charges.py`:
  - Point 1: `test_indexing_reads_an_answer_without_index_in_the_order_sent` and `test_question_embedding_reads_an_answer_without_index`.
  - Point 2: `test_paid_embedding_answered_200_but_unreadable_keeps_its_charge`, `test_paid_embedding_refused_by_the_provider_is_not_charged` (already passes; it guards the other side) and `test_paid_slot_answered_200_but_unusable_keeps_its_charge`.
  - Point 3: `test_embedding_failure_names_status_and_reason_without_the_key`.
- `apps/api/tests/test_seed.py::test_an_embedding_failure_shows_its_reason` (point 4).
- `apps/api/tests/test_answer_live.py::test_embedding_vectors_follow_the_order_sent_on_both_paths`. It is a live test on the free embedding key, passed in both key names so that `embed_documents` costs US$ 0. It sends two different texts in both orders and checks that each text gets the same vector, on the indexing path and on the question path. The reviewer runs it, because it needs the real free key (`AGENTS.md` section 8). If the order turns out not to be guaranteed, stop and tell the owner.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env.test pytest` (all tests);
- `uv run ruff check .` and `uv run ruff format --check .`.

**Out of scope.**
- Running the seed again with `--retry-failed`: that needs the owner's approval after the merge.
- Falling back from the free key to the paid key on an unreadable answer.
- Storing the reason in the database.

## Spec check (implementer, before any code)

**Contradictions and questions.**

1. **Existing unit test contradicts point 2 (`apps/api/tests/test_providers_unit.py:257-274`).** `test_every_failed_paid_embedding_releases_its_reservation` (a T-021 implementer test, not an acceptance test) asserts `paid_spent_micro_usd == 0` for `respond(200, b"{")` (`bad-json`) and `respond(200, {"data": [{"index": 0, "embedding": [0.1]}]})` (`wrong-size`), alongside `400` and `401`. Point 2 and `test_paid_embedding_answered_200_but_unreadable_keeps_its_charge` require both `200` cases to keep their charge. Confirm the implementer should narrow that test in `test_providers_unit.py` to the non-200 cases (`400`, `401`).
2. **Point 1 — `"index": null` and strict types in `_embed_call` (`apps/api/app/providers.py:565-572`).**
   - Does `{"index": None, "embedding": [...]}` count as "has `index`" (malformed -> `ProviderError`) or "no `index`"? Proposal: check `"index" in item`, so `"index": None` is a `ProviderError`.
   - Confirm `index` must be a plain `int` (rejecting `bool` — in Python `isinstance(True, int)` is `True`, so `False`/`True` would pass as `0`/`1` — as well as `float` and `str`), `data` must be a `list` of `dict`s, and each `embedding` must be a `list` of finite numbers (`int | float`, not `bool`, `math.isfinite`), rejecting strings (e.g. `"1234"`) and `NaN`/`Infinity` (which Python's `json.loads` accepts by default and which currently fail later in `ingest._vector_literal` as `internal_error` or in Postgres `search`).
3. **Point 2 — reading `usage` on an unusable HTTP 200, and `Generation.cost_usd` / `message.cost_usd`.**
   - In `_attempt` (`providers.py:474-478`), `usage = data.get("usage")` currently runs *after* `data["choices"][0]["message"]["content"]`, so `{"choices": [], "usage": {...}}` ignores `usage`; likewise `_embed_call` (`:565-573`) skips `usage` when `data` fails validation. Confirm both `_attempt` and `_paid_embed` should read `usage` whenever a 200 body parses as a JSON `dict` and adjust the paid counter to that cost even when `content` or `vectors` are unusable, falling back to `reserved` otherwise. (Note: `chat_ok(content=None)` in `test_embedding_charges.py:89` includes `usage: 100/50`.)
   - Confirm that on a failed paid 200 call, only `usage_counter` keeps the charge: `generate()` still returns `Generation(outcome="error", cost_usd=0.0)` and `create_message` (`main.py:284-285`) still records `message.cost_usd = 0.0` when `embed_query` raises `ProviderError`.
4. **Point 3 — error-reason shapes, `TransportError`, missing paid key, and free-key fallback.**
   - Google/Gemini errors can arrive wrapped in a JSON list `[{"error": {"message": "..."}}]` (`tests/provider_fakes.py:110-136`) as well as an object `{"error": {"message": "..."}}`. Confirm the extractor should handle both shapes (and when a 200 body has `error.message` instead of `data`, report that reason too), while never echoing raw non-JSON error bodies (e.g. HTML 502 pages — just `HTTP <status>`).
   - `urllib_transport` (`providers.py:149`) raises `TransportError(type(error).__name__)`, so `str(error)` holds the underlying transport error type (`TimeoutError`, `URLError`, etc.) while `type(error).__name__` is always `TransportError`. Confirm embedding failures on `TransportError` should format `str(error) or type(error).__name__` (kept on one line, scrubbed).
   - For `_paid_embed` when `EMBED_PAID_API_KEY` is missing (`providers.py:534`, before any HTTP call): confirm the message stays `"EMBED_PAID_API_KEY is not set"` and is also logged at WARNING on `app.providers`.
   - When `embed_query` falls back from the free key to the paid key on 429/5xx/`TransportError` (`providers.py:517-518`, no `ProviderError` raised if the paid key succeeds), should the fallback WARNING stay as is or include the free-key status/reason?
5. **Point 5 — `configure_logging()` in `app.seed.main` (`apps/api/app/seed.py:1095`, `apps/api/app/logs.py:53-60`).** `configure_logging()` adds a JSON `StreamHandler(sys.stdout)` at `INFO` level. Should `app.seed.main` call it at the start of `main()` (all modes, which would mix any `pypdf` warnings into stdout during `--estimate`) or only on a full run (after the `--estimate` branch returns)?

**Attack and edge cases not covered by the spec (`Critical: yes`).**

6. **Connection drop or timeout mid-body after HTTP 200 headers (`providers.py:135-149`).** Once `urlopen` returns `response`, `response.status` is already known to be `200`, but if `response.read()` then raises `http.client.IncompleteRead` or `TimeoutError` (`OSError`), `urllib_transport` converts it to `TransportError` and releases the paid reservation even though the provider already answered 200 and billed the call. Similarly, a request that times out right at `LLM_REQUEST_TIMEOUT_SECONDS` after server-side computation raises `TransportError` and releases the reservation (and `_paid_embed` has no cooldown on `TransportError`). Is releasing on every `TransportError` accepted for Stage 1 (with the prepaid no-reload account as backstop), or should a read failure after `response.status == 200` in `urllib_transport` return `HttpResponse(200, lowered, b"")` so the charge stays?
7. **Malicious or broken `usage` values on HTTP 200 (`providers.py:274-290`, `0001_initial.sql:102`).**
   - **Zero-token `usage` refunding a 200:** `_token_counts` accepts `0`. A 200 response with unusable content/vectors and `{"usage": {"prompt_tokens": 0, "completion_tokens": 0}}` (or `prompt_tokens: 0` on embeddings) would adjust the counter by `-reserved`, reducing the charge to `0` despite HTTP 200. Should valid `0`-token `usage` adjust to `0`, or should a 200 with zero reported tokens on non-empty input keep `reserved`?
   - **Integer/float overflow in `usage`:** `usage_counter.count` is Postgres `int` (32-bit signed, max `2,147,483,647`), and `_micro` runs `math.ceil(tokens * price - 1e-9)`. An absurd `prompt_tokens` / `completion_tokens` (e.g. `10**20` or `10**308`) raises `OverflowError` in `_micro` or `NumericValueOutOfRange` in `PgUsageStore.adjust_paid`, crashing `generate()` instead of returning `Generation`. Should any `usage` whose micro-USD cost is non-finite or exceeds `int32` be treated as unreadable (keeping `reserved`)?
8. **Repeated paid HTTP 200 unusable responses draining `PAID_DAILY_CAP_USD` without cooldown.** In `_attempt`, HTTP 200 with unusable content returns `(None, FAILURE)` without calling `_rest`. Because such 200s now stay charged, a paid slot repeatedly returning 200 with `content: null` while free slots are resting will be charged on every incoming request until `PAID_DAILY_CAP_USD` is hit. Likewise, `seed` (`while ingestor.run_once(): pass`) continues through remaining pending documents after one fails on a 200 unreadable batch, paying one batch reservation per document. Confirm relying on `PAID_DAILY_CAP_USD` (no cooldown on 200 unusable, no change to `seed`'s loop) is intended.
9. **Provider echoing secrets or visitor/document text inside `error.message`, and oversized `error.message`.** Even if our code never inserts keys, URL credentials, or request bodies, a provider or proxy can echo them inside JSON `error.message` (which would also violate D-025 point 6 if a visitor question or uploaded PDF chunk is logged), or return a multi-kilobyte `error.message` with control characters.
   - Proposal: always collapse whitespace to one line (`" ".join(msg.split())`) and scrub the active key (raw and URL-encoded), `embed_base_url` password, and any `scheme://userinfo@host` credentials from `error.message` (and from `TransportError` text).
   - Should we also scrub echoed request inputs (`texts`) from `error.message`, and should `error.message` be truncated (if so, please name the limit in the spec so there is no unconfigured magic number)?
10. **Structured `tenant_id` on `app.providers` logs during ingestion (`R-OPS-02`, `apps/api/app/ingest.py:180-204`).** `Ingestor.run_once` does not currently wrap `_process_document` in `with tenant_scope(tenant_id):`, so the `app.providers` WARNING emitted during `self.embed(...)` will lack `tenant_id` in JSON output unless `run_once` enters `tenant_scope(tenant_id)` (in addition to passing `extra={"tenant_id": str(tenant_id), "document_id": str(document_id)}` and including both IDs and the error text in the `app.ingest` WARNING message). Confirm wrapping `run_once` in `tenant_scope(tenant_id)` is desired.

**Writer's answers (2026-12-09).**
1. Yes: narrow `test_every_failed_paid_embedding_releases_its_reservation` to the non-200 cases (`400`, `401`). The two 200 cases are now covered the other way by the acceptance tests.
2. `"index" in item` decides, so `"index": null` is a `ProviderError`. Strict types as proposed:
   - `data` is a list of dicts;
   - `index` is a plain `int`, not a `bool`;
   - each `embedding` is a list of finite `int` or `float` values, not `bool`, checked with `math.isfinite`.
3. Yes: whenever a 200 body parses as a JSON object, read `usage` and charge its cost, otherwise the reservation. Only `usage_counter` keeps the charge of a failed call: `Generation.cost_usd` stays `0.0` and `message.cost_usd` is unchanged.
4. Error reasons:
   - Both shapes, `{"error": {"message": ...}}` and `[{"error": {"message": ...}}]`, including on a 200 that has `error` instead of `data`. A body that is not JSON gives only `HTTP <status>`.
   - For a `TransportError`, use `str(error) or type(error).__name__`.
   - A missing paid key keeps its message and is also logged at WARNING.
   - The free-key fallback warning in `embed_query` uses the same formatter (status and reason, no key).
5. Call `configure_logging()` only on a full run, after the `--estimate` branch has returned.
6. Yes: if reading the body fails after `urlopen` returned status 200, `urllib_transport` returns `HttpResponse(200, headers, b"")`, so the charge stays. A timeout before any status still releases the reservation; that is accepted for Stage 1.
7. Unreadable `usage`, which keeps the reservation:
   - a count of `0` for non-empty input;
   - a cost that is not finite, or above the `usage_counter.count` column's range. Name that bound as a constant from the column type (`int`, 2,147,483,647); it is a type bound, not a limit.
8. Rely on `PAID_DAILY_CAP_USD`; no cooldown change. Add new point 7 below: the seed stops at the first failed document.
9. Scrubbing:
   - Collapse whitespace to one line.
   - Scrub the active key (raw and URL-encoded), URL credentials, and every sent input text that appears verbatim (replace it with `[input]`).
   - Then cut to `PROVIDER_ERROR_MAX_CHARS` characters, a new `ProviderSettings` key with default 200 (architecture section 9, added by the writer; add it to `.env.example` with a comment).
10. Yes: `run_once` wraps the processing in `tenant_scope(tenant_id)`, and its WARNING carries `extra` with `tenant_id` and `document_id`.

**7. (added) Seed stops at the first failure** (owner, 2026-12-09; D-027 point 10). After each `Ingestor.run_once`, if a seed document ended `failed`, `run_seed` stops processing and raises `SeedError`. The error names the document and says to rerun with `--retry-failed`; the remaining documents stay `pending`. Acceptance: `test_an_embedding_failure_shows_its_reason` now also checks one `failed` and six `pending`.

## Handoff (implementer)

**What changed.**
- `apps/api/app/providers.py` — adds `POSTGRES_INT_MAX = 2_147_483_647` and `ProviderSettings.provider_error_max_chars` (default `200`, `gt=0`); updates `urllib_transport` to return `HttpResponse(200, lowered, b"")` when body reading fails after HTTP 200; hardens `PgUsageStore.adjust_paid` with `bigint` arithmetic saturated at `POSTGRES_INT_MAX`; updates `_token_counts` and adds `_checked_micro` so `0` input tokens on non-empty input, non-finite costs, or values past `POSTGRES_INT_MAX` are treated as unreadable usage and keep the reservation; updates `_attempt` and `_paid_embed` so paid calls keep their charge after HTTP 200 (adjusted to readable `usage` when present, otherwise keeping `reserved`, while failed `Generation.cost_usd` stays `0.0`); replaces `_embed_call` parsing with `_parse_embedding_data` (reworked for B1: missing `index` counts as `0`, every present `index` must be a plain `int` — rejecting `null`/`bool`/non-int — and the resulting indexes must form a permutation of `0..len(texts)-1` with no duplicates, including multiple items missing `index`, placing vectors by index, and checking embedding dimensions and finite non-bool numeric values); adds `_extract_error_message` (object and list-wrapped `error.message`, including on HTTP 200) and `_scrub_provider_text` (single-line collapse, URL userinfo stripping, raw + URL-encoded key and base-URL password redaction, verbatim input replacement with `[input]`, then truncation to `provider_error_max_chars`); logs every embedding `ProviderError` (including missing `EMBED_PAID_API_KEY`) and `embed_query` free-key fallback at WARNING on `app.providers`.
- `.env.example` — adds `PROVIDER_ERROR_MAX_CHARS=` with a comment.
- `apps/api/app/ingest.py` — wraps `Ingestor.run_once` processing in `tenant_scope(tenant_id)` and logs a WARNING with document id, tenant id, error text, and `extra={"tenant_id", "document_id"}` on `ProviderError` while keeping `failure_reason = "embedding_failed"`.
- `apps/api/app/seed.py` — calls `configure_logging()` in `main()` on full runs (after `--estimate` returns); in `run_seed()`, checks tracked seed documents after each `Ingestor.run_once()` and stops immediately with `SeedError` naming the failed document and instructing to rerun with `--retry-failed` while leaving remaining seed documents `pending`.
- `AGENTS.md` — updates section 8's live-tests row to note that the same command runs the embedding-order test on the free embedding key (`R-LLM-05`, US$ 0).
- `apps/api/tests/test_providers_unit.py` — narrows `test_every_failed_paid_embedding_releases_its_reservation` to `400` and `401` (per spec check #1) and adds 52 unit tests covering mid-body transport read failures, all malformed embedding/index/value shapes (reworked for B1: renamed `mixed-index` to `duplicate-zero-explicit-and-missing`, added `duplicate-zero-both-missing` and `wrong-vector-count`, added `"index": 1` on the 2-item embedding-value cases and exact `HTTP 200 (<reason>)` assertions so each case hits its intended validator, added positive tests for `[missing, 1, 2]` and shuffled `[2, missing, 1]`, and added the 3-item `[0, missing, missing]` duplicate-index rejection test), HTTP 200 usage settlement and zero/overflow bounds on embeddings and paid chat slots, object/list/non-JSON/transport error formatting, scrubbing and truncation, missing paid key warning, and free-key fallback/200-error handling.
- `apps/api/tests/test_embedding_charges_db.py` — 5 tests (4 Postgres-backed using the real `db` fixture, no fake database, plus 1 CLI test) covering `PgUsageStore` HTTP 200 usage persistence and `int4` saturation, `Ingestor.run_once` `tenant_scope` propagation and structured WARNING logging, `run_seed` stop-at-first-failure + `--retry-failed` recovery, unrelated sandbox document failure isolation, and `seed.main` calling `configure_logging()` only on full runs.

**Rework after spec correction (B1).**
- `apps/api/app/providers.py` (`_parse_embedding_data`): removed the all-or-none `has_index` split and `mixed index fields` error; each item now resolves `idx = item["index"] if "index" in item else 0`, followed by plain-`int`, range, duplicate, and `expected_count` checks (proving a permutation of `0..len(texts)-1`) and sorting by `idx`.
- `apps/api/tests/test_providers_unit.py`: updated `test_malformed_embedding_shapes_are_provider_errors_that_keep_charge` (`duplicate-zero-explicit-and-missing`, `duplicate-zero-both-missing`, `wrong-vector-count`, valid `index: 1` on the embedding-value cases, exact reason checks), added `test_missing_index_counts_as_zero_and_places_vectors_by_index` (`[missing, 1, 2]` and `[2, missing, 1]`), and added `test_explicit_zero_plus_two_missing_indexes_is_rejected_and_keeps_charge` (`[0, missing, missing]`).

**Verification output.**
- `Set-Location apps/api; uv run ruff check .; uv run ruff format --check .` (exit 0):
  ```
  All checks passed!
  59 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_embedding_charges.py tests/test_embedding_charges_db.py tests/test_providers.py tests/test_providers_db.py tests/test_providers_unit.py tests/test_ingest.py tests/test_seed.py tests/test_seed_db.py tests/test_seed_unit.py tests/test_env_example.py` (exit 0):
  ```
  tests\test_embedding_charges.py ..............                           [  5%]
  tests\test_embedding_charges_db.py .....                                 [  8%]
  tests\test_providers.py ...........................................      [ 26%]
  tests\test_providers_db.py ........                                      [ 29%]
  tests\test_providers_unit.py ........................................... [ 48%]
  .....................................................                    [ 70%]
  tests\test_ingest.py .................                                   [ 77%]
  tests\test_seed.py .................                                     [ 85%]
  tests\test_seed_db.py ....                                               [ 86%]
  tests\test_seed_unit.py ..............................                   [ 99%]
  tests\test_env_example.py .                                              [100%]

  ============================ 235 passed in 40.87s =============================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 1 in sandbox — see Notes):
  ```
  tests\test_transport_user_agent.py FF.                                   [ 88%]
  tests\test_verify.py ..............................                      [ 92%]
  tests\test_verify_unit.py .....                                          [ 92%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ...
  FAILED tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent
  FAILED tests/test_transport_user_agent.py::test_the_user_agent_is_never_urllib_default
  ======= 2 failed, 905 passed, 3 skipped, 1 warning in 104.80s (0:01:44) =======
  ```

**Deviations from the spec.**
None.

**Notes.**
- In the full-suite run inside the Windows sandbox, `tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent` and `test_the_user_agent_is_never_urllib_default` failed with `HttpResponse(status=400, ..., body=b'Direct IP access is not allowed\n')` because the sandbox HTTP proxy intercepts `urllib` requests to the local `127.0.0.1` test server. All other 905 tests passed (including all Postgres DB tests and all T-027a acceptance tests); the 3 skips are `tests/test_answer_live.py` (which requires `CROSSCHECK_LIVE_TESTS=1` and the real free key, left for the reviewer).
- New seed DB and CLI tests were placed in `apps/api/tests/test_embedding_charges_db.py` because `apps/api/tests/test_seed_*.py` matched a workspace write-deny rule (guarding `test_seed.py`).
- No acceptance test, `docs/spec/*`, or `docs/decisions.md` was modified, and no new dependency was added; changes are left unstaged on `fix/T-027a-embedding-response` for the orchestrator.

## Review (reviewer)

**Verdict: `changes-requested`.** One blocker, against the **spec**, not against the implementation: AGY built point 1 as written. No blocker or major against AGY's code. Reviewed from `git diff main...HEAD -- apps .env.example AGENTS.md` at `9d13189`.

**Checks run by the reviewer** (from `apps/api`, test Postgres, no network, no live test):
- `uv run --env-file ../../.env.test pytest tests/test_embedding_charges.py tests/test_embedding_charges_db.py tests/test_providers.py tests/test_providers_unit.py tests/test_providers_db.py tests/test_ingest.py tests/test_seed.py tests/test_seed_db.py tests/test_seed_unit.py tests/test_transport_user_agent.py tests/test_env_example.py -q -p no:cacheprovider`:
  ```
  233 passed in 42.28s
  ```
- `uv run ruff check .` gives `All checks passed!`. `uv run ruff format --check .` gives `59 files already formatted`.
- `tests/test_transport_user_agent.py`: all 3 tests pass outside AGY's sandbox. They are included in the 233 above. The 2 failures in the Handoff come from the sandbox proxy, as AGY said.

**Requirements and spec points**

| Item | Result | Evidence |
|---|---|---|
| `R-LLM-05`, point 1 (reading vectors) | **fail (spec)** | The orchestrator made a live run on the free key. The real 3-text answer has no `index` on item 0 and `index` 1 and 2 on the others, because proto3 omits the default 0. `providers.py:410-413` rejects that answer as `mixed index fields`, which is exactly what spec point 1, bullet 3, asks for. The writer's fake `gemini_answer` (`tests/test_embedding_charges.py:20-31`) omits `index` on every item, a shape the provider does not send. That is why the acceptance tests passed. See blocker B1. |
| Point 1, strict types (answer 2) | pass | `providers.py:402-437`: `data` must be a list of dicts. A `null` index is rejected (`"index" in item`). A `bool` index is rejected. Duplicate and out-of-range indexes are rejected. Each embedding must be a list of finite `int` or `float` values, not `bool`, checked with `math.isfinite`, and `OverflowError` is caught. The count and size checks are kept. Tests: `test_providers_unit.py:425-531`. |
| `R-LLM-03`, `R-ABU-05`, point 2, cap before the call | pass | The cap is checked before any HTTP call: `_attempt` at `providers.py:602` and `_paid_embed` at `providers.py:747`. |
| Point 2, release only without an HTTP 200 | pass | Answers: a transport error, 429, 5xx or another non-200 calls `release()` (`providers.py:617-639`). Embeddings: `_Unavailable` (transport, 429, 5xx) and non-200 `_EmbedFailure` give the reservation back (`providers.py:761-772`). |
| Point 2, charge stays after a 200 | pass | Answers: after a 200, the reservation is kept, or adjusted to `usage` when it can be read, before the check on `content` (`providers.py:658-675`). A failed call returns `(None, FAILURE)`, so `Generation.cost_usd` stays 0, as answer 3 asks. Embeddings: `settle()` (`providers.py:750-758`) runs on success and on every `status_200` failure. `usage` is read whenever the 200 body is a JSON object, even when `data` is unusable (`providers.py:812-817`). |
| Point 2, mid-body read failure (answer 6) | pass | `urllib_transport` returns `HttpResponse(200, headers, b"")` when the read fails after status 200, and raises otherwise (`providers.py:141-147`). Tests: `test_providers_unit.py:386-420`. |
| Point 2, zero or absurd usage (answer 7) | pass | `_token_counts` rejects a 0 input count for non-empty input and any count above int4 (`providers.py:322-336`). `_checked_micro` rejects non-finite costs, negative costs and costs above int4 (`providers.py:306-316`). Both keep the reservation. Tests: `test_providers_unit.py:599-650`. |
| `PgUsageStore.adjust_paid` | pass | `providers.py:209-224` does bigint arithmetic, clamps the result to `GREATEST(.., 0)` and `LEAST(.., POSTGRES_INT_MAX)`, and casts it to `int`. The counter cannot go negative or overflow int4. The delta itself fits in bigint: `measured` is at most `POSTGRES_INT_MAX`, and `reserved` is at most `PAID_MAX_REQUEST_USD` (`_reserve`). DB test: `test_embedding_charges_db.py:57-86`. |
| Point 3, error text | pass | Status and reason: `HTTP <status> (<error.message>)`, or the transport type alone (`providers.py:701-709`, `786-791`). Reasons for an unusable 200: `invalid JSON`, `no data`, `invalid response`, or the parse reason. Both error shapes are read (`_extract_error_message`, `providers.py:343-354`). A body that is not JSON gives only `HTTP <status>`. Scrubbing (`providers.py:385-399`), in this order: collapse to one line, strip URL userinfo, remove the key raw and URL-encoded in both cases (and `quote_plus`), remove the base-URL password, replace verbatim inputs with `[input]`, then cut to `provider_error_max_chars` (settings, `providers.py:92`). Every message is logged at WARNING on `app.providers` (`providers.py:726`, `744`, `765`, `773`), and so is the free-key fallback (`providers.py:722-723`). No request body and no URL is ever put into a message. Test: `test_providers_unit.py:727-766`. |
| Point 4, Ingestor | pass | `ingest.py:187` wraps processing in `tenant_scope(tenant_id)`. `ingest.py:195-201` logs a WARNING with the document id, the tenant id, the error text and `extra`. The stored reason stays `embedding_failed` (`ingest.py:202`). DB test: `test_embedding_charges_db.py:89`. |
| Point 5, `configure_logging` | pass | `seed.py:1165` calls it only after the `--estimate` branch has returned (`seed.py:1144-1163`). Test: `test_embedding_charges_db.py:363`. |
| Point 7 (D-027 point 10), seed stops | pass | After every `run_once`, `seed.py:973-1005` checks the tracked seed documents. On the first `failed` one, it raises `SeedError` with its title, slug and reason, and tells the operator to rerun with `--retry-failed`. The remaining documents are never claimed and stay `pending`. A failed document of an unrelated tenant does not stop the seed (`test_embedding_charges_db.py:316`). Acceptance test `test_seed.py::test_an_embedding_failure_shows_its_reason` passes. |
| Point 6, `AGENTS.md` section 8 | pass | The live-tests row names the embedding-order test on the free key (`R-LLM-05`, US$ 0). |
| Sandbox rule (CLAUDE.md) | pass | I searched every added line, tests included, for `environ`, `getenv`, `.env`, `dotenv`, `socket`, `urlopen`, `urllib`, `http.client`, `requests`, `httpx` and `subprocess`. Results: AGY's tests replace `urlopen` with in-process fakes (`https://x.example`, never contacted). They pass `environ` as dicts holding fake keys. They only `delenv` the CLI variables (`test_embedding_charges_db.py:363-375`). `--estimate` fails at `_parse_price_in` before any download (`seed.py:1067`). No code in `app/` declares an `env_file`. The only real key read is `os.environ.get("EMBED_API_KEY")` in the writer's live test (`test_answer_live.py`, commit `bcc7eb8`), which is the intended test and runs only with `CROSSCHECK_LIVE_TESTS=1`. |
| Limits, scope, dependencies, secrets | pass | The new limit, `PROVIDER_ERROR_MAX_CHARS`, is in `ProviderSettings`, `.env.example` and architecture section 9. `POSTGRES_INT_MAX` is a type bound, as answer 7 allows. Changes outside the task: none. Dependencies: none added (`pyproject.toml` and `uv.lock` are untouched). The only secrets are fake test keys. |

**Findings**

- **B1 — blocker (spec; for the writer, not an AGY rework round).** Point 1 does not match the real wire shape. The live answer to 3 texts is `[{no index}, {index: 1}, {index: 2}]`, and `_parse_embedding_data` rejects it as `mixed index fields` (`providers.py:410-413`). Every paid seed batch would still fail. The writer's planned rule is: a missing `index` counts as 0, and the indexes must form a permutation of `0..n-1`. These parts must change with it:
  1. **Parser.** `providers.py:410-424` drops the "some, all or none" split. Each item's index becomes `item["index"]` when the key is present, otherwise 0. The existing type, range and duplicate checks stay, and so does the count check at `:426`. Together they prove a permutation. `"index": null` stays an error (answer 2), and the reason `mixed index fields` disappears.
  2. **Spec point 1, bullet 1** ("no item has `index`: order received"). Under the new rule, a multi-item answer with no `index` at all becomes `duplicate index`. The writer must say whether that shape is an error (point 1 changes) or stays a special case. A one-text answer without `index` is valid either way.
  3. **Acceptance fake.** `gemini_answer` (`tests/test_embedding_charges.py:20-31`) must send the real shape, with no `index` on item 0 and `index` on items 1 to n-1. Otherwise both point-1 acceptance tests fail, with batch size 2, under a strict permutation rule.
  4. **AGY's unit cases.** At `test_providers_unit.py:433-437`, the `mixed-index` case (`index` 0 plus a missing one) is still rejected, but as `duplicate index`, so its id must be renamed. Positive cases must be added: `[missing, 1, 2]` and a shuffled one, `[2, missing, 1]`. The case with an index of 0 and two items without one must be rejected.
- **m1 — minor.** Only exact copies of the sent inputs are replaced with `[input]` (`providers.py:393-398`). If the provider echoes only part of a question or chunk, or changes its spacing, that part reaches the exception and the log (D-025 point 6). This follows answer 9 as written. The writer may want to note it, or scrub the longest common fragment.
- **m2 — minor.** `_failed_seed_documents` (`seed.py:973`) opens one connection per tenant after every `run_once`. That is harmless at seed size, but a single query would do.
- **m3 — minor.** In `_attempt`, `has_input = bool(schema) or ...` (`providers.py:597`) is always true when a schema is sent, so the zero-input check always applies on the answer path. The behavior is correct, but the condition reads as if it could be false. The `_Unavailable` docstring (`providers.py:287-288`) does not say that the exception now carries the scrubbed detail text.

**Not checked:** the live test (`test_answer_live.py`), which needs the real free key and is the orchestrator's job; the full suite, which the orchestrator's instructions excluded.

**Re-review after the spec correction (orchestrator, 2026-12-09).** B1 closed: `_parse_embedding_data` counts a missing `index` as 0 and requires a permutation; AGY renamed the mixed case and added positive cases. Task tests 234 passed; ruff clean; live tests `CROSSCHECK_LIVE_TESTS=1 ... pytest tests/test_answer_live.py` 5 passed, including the embedding-order test on both paths (free key, US$ 0). Minors m1 to m3 logged in `docs/PLAN.md`. Verdict: **approved**.
