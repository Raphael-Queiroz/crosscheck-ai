# T-002 — Provider keys and real free-tier limits

- **Status:** spec-ready
- **Milestone:** M0
- **Critical:** no
- **Implementer:** Owner, with Claude Code writing the document
- **Reviewer:** AGY
- **Branch:** `docs/T-002-provider-limits`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The real limits of each AI provider are written down, and the provider slots of `docs/spec/architecture.md` section 7 are decided.

**Requirements covered.**
- `R-LLM-01`

**Owner gate.** This task involves API keys and a paid provider. The owner creates the accounts and keys. Keys go only into the local `.env`; they are never pasted into chat, a task file, or Git.

**What to do.**
1. Owner: create one free key at each of three or four **different** providers that offer an OpenAI-compatible endpoint, one key for the embedding model, and one prepaid paid key with automatic reload turned off.
2. Owner: read the real limits on each provider's dashboard and dictate them. Published limits on third-party sites are not accepted.
3. Claude Code: write `docs/spec/provider-limits.md` with one row per slot: provider, model, base URL, requests per minute, requests per day, tokens per minute, whether structured output is supported (filled by T-004), data-use terms of the tier, price per million tokens, date checked.
4. Claude Code: propose values for `GLOBAL_LLM_CALLS_PER_DAY` and `GLOBAL_EMBED_CALLS_PER_DAY` (70% of the real daily limits), replace the `TBD-M0` marks in `architecture.md`, and add a decision entry.

**Acceptance tests.** None; this is a document.

**Verification.** `docs/spec/provider-limits.md` has no empty cell except the column filled by T-004. `git grep -nE "sk-|AIza|gsk_"` returns nothing.

**Out of scope.** Code. Choosing models by reputation: the smoke test in T-004 decides which slots stay.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
