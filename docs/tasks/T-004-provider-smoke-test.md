# T-004 — Provider smoke test: structured output and embeddings

- **Status:** in-progress
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-004-provider-smoke-test`
- **Rework rounds:** 0
- **Depends on:** T-002

## Spec (writer)

**Goal.** Know which candidate slots can actually do what the product needs: return the answer contract as valid structured output, judge an answer as structured output, and embed text across languages. Measure tokens per answer call and per judge call.

**Requirements covered.**
- `R-LLM-01`
- `R-LLM-05`
- `R-ANS-01`
- `R-EVL-05` (judges)

**Read first.** `docs/spec/architecture.md` sections 5 and 7; `docs/spec/provider-limits.md` (all of it, including "Notes for later tasks").

**Owner conditions (2026-12-08).** AGY writes the script but never runs it and never opens `.env`. The orchestrator runs it with the real keys. At most 5 calls in total with the paid keys (`GEMINI_PAID_API_KEY`, `EMBED_PAID_API_KEY`). No key in any output, report or commit.

**What to build.** A throwaway script, `spikes/provider_smoke.py`, with inline dependencies (PEP 723) limited to `httpx==0.29.0`, run with `uv run spikes/provider_smoke.py`. It never runs in CI and gets no tests.

1. **Slots.** The candidate slots of `provider-limits.md` are a constant list in the script (name, base URL, model, key variable name, paid flag): `free-gemini`, `free-groq`, `free-openrouter`, `paid-gemini`, `judge-groq`, `judge-gemini`. The script loads the key values from the root `.env` at run time (a few lines of parsing; no new dependency) and keeps them in memory only.
2. **Answer slots.** Send one fixed question with two fixed chunks written in the script (chunk 1 in Portuguese, chunk 2 in English), asking for the JSON contract of `architecture.md` section 5 through the OpenAI-compatible `response_format` with a JSON schema. Runs: 5 per free slot, **2** on `paid-gemini`. Record per slot: valid JSON out of N, quotes that are literal substrings of the cited chunk out of N, median latency, and median `prompt_tokens` and `completion_tokens` from the response's `usage`.
3. **Judges.** Send one fixed judge prompt (question, reference answer, candidate answer, written in the script) asking for `{"correct": boolean, "reason": string}` as structured output. Runs: 5 on `judge-groq`, **2** on `judge-gemini`. Record the same fields as step 2.
4. **Embeddings** (`gemini-embedding-001`, free key). Record the vector dimension; whether batches of 100 and 250 short sentences are accepted; latency of the batch of 100; and three cosine similarities: a Portuguese sentence with its English translation, the same Portuguese sentence with an unrelated English sentence, and the English translation with the unrelated sentence. Then **1** call with `EMBED_PAID_API_KEY` to confirm the paid key returns the same dimension.
5. **Paid-call guard.** The script counts every request sent with a paid key and refuses to send a sixth (2 answer + 2 judge + 1 embedding = 5). A failed request counts.
6. **No secrets in output.** The script never prints keys, request headers or full request bodies. Any error message it prints or saves passes through a function that replaces every loaded key value with `***`. On an HTTP error it records the status code and at most 300 characters of the provider's message.
7. **Results file.** The script prints one row per slot and writes everything it measured to `spikes/data/provider_smoke.json` (ignored by Git).
8. **Report (second implementer step).** After the orchestrator has run the script and noted the run in the Handoff, the implementer reads `spikes/data/provider_smoke.json` (never `.env`) and updates `docs/spec/provider-limits.md`: fills the *Structured output* column, writes `EMBED_DIM`, the measured tokens per answer call and per judge call, the batch result, the three similarities, and which slots are kept with the reason for dropping any. If measured tokens per answer call or per judge call differ from the estimates (3,300 and 1,500) by more than 20%, propose new ceiling and evaluation-capacity values in the Handoff; do not change `architecture.md` (owner gate).

**Acceptance tests.** None; this is a spike.

**Verification.** `uv run spikes/provider_smoke.py`, run by the orchestrator, prints one row per slot and the embedding numbers; paid-key requests sent are 5 or fewer. `git grep -nE "AIza[0-9A-Za-z_-]{10}|gsk_[0-9A-Za-z]{10}|sk-or-v1-"` returns nothing, and neither the printed output nor `spikes/data/provider_smoke.json` contains a key value (the orchestrator checks by searching for each key value). `provider-limits.md` names the slots kept and the reason for dropping any.

**Headless mode.** AGY runs with `agy -p`. Allowed: read `docs/`, `spikes/` (except `spikes/.venv`) and `AGENTS.md`; write `spikes/`, `docs/tasks/` and `docs/spec/provider-limits.md`; `git status`, `git diff`, `git log`. Reading `.env` is denied. Running the script is not allowed: write `Not run: the orchestrator runs it with the keys` in the Handoff.

**Out of scope.** The provider layer itself (T-021). Prompt tuning. Any change under `apps/`, to `architecture.md` or to `decisions.md`.

## Spec check (implementer, before any code)

## Handoff (implementer)

## Review (reviewer)
