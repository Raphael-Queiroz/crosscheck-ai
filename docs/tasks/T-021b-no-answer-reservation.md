# T-021b — A paid call with no answer keeps its reservation (audit A3)

- **Status:** approved
- **Milestone:** M2
- **Critical:** yes
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-021b-no-answer-keeps-reservation`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A paid call that got no HTTP answer keeps the reservation it made before the call, so paid spend can never pass `PAID_DAILY_CAP_USD` without being counted (D-034, which changes D-021). Answers and embeddings both.

**Requirements covered.**
- `R-LLM-03`

**Read first.**
- `docs/decisions.md`: D-021, D-034.
- `docs/audit-2026-12-10-action-plan.md`: item A3 and decision 2 of section 1.
- `docs/spec/architecture.md`, section 7.
- `apps/api/app/providers.py`: `ProviderLayer._attempt` (the `release()` call on `TransportError`, `:612-616`) and `ProviderLayer._paid_embed` with `_embed_call` (`:735-791`; `_embed_call` turns both a `TransportError` and an HTTP 429/5xx into `_Unavailable`, and `_paid_embed` releases on `_Unavailable`).
- `apps/api/tests/provider_fakes.py` and `apps/api/tests/test_providers.py` (the fakes and helpers the tests use).

**What to build.**
1. **Definition.** A call has "no answer" when the transport raised `TransportError` (no HTTP status came back). Nothing else counts as no answer.
2. **Answers** (`ProviderLayer._attempt`, used by `generate` for answer slots and judge slots): on `TransportError` a paid slot keeps its whole reservation. The rest of that branch does not change: the warning log line, the slot's rest for `LLM_SLOT_COOLDOWN_SECONDS`, and the `FAILURE` result. The `Generation` returned by `generate` does not change either (see Out of scope).
3. **Paid embeddings** (`ProviderLayer._paid_embed`, used by `embed_query` on the paid key and by `embed_documents`): on `TransportError` the batch keeps its whole reservation and `ProviderError` is raised as today, with the same message and warning. An HTTP 429 or 5xx on the paid key still gives the reservation back. The code must tell the two apart; how is the implementer's choice (for example a separate exception class or a flag on `_Unavailable`).
4. **Free embedding key** (`embed_query`): unchanged. A `TransportError` on the free key still moves the question to the paid key; the free key holds no paid reservation.
5. **Unchanged.** HTTP 4xx, 429 and 5xx still give the reservation back, for answers and embeddings. HTTP 200 stays charged as today (reported usage, else the reserved estimate). `UsageStore`, `PgUsageStore`, `urllib_transport`, the caps and every configuration key do not change.
6. Update the comments and docstrings that describe the old behavior, if any (for example `_Unavailable`'s docstring, "HTTP 429, 5xx or no answer"). Comments only; no other refactor.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_no_answer_reservation.py` (new):
  - `test_paid_answer_with_no_answer_keeps_its_reservation[timeout|reset|blank]` — a paid answer slot whose call raises `TransportError` returns `error` and the day's spend equals its reservation.
  - `test_paid_judge_slot_with_no_answer_keeps_its_reservation` — the same through `generate(..., slots=[...])`, the path the judges use.
  - `test_kept_reservations_reach_the_daily_cap_and_never_pass_it` — with room for one reservation, a kept no-answer reservation makes the next paid call `limit_reached` without a provider call; spend stays at or under the cap.
  - `test_paid_indexing_with_no_answer_keeps_its_reservation[timeout|reset|blank]` — `embed_documents` raises `ProviderError` and keeps the batch's reservation.
  - `test_question_embedding_on_the_paid_key_with_no_answer_keeps_its_reservation` — free key answers 429, paid key raises `TransportError`: `ProviderError`, reservation kept.
  - `test_indexing_stops_at_the_unanswered_batch_and_keeps_what_it_reserved` — batch 1 is settled at its reported usage, batch 2 gets no answer and keeps its reservation, batch 3 is never sent.
  - `test_paid_answer_refused_with_an_http_status_still_releases[400|429|503]` — guard of the unchanged behavior; passes before and after.
- Rewritten by the writer (it asserted the old behavior, the release on `TransportError`):
  - `apps/api/tests/test_providers_unit.py::test_embedding_transport_error_names_type_and_keeps_reservation` (renamed from `..._releases_reservation`; now asserts spend > 0).
- Unchanged guards that must keep passing (HTTP answers still release): `tests/test_providers.py::test_failed_paid_call_releases_its_reservation`, `tests/test_providers_unit.py::test_failed_paid_embedding_releases_its_reservation`, `tests/test_providers_unit.py::test_every_failed_paid_embedding_releases_its_reservation`, `tests/test_providers_unit.py::test_paid_slot_resting_after_a_rate_limit_is_limit_reached`, `tests/test_embedding_charges.py::test_paid_embedding_refused_by_the_provider_is_not_charged`.

Writer's check before handover (2026-12-10): the 12 new or rewritten tests fail on `main`'s code with failed assertions (`assert 0 == 1509`, `assert 0 == 1`, `('error', 'error') == ('error', 'limit_reached')`, `3000 == 3000 + 1`, `0 > 0`); the 3 HTTP guards pass.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_no_answer_reservation.py tests/test_providers.py tests/test_providers_unit.py tests/test_embedding_charges.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes. If a test of another task fails because it relied on the release on `TransportError`, do not change it: stop and list it in the Handoff.

**Out of scope.**
- `Generation.cost_usd` and the message's `usage.cost_usd` for a call with no answer: the kept reservation counts toward the cap only, and a failed attempt still reports no cost (`generate` returns `Generation(outcome="error")` as today).
- `docs/spec/*` and `docs/decisions.md` (D-034 is written by the writer).
- Any change to a cap, a price, a configuration key, `UsageStore`/`PgUsageStore`, `urllib_transport` or the free-key counters.
- The open minors listed in `docs/PLAN.md` for `app/providers.py` (audit decision 4), the other audit items, `docker-compose.prod.yml`.
- Any paid or live call.

**Answers to the spec check (writer, 2026-12-10).** Numbers follow the spec check below.
1. **No cooldown on paid embeddings.** Accepted as D-034 states it ("a day with many network failures reaches the cap sooner"). No cooldown or backoff is added to `_paid_embed`: that would be a new limit rule and needs the owner. Recorded in `docs/PLAN.md` for T-033 (the trial worker loop) and T-041 (global ceilings).
2. **`CHARS_PER_TOKEN = 4` estimate.** Unchanged. The counter can never pass the cap; the provider's real bill on an unanswered call can still differ from the estimate, as it already could for an HTTP 200 without usage (D-021). Changing the estimate is a spending-cap rule and is out of scope. The prepaid account with reload off (D-015) stays the backstop.
3. **Free-key fallback.** Your plan is accepted: keep a single `_Unavailable` with a `no_answer` flag, so `embed_query` still falls back on both; `str(error)` stays the scrubbed detail; `_paid_embed` releases only when the call had an HTTP answer. The UTC-midnight case of `embed_query` (one `now` for both keys) is pre-existing: leave `embed_query` unchanged; noted in `docs/PLAN.md` as a minor for the next task that touches `app/providers.py`.
4. **`urllib_transport`.** Unchanged. A read failure that `urllib_transport` turns into `TransportError`, and any other exception raised by the transport, keep the reservation (fail closed). Accepted.
5. **Several paid slots and reported cost.** Matches Out of scope: the counter holds the kept reservation, `Generation.cost_usd` and eval reports do not. The `error` outcome for `[FAILURE, LIMIT]` is existing behavior and does not change.
6. **Implementer tests.** Accepted, with the Postgres cases through the `db` fixture. Keep any concurrency test deterministic (threads with a barrier, no sleeps) and short.

## Spec check (implementer, before any code)

**Contradictions and questions.**

No contradictions between the spec, `docs/spec/requirements.md` (`R-LLM-03`), `docs/spec/architecture.md` (section 7), `docs/decisions.md` (D-021, D-034), `docs/audit-2026-12-10-action-plan.md` (item A3 and decisions 2 and 4), `apps/api/app/providers.py`, and the committed acceptance tests (`apps/api/tests/test_no_answer_reservation.py` and the rewritten test in `apps/api/tests/test_providers_unit.py`). Checked all other test files in `apps/api/tests/`: no other test asserts a reservation release on `TransportError`.

Please confirm the boundary choices in items 1–4 below (all stay unchanged under the current spec unless the writer wants any adjusted).

**Attack and edge cases not covered by the spec (`Critical: yes`).**

1. **No cooldown on paid embeddings after `TransportError` (cap exhaustion / self-DoS during an outage).** In `_attempt` (`apps/api/app/providers.py:615`), a `TransportError` rests the paid answer slot for `LLM_SLOT_COOLDOWN_SECONDS` (60 s), limiting burn during an outage to at most one reservation per minute per paid slot. In `_paid_embed` (`:735-771`), there is no cooldown:
   - During a network/egress outage or embedding-endpoint timeout storm, every `embed_query` call (after the free key also hits `TransportError` and falls back to the paid key) reserves and keeps its reservation immediately with no backoff.
   - Once `Ingestor.run_worker` runs in M3/T-033, it loops across pending trial documents (unlike `seed`, which stops at the first failed document per D-027 point 10), keeping one batch reservation per pending document (~$0.001875 per 50 × 1,000-char batch).
   A burst of unanswered embedding calls can therefore exhaust `PAID_DAILY_CAP_USD` quickly and turn every paid answer, judge, and embedding call into `limit_reached` for the rest of the UTC day even after recovery. Confirm this trade-off is accepted under D-034 ("a day with many network failures reaches the cap sooner") and that no cooldown is added to `_paid_embed`.
2. **Pre-call reservation estimate (`CHARS_PER_TOKEN = 4`) can undercount real billed tokens when no `usage` returns (`providers.py:29, 318-319, 596, 741`).** Keeping `reserved` guarantees `usage_counter` never exceeds `PAID_DAILY_CAP_USD`, but `reserved` is only a heuristic estimate. For `_paid_embed` (`:741`), there is no output-token buffer: dense inputs (non-ASCII/emoji, punctuation, numbers, or short single-character tokens) can tokenize at 1 token per 1–2 chars (2×–4× higher than `len / 4`), so real provider-billed spend on repeated timed-out dense batches could still exceed `PAID_DAILY_CAP_USD` by that factor (and similarly for `_attempt` if a dense prompt also exhausts `max_tokens` before timing out). Confirm keeping the D-021 `CHARS_PER_TOKEN = 4` estimate, with the prepaid no-reload account (D-015) as backstop.
3. **Free-key fallback trap in `embed_query` and stale `now` across UTC midnight (`providers.py:708-724`).**
   - *Implementation trap:* If `_embed_call` used a separate exception class for `TransportError` that did not inherit from `_Unavailable`, `embed_query`'s `except _Unavailable` (`:717`) would fail to fall back from the free key to the paid key on `TransportError` (breaking Spec item 4). Implementation plan: keep `_Unavailable(detail, *, no_answer=False)` so `embed_query` catches both identically, `str(error)` remains the scrubbed `detail` (preserving `_scrub_embed_reason` scrubbing and both warning/exception messages), `_paid_embed` releases only when `reserved and not error.no_answer`, and `_Unavailable`'s docstring documents both cases (Spec item 6).
   - *UTC midnight crossing (pre-existing):* `embed_query` captures `now = self.now()` once before the free-key call (`:708`) and passes that same `now` into `_paid_embed([text], now)` (`:723`). If the free key times out across `00:00 UTC`, the paid call executes on Day 2 but reserves and keeps its reservation on Day 1's counter bucket. Confirm leaving `embed_query` untouched (Spec item 4).
4. **`urllib_transport` mid-body read failure on non-200 non-`HTTPError` statuses and non-`TransportError` failures (`providers.py:143-159`).**
   - If a server sends a non-200 non-`HTTPError` status (e.g., HTTP 204) and `response.read()` fails, `urllib_transport` raises `TransportError`, which now keeps the reservation (fail-closed, whereas a completed 204 releases it); `HTTPError` (4xx/429/5xx) whose `error.read()` fails still returns `HttpResponse(error.code, ...)` and releases.
   - Any unexpected non-`TransportError` exception from `self.transport(...)` (or a worker crash mid-call) also leaves the already-committed reservation in `usage_counter` (fail-closed). Confirm `urllib_transport` stays unchanged (Spec item 5 / Out of scope).
5. **Multi-paid-slot fallback and cost-reporting divergence (informational; matches Out of scope).**
   - If a slot list contains multiple paid slots (`[p1, p2]`) and `p1` gets `TransportError`, `p1` keeps its reservation `R1` and rests, and `generate()` continues to `p2`: if `p2` succeeds with settled cost `C2`, `usage_counter` holds `R1 + C2` while `Generation.cost_usd` reports `C2` only; if `p2` is blocked by `PAID_DAILY_CAP_USD` (`LIMIT`), `kinds` is `[FAILURE, LIMIT]`, so `generate()` returns `outcome="error"` rather than `limit_reached`.
   - `eval.py` sums `Generation.cost_usd` for reports, which will be lower than `usage_counter` whenever a paid answer or judge call hits `TransportError` (same as unusable HTTP 200 from T-027a). `accent_check.py:341` does not catch `ProviderError`, so it aborts immediately on an unanswered paid embedding call and cannot loop past `--max-paid-usd`.
6. **Edge cases not covered by the committed acceptance tests (planned for implementer tests, using the `db` fixture for Postgres tests).**
   - `PgUsageStore` with real Postgres (`db` fixture): paid answer `TransportError` and paid embedding `TransportError` keep their reservations durably in `usage_counter`, block subsequent calls at `PAID_DAILY_CAP_USD`, and stay at or under the cap under concurrent `TransportError`s.
   - `embed_query`: free-key `TransportError` -> paid-key `TransportError` (fallback warning logged, paid reservation kept, scrubbed `ProviderError` raised); free-key `TransportError` -> paid-key HTTP 429/503 (paid reservation released); free-key `TransportError` -> paid cap already exhausted by an earlier kept no-answer reservation (`LimitReached`, zero paid transport calls).
   - `embed_documents`: reaching `PAID_DAILY_CAP_USD` after a kept no-answer reservation (`LimitReached` without a provider call), and paid HTTP 429 still releasing on both `embed_documents` and `embed_query`.
   - Pinned paid slot (`llm_pin_slot`) on `TransportError`: keeps reservation, rests for `LLM_SLOT_COOLDOWN_SECONDS`, returns `error`, and subsequent calls during cooldown or after cooldown at cap return `limit_reached` with zero transport calls.
   - `_attempt` on `TransportError`: warning log `"slot <name>: no answer (<error>)"`, cooldown measured from post-call `now`, `Generation(outcome="error", cost_usd=0.0, slot=None)`, and `store.adjust_paid` not called; plus `urllib_transport` end-to-end (`urlopen` raising `TimeoutError` / `ConnectionResetError`) keeping the reservation on both answer and embedding paths.
   - Multiple paid slots `[p1, p2]` where `p1` gets `TransportError` and `p2` succeeds: `usage_counter` equals `R1 + C2`, `Generation.cost_usd` equals `C2`.

**Writer's answer (2026-12-10).** All six items answered in the Spec section, under "Answers to the spec check". No change to What to build or to the acceptance tests.

## Handoff (implementer)

**What changed.**
- `apps/api/app/providers.py`:
  - Added `no_answer: bool = False` to `_Unavailable` and updated its docstring (and the module docstring to cite `D-034`) so `_Unavailable` distinguishes HTTP 429/5xx (releases a paid reservation) from `TransportError` (keeps it) while `embed_query` still falls back from the free key to the paid key on both with the same scrubbed `str(error)`.
  - Updated `ProviderLayer._attempt`: removed the `release()` call in the `except TransportError` branch so a paid answer or judge slot keeps its whole reservation on no answer, keeping the warning log line, post-call cooldown (`LLM_SLOT_COOLDOWN_SECONDS`), `FAILURE` result, and `Generation(outcome="error")` unchanged.
  - Updated `ProviderLayer._embed_call` to raise `_Unavailable(detail, no_answer=True)` on `TransportError` (leaving HTTP 429 and 5xx as `no_answer=False`), and updated `ProviderLayer._paid_embed` to release the reservation only when `reserved and not error.no_answer`, keeping the warning log line and `ProviderError` message unchanged.
- `apps/api/tests/test_no_answer_reservation_extra_unit.py` (new, fakes and monkeypatched `providers.urlopen` only):
  - Covers `_attempt` on slow `TransportError` (warning log, post-call cooldown timing, `Generation(outcome="error", cost_usd=0.0)`, `adjust_paid` not called), pinned paid slot (`llm_pin_slot`) hitting cooldown and then `PAID_DAILY_CAP_USD`, multiple paid slots `[p, t]` (both second succeeding and second blocked by cap), `embed_query` free `TransportError` falling back to paid `TransportError` (scrubbed warning/error, reservation kept), paid HTTP 429/503/400 (reservation released), and paid cap already exhausted (`LimitReached`, zero paid calls), `embed_documents` reaching `PAID_DAILY_CAP_USD` after a kept no-answer reservation, and `urllib_transport` end-to-end (`TimeoutError`, `ConnectionResetError`, and mid-body read failure on HTTP 204) keeping reservations on both answer and embedding paths.
- `apps/api/tests/test_no_answer_reservation_db.py` (new, real test Postgres via `db` fixture and `PgUsageStore`):
  - Covers `PgUsageStore` persisting kept reservations in `usage_counter` for paid answers (blocking at `PAID_DAILY_CAP_USD` after cooldown and resetting the next UTC day), paid `embed_documents` (HTTP 503 releasing vs. `TransportError` persisting and blocking subsequent calls with `LimitReached`), `embed_query` free-to-paid `TransportError` persisting and blocking the next call, and deterministic barrier-synchronized concurrent `TransportError`s (6 threads, cap for 3) for both paid answers and paid embeddings staying at or under `PAID_DAILY_CAP_USD`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  76 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_no_answer_reservation.py tests/test_providers.py tests/test_providers_unit.py tests/test_embedding_charges.py` (exit 0):
  ```
  tests\test_no_answer_reservation.py .............                        [  7%]
  tests\test_providers.py ...........................................      [ 33%]
  tests\test_providers_unit.py ........................................... [ 59%]
  .....................................................                    [ 91%]
  tests\test_embedding_charges.py ..............                           [100%]
  ============================= 166 passed in 0.74s =============================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_no_answer_reservation.py tests/test_no_answer_reservation_extra_unit.py tests/test_no_answer_reservation_db.py tests/test_providers.py tests/test_providers_unit.py tests/test_embedding_charges.py` (exit 0):
  ```
  tests\test_no_answer_reservation.py .............                        [  7%]
  tests\test_no_answer_reservation_extra_unit.py .............             [ 14%]
  tests\test_no_answer_reservation_db.py .....                             [ 16%]
  tests\test_providers.py ...........................................      [ 40%]
  tests\test_providers_unit.py ........................................... [ 63%]
  .....................................................                    [ 92%]
  tests\test_embedding_charges.py ..............                           [100%]
  ============================= 184 passed in 1.96s =============================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_no_answer_reservation.py .............                        [ 55%]
  tests\test_no_answer_reservation_db.py .....                             [ 56%]
  tests\test_no_answer_reservation_extra_unit.py .............             [ 57%]
  tests\test_providers.py ...........................................      [ 61%]
  tests\test_providers_db.py ........                                      [ 62%]
  tests\test_providers_unit.py ........................................... [ 66%]
  .....................................................                    [ 71%]
  ...
  tests\test_transport_user_agent.py ...                                   [ 90%]
  tests\test_verify.py ..............................                      [ 93%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ============ 1046 passed, 3 skipped, 1 warning in 80.40s (0:01:20) ============
  ```

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`tests/test_no_answer_reservation.py`, `tests/test_providers.py`, `tests/test_providers_unit.py`, `tests/test_embedding_charges.py`), `UsageStore`, `PgUsageStore`, `urllib_transport`, `embed_query`, configuration keys, `docs/spec/*`, `docs/decisions.md`, `docs/PLAN.md`, and `docker-compose.prod.yml` were not modified.
- No existing test from another task failed under the new behavior; all 1,046 non-live tests passed (the 3 skipped tests are `tests/test_answer_live.py`).
- Changes remain unstaged on `fix/T-021b-no-answer-keeps-reservation` for the orchestrator.

## Review (reviewer)

Reviewed on 2026-12-10 in a new session, from `git diff main...HEAD` (commits `6689f49`, `b994845`, `f227660`).

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-03` (D-034) | pass | Answers: `apps/api/app/providers.py:616-620`, the `TransportError` branch of `_attempt` no longer calls `release()`; it keeps the warning, the rest for `LLM_SLOT_COOLDOWN_SECONDS` and `FAILURE`. `release()` is now called only after an HTTP status (429 `:625`, 5xx `:630`, other non-200 `:634`). Embeddings: `_embed_call` raises `_Unavailable(detail, no_answer=True)` only on `TransportError` (`:785-790`); HTTP 429/5xx stay `no_answer=False` (`:794`); `_paid_embed` releases only when `reserved and not error.no_answer` (`:761-762`); `_EmbedFailure` paths are unchanged. `embed_query` still falls back from the free key on both (`:717`). Reservations are taken through `_reserve` against the cap before every paid call (`:599-601`, `:742-743`), so a kept reservation can make the cap reached early but never passed. |
| D-034 scope (spec items 1-6) | pass | No change to `UsageStore`, `PgUsageStore`, `urllib_transport`, caps, prices or configuration keys (`git diff main...HEAD --stat`: only `providers.py`, tests and docs). `_Unavailable`'s docstring and the module docstring updated (`:1`, `:288`). |

**Attack and edge cases (spec check items 1-6).** Each answer in the Spec section is reflected in the code: no cooldown added to `_paid_embed` (item 1, recorded in `docs/PLAN.md` for T-033/T-041); `CHARS_PER_TOKEN` unchanged (item 2); a single `_Unavailable` with a `no_answer` flag, `embed_query` untouched (item 3); `urllib_transport` unchanged, so any non-`TransportError` exception from the transport propagates without a release (fail closed, item 4); `Generation.cost_usd` unchanged (item 5); implementer tests use the `db` fixture, and the concurrency tests use `threading.Barrier` and `join()`, no sleeps (item 6).

Searched for a path where paid spend passes the cap or a reservation is given back without an HTTP answer: every `adjust_paid(-reserved, ...)` in `app/` (`:606`, `:762`, `:770`) runs only after a response with an HTTP status; none found.

**Commands run by the reviewer.** From `apps/api`.

- `uv run --env-file ../../.env.test pytest tests/test_no_answer_reservation.py tests/test_no_answer_reservation_db.py tests/test_no_answer_reservation_extra_unit.py tests/test_providers_unit.py tests/test_providers.py tests/test_embedding_charges.py`:
  ```
  ============================= 184 passed in 1.84s =============================
  ```
- Same tests with `main`'s `app/providers.py` checked out, then restored (`git status` clean afterwards): `27 failed, 157 passed`. The 27 are the 12 acceptance tests and the 15 implementer tests that assert a kept reservation; every HTTP-release guard passes on both.
- `uv run ruff check .`: `All checks passed!`; `uv run ruff format --check .`: `76 files already formatted`.
- Acceptance tests untouched by the implementer: `git diff 6689f49 HEAD --stat -- apps/api/tests/test_no_answer_reservation.py apps/api/tests/test_providers_unit.py` is empty.
- Full suite: not rerun (`CLAUDE.md`, Reviewing); the Handoff shows `1046 passed, 3 skipped`. CI is the independent check.

**What the diff should not contain.** No unrelated changes, no secrets, no new dependency, no hard-coded limit (the tests derive caps from a measured reservation). The new tests do not read environment files or open network connections: `urlopen` is monkeypatched in `test_no_answer_reservation_extra_unit.py`, the keys come from the fake `ENV` of `tests/test_providers.py`, and the database tests connect only through the `db` fixture.

**Findings.**
- `minor` — The module docstring now reads "architecture 7" instead of "architecture section 7" (`apps/api/app/providers.py:1`), shortened to fit the line length. Cosmetic.
- `minor` — The Handoff Notes say `docs/PLAN.md` was not modified and the changes are unstaged; both describe AGY's run, before the orchestrator committed the status change in `f227660`. No action.

**Verdict.** approved
