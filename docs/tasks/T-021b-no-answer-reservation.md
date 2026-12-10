# T-021b — A paid call with no answer keeps its reservation (audit A3)

- **Status:** spec-ready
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

## Spec check (implementer, before any code)

Questions and contradictions, or `No questions`. This task is `Critical: yes`: also list the attack and edge cases the spec does not cover.

## Handoff (implementer)

**What changed.** Files and a line on each.

**Verification output.** The tail of the real output of each command.

**Deviations from the spec.** Or `None`.

**Notes.** Ideas, risks, anything the reviewer should look at first.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-03` | pass / fail | file:line or command output |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**
- `blocker` / `major` / `minor` — description, file:line

**Verdict.** approved | changes-requested
