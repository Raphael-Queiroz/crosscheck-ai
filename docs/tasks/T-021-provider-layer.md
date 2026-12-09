# T-021 — Provider layer: slots, rotation, cooldown, paid caps, embeddings

- **Status:** ready-for-review
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-021-provider-layer`
- **Rework rounds:** 0
- **Depends on:** T-010 (`usage_counter`, `tenant.llm_profile`)

## Spec (writer)

**Goal.** One module calls every AI provider the product uses: answer generation over a list of slots, with turns, cooldowns, a daily-quota rest, a paid fallback inside two spending caps and pinning, plus embeddings with the free key for questions and the paid key for indexing. Later tasks (T-022 indexing, T-026 messages, T-028 evaluation) call it and never talk HTTP to a provider themselves. The task also smoke-tests a third free answer provider.

**Requirements covered.**
- `R-LLM-01` to `R-LLM-06` — the whole requirements.
- `R-ABU-08` — the answer output limit only (`ANSWER_MAX_OUTPUT_TOKENS` or the slot's `max_output_tokens`). The question length limit is T-026.
- Owner pending items from `docs/PLAN.md` (M2 note) and `docs/spec/provider-limits.md` ("Notes for later tasks"): reasoning parameters and output limit per slot; a slot rests until its provider's quota resets when the daily quota is exhausted; a third free answer provider is smoke-tested.

**Read first.**
- `docs/spec/architecture.md` section 7 (provider layer) and section 9 (keys).
- `docs/decisions.md` `D-016`, `D-017` and `D-021` (added with this spec: two new keys, UTC day, fallback rest).
- `docs/spec/provider-limits.md`, all of it: slots, reasoning settings, prices, the daily-quota note, the candidate list under "Models seen and not used".
- `apps/api/app/migrations/0001_initial.sql`: `usage_counter` and `tenant.llm_profile`.
- `apps/api/app/turnstile.py`: how the API calls HTTP today (standard library, fail closed, never log a secret).

**What to build.**

1. **`apps/api/app/providers.py`** (new). No new dependency: HTTP goes through `urllib.request`, like `turnstile.py`.
   - `Slot` (pydantic): `name`, `base_url`, `model`, `api_key_env`, `paid: bool`, `price_in`, `price_out` (USD per million tokens, not negative), `reasoning_params: dict = {}`, `max_output_tokens: int | None` (positive). `reasoning_params` may not contain `model`, `messages`, `max_tokens`, `max_completion_tokens`, `response_format`, `stream` or `n`.
   - `ProviderSettings(BaseSettings)`, separate from the API's `Settings` so the existing app and its tests do not need provider keys. Fields: `llm_slots: list[Slot]` (JSON, at least one, unique names), `llm_pin_slot: str | None = None` (must name a slot of `llm_slots`), `llm_slot_cooldown_seconds`, `llm_request_timeout_seconds`, `answer_max_output_tokens = 600`, `paid_daily_cap_usd = 0.50`, `paid_max_request_usd = 0.01`, `embed_base_url`, `embed_model`, `embed_dim = 768`, `embed_batch_size = 50` (1 to 100), `embed_paid_price_in`, `embed_free_texts_per_minute = 90`, `global_embed_calls_per_day = 700`. Defaults are the values of architecture section 9; keys without a value there have no default. Numbers must be positive (caps and prices not negative).
   - API keys are read at call time from `ProviderLayer.environ` (default `os.environ`) under the slot's `api_key_env`, and `EMBED_API_KEY` / `EMBED_PAID_API_KEY`. A key value never appears in a log line, an exception message or a returned object.
   - `HttpResponse(status, headers, body: bytes)` with lower-case header names; `TransportError` for network failures and timeouts. A transport is `transport(url, headers, body: dict, timeout) -> HttpResponse`; the default one posts JSON with `urllib`.
   - **Usage store.** `PgUsageStore(connect)` over `usage_counter`, where `connect()` returns a new psycopg connection context. Money is counted in whole micro-dollars, rounded up. The day is the UTC day. Methods: `paid_spent_micro_usd(now)`, `reserve_paid(micro_usd, cap_micro_usd, now) -> bool` (adds only if the day's total stays within the cap, atomically under concurrent callers), `adjust_paid(delta_micro_usd, now)`, `reserve_free_embed(texts, per_day, per_minute, now) -> bool` (adds only if both today's texts and the texts of the last 60 seconds stay within their limits, atomically). Rows older than the windows may stay; cleanup is T-043.
   - `ProviderLayer(settings, store, transport=…, now=…, environ=os.environ)` with `now()` returning an aware UTC datetime. Cooldown and rest state live in the process (one API process, architecture section 8); the paid spend and free-key counts live in Postgres.
   - **`generate(messages, schema, slots=None) -> Generation`**. `Generation`: `outcome` (`ok`, `limit_reached` or `error`), `slot`, `model`, `content` (the raw message text; parsing and validation are T-024), `tokens_in`, `tokens_out`, `cost_usd`, `latency_ms`.
     - Request: `POST {base_url}/chat/completions`, `Authorization: Bearer <key>`, body `model`, `messages`, `response_format` = `{"type": "json_schema", "json_schema": {"name": "crosscheck_answer", "strict": true, "schema": schema}}`, `max_tokens` = the slot's `max_output_tokens` or `answer_max_output_tokens`, then the slot's `reasoning_params` merged in. Timeout `llm_request_timeout_seconds`.
     - Slots: `slots` when given (a tenant profile, below), otherwise `llm_slots`. With `llm_pin_slot` set and `slots` not given, only the pinned slot is tried, paid or free, with no fallback.
     - Turns: each request starts at the next free slot in turn (a, b, a, b …) and tries the free slots that are not resting, in order.
     - HTTP 429, 5xx or `TransportError`: the slot rests and the same request moves on. A 429 whose body says a daily quota is exhausted (Groq "per day (TPD)" / "(RPD)", Google `quotaId` with `PerDay`) rests until the reset the provider reports (`retry-after`, Groq "try again in 1h2m3.5s", Google `retryDelay`; the latest of them), else until the next 00:00 UTC; never less than the cooldown. Every other rest lasts `llm_slot_cooldown_seconds`.
     - Any other non-200 answer, or a 200 without a message: the request moves on and the slot does not rest. A slot whose key is missing from `environ` is skipped.
     - Paid slots are tried, in list order, only when every free slot is resting. Before the call, the worst-case cost (input estimated at 4 characters per token over the message texts and the schema, the T-002 rule, plus the full output limit at `price_out`) must be within `paid_max_request_usd` and must be reserved within `paid_daily_cap_usd`; otherwise `limit_reached` with no call. After the call the reservation is corrected to the cost from the reported `usage`, released if the call failed, and kept as it is if `usage` is missing.
     - Outcome: `ok` on the first success; otherwise `limit_reached` when no slot could be tried or every attempt failed on a rate limit or a cap; otherwise `error`.
   - **`embed_query(text) -> EmbedResult(vector, key, cost_usd)`**, `key` is `free` or `paid`. The free key is used when `reserve_free_embed(1, global_embed_calls_per_day, embed_free_texts_per_minute)` succeeds; on a 429, 5xx or `TransportError` from the free key, or when the reservation fails, the paid key is used at once (no waiting). Paid embedding cost counts toward the caps like paid answers, at `embed_paid_price_in`. `LimitReached` when a cap blocks; `ProviderError` when the paid key fails.
   - **`embed_documents(texts) -> list[list[float]]`**: paid key only, batches of at most `embed_batch_size`, each batch reserved within the caps before its call. `LimitReached` or `ProviderError` as above.
   - Every embedding request: `POST {embed_base_url}/embeddings`, body `{"model": embed_model, "input": [...], "dimensions": embed_dim}`. Vectors are returned in input order (sorted by `index`). A response with the wrong number of vectors or a vector whose length is not `embed_dim` raises `ProviderError`.
   - **`slots_for_profile(llm_profile, settings) -> list[Slot]`**: `None` gives `settings.llm_slots`; otherwise the profile is a list of slot objects, validated like `llm_slots` (`R-LLM-06`).
2. **`.env.example`**: every `ProviderSettings` key, plus `EMBED_API_KEY`, `EMBED_PAID_API_KEY` and the slot key variables of `provider-limits.md`, without values, each with a one-line comment.
3. **`docs/spec/architecture.md` section 9 and `docs/decisions.md`**: done by the writer with this spec (`D-021`).
4. **Third free answer provider (owner pending item).** AGY adds candidate slots to `spikes/provider_smoke.py` (see Spec check / sub-step below); the orchestrator runs it with `--max-paid 0` and writes the result into `docs/spec/provider-limits.md` (kept or dropped, with the measured rows). A kept candidate is added to the documented slot list; nothing is added to code.

**Sub-step for AGY (third provider smoke script).** In `spikes/provider_smoke.py` only: add answer slots `free-openrouter-muse` (`meta/muse-ember-1.1:free`) and `free-openrouter-particle` (`particle-ai/particle-1:free`), both on `https://openrouter.ai/api/v1` with `OPENROUTER_API_KEY`, `paid=False`, `rpm=20`, `tpm=None`, `runs=5`, `reasoning_params={"reasoning": {"effort": "low"}}`. Change nothing else in the script. AGY does not run it (it uses real keys). From the repo root, `uv --directory apps/api run ruff check ../../spikes/provider_smoke.py` and `uv --directory apps/api run ruff format --check ../../spikes/provider_smoke.py` must pass.

**Acceptance tests.** Committed on the branch before implementation.
- `apps/api/tests/test_providers.py` (no Postgres; uses `tests/provider_fakes.py`: scripted transport, clock, in-memory store with the `PgUsageStore` contract):
  - `R-LLM-01`: `test_slots_come_from_configuration_and_none_is_hard_coded`, `test_request_is_an_openai_chat_completion_with_schema_and_slot_settings`, `test_reasoning_params_cannot_override_the_request`, `test_slot_names_must_be_unique_and_the_list_not_empty`, `test_slot_with_missing_key_is_skipped_and_the_key_name_is_not_a_value`.
  - `R-ABU-08`: `test_output_limit_defaults_to_answer_max_output_tokens`, and `max_tokens` in the request test above.
  - `R-LLM-02`: `test_free_slots_take_turns_per_request`, `test_rate_limited_or_failing_slot_cools_down_and_the_request_moves_on` (429, 500, 503), `test_network_error_cools_the_slot_down`, `test_other_client_error_moves_on_without_cooling_down`, `test_minute_limit_rests_only_for_the_cooldown`, `test_daily_quota_rests_until_the_reset_the_provider_reports` (Groq, Google), `test_daily_quota_without_a_reported_reset_rests_until_midnight_utc`, `test_every_slot_rate_limited_is_limit_reached`, `test_failure_that_is_not_a_limit_is_error`.
  - `R-LLM-03`: `test_paid_slot_is_not_used_while_a_free_slot_is_available`, `test_paid_slot_is_used_when_every_free_slot_is_cooling_down_and_its_cost_is_recorded`, `test_paid_request_above_the_per_request_cap_is_limit_reached_without_a_call`, `test_paid_request_above_the_daily_cap_is_limit_reached_without_a_call`, `test_failed_paid_call_releases_its_reservation`, `test_paid_call_without_reported_usage_keeps_its_reserved_estimate`.
  - `R-LLM-04`: `test_pinned_slot_is_the_only_one_used`, `test_pinned_slot_gets_no_fallback_when_it_is_limited`, `test_pinned_paid_slot_still_obeys_the_caps`, `test_pin_must_name_a_configured_slot`.
  - `R-LLM-05`: `test_question_embedding_uses_the_free_key_first`, `test_question_embedding_moves_to_the_paid_key_when_the_free_key_fails` (429, 503), `…_at_the_daily_free_ceiling`, `…_at_the_per_minute_free_ceiling`, `test_indexing_uses_only_the_paid_key_in_batches_and_keeps_the_order`, `test_indexing_cost_counts_toward_the_daily_cap`, `test_indexing_spend_is_recorded`, `test_embedding_of_the_wrong_size_is_an_error`.
  - `R-LLM-06`: `test_absent_tenant_profile_uses_the_global_slots`, `test_tenant_profile_replaces_the_global_slots`.
- `apps/api/tests/test_providers_db.py` (Postgres, runs as the `app` role):
  - `R-LLM-06`: `test_tenant_has_an_optional_provider_profile_column`.
  - `R-LLM-03`, `R-LLM-05` counters: `test_paid_reservation_respects_the_cap`, `test_paid_reservations_never_exceed_the_cap_under_concurrency`, `test_paid_adjustment_corrects_a_reservation`, `test_paid_spend_starts_again_each_utc_day`, `test_free_embedding_minute_window_counts_the_last_60_seconds`, `test_free_embedding_daily_ceiling_starts_again_each_utc_day`.
  - `test_every_provider_setting_is_listed_in_env_example`.

The writer ran them before implementation: both files fail at collection with `ModuleNotFoundError: No module named 'app.providers'`, the expected reason.

**Verification.** From `apps/api`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run --env-file ../../.env pytest` with Postgres up (`docker compose up -d db`). Also from `apps/api`: `uv run ruff check ../../spikes/provider_smoke.py`. No test calls a real provider.

**Paid spending.** None planned. Tests use stubs; the smoke run uses `--max-paid 0`. Any paid call needs the owner told the estimate first and a row in the M2 spending table in the same commit.

**Out of scope.**
- Judges (`JUDGE_SLOTS`) and their calls: T-028 reuses `Slot` and the transport.
- `GLOBAL_LLM_CALLS_PER_DAY` and the other global ceilings and their order (T-041); the question limits (T-026, T-040).
- Parsing or validating the model's answer (T-024, T-025), prompts, retrieval.
- Setting a real `LLM_SLOTS` value in `.env` or on the server (owner, before T-026/T-027).
- Cleanup of old `usage_counter` rows (T-043).

## Spec check (implementer, before any code)

No questions. The implementer is also the spec author on this critical task, so this check catches little; the independent read is AGY's review.

## Sub-step: third provider smoke script (AGY)

- Changed `spikes/provider_smoke.py` lines 109–132 (`SLOTS`): added answer slots `free-openrouter-muse` (`meta/muse-ember-1.1:free`) and `free-openrouter-particle` (`particle-ai/particle-1:free`), both on `https://openrouter.ai/api/v1` with `OPENROUTER_API_KEY`, `paid=False`, `rpm=20`, `tpm=None`, `runs=5`, `reasoning_params={"reasoning": {"effort": "low"}}`. Nothing else changed; script was not run.
- Verification:
  ```text
  $ uv --directory apps/api run ruff check ../../spikes/provider_smoke.py
  All checks passed!

  $ uv --directory apps/api run ruff format --check ../../spikes/provider_smoke.py
  1 file already formatted
  ```

## Handoff (implementer)

**What changed.**
- `apps/api/app/providers.py` (new): `Slot`, `ProviderSettings`, `slots_for_profile`, `HttpResponse`, `TransportError`, `urllib_transport`, `PgUsageStore`, `ProviderLayer` (`generate`, `embed_query`, `embed_documents`), `Generation`, `EmbedResult`, `LimitReached`, `ProviderError`.
- `apps/api/tests/test_providers_unit.py` (new, implementer): urllib transport (JSON post, HTTP errors as responses, network errors without details), blank pin, slots from JSON env, invalid tenant profiles, negative prices, 200 without a message, Groq wait parsing, daily rest never under the cooldown, paid slot rate-limited, embedding branches (no free key, free 400, no paid key, failed paid release, unreadable response, per-request cap, empty input).
- `apps/api/pyproject.toml`: `[tool.ruff.lint.isort] known-first-party = ["app"]`, so test imports keep their order before and after a new `app` module exists (the T-020 spec check hit this).
- `.env.example`: provider keys with one-line comments, no values.
- `spikes/provider_smoke.py`: two candidate slots (AGY sub-step). `docs/spec/provider-limits.md`: third-provider results.

**Verification output.** From `apps/api`, Postgres up:
```
$ uv run --env-file ../../.env pytest -q tests/test_providers.py tests/test_providers_db.py tests/test_providers_unit.py tests/test_env_example.py
77 passed in 1.19s
$ uv run --env-file ../../.env pytest -q
369 passed, 1 warning in 7.95s
$ uv run ruff check .
All checks passed!
$ uv run ruff format --check .
30 files already formatted
$ uv run ruff check ../../spikes/provider_smoke.py
All checks passed!
```
Third-provider smoke (orchestrator, `--max-paid 0`): `Paid-key requests sent: 0 / 0`; table in `docs/spec/provider-limits.md`, "Third free provider candidates".

**Deviations from the spec.** `slots_for_profile` raises `ValueError` for an empty or duplicate-name profile (pydantic's `ValidationError` for field errors, which is a `ValueError` too). Nothing else.

**Notes.**
- Look first at the spending path: `ProviderLayer._attempt` (reserve before the call, correct or release after) and `PgUsageStore.reserve_paid` (single `INSERT … ON CONFLICT … WHERE` statement). The correction after a call may push the day's total a little above the cap when the real usage exceeds the estimate; the estimate counts the full output limit, so for answers this only happens if the provider bills more output than `max_tokens`. For embeddings the estimate is 4 characters per token.
- The free-key minute window uses one-second buckets and counts buckets newer than 61 seconds, so it can only be stricter than 60 s, never looser.
- Rest state is per process and is lost on restart: after a restart a resting slot is tried once more and rests again.
- Daily-quota detection reads the error text (`per day`, `perday`, `daily`). Formats come from the providers' documented errors, not from a real exhausted quota.
- Paid calls in this task: none.


## Review (reviewer)
