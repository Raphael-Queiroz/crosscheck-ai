# T-021 — Provider layer: slots, rotation, cooldown, paid caps, embeddings

- **Status:** done
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** Claude Code
- **Reviewer:** AGY
- **Branch:** `feat/T-021-provider-layer`
- **Rework rounds:** 1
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


**Rework round 1 (answers the AGY review, round 1).**
- `blocker` paid embedding reservation leak: `_paid_embed` now releases the reservation on every failure, including `ProviderError` from HTTP 4xx, unreadable JSON and wrong count or size. Test: `test_every_failed_paid_embedding_releases_its_reservation` (400, 401, bad JSON, wrong size).
- `major` rest from pre-call time: `_attempt` keeps the pre-call `now` only for spend (reservation, release and correction stay on one UTC day) and starts every rest from `self.now()` after the call ended. Test: `test_rest_starts_when_a_slow_call_ends_and_the_paid_slot_takes_over` (timeout and slow 503 lasting the whole cooldown: full rest, paid fallback used).
- `major` malformed usage and absurd waits: `_token_counts` accepts only a dict whose counts are non-negative ints that are not bool, otherwise usage counts as missing and the paid call keeps its reserved estimate (answers and embeddings); waits must be finite, and a wait too large for a date falls back to 00:00 UTC; every failure path releases the paid reservation before computing the rest. Tests: `test_malformed_usage_keeps_the_reserved_estimate` (string, list, bool, negative), `test_malformed_embedding_usage_keeps_the_reserved_estimate`, `test_absurd_reported_wait_falls_back_to_midnight_and_releases_the_reservation` (inf, nan, 1e20).
- `minor` infinite floats: every float setting and slot price has `allow_inf_nan=False`. Tests: `test_infinite_settings_are_refused`, `test_infinite_slot_price_is_refused`.
- `minor` `HTTPError` is closed after its body is read; free-key `TransportError` fallback now has `test_question_embedding_moves_to_the_paid_key_when_the_free_key_gives_no_answer`.
- Not changed: rest state keyed by slot name (Stage 1 never sets a tenant profile, `R-LLM-06`; noted for Stage 2), and a free-slot failure followed by a paid-cap block stays `error`, as the spec's outcome rule says.
- The new tests were run against the round-1 module first: 18 of them failed there, so they reproduce the findings.

Verification after rework, from `apps/api` with Postgres up:
```
$ uv run --env-file ../../.env pytest -q
390 passed, 1 warning in 7.77s
$ uv run ruff check .
All checks passed!
$ uv run ruff format --check .
30 files already formatted
```

## Review (reviewer)

Round 1, on commit `9f9924a` (spec and acceptance tests `7028604`..`ba685fa`, base `b27cd4d`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-01` | pass | One OpenAI-compatible interface (`apps/api/app/providers.py:308-485`) over `urllib.request` (`:125-145`) with no hard-coded provider URLs, models, or keys. `Slot` (`:41-58`) and `ProviderSettings` (`:70-98`) load slots from configuration and reject all 7 `RESERVED_REQUEST_KEYS` (`:24-26, 52-58`), empty slot lists, and duplicate names (`:61-67`). Keys are read from `environ` at call time (`:400, 493, 515`) and never logged, returned, or chained on `TransportError` (`:145`). All `R-LLM-01` acceptance and unit tests pass locally. |
| `R-LLM-02` | fail | Free-slot turn rotation (`:384-388`), 429/5xx/`TransportError` cooldown, non-cooling fallback on 4xx/unusable 200 (`:453-464`), `max(until, current)` rest preservation (`:334-337`), and Groq/Google daily-quota rest parsing (`:283-303, 342-352`) pass all acceptance tests on instant fake clocks. Fails on Findings 2 and 3 (`major`): `_attempt` (`:397, 438, 445, 450`) anchors cooldown and daily-quota rest to pre-call `now` instead of post-call time (so a timeout or slow failure shortens or completely eliminates the `LLM_SLOT_COOLDOWN_SECONDS` cooldown — confirmed by Probe 2), and non-finite/huge `retry-after`/wait values (`:290-302, 349`) or non-dict `usage` (`:458, 466`) raise unhandled `OverflowError` / `AttributeError` instead of moving on (confirmed by Probes 3 and 5). |
| `R-LLM-03` | fail | Pre-call worst-case cost estimation (`:418-422, 518-520`), per-request and daily cap checks (`:354-362`), UTC-day `PgUsageStore.reserve_paid` via atomic `INSERT … ON CONFLICT … WHERE` (`:179-193`), and post-call adjustment on valid usage pass all acceptance tests (DB concurrency/cap tests judged from implementer's PG 18 run + local SQL spy). Fails on Finding 1 (`blocker`), Finding 2 (`major`), and Finding 3 (`major`): `_paid_embed` (`:521-525`) leaks paid reservations when `_embed_call` raises `ProviderError` (HTTP 4xx, unreadable JSON, wrong vector size/count — Probe 1); pre-call `now` on a slow free-slot timeout leaves `_is_resting` false at `:389` so paid fallback is skipped (Probe 2); `bool` or negative token counts in `usage` (`:467, 553`) release the paid reservation down to `0` instead of keeping the reserved estimate (Probe 4); and an `OverflowError` at `:445` runs before `release()` at `:446`, leaking a paid slot's reservation. |
| `R-LLM-04` | pass | `llm_pin_slot` (`:74, 88-98`) coerces blank strings to `None`, rejects names absent from `llm_slots`, restricts `generate()` to the pinned slot alone when `slots is None` (`:370, 381-382`) with no fallback, and still enforces both paid caps when a paid slot is pinned. All `R-LLM-04` acceptance and unit tests pass locally. |
| `R-LLM-05` | fail | Single embedding model with explicit `dimensions: embed_dim` (`:537`), free key first for `embed_query` (`:489-503`) with immediate paid fallback on 429/5xx/`TransportError` or daily/60-second ceiling exhaustion (`PgUsageStore.reserve_free_embed`, `:205-233`, serialized via `pg_advisory_xact_lock`, exact 61-second floor over 1-second buckets), and paid-only batched `embed_documents` (`:505-512`) preserving `index` order and checking vector count and length (`:546-551`). All `R-LLM-05` acceptance tests pass locally (DB tests judged from implementer's PG 18 run + local SQL spy). Fails on Finding 1 (`blocker`) and Finding 3 (`major`): `_paid_embed` (`:521-525`) leaks paid reservations on every `ProviderError` from `_embed_call`, and `_embed_call` (`:552-553`) crashes with `AttributeError` on non-dict `usage` and accepts `bool`/negative `prompt_tokens`. |
| `R-LLM-06` | pass | `slots_for_profile` (`:101-105`) returns `settings.llm_slots` when `llm_profile is None` and otherwise validates a non-empty unique-name `list[Slot]`; `generate(..., slots=...)` replaces global slots and ignores `llm_pin_slot` (`:369-370`); `tenant.llm_profile` is nullable `jsonb` (`apps/api/app/migrations/0001_initial.sql:16`, tested in `tests/test_providers_db.py:24-31`). Non-DB tests pass locally; schema test passed in implementer's PG 18 run. |
| `R-ABU-08` (answer output limit) | pass | `max_tokens = slot.max_output_tokens or self.settings.answer_max_output_tokens` (`:405, 413`), defaulting to positive `answer_max_output_tokens` (600) unless overridden by positive `slot.max_output_tokens` (`:50`), and `reasoning_params` cannot override `max_tokens` or `max_completion_tokens` (`:24-26, 52-58`). Acceptance tests pass locally. |
| `R-OPS-04` & `D-021` (`.env.example`, config separation) | pass | All 14 `ProviderSettings` keys plus `EMBED_API_KEY`, `EMBED_PAID_API_KEY`, and the 4 slot key variables of `provider-limits.md` (`GEMINI_FREE_API_KEY`, `GEMINI_PAID_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`) appear in `.env.example:21-72` with comments and no values (`test_every_provider_setting_is_listed_in_env_example` and `test_every_setting_is_listed` pass locally). `ProviderSettings` is separate from `app.config.Settings` and verified locally to load cleanly alongside unrelated env vars (`DATABASE_URL`, `SESSION_SECRET`). No hard-coded limits in code. |
| Owner pending items (per-slot reasoning/output, daily-quota rest, third free provider) | pass (subject to `R-LLM-02` findings above) | `Slot` supports per-slot `reasoning_params` and `max_output_tokens`; `spikes/provider_smoke.py:109-132` adds only `free-openrouter-muse` and `free-openrouter-particle` (ruff check & format clean); `docs/spec/provider-limits.md:23-35` records the `--max-paid 0` measurements and leaves adding `free-openrouter-muse` / recomputing `GLOBAL_LLM_CALLS_PER_DAY` to an owner gate, with nothing added to code. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git show --stat 7028604 9c8d421 602ba99 ba685fa 9f9924a`, and `git diff 602ba99..HEAD -- apps/api/tests/test_providers.py apps/api/tests/test_providers_db.py apps/api/tests/provider_fakes.py`: no acceptance test was modified, deleted, skipped, or weakened by the implementation commit `9f9924a`; no secrets in Git or `.env.example`; no new dependencies (`apps/api/pyproject.toml` only added `[tool.ruff.lint.isort] known-first-party = ["app"]` in writer commit `7028604`, and `uv.lock` is untouched); `docs/spec/architecture.md` and `docs/decisions.md` were edited only by the writer in `7028604` (`D-021`), and `docs/spec/provider-limits.md` was updated with the third-provider smoke results per Spec item 4; no hard-coded limits or provider names/URLs in `apps/api/app/providers.py`; no HTML rendering; `R-TEN-05` static checks in `tests/test_isolation.py` still pass.

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
30 files already formatted

repo root> uv --directory apps/api run ruff check ../../spikes/provider_smoke.py
All checks passed!

repo root> uv --directory apps/api run ruff format --check ../../spikes/provider_smoke.py
1 file already formatted

repo root> uv --directory apps/api run pytest tests/test_providers.py tests/test_providers_unit.py tests/test_env_example.py -v
69 passed in 0.33s

repo root> uv --directory apps/api run pytest tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example -v
1 passed in 0.19s

repo root> uv --directory apps/api run pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.37s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv --directory apps/api run pytest -q
281 passed, 1 warning, 88 errors in 2.92s
(all 88 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 281 + 88 = 369 total tests, matching the implementer's PG 18 run)

# Direct reviewer probes against app.providers:
Probe 1 (http_400): leaked_micro_usd=188
Probe 1 (http_401): leaked_micro_usd=188
Probe 1 (bad_json): leaked_micro_usd=188
Probe 1 (wrong_dim): leaked_micro_usd=188
Probe 2 (slow timeout): outcome=error, slot_a_resting=False, hosts=['a.example']
Probe 3 (chat_usage_str): RAISED AttributeError: 'str' object has no attribute 'get'
Probe 4 (bool usage): tokens_in=False (type=bool), cost=0.0, spent=0
Probe 4 (neg usage): tokens_in=-500, cost=0.0, spent=0
Probe 5 (retry-after=inf): RAISED OverflowError: cannot convert float infinity to integer
Probe 5 (retry-after=1e20): RAISED OverflowError: Python int too large to convert to C int
Probe 6 (slot_price_inf / cap_inf / cooldown_inf): ACCEPTED
Probe 7 (free 500 + paid cap): outcome=error, hosts=['a.example']
Env load with unrelated vars / PgUsageStore SQL spy (UTC conversion, advisory lock, 61s floor) / all 7 RESERVED_REQUEST_KEYS / _micro rounding: OK
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. The 7 Postgres tests in `apps/api/tests/test_providers_db.py` (88 DB tests total; `369 passed in 7.95s` in the handoff) and the live `--max-paid 0` third-provider smoke run were judged from the implementer's handoff output, corroborated locally by the exact test count (`281 + 88 = 369`) and the `PgUsageStore` SQL spy probe; GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.**
- `blocker` — `_paid_embed` leaks paid spending-cap reservations whenever `_embed_call` raises `ProviderError` (`apps/api/app/providers.py:521-525`). `_embed_call` (`:542-551`) raises `ProviderError` on every non-200 status other than 429/5xx (HTTP 400, 401, 403, 404), on unreadable JSON/missing keys, and on wrong vector count or dimension, but `_paid_embed` only catches `(_Unavailable, TransportError)`. Any `ProviderError` therefore skips `self.store.adjust_paid(-reserved, now)` and permanently deducts `reserved` from `PAID_DAILY_CAP_USD` for the UTC day (Probe 1: `leaked_micro_usd=188` on HTTP 400, HTTP 401, bad JSON, and wrong dim), violating the spec requirement ("released if the call failed", "Paid embedding cost counts toward the caps like paid answers", `R-LLM-03`/`R-LLM-05`/`D-021`) and inconsistent with `_attempt` (`:461-464`). `test_failed_paid_embedding_releases_its_reservation` (`apps/api/tests/test_providers_unit.py:213-222`) only tested HTTP 503 (`_Unavailable`), missing the `ProviderError` path. Rework: release the reservation in `_paid_embed` on `ProviderError` as well (re-raising `ProviderError`), and add unit tests covering HTTP 4xx and unreadable/wrong-size embedding failures.
- `major` — Cooldown and daily-quota rest deadlines are computed from pre-call `now` instead of post-call time (`apps/api/app/providers.py:397, 438, 445, 450`). `_attempt` captures `now = self.now()` before `self.transport(...)`, then passes that same `now` to `_cooldown_end(now)` and `_rate_limit_end(response, now)` after the call fails or times out. A slow 504/429 or a timeout lasting `llm_request_timeout_seconds` shortens the cooldown by the call duration, and when `elapsed >= llm_slot_cooldown_seconds` the slot is not resting at all when `_attempt` returns (Probe 2: after a 60 s timeout with a 60 s cooldown, `_is_resting(slot_a, clock())` is `False`, so `generate()` skips paid fallback at `:389` and returns `error` without calling the paid slot, violating both `R-LLM-02` and `R-LLM-03`). Rework: keep pre-call `now` for `adjust_paid(..., now)` so reservation and release/adjustment stay on the same UTC day across midnight, and call `self.now()` after `self.transport(...)` for `_cooldown_end` and `_rate_limit_end`. Add a unit test whose fake transport advances the clock during a timeout/5xx and verifies both full cooldown duration and paid fallback.
- `major` — Malformed provider `usage` payloads and extreme `retry-after`/wait values cause unhandled crashes (including a reservation leak) or corrupt paid billing (`apps/api/app/providers.py:290-302, 349, 445-446, 458, 466-474, 552-553`):
  1. Non-dict `usage` (e.g., `"usage": "n/a"` or `"usage": [1]`) runs `.get("prompt_tokens")` outside `try` at `:466` and `:552`, raising an uncaught `AttributeError` and skipping `adjust_paid` on paid calls (Probe 3).
  2. `bool` (`True`/`False`) and negative integers pass `isinstance(..., int)` at `:467` and `:553`, storing `bool`/negative token counts and releasing the entire paid reservation down to `0` instead of treating invalid usage as missing and keeping the reserved estimate (Probe 4).
  3. Non-finite (`"inf"`) or huge (`"1e20"`) `retry-after`/wait values pass `_reported_wait_seconds` (`:290-302`) and raise an uncaught `OverflowError` in `now + timedelta(seconds=max(waits))` (`:349`), and because `_rate_limit_end` runs before `release()` at `:445-446`, this also leaks a paid slot's reservation (Probe 5).
  Rework: check `isinstance(usage, dict)`, require `isinstance(v, int) and not isinstance(v, bool) and v >= 0` for reported token counts, guard wait values with `math.isfinite` and safe `timedelta`/datetime bounds (falling back to midnight UTC / cooldown), and release any paid reservation before or regardless of rest computation; add unit tests for each case.
- `minor` — Float configuration fields on `Slot` and `ProviderSettings` (`apps/api/app/providers.py:47-48, 75-76, 78-79, 84`) do not set `allow_inf_nan=False`, so `float("inf")` passes validation (Probe 6) and would later fail with `OverflowError` in `_caps()` or `_cooldown_end()`.
- `minor` — `ProviderLayer._resting_until` (`apps/api/app/providers.py:324, 330-337`) is keyed only by `slot.name`. Harmless in Stage 1 (`R-LLM-06`: "Stage 1 never sets it"), but if Stage 2 enables per-tenant profiles that reuse a slot name, resting one tenant's slot would rest another's.
- `minor` — In `generate()` (`apps/api/app/providers.py:389-394`), if a free slot fails with 500/`TransportError` (`FAILURE`) and the fallback paid slot is then blocked by a paid cap (`LIMIT`), `generate()` returns `outcome="error"` (matching Spec line 44 literally) while the next identical request a second later returns `outcome="limit_reached"` (Probe 7). Noted in case the writer prefers a paid-cap block to report `limit_reached` under `R-LLM-03` on the first request as well.
- `minor` — `urllib_transport` (`apps/api/app/providers.py:136-142`) does not close `HTTPError` (`with error:`) after reading the error body; also `TransportError` fallback from the free key to the paid key in `embed_query` has no dedicated unit test (only 429 and 503 are tested).

**Verdict.** changes-requested

---

Round 2, on commit `059004f`.

**Round 1 findings check.** Verified `git diff 602ba99..HEAD -- apps/api/tests/test_providers.py apps/api/tests/test_providers_db.py apps/api/tests/provider_fakes.py` (empty) and `git show 059004f`: no acceptance test was edited, deleted, skipped, or weakened; rework changes are confined to `apps/api/app/providers.py`, `apps/api/tests/test_providers_unit.py`, `docs/PLAN.md`, and this task file.
- `blocker` (`_paid_embed` reservation leak on `ProviderError`) — **resolved**: `_paid_embed` (`apps/api/app/providers.py:541-543`) now catches `ProviderError`, calls `self.store.adjust_paid(-reserved, now)`, and re-raises. Covered by `test_every_failed_paid_embedding_releases_its_reservation` (`apps/api/tests/test_providers_unit.py:257-274`: HTTP 400, 401, bad JSON, wrong size) and verified locally via Probe 1 (400, 401, 403, bad JSON, JSON list, wrong dim, wrong count, `TransportError` — `0` micro-USD leaked on every path).
- `major` (cooldown and daily-quota rest anchored to pre-call `now`) — **resolved**: `_attempt` (`apps/api/app/providers.py:450-468`) keeps pre-call `now` for `release()` and post-call `adjust_paid(..., now)` (preserving same-UTC-day accounting across midnight) and anchors every rest deadline to post-call `self.now()` (`ended`). Covered by `test_rest_starts_when_a_slow_call_ends_and_the_paid_slot_takes_over` (`apps/api/tests/test_providers_unit.py:277-295`: timeout and slow 503) and verified locally via Probes 2 and 2b (slow timeout, slow 503, slow minute/daily 429 across midnight UTC, and paid-slot failure across midnight UTC releasing on the reservation day while resting from call end).
- `major` (malformed `usage` payloads and extreme `retry-after`/wait values) — **resolved**: `_token_counts` (`apps/api/app/providers.py:281-288`) requires `isinstance(usage, dict)` and plain non-negative ints (`not isinstance(v, bool)`), used by both `_attempt` (`:470-489`) and `_embed_call` (`:562-572`, catching `AttributeError` as well); `_reported_wait_seconds` (`:314`) filters `math.isfinite(wait) and wait > 0`; `_rate_limit_end` (`:359-366`) defaults to 00:00 UTC and catches `OverflowError` on `now + timedelta(seconds=max(waits))`; every failure path in `_attempt` (`:452, 461, 466`) calls `release()` before `_rest(...)`. Covered by `test_malformed_usage_keeps_the_reserved_estimate`, `test_malformed_embedding_usage_keeps_the_reserved_estimate`, and `test_absurd_reported_wait_falls_back_to_midnight_and_releases_the_reservation` (`apps/api/tests/test_providers_unit.py:298-354`), and verified locally via Probes 3–5 (including zero tokens adjusting cleanly to `0`, float tokens keeping the estimate, `8e13` / `999999999999` datetime year-9999 overflow, HTTP-date `retry-after`, and huge Groq/Google wait strings).
- `minor` (infinite/NaN float configuration values) — **resolved**: `allow_inf_nan=False` added to all 7 float fields on `Slot` and `ProviderSettings` (`apps/api/app/providers.py:47-48, 75-76, 78-79, 84`), covered by `test_infinite_settings_are_refused` and `test_infinite_slot_price_is_refused` (`apps/api/tests/test_providers_unit.py:357-367`), and verified for `inf`, `-inf`, and `nan` on all 7 fields in Probe 6.
- `minor` (`HTTPError` cleanup and free-key `TransportError` embedding fallback test) — **resolved**: `urllib_transport` (`apps/api/app/providers.py:142-143`) closes `HTTPError` in `finally` (verified even when `error.read()` raises in Probe 7), and `test_question_embedding_moves_to_the_paid_key_when_the_free_key_gives_no_answer` (`apps/api/tests/test_providers_unit.py:370-379`) covers the `TransportError` fallback branch.
- `minor` (rest keyed by slot name; free-slot failure + paid-cap outcome `error`) — kept intentionally as noted in the Handoff (`R-LLM-06` Stage 1 never sets per-tenant profiles; outcome rule matches Spec line 44 verbatim); non-blocking.

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-01` | pass | One OpenAI-compatible interface (`apps/api/app/providers.py:320-500`) over `urllib.request` (`:125-147`) with no hard-coded provider URLs, models, or keys. `Slot` (`:41-58`) and `ProviderSettings` (`:70-98`) validate slots from configuration, reject all 7 `RESERVED_REQUEST_KEYS` (`:24-26, 52-58`), non-finite floats, empty slot lists, and duplicate names (`:61-67`). Keys are read from `environ` at call time (`:414, 508, 530`) and never logged, returned, or chained on `TransportError` (`:147`). All `R-LLM-01` acceptance and unit tests pass locally. |
| `R-LLM-02` | pass | Free-slot turn rotation (`:398-402`), 429/5xx/`TransportError` cooldown anchored to post-call `self.now()` (`:450-468`), non-cooling fallback on other 4xx/unusable 200 (`:470-480`), `max(until, current)` rest preservation (`:346-349`), and Groq/Google daily-quota rest parsing with `math.isfinite` and `OverflowError` fallback to 00:00 UTC (`:302-314, 354-366`). All `R-LLM-02` acceptance tests, Round-1 rework tests, and Probes 2–5 pass locally. |
| `R-LLM-03` | pass | Paid slots run only when every free slot is resting (`:403-404`, verified on slow timeouts via post-call rest). Pre-call worst-case estimation (`:432-436, 533-535`), per-request and UTC-day cap checks (`:368-376`), atomic `PgUsageStore.reserve_paid` (`:181-195`), release on every answer and embedding failure before rest computation (`:438-440, 452, 461, 466, 479, 538-543`), and post-call adjustment only on validated non-negative plain-int usage (`:281-288, 482-489, 544-547`). All non-DB tests and Probes 1–5 pass locally; all 390 tests (including PG concurrency and cap tests) passed in the implementer's PG 18 run. |
| `R-LLM-04` | pass | `llm_pin_slot` (`:74, 88-98`) coerces blank strings to `None`, validates membership in `llm_slots`, restricts `generate()` to the pinned slot alone when `slots is None` (`:384, 395-396`) with no fallback, and still enforces both paid caps on a pinned paid slot. All `R-LLM-04` acceptance and unit tests pass locally. |
| `R-LLM-05` | pass | Single embedding model with explicit `dimensions: embed_dim` (`:555`), free key first for `embed_query` (`:504-518`) with immediate paid fallback on 429/5xx/`TransportError` or daily/60-second ceiling exhaustion (`PgUsageStore.reserve_free_embed`, `:207-235`), and paid-only batched `embed_documents` (`:520-527`) preserving `index` order, checking vector count and dimension (`:564-570`), releasing reservations on every failure (`:538-543`), and validating `usage.prompt_tokens` (`:571-572`). All non-DB tests and Probes 1, 3–4 pass locally; DB tests passed in the implementer's PG 18 run. |
| `R-LLM-06` | pass | `slots_for_profile` (`:101-105`) returns `settings.llm_slots` when `llm_profile is None` and validates non-empty unique-name `list[Slot]` otherwise; `generate(..., slots=...)` replaces global slots and ignores `llm_pin_slot` (`:383-384`); `tenant.llm_profile` is nullable `jsonb` (`apps/api/app/migrations/0001_initial.sql:16`, tested in `tests/test_providers_db.py:24-31`). Non-DB tests pass locally; schema test passed in the implementer's PG 18 run. |
| `R-ABU-08` (answer output limit) | pass | `max_tokens = slot.max_output_tokens or self.settings.answer_max_output_tokens` (`:419, 427`), defaulting to positive `answer_max_output_tokens` (600) unless overridden by positive `slot.max_output_tokens` (`:50`), with `max_tokens` and `max_completion_tokens` blocked from `reasoning_params` (`:24-26, 52-58`). Acceptance tests pass locally. |
| `R-OPS-04` & `D-021` (`.env.example`, config separation) | pass | All 14 `ProviderSettings` keys plus `EMBED_API_KEY`, `EMBED_PAID_API_KEY`, and the 4 slot key variables of `provider-limits.md` appear in `.env.example:21-72` with comments and no values (`test_every_provider_setting_is_listed_in_env_example` and `test_every_setting_is_listed` pass locally). `ProviderSettings` is separate from `app.config.Settings` and no limits are hard-coded. |
| Owner pending items (per-slot reasoning/output, daily-quota rest, third free provider) | pass | `Slot` supports per-slot `reasoning_params` and `max_output_tokens`; daily-quota rest handles Groq/Google waits and 00:00 UTC fallback safely; `spikes/provider_smoke.py:109-132` adds only the two OpenRouter candidate slots (ruff check & format clean); `docs/spec/provider-limits.md:23-35` records the `--max-paid 0` measurements and leaves any slot/limit change to an owner gate, with nothing added to code. |

**Diff hygiene.** Checked `git diff main...HEAD`, `git diff 9f9924a..HEAD`, and `git show 059004f`: no acceptance test was modified, deleted, skipped, or weakened; no secrets in Git or `.env.example`; no new dependencies (`uv.lock` untouched; `apps/api/pyproject.toml` only adds `[tool.ruff.lint.isort] known-first-party = ["app"]` from the writer commit); `docs/spec/*` and `docs/decisions.md` untouched in rework; no hard-coded limits or provider names/URLs in `apps/api/app/providers.py`; no HTML rendering; `R-TEN-05` static checks in `tests/test_isolation.py` pass.

**Commands run by the reviewer.**
```
repo root> uv --directory apps/api run ruff check .
All checks passed!

repo root> uv --directory apps/api run ruff format --check .
30 files already formatted

repo root> uv --directory apps/api run ruff check ../../spikes/provider_smoke.py
All checks passed!

repo root> uv --directory apps/api run ruff format --check ../../spikes/provider_smoke.py
1 file already formatted

repo root> uv --directory apps/api run pytest tests/test_providers.py tests/test_providers_unit.py tests/test_env_example.py tests/test_providers_db.py::test_every_provider_setting_is_listed_in_env_example -v
91 passed in 0.39s

repo root> uv --directory apps/api run pytest tests/test_isolation.py -k "settings or credential or migrate" -v
5 passed, 44 deselected, 1 error in 0.37s
(the 1 error is test_migrate_refuses_an_application_role_reached_through_pguser, which requires the db fixture)

repo root> uv --directory apps/api run pytest -q
302 passed, 1 warning, 88 errors in 3.03s
(all 88 errors are db fixture setup failures: missing DATABASE_URL_ADMIN, APP_DB_PASSWORD, MAINTENANCE_DB_PASSWORD, EMBED_DIM; 302 + 88 = 390 total tests, matching the implementer's PG 18 run)

# Direct reviewer edge-case probes against app.providers (commit 059004f):
Probe 1 (all paid embed errors release reservation): OK
Probe 2 (slow calls + midnight rollover): OK
Probe 2b (paid midnight rollover release + post-call rest): OK
Probe 3 & 4 (malformed usage + zero tokens on chat & embed): OK
Probe 5 (extreme retry-after / datetime overflow / huge body wait): OK
Probe 6 (inf/nan on all float settings & slot prices): OK
Probe 7 (HTTPError.close() in finally): OK
```

**Checks not run directly by the reviewer (headless mode).** AGY cannot start Postgres or read `.env` in this sandbox. The 7 Postgres tests in `apps/api/tests/test_providers_db.py` (88 DB tests total; `390 passed, 1 warning in 7.77s` in the post-rework handoff, with `PgUsageStore` unchanged since Round 1) and the Round-1 live `--max-paid 0` third-provider smoke run were judged from the implementer's handoff output, corroborated locally by the exact test count (`302 + 88 = 390`); GitHub Actions CI job `API` provides the independent live-Postgres execution gate before merge.

**Findings.** None.

**Verdict.** approved
