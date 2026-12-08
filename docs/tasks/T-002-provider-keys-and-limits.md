# T-002 — Provider keys and real free-tier limits

- **Status:** ready-for-review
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

No questions.

## Handoff (implementer)

**What changed.**
- Owner: created the keys and stored them only in the local `.env` as `GEMINI_FREE_API_KEY`, `EMBED_API_KEY`, `GEMINI_PAID_API_KEY`, `EMBED_PAID_API_KEY`, `GROQ_API_KEY`, `OPENROUTER_API_KEY`; read the limits on each dashboard on 2026-12-08. Three free providers (Google AI Studio, Groq, OpenRouter), one embedding model, one prepaid paid project with automatic reload off.
- `docs/spec/provider-limits.md` (new): one row per proposed slot (answer, paid, embeddings), judges proposal, paid billing, ceiling calculation, models seen and not used. Paid prices from the official Gemini API pricing page.
- `docs/spec/architecture.md`: section 7 names the slots; section 9 sets `GLOBAL_LLM_CALLS_PER_DAY` = 420 and `GLOBAL_EMBED_CALLS_PER_DAY` = 700. The remaining `TBD-M0` is the line 5 legend, which explains the mark.
- `docs/decisions.md`: D-015.

**Verification output.**
- Empty cells in `provider-limits.md`: none; the *Structured output* column holds `T-004`.
- `git grep -nE "sk-|AIza|gsk_"` returns two lines, neither a key: `apps/web/package-lock.json:5070` (`queue-microtask` contains `sk-`) and this task file's Verification line, which quotes the pattern.

**Deviations from the spec.** `EMBED_DIM` is not on the pricing page; T-004 measures it. OpenRouter publishes no fixed TPM for free variants; the cell says so.

**Notes.**
- The ceilings depend on an estimate of 3,300 tokens per answer call. Groq is bound by 200,000 tokens per day, not by its 1,000 RPD.
- Owner gate: the two ceilings are new spending limits and need the owner's approval before merge.
- The OpenRouter account allows free endpoints that train on request data. Showcase content is public (FAA) or fictional (clinic); trial uploads are covered by the notice of R-SBX-01.


## Review (reviewer)
