# T-002 — Provider keys and real free-tier limits

- **Status:** done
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

Reviewed from `git diff main...HEAD` (1 commit, `d703696`) on a clean working tree.

| Requirement | Result | Evidence |
|---|---|---|
| `R-LLM-01` | pass | For T-002's document scope (code and stub-slot tests are out of scope and belong to T-021): `docs/spec/provider-limits.md:9-16` defines four answer slots (`free-gemini`, `free-groq`, `free-openrouter`, `paid-gemini`) across three distinct free providers (Google AI Studio, Groq, OpenRouter) plus an isolated prepaid Google project (`crosscheck-paid`, Cloud Prepay with auto-reload off, `:35`), each with an OpenAI-compatible `Base URL`, `Model`, `Key variable`, RPM/RPD/TPM, `Structured output` (`T-004`), data-use terms, pricing, and checked date (`2026-12-08`). `docs/spec/provider-limits.md:18-27` records the single embedding model (`gemini-embedding-001`) with free key first and paid key second. `docs/spec/architecture.md:124,130` keeps providers configured via `LLM_SLOTS` with no hard-coded provider, and `:163-164` replaces the remaining `TBD-M0` limit marks (`420` and `700`, 70% of 610 free answer calls/day rounded down and 70% of 1,000 free embedding RPD; verified in `provider-limits.md:37-49`). `docs/decisions.md:22` appends `D-015` without altering prior entries. |

**Commands run by the reviewer.**

- `git diff main...HEAD --name-status` (exit 0):
  ```
  M	docs/PLAN.md
  M	docs/decisions.md
  M	docs/spec/architecture.md
  A	docs/spec/provider-limits.md
  M	docs/tasks/T-002-provider-keys-and-limits.md
  ```
- Empty-cell check over every Markdown table row in `docs/spec/provider-limits.md` (exit 0; all column counts match 12 / 10 / 3):
  ```
  Line 46 col 2 is empty: | **Total** | | **610** |
  Check complete
  ```
  Zero empty cells in the slot tables (`Answer slots`, `:11-16`; `Embeddings`, `:22-25`); the *Structured output* column holds `T-004`.
- `git ls-files .env` (exit 0, no output) and `git status --ignored -s` confirms `.env` is ignored (`!! .env`).
- `git grep -nE "sk-|AIza|gsk_"` (exit 0; 3 lines, none a secret — the Handoff ran before adding line 46):
  ```
  apps/web/package-lock.json:5070:      "resolved": "https://registry.npmjs.org/queue-microtask/-/queue-microtask-1.2.3.tgz",
  docs/tasks/T-002-provider-keys-and-limits.md:28:**Verification.** `docs/spec/provider-limits.md` has no empty cell except the column filled by T-004. `git grep -nE "sk-|AIza|gsk_"` returns nothing.
  docs/tasks/T-002-provider-keys-and-limits.md:46:- `git grep -nE "sk-|AIza|gsk_"` returns two lines, neither a key: `apps/web/package-lock.json:5070` (`queue-microtask` contains `sk-`) and this task file's Verification line, which quotes the pattern.
  ```
- `git grep -nE "AIza[0-9A-Za-z_-]{10}|gsk_[0-9A-Za-z]{10}|sk-or-v1-[0-9a-f]{10}|sk-[A-Za-z0-9]{20}"` → no output, exit 1 (no matches).
- `git grep -n "TBD-M0"` (exit 0):
  ```
  docs/spec/architecture.md:5:Items marked **TBD-M0** are fixed by a task in milestone M0 and then written here.
  docs/tasks/T-002-provider-keys-and-limits.md:24:...
  docs/tasks/T-002-provider-keys-and-limits.md:41:...
  ```

**What the diff must not contain.**
- Unrelated changes: none (only the five expected documentation files changed; no code touched).
- Secrets: none (only environment variable names appear; `.env` is untracked and gitignored).
- New dependencies: none.
- Hard-coded limits: none (ceilings are documented as configuration keys in `docs/spec/architecture.md:163-164`).
- Model output rendered as HTML: not applicable (docs-only diff).

**Findings.**
1. `minor` — The second judge slot (`gemini-3-flash-preview` on the paid Gemini project) is described in prose without a slot `name` or table row (`docs/spec/provider-limits.md:29-31`, `docs/spec/architecture.md:130`), whereas `architecture.md:124,128` specifies `JUDGE_SLOTS` with the same shape (`name`, `base_url`, `model`, `api_key_env`, `paid`, `price_in`, `price_out`) and T-002 What to do #3 asks for one row per slot. Give it a slot name (e.g., `judge-gemini`) and a table row when T-004 updates `provider-limits.md`.
2. `minor` — `docs/spec/provider-limits.md:46` leaves the middle cell empty in the ceiling summary row (`| **Total** | | **610** |`). Slot tables have no empty cells, so this is cosmetic; placing `—` in that cell would satisfy a literal empty-cell check across the entire file.
3. `minor` — `docs/spec/provider-limits.md:31` (and `docs/spec/architecture.md:130`) state that T-004 confirms both judge slots return the judge schema, while `docs/tasks/T-004-provider-smoke-test.md` currently scopes only `LLM_SLOTS` and `EMBED_*`. Align T-004's spec before starting T-004 (outside T-002's scope).
4. `minor` — Minor rounding slip in `docs/spec/provider-limits.md:35`: at `$0.30 / $2.50` per 1M tokens (`:16`) with `2,700` input and `600` output tokens (`:39`), one `paid-gemini` answer costs `$0.00231` (about `$0.0023`, ~216 answers per `$0.50` cap) rather than "about $0.0024". Still well under `PAID_MAX_REQUEST_USD` (`$0.01`).

**Owner gate note.** Per `AGENTS.md` section 6, merging this branch sets two global limits (`GLOBAL_LLM_CALLS_PER_DAY = 420`, `GLOBAL_EMBED_CALLS_PER_DAY = 700`) and commits a paid-provider decision (`D-015`), so wait for owner approval before merge.

**Verdict.** approved

**Writer follow-up.** Minor findings 1, 2 and 4 fixed in `provider-limits.md` and `architecture.md` after the review. Finding 3 is handled in the T-004 spec before T-004 starts.

**Owner approval.** 2026-12-08: owner approved `GLOBAL_LLM_CALLS_PER_DAY` = 420, `GLOBAL_EMBED_CALLS_PER_DAY` = 700 and D-015, and asked for the two notes now in `provider-limits.md` ("Notes for later tasks").
