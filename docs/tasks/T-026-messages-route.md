# T-026 — Messages route, logging and usage

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-026-messages-route`
- **Rework rounds:** 1

## Spec (writer)

**Goal.** `POST /v1/assistants/{key}/messages` answers a visitor's question end to end (embed, search, evidence check, answer model, verification), stores the exchange with its usage, and returns the section 5 payload; logs become JSON lines that carry the tenant; the pending items of T-022 and T-023 are closed.

**Requirements covered.**
- `R-ANS-07` (payload; the browser test is T-030)
- `R-ABU-09` (payload and stored message; showing it under the answer is T-030)
- `R-OPS-02` (structured logs with `tenant_id`; the health route exists since T-001)
- `R-RET-03` (the route refuses without calling the model when the threshold is set)
- `R-ABU-08` (question part only: `QUESTION_MAX_CHARS`)

**Read first.**
- `docs/decisions.md` D-024 and D-025 (the rules this task builds), D-017 (question embedding), D-023 (search).
- `docs/spec/architecture.md` section 3 (`conversation`, `message`), section 5 (flow and payload), section 9 (keys).
- `docs/PLAN.md`, M2 notes: the T-022 worker-loop item, the T-023 NUL item, the provider keys of the API container.
- `apps/api/app/main.py` (`require_visitor`, `tenant_connection`, the existing route style), `apps/api/app/providers.py` (`ProviderLayer`, `ProviderSettings`, `PgUsageStore`, `slots_for_profile`, `LimitReached`, `ProviderError`, `EmbedResult`), `apps/api/app/search.py`, `apps/api/app/answer.py`, `apps/api/app/verify.py`, `apps/api/app/ingest.py` (`Ingestor.run_once`, `recover_interrupted`), `docker-compose.yml`.

**What to build.**

1. **Settings** (`apps/api/app/config.py`): `question_max_chars: int = 500` (positive) and `retrieval_min_similarity: float | None = None` (when set, between -1 and 1; an empty environment value means unset, as `.env.example` leaves it empty). Add `QUESTION_MAX_CHARS` and `RETRIEVAL_MIN_SIMILARITY` to `.env.example` with a comment and no value.
2. **Provider layer dependency** (`main.py`): `get_providers() -> ProviderLayer`, built once per process from `ProviderSettings()` with a `PgUsageStore` that connects with `Settings.database_url` (the `app` role). Tests override it. The route reads the embedding model from `layer.settings.embed_model`. Slots (spec check 1, answer a): a tenant with no `llm_profile` passes `slots=None`, so `ProviderLayer.generate` keeps applying `LLM_PIN_SLOT` (`R-LLM-04`); a tenant with a profile passes `slots_for_profile(<llm_profile>, layer.settings)`.
3. **Route** `POST /v1/assistants/{key}/messages`, body `{"question": str, "conversation_id": uuid | null}` (extra fields refused). Token and key are checked as in `GET /v1/assistants/{key}` (401, then 404). Then, in this order:
   - Validate the question (D-025 point 2): `422`, no provider call, nothing stored.
   - `conversation_id` given: it must be a conversation of this tenant and this visitor, else `404`. Not given: create one (`channel = 'web_widget'`).
   - Embed with `layer.embed_query(question)`. `LimitReached` gives `limit_reached`; `ProviderError` gives `error`; no search, no model call.
   - `search(...)` with the `Settings` retrieval keys. No hit: `refuse_no_evidence([])`. Threshold set and `lacks_evidence(result, threshold)`: `refuse_no_evidence(hits)` with no model call.
   - Otherwise `generate_answer(layer, question, hits, slots)` (slots as in item 2) then `verify(result, hits)`.
   - `language`: the verified language, else the tenant's `default_locale`.
   - Store the `user` and `assistant` messages (D-025 point 5) with `outcome`, `language`, `statements`, `sources`, `retrieved`, `provider_slot`, `model`, `tokens_in`, `tokens_out`, `cost_usd`, `latency_ms` (D-025 point 4), all inside the tenant (row-level security), committed with the conversation.
   - Return `200` with the section 5 payload: `conversation_id`, `outcome`, `language`, `statements`, `sources`, `related`, `usage` (`latency_ms`, `tokens_in`, `tokens_out`, `cost_usd`, `provider_slot`).
   - Log one INFO line per question with the outcome, latency, slot, tokens and cost, never the question or the answer text.
4. **Logs** (`R-OPS-02`, D-025 point 6): new module `apps/api/app/logs.py` with `JsonFormatter` (a `logging.Formatter`; one JSON object per line with `time`, `level`, `logger`, `message`, `tenant_id` when set, and `exception` when the record has `exc_info`) and `tenant_scope(tenant_id)`, a context manager that sets the current tenant in a context variable and restores the previous value on exit; `main.py` installs it on the root logger at INFO when the app module loads. The route sets the tenant for the duration of its work (a context variable set in a `yield` dependency does not reach a sync route, so set it where the route runs). A record that carries `tenant_id` in `extra` (as `ingest.py` does) keeps it. Lines outside a tenant have no `tenant_id` key.
5. **Worker loop** (D-025 point 7, PLAN item from T-022): `ingest.run_worker(ingestor, stop: threading.Event, poll_seconds: float) -> None`. It waits with `stop.wait(poll_seconds)` (so a stop ends the wait at once), never with `time.sleep`; no wait after a document was processed. Not started by the API in this task.
6. **Provider keys for the API container** (PLAN item from T-021): in `docker-compose.yml`, the `api` service receives every `ProviderSettings` field (`LLM_SLOTS`, `LLM_PIN_SLOT`, `LLM_SLOT_COOLDOWN_SECONDS`, `LLM_REQUEST_TIMEOUT_SECONDS`, `ANSWER_MAX_OUTPUT_TOKENS`, `PAID_DAILY_CAP_USD`, `PAID_MAX_REQUEST_USD`, `EMBED_BASE_URL`, `EMBED_MODEL`, `EMBED_DIM`, `EMBED_BATCH_SIZE`, `EMBED_PAID_PRICE_IN`, `EMBED_FREE_TEXTS_PER_MINUTE`, `GLOBAL_EMBED_CALLS_PER_DAY`), the keys `GEMINI_FREE_API_KEY`, `GEMINI_PAID_API_KEY`, `GROQ_API_KEY`, `EMBED_API_KEY`, `EMBED_PAID_API_KEY`, and `RETRIEVAL_TOP_K`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_RRF_K`, `RETRIEVAL_MIN_SIMILARITY`, `QUESTION_MAX_CHARS`, each as `KEY: ${KEY...}`. Spec check 2, answer a: keys with no default are required with `:?` (`LLM_SLOTS`, `LLM_SLOT_COOLDOWN_SECONDS`, `LLM_REQUEST_TIMEOUT_SECONDS`, `EMBED_BASE_URL`, `EMBED_MODEL`, `EMBED_DIM`, `EMBED_PAID_PRICE_IN`); keys whose code default is a number get that same default from architecture section 9 (`${ANSWER_MAX_OUTPUT_TOKENS:-600}`, `${RETRIEVAL_TOP_K:-8}` and so on), because an empty value would fail validation; `LLM_PIN_SLOT`, `RETRIEVAL_MIN_SIMILARITY` and the five API keys use `${KEY:-}` (empty means unset). The local `.env` leaves most numeric keys out, so `:?` on them would stop even `docker compose up -d db`. Not `DATABASE_URL_MAINTENANCE` (D-025 point 7, `R-TEN-05`). `docker-compose.prod.yml` is not touched (deploy is an owner gate, M5).

No other new key. Nothing is hard-coded: limits come from `Settings` or `ProviderSettings`.

**Acceptance tests.** Committed on the branch by the writer before implementation. The route tests use the test Postgres (`db` fixture) and a scripted provider layer (no network).
- `apps/api/tests/test_messages.py`:
  - `test_an_english_question_gets_a_verified_answer_with_sources_and_usage` — `R-ANS-07`, `R-ABU-09`.
  - `test_a_portuguese_question_is_answered_in_portuguese`.
  - `test_the_exchange_is_stored_with_its_usage` — `R-ABU-09`, D-025 point 5.
  - `test_a_follow_up_question_continues_the_conversation`, `test_a_conversation_of_another_visitor_is_not_found`, `test_a_conversation_id_that_does_not_exist_is_not_found`.
  - `test_an_unverified_answer_is_refused_with_related_pages` — D-024 through the route.
  - `test_below_the_evidence_threshold_the_model_is_not_called`, `test_without_a_threshold_the_model_is_called`, `test_a_tenant_without_documents_is_refused_without_calling_the_model` — `R-RET-03`, D-025 point 1.
  - `test_the_tenant_provider_profile_is_used`.
  - `test_a_limit_on_the_answer_model_is_limit_reached_with_status_200`, `test_a_limit_on_the_embedding_stops_before_search`, `test_an_embedding_failure_is_an_error_with_status_200` — `R-ABU-06`, D-025 point 3.
  - `test_invalid_questions_are_rejected_before_any_provider_call` (missing, empty, blank, one character too long, NUL, extra field), `test_a_question_of_exactly_the_maximum_length_is_accepted` — `R-ABU-08`, D-025 point 2.
  - `test_a_question_without_a_token_is_rejected`, `test_a_question_to_an_unknown_assistant_is_not_found`.
  - `test_every_log_line_of_a_question_is_json_with_the_tenant_id` — `R-OPS-02`.
- `apps/api/tests/test_messages_unit.py` (no database):
  - `test_the_worker_loop_survives_an_exception_and_keeps_going`, `test_the_worker_loop_recovers_interrupted_documents_once_and_waits_when_idle` — D-025 point 7.
  - `test_a_log_line_outside_a_tenant_has_no_tenant_id`, `test_a_log_record_with_a_tenant_in_extra_keeps_it`.
  - `test_question_and_threshold_settings_have_their_defaults`, `test_question_and_threshold_settings_are_validated`.
  - `test_the_api_container_receives_the_provider_and_route_keys`, `test_the_api_container_gets_no_maintenance_credentials`.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env pytest` — every test passes.
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- From the repository root: `docker compose config --quiet` — the compose file is valid (needs `.env`; if headless mode cannot read it, say so and the reviewer runs it).
If headless mode cannot reach Postgres, say so in the Handoff with the non-database results; the reviewer runs the database tests.

**Out of scope.**
- Per-visitor, per-IP and global limits and the block log (T-040 to T-042). Message retention (T-043). Rendering of model output (T-044).
- The document file route behind the source `url` (T-026a).
- Starting the worker inside the API process (T-033), and any change to `Ingestor` itself.
- Any change to `answer.py`, `verify.py`, `search.py`, `providers.py` or the prompt. Any real provider call.

## Spec check (implementer, before any code)

1. **`LLM_PIN_SLOT` (`R-LLM-04`) is disabled if the route passes non-`None` `slots` when `llm_profile` is `None`.** Spec item 2 reads slots from `slots_for_profile(<tenant llm_profile>, layer.settings)`, spec item 3 calls `generate_answer(layer, question, hits, slots)`, and `apps/api/tests/test_messages.py:324` asserts `layer.calls[0]["slots"] == [FREE_GEMINI]` on `world["aviation"]` (whose `llm_profile` is `None`). However, `slots_for_profile(None, layer.settings)` returns `layer.settings.llm_slots` (not `None`), and `apps/api/app/providers.py:386` sets `pin = self.settings.llm_pin_slot if slots is None else None`. Passing `slots_for_profile(...)` when `llm_profile is None` therefore makes `ProviderLayer.generate` ignore `LLM_PIN_SLOT` on every request through the route (all Stage 1 tenants have `llm_profile = NULL`), while `providers.py` is listed under Out of scope. Which resolution should be used?
   - **(a)** Pass `slots=None` when `llm_profile is None` (calling `slots_for_profile` only when `llm_profile is not None`), updating spec items 2–3 and `test_messages.py:324`.
   - **(b)** Allow a one-line change in `providers.py:386` so `llm_pin_slot` applies when `slots is None or slots is self.settings.llm_slots`, keeping spec items 2–3 and `test_messages.py:324` as written.
   - **(c)** Keep T-026 and `providers.py` as written and defer fixing `LLM_PIN_SLOT` to T-045 / a separate task.
2. **Optional defaulted numeric keys in `docker-compose.yml` (`${KEY:-}` vs `${KEY:-<default>}`).** Spec item 6 passes every `ProviderSettings` field and the five route keys to the `api` service as `KEY: ${KEY...}` ("required ones with `:?`, optional ones with `:-`"), while keeping `providers.py` out of scope and without hard-coding limits. For `LLM_PIN_SLOT`, `RETRIEVAL_MIN_SIMILARITY`, and the five `*_API_KEY` variables, `${KEY:-}` works because an empty string is treated as unset. For the 10 defaulted numeric keys (`ANSWER_MAX_OUTPUT_TOKENS`, `PAID_DAILY_CAP_USD`, `PAID_MAX_REQUEST_USD`, `EMBED_BATCH_SIZE`, `EMBED_FREE_TEXTS_PER_MINUTE`, `GLOBAL_EMBED_CALLS_PER_DAY`, `RETRIEVAL_TOP_K`, `RETRIEVAL_CANDIDATES`, `RETRIEVAL_RRF_K`, `QUESTION_MAX_CHARS`), `.env.example` leaves them empty (`KEY=`). Writing `KEY: ${KEY:-}` injects `KEY=""` into the `api` container whenever `.env` omits or leaves them blank, which causes Pydantic `BaseSettings` (`ProviderSettings` at `apps/api/app/providers.py:79-88` and `Settings` at `apps/api/app/config.py:17-19`) to raise `ValidationError` (`providers.py` only coerces blank strings for `llm_pin_slot`). How should those 10 keys be written in `docker-compose.yml`?
   - **(a)** Give each its architecture section 9 default in `docker-compose.yml` (e.g. `${ANSWER_MAX_OUTPUT_TOKENS:-600}`, `${RETRIEVAL_TOP_K:-8}`), and keep `EMBED_DIM` required with `:?` (matching `migrate` at `docker-compose.yml:25`).
   - **(b)** Use `${KEY:-}` (requiring `.env` to set non-empty values for all 10) or make them required with `:?`.

**Writer's answers (2026-12-09).** 1: (a), spec item 2 and `test_messages.py` updated (the aviation tenant has no profile, so the test now expects `slots=None`). 2: (a), spec item 6 updated.

## Handoff (implementer)

**What changed.**
- `apps/api/app/config.py` — adds `question_max_chars: int = 500` (validated positive) and `retrieval_min_similarity: float | None = Field(default=None, ge=-1.0, le=1.0, allow_inf_nan=False)` to `Settings`, coercing empty/whitespace environment values to `None` and rejecting booleans.
- `.env.example` — adds `RETRIEVAL_MIN_SIMILARITY=` and `QUESTION_MAX_CHARS=` with comments and no values.
- `apps/api/app/logs.py` — new module providing `JsonFormatter` (one JSON object per line with `time`, `level`, `logger`, `message`, `tenant_id` from `record.tenant_id` or contextvar when set, and `exception` when `exc_info` is set), `tenant_scope(tenant_id)` context manager backed by a `ContextVar`, and idempotent `configure_logging(level=logging.INFO)` installing a stdout `JsonFormatter` handler on the root logger without stripping existing handlers.
- `apps/api/app/ingest.py` — adds module-level `run_worker(ingestor, stop, poll_seconds)` (`Ingestor` itself untouched): validates `poll_seconds`, returns immediately if already stopped, calls `recover_interrupted()` once (catching and logging exceptions), then loops `run_once()` until `stop` is set, waiting with `stop.wait(poll_seconds)` only when idle or after a logged exception.
- `apps/api/app/main.py` — installs JSON logging on module load (`configure_logging()`), adds `@lru_cache` `get_providers() -> ProviderLayer` using `ProviderSettings()` and `PgUsageStore` on `Settings.database_url` (`app` role), and implements `POST /v1/assistants/{key}/messages`: checks token (`401`), assistant key (`404`), and tenant row (`404`), enters `tenant_scope(tenant_id)`, validates the question against `Settings.question_max_chars` / blank / NUL (`422`), checks existing `conversation_id` belongs to this tenant and visitor (`404`) or creates a `web_widget` conversation on save, embeds with `embed_query` (`LimitReached` -> `limit_reached`, `ProviderError` -> `error`), searches with `Settings` retrieval keys and `layer.settings.embed_model`, refuses without calling the model on empty hits or `lacks_evidence`, calls `generate_answer` (passing `slots=None` when `llm_profile` is `None` or `slots_for_profile(...)` when set) and `verify`, falls back `language` to `default_locale`, aggregates usage across calls, stores `user` and `assistant` messages atomically in the tenant transaction, logs one INFO line with outcome/latency/slot/tokens/cost (never question or answer text), and returns `200` with the section 5 payload.
- `docker-compose.yml` — passes all 24 provider and route keys to the `api` service (`:?` for the 7 required keys without defaults, `:-<default>` matching architecture section 9 for the 10 numeric keys with defaults, `:-` for `LLM_PIN_SLOT`, `RETRIEVAL_MIN_SIMILARITY`, and the 5 API keys); no maintenance or admin credentials; `docker-compose.prod.yml` untouched.
- `apps/api/tests/test_messages_extra_unit.py` — 37 pure-Python unit tests (no DB) covering nested/exception-restoring `tenant_scope`, `extra` precedence, empty `exc_info`, single-line multiline messages, idempotent `configure_logging`, `Settings` boundary/NaN/bool/env overrides, `.env.example` keys, `run_worker` edge cases (invalid `poll_seconds`, pre-stopped event, exception in `recover_interrupted`, stop during recovery), `_validate_question`, `_summarize_usage` retry/missing-field aggregation, `get_providers()` caching, and `docker-compose.yml` interpolation syntax.
- `apps/api/tests/test_messages_db.py` — 11 Postgres-backed tests using the real `db` fixture (no fake database) covering cross-tenant `conversation_id` rejection, 401/404/422 validation ordering, dynamic `Settings.question_max_chars`, explicit `conversation_id: null`, retry usage summing and last slot/model selection, two invalid outputs falling back to `default_locale`, `partially_verified` newline joining, model `error` with status 200, `revision=None` sources, `retrieved` storage on `lacks_evidence`, and `app.providers` warning inheritance/cleanup of `tenant_scope`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  50 files already formatted
  ```
- `Set-Location apps/api; uv run pytest tests/test_messages.py tests/test_messages_db.py --collect-only` (exit 0):
  ```
  ========================= 35 tests collected in 0.68s =========================
  ```
- `Set-Location apps/api; uv run python -c "import yaml, pathlib; data = yaml.safe_load(pathlib.Path('../../docker-compose.yml').read_text(encoding='utf-8')); print('services:', list(data['services'])); print('api env count:', len(data['services']['api']['environment']))"` (exit 0):
  ```
  services: ['db', 'migrate', 'api', 'web']
  api env count: 28
  ```
- `Set-Location apps/api; uv run pytest tests/test_messages_unit.py tests/test_messages_extra_unit.py tests/test_answer.py tests/test_answer_unit.py tests/test_verify.py tests/test_verify_unit.py tests/test_search_unit.py -k "not omits_min_similarity" tests/test_search.py::test_evidence_is_lacking_only_below_the_threshold tests/test_search.py::test_retrieval_settings_have_their_defaults tests/test_search.py::test_retrieval_settings_must_be_positive tests/test_env_example.py tests/test_health.py tests/test_migrate.py tests/test_chunking.py tests/test_chunking_unit.py tests/test_golden_check.py tests/test_golden_check_unit.py tests/test_ingest_unit.py tests/test_providers.py tests/test_providers_unit.py tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role` (exit 0):
  ```
  tests\test_messages_unit.py ..................................           [  6%]
  tests\test_messages_extra_unit.py .....................................  [ 13%]
  tests\test_answer.py ....................................                [ 20%]
  tests\test_answer_unit.py .............................                  [ 26%]
  tests\test_verify.py ..............................                      [ 31%]
  tests\test_verify_unit.py .....                                          [ 32%]
  tests\test_search_unit.py .............................................. [ 41%]
  ......                                                                   [ 42%]
  tests\test_search.py .......                                             [ 44%]
  tests\test_env_example.py .                                              [ 44%]
  tests\test_health.py ..                                                  [ 44%]
  tests\test_migrate.py ......................                             [ 48%]
  tests\test_chunking.py .....................                             [ 52%]
  tests\test_chunking_unit.py ............................................ [ 61%]
  ......                                                                   [ 62%]
  tests\test_golden_check.py .....................................         [ 69%]
  tests\test_golden_check_unit.py ...............................          [ 75%]
  tests\test_ingest_unit.py .................................              [ 81%]
  tests\test_providers.py ...........................................      [ 90%]
  tests\test_providers_unit.py ........................................... [ 98%]
  ...                                                                      [ 98%]
  tests\test_providers_db.py .                                             [ 99%]
  tests\test_isolation.py .....                                            [100%]

  ================ 522 passed, 1 deselected, 1 warning in 3.57s =================
  ```

**Deviations from the spec.**
- Minor 4 from Review round 1: on a `RETRIEVAL_MIN_SIMILARITY` refusal, `message.retrieved` stores the retrieved hits (matching `related`, useful for T-028), whereas D-025 point 5 describes `retrieved` as "each chunk sent". Left as-is pending writer confirmation.

**Notes.**
- **Stale T-023 implementer test (`apps/api/tests/test_search_unit.py:167`):** `test_env_example_lists_retrieval_keys_without_values_and_omits_min_similarity` fails with `AssertionError: assert 'RETRIEVAL_MIN_SIMILARITY' not in entries` because T-026 adds `RETRIEVAL_MIN_SIMILARITY` to `Settings` and `.env.example` (spec item 1; also required by `tests/test_env_example.py`). Headless permissions deny writes to `apps/api/tests/test_search_unit.py`, so it could not be updated here; remove line 167 (and rename the test) before running full `pytest` / CI. *(Fixed by writer in `b63076c`.)*
- Headless sandbox mode cannot read `.env` (`os error 5`) or run Docker/Postgres (`docker compose config --quiet` also failed under sandbox permissions), so `uv run --env-file ../../.env pytest` (including `tests/test_messages.py`, `tests/test_messages_db.py`, `tests/test_visitors.py`, `tests/test_isolation.py`, `tests/test_search.py`, `tests/test_ingest.py`, `tests/test_schema.py`) and `docker compose config --quiet` are left for the reviewer to verify.
- `tests/test_transport_user_agent.py` fails inside the headless sandbox because the sandbox proxy rejects direct `127.0.0.1` HTTP requests (`Direct IP access is not allowed`); unrelated to T-026.
- No acceptance tests (`tests/test_messages.py`, `tests/test_messages_unit.py`), `answer.py`, `verify.py`, `search.py`, `providers.py`, `Ingestor`, `docker-compose.prod.yml`, `docs/spec/*`, or `docs/decisions.md` were modified; changes are unstaged on `feat/T-026-messages-route` for the orchestrator to commit.

**Rework round 1 (major finding 1).**
- `apps/api/app/main.py` — calls `connection.commit()` inside `create_message` immediately after inserting the conversation and both messages, before logging `"question handled ..."` and before building/returning `MessageResponse`. Because FastAPI runs `scope="request"` `yield`-dependency exits after sending the HTTP response, committing inside the route guarantees the exchange is persisted before any `200` is sent, prevents immediate follow-up `404` races, and ensures a commit failure returns `500` (rolling back via `tenant_connection.__exit__` without logging `"question handled"`). On a successful commit, psycopg's subsequent `Connection.__exit__` sees `transaction_status == IDLE` (no-op) and closes the connection.
- `apps/api/tests/test_messages_db.py` — adds optional `raise_server_exceptions: bool = True` to the `api` fixture helper and adds `test_a_failing_commit_does_not_return_200_and_stores_nothing` (using the real Postgres `db` fixture and a `psycopg.Connection` subclass whose `commit()` raises `psycopg.OperationalError` once armed right before persistence, with no fake database or SQL matching). Asserts `commit_attempts == 1`, `response.status_code == 500` (not `200`), no `"question handled"` log emitted, and unchanged `conversation` and `message` row counts in Postgres.
- Minors 2, 3 and 4 from Review round 1 are left untouched per reviewer notes (writer follow-ups / D-025 clarifications).

**Verification output (rework round 1).**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  50 files already formatted
  ```
- `Set-Location apps/api; uv run pytest tests/test_messages.py tests/test_messages_db.py --collect-only` (exit 0):
  ```
  ========================= 36 tests collected in 0.68s =========================
  ```
- `Set-Location apps/api; uv run pytest tests/test_messages_unit.py tests/test_messages_extra_unit.py tests/test_answer.py tests/test_answer_unit.py tests/test_verify.py tests/test_verify_unit.py tests/test_search_unit.py tests/test_search.py::test_evidence_is_lacking_only_below_the_threshold tests/test_search.py::test_retrieval_settings_have_their_defaults tests/test_search.py::test_retrieval_settings_must_be_positive tests/test_env_example.py tests/test_health.py tests/test_migrate.py tests/test_chunking.py tests/test_chunking_unit.py tests/test_golden_check.py tests/test_golden_check_unit.py tests/test_ingest_unit.py tests/test_providers.py tests/test_providers_unit.py tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example tests/test_isolation.py::test_settings_hold_no_admin_or_maintenance_credentials tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials tests/test_isolation.py::test_migrate_refuses_an_admin_url_that_uses_an_application_role` (exit 0):
  ```
  tests\test_messages_unit.py ..................................           [  6%]
  tests\test_messages_extra_unit.py .....................................  [ 13%]
  tests\test_answer.py ....................................                [ 20%]
  tests\test_answer_unit.py .............................                  [ 26%]
  tests\test_verify.py ..............................                      [ 31%]
  tests\test_verify_unit.py .....                                          [ 32%]
  tests\test_search_unit.py .............................................. [ 41%]
  .......                                                                  [ 42%]
  tests\test_search.py .......                                             [ 44%]
  tests\test_env_example.py .                                              [ 44%]
  tests\test_health.py ..                                                  [ 44%]
  tests\test_migrate.py ......................                             [ 48%]
  tests\test_chunking.py .....................                             [ 52%]
  tests\test_chunking_unit.py ............................................ [ 61%]
  ......                                                                   [ 62%]
  tests\test_golden_check.py .....................................         [ 69%]
  tests\test_golden_check_unit.py ...............................          [ 75%]
  tests\test_ingest_unit.py .................................              [ 81%]
  tests\test_providers.py ...........................................      [ 90%]
  tests\test_providers_unit.py ........................................... [ 98%]
  ...                                                                      [ 98%]
  tests\test_providers_db.py .                                             [ 99%]
  tests\test_isolation.py .....                                            [100%]

  ======================= 523 passed, 1 warning in 3.82s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env pytest tests/test_messages_db.py -v` (exit 1 in headless sandbox):
  ```
  error: Failed to read environment file `../../.env`: Acesso negado. (os error 5)
  ```
  Database tests (including the new `test_a_failing_commit_does_not_return_200_and_stores_nothing`) and `docker compose config --quiet` cannot run inside the headless sandbox and are left for the reviewer to verify with Postgres up.

## Review (reviewer)

Reviewer: Claude Code, new session, 2026-12-09. Reviewed `git diff main...HEAD` (implementation 10fd0c2, writer fix b63076c). The acceptance tests are unchanged since the writer's commit: `git diff --stat 548ae8f HEAD -- apps/api/tests/test_messages.py apps/api/tests/test_messages_unit.py` prints nothing.

**Verification (run by the reviewer).**
- `apps/api`: `uv run ruff check .` → `All checks passed!`
- `apps/api`: `uv run ruff format --check .` → `50 files already formatted`
- `apps/api`: `uv run --env-file ../../.env pytest -q -p no:cacheprovider` (Postgres up) →
  ```
  ......................                                                   [100%]
  ============================== warnings summary ===============================
  .venv\Lib\site-packages\fastapi\telemetry\_api.py:10: DeprecationWarning: The opentelemetry._logs module is deprecated ...
  740 passed, 2 skipped, 1 warning in 31.44s
  ```
  The two skips are `tests/test_answer_live.py` (needs `CROSSCHECK_LIVE_TESTS=1`).
- Repository root: `docker compose config --quiet` → exit 0.

**Requirements.**
- `R-ANS-07` (payload): pass. Sources carry `n`, `document_id`, `title`, `page`, `quote`, `revision`, `url` (`main.py` `MessageSource`, built from `verify`); `test_an_english_question_gets_a_verified_answer_with_sources_and_usage` and `test_document_without_revision_returns_null_revision_in_source` pass.
- `R-ABU-09` (payload and stored message): pass for the payload and the row contents (`main.py:342-366`, `test_the_exchange_is_stored_with_its_usage`). See major finding 1 for when the row is committed.
- `R-OPS-02`: pass for the scope of this task. `logs.py` `JsonFormatter` writes `time`, `level`, `logger`, `message`, `tenant_id` (from `extra` first, then the context variable, `logs.py:38-43`), `exception`; installed on the root logger at import (`main.py:35`); the route runs inside `tenant_scope` (`main.py:260`); `test_every_log_line_of_a_question_is_json_with_the_tenant_id` passes. Uvicorn's own log lines are outside it (minor 2).
- `R-RET-03`: pass. No hit → `refuse_no_evidence([])`; threshold set and `lacks_evidence` → `refuse_no_evidence(hits)`, both before `generate_answer` (`main.py:295-300`); threshold tests pass.
- `R-ABU-08` (question part): pass. `_validate_question` checks blank, `len > question_max_chars`, NUL (`main.py:206-213`), called first inside the route (`main.py:261`), before any provider call; extra fields refused by `extra="forbid"` (`main.py:90`); boundary tests pass.
- `R-ABU-06` (via D-025 point 3): pass. `LimitReached`/`ProviderError` on the embedding give `limit_reached`/`error` with status 200 (`main.py:277-281`); the answer-model limit test passes.
- `R-LLM-04` (spec check 1): pass. `slots=None` when `llm_profile` is null (`main.py:303-307`).
- `R-TEN-05`: pass. The `api` service gets only `DATABASE_URL` with the `app` role, no `DATABASE_URL_MAINTENANCE`/`DATABASE_URL_ADMIN`/`MAINTENANCE_DB_PASSWORD` (`docker-compose.yml` api block); `get_providers` uses `Settings.database_url` (`main.py:62-68`).
- Tenant isolation: pass. The route uses `tenant_connection` (RLS via `set_tenant`); the conversation check filters by `tenant_id` and `visitor_id` (`main.py:266`); `test_a_conversation_of_another_visitor_is_not_found` and `test_conversation_of_same_visitor_on_another_tenant_is_not_found` pass.

**D-025 points.**
1. Optional threshold: pass. `retrieval_min_similarity: float | None`, blank → `None`, bounded -1..1 (`config.py:20-32`); tenant without chunks refused without a model call.
2. 422 before any provider call (empty/blank, too long, NUL): pass (`main.py:206-213, 261`). Lone surrogates: minor 1.
3. 200 for every outcome: pass.
4. Usage: pass. `_summarize_usage` sums reported tokens (`None` when none), adds the embedding cost to every call's cost as `Decimal`, takes the last non-null slot and model (`main.py:216-227`); `test_retry_sums_tokens_and_costs_and_uses_last_slot_and_model` passes.
5. Stored messages: pass for content (one `user`, one `assistant`; text is kept statements joined by `\n`; `retrieved` has `chunk_id`, `document_id`, `page`, `similarity`, `score`). The commit timing is major 1; `retrieved` on a threshold refusal is minor 3.
6. JSON logs, no question or answer text: pass. The single INFO line carries outcome, latency, slot, tokens and cost only (`main.py:368-377`); provider warnings name the slot and status, never the prompt or output.
7. Worker loop: pass. `run_worker` calls `recover_interrupted` once, loops `run_once`, waits with `stop.wait(poll_seconds)` only when idle or after an exception, logs exceptions with `logger.exception` (`ingest.py:308-331`); not started by the API.

**Checks on what the diff should not contain.** No unrelated code changes (the PLAN, decisions and T-025 status edits are the writer's/orchestrator's). No secrets: the tests use fixed test strings and Turnstile's published test secret. No new dependency (`pyproject.toml` and `uv.lock` untouched; the tests import only stdlib, pytest, fastapi, pydantic, psycopg). No hard-coded limits: question length and retrieval keys come from `Settings`, slots and the embedding model from `ProviderSettings`; the compose defaults repeat architecture section 9 as spec item 6 asks. No model output rendered as HTML (JSON only).

**Findings.**
1. **major** — The exchange is committed after the `200` has been sent. `tenant_connection` (`main.py:187-200`) commits when its `with psycopg.connect(...)` block exits after `yield`, and in FastAPI 0.165.1 the exit code of a `yield` dependency (default `scope="request"`) runs after the response is sent. Reproduced in a scratch app with the installed FastAPI: a `yield` dependency whose exit raises still returns `200` (call order `['route', 'dep-exit']`). Consequences: if the commit fails, the visitor gets a `conversation_id` and usage for an exchange that was never stored (`R-ABU-09`, D-025 point 5, spec item 3 "committed with the conversation" before "Return 200"), and a client that sends the follow-up as soon as it reads the answer can race the commit and get `404` for its own conversation. No test can see it because `TestClient` waits for the dependency exit. Expected: commit inside the route before building the response (for example `connection.commit()` after the inserts, or `Depends(tenant_connection, scope="function")` for this route), plus a test that a failing commit does not return `200`.
2. **minor** — Uvicorn's own loggers (`uvicorn.error`, `uvicorn.access`) have `propagate=False` and their own handlers, so access lines and the "Exception in ASGI application" traceback of a failed question stay plain text without `tenant_id` (`Dockerfile` runs plain `uvicorn app.main:app`). Spec item 4 only asked for the root logger, so this is a follow-up for the writer (for example a `--log-config` or routing those loggers to `JsonFormatter`), not a defect of this implementation.
3. **minor** — A question holding a lone UTF-16 surrogate (JSON `"\ud800"`) passes validation: Python's JSON parser accepts it and the pydantic `str` field keeps it (checked in a scratch app). The route then calls `embed_query` and fails later when psycopg encodes the text as UTF-8, giving a `500` after a possible paid embedding call, with nothing stored. D-025 point 2 does not list this case; proposed for the writer to add to D-025 point 2.
4. **minor** — On a threshold refusal the route stores the retrieved hits in `retrieved` (`main.py:316-325`, and the implementer's `test_below_threshold_refusal_stores_retrieved_and_returns_related`), although D-025 point 5 says `retrieved` lists "each chunk sent" and none is sent in that case. Useful for T-028, but the Handoff says "Deviations: None". The writer should confirm the behavior in D-025 or ask for it to be removed.

Verdict: changes-requested

### Review round 2

Reviewer: Claude Code, new session, 2026-12-09. Reviewed `git diff 757bcb4...HEAD` (rework fc095cf) in the context of `git diff main...HEAD`.

**Verification (run by the reviewer).**
- `apps/api`: `uv run ruff check .` → `All checks passed!`
- `apps/api`: `uv run ruff format --check .` → `50 files already formatted`
- `apps/api`: `uv run --env-file ../../.env pytest -q -p no:cacheprovider` (Postgres up) →
  ```
  .......................                                                  [100%]
  ============================== warnings summary ===============================
  .venv\Lib\site-packages\fastapi\telemetry\_api.py:10: DeprecationWarning: The opentelemetry._logs module is deprecated ...
  741 passed, 2 skipped, 1 warning in 29.64s
  ```
  One more test than round 1 (the new commit test); the two skips are `tests/test_answer_live.py`.
- Mutation check: with only the `connection.commit()` line removed from `main.py` (file restored afterwards, `git status` clean), `pytest tests/test_messages_db.py::test_a_failing_commit_does_not_return_200_and_stores_nothing` fails for the right reason:
  ```
  >       assert response.status_code == 500
  E       assert 200 == 500
  tests\test_messages_db.py:533: AssertionError
  1 failed, 1 warning in 1.03s
  ```

**Major finding 1 (commit after the 200): pass.**
- `main.py:367-368`: `connection.commit()` now runs inside `create_message` right after the conversation and both message inserts, before the INFO log and before `MessageResponse` is built. Every outcome that stores messages (`limit_reached`, `error` on the embedding, `refused` with no hit or below the threshold, and every `generate_answer`/`verify` outcome) falls through to the same insert block, so all of them commit before the response. The paths that store nothing (`401`, `404`, `422`) raise before any insert, and `tenant_connection`'s `with psycopg.connect(...)` rolls back on the exception. After a successful commit the connection is idle, so the `with` exit is a no-op commit and a close; no query runs after the commit, so the transaction-scoped tenant setting is not needed again.
- `tests/test_messages_db.py:489-542`: the new test uses the real Postgres, makes the commit fail once the answer model has been called, and asserts `500`, no `question handled` log line, and unchanged `conversation` and `message` counts. The mutation check above shows it catches the original defect.

**Regressions and unrelated changes.** None. The rework touches only `main.py` (two lines), `test_messages_db.py` (an optional `raise_server_exceptions` argument on the existing `api` helper, default unchanged, and the new test), and the task file and PLAN status. No acceptance test changed, no new dependency, no hard-coded limit, no secret. The full suite passes.

**New findings.** None. Minors 2, 3 and 4 of round 1 remain open as writer follow-ups (uvicorn loggers, lone surrogates in D-025 point 2, `retrieved` on a threshold refusal in D-025 point 5); they do not send the task back.

Verdict: approved
