# T-027a — Embedding answers without `index`, charges after HTTP 200, failure reasons

- **Status:** in-progress
- **Milestone:** M2
- **Critical:** yes (touches the paid spending cap)
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `fix/T-027a-embedding-response`
- **Rework rounds:** 0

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

1. **Reading the vectors (`_embed_call`).**
   - If no item of `data` has `index`, take the vectors in the order received.
   - If every item has `index`, sort by it. The existing test with a reversed answer keeps passing.
   - Any other shape is a `ProviderError`: some items with `index` and some without, a duplicate `index`, or an `index` outside `0..len(texts)-1`.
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

## Handoff (implementer)

## Review (reviewer)
