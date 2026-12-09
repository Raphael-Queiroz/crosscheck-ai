# T-026 — Messages route, logging and usage

- **Status:** in-progress
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-026-messages-route`
- **Rework rounds:** 0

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

## Review (reviewer)
