# T-004 — Provider smoke test: structured output and embeddings

- **Status:** spec-ready
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-004-provider-smoke-test`
- **Rework rounds:** 0
- **Depends on:** T-002

## Spec (writer)

**Goal.** Know which candidate slots can actually do the two things the product needs: return the answer contract as valid structured output, and embed text across languages.

**Requirements covered.**
- `R-LLM-01`
- `R-LLM-05`
- `R-ANS-01`

**Read first.** `docs/spec/architecture.md` sections 5 and 7; `docs/spec/provider-limits.md`.

**What to build.** A throwaway script, `spikes/provider_smoke.py`, that reads `LLM_SLOTS` and the `EMBED_*` keys from the local `.env`. It never runs in CI.

1. **Answer slots.** For each slot, send one fixed question with two fixed chunks (one Portuguese, one English, written in the script) and ask for the JSON contract of `architecture.md` section 5. Run it five times per slot. Record: valid JSON out of five, quotes that are literal substrings of the chunk out of five, median latency, tokens in and out.
2. **Embeddings.** Record the vector dimension, the largest batch accepted, and latency for a batch of 100. Then check cross-language behavior: the similarity between a Portuguese sentence and its English translation must be clearly higher than between that sentence and an unrelated English one. Report the three numbers.
3. Append the results to `docs/spec/provider-limits.md` and state which slots are kept.

**Acceptance tests.** None; this is a spike.

**Verification.** The script prints one row per slot. The output contains no key. The document names the slots kept and the reason for dropping any.

**Out of scope.** The provider layer itself (T-021). Prompt tuning.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
