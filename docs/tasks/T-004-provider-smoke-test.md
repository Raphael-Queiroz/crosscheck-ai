# T-004 — Provider smoke test: structured output and embeddings

- **Status:** approved
- **Milestone:** M0
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-004-provider-smoke-test`
- **Rework rounds:** 1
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
2. **Answer slots.** Send one fixed question in Portuguese with a production-sized context: **8 numbered chunks of about 1,000 characters each** (`RETRIEVAL_TOP_K`, `CHUNK_CHARS`), written in the script on aircraft maintenance records; chunk 2 is in Portuguese and holds the answer, chunk 6 is in English and holds a supporting fact, the others are related but irrelevant (mixed languages). Ask for the JSON contract of `architecture.md` section 5 through the OpenAI-compatible `response_format` with a JSON schema, with `max_tokens` = 600 (`ANSWER_MAX_OUTPUT_TOKENS`). Runs: 5 per free slot, **2** on `paid-gemini`. Record per slot:
   - valid out of N: the response parses and conforms to the full contract schema (required keys and types), not only parseable JSON;
   - quotes verified out of N: a run counts when it has at least one citation and every citation names a chunk that was sent and its quote is found in that chunk; record two counts, literal (`quote in chunk`) and normalized as `R-ANS-02` (whitespace collapsed, case folded);
   - `finish_reason` of each run (a run cut by the token limit is a finding, not a script error), and reasoning tokens when `usage.completion_tokens_details.reasoning_tokens` is present;
   - median latency, and median `prompt_tokens` and `completion_tokens` from `usage`.
3. **Judges.** Send a fixed judge prompt (rubric, question, reference answer, candidate answer; about 5,000 characters in total, written in the script) asking for `{"correct": boolean, "reason": string}` as structured output, with `max_tokens` = 300. The script has two candidate answers, one correct and one wrong, and alternates them across runs, starting with the correct one. Runs: 5 on `judge-groq`, **2** on `judge-gemini` (one of each). Record per judge: valid out of N (full schema), verdict matches the expected one out of N, `finish_reason`, reasoning tokens when present, median latency, median `prompt_tokens` and `completion_tokens`.
4. **Embeddings** (`gemini-embedding-001`, free key). Record the vector dimension; whether batches of 100 and 250 short sentences are accepted; latency of the batch of 100; any rate-limit response headers whose names start with `x-ratelimit` (they carry no secret; if none are present, record that whether a batch counts as one request is not observable from the API and is left to the owner's dashboard); and three cosine similarities: a Portuguese sentence with its English translation, the same Portuguese sentence with an unrelated English sentence, and the English translation with the unrelated sentence. Then **1** call with `EMBED_PAID_API_KEY` to confirm the paid key returns the same dimension.
5. **Pacing, no retries.** Before each request, wait so that each key stays under its RPM and TPM in `provider-limits.md`: at least `60 / RPM` seconds since the previous request on the same key, and for Groq (`free-groq` and `judge-groq` share one key and 8,000 TPM) at least `estimated tokens × 60 / 8,000` seconds. No retries on any slot: an HTTP 429 or 5xx is recorded as a failed run.
6. **Paid-call guard.** The script counts every request sent with a paid key and refuses to send a sixth (2 answer + 2 judge + 1 embedding = 5). A failed request counts.
7. **No secrets in output.** The script never prints keys, request headers or full request bodies. Any error message it prints or saves passes through a function that replaces every loaded key value with `***`. On an HTTP error it records the status code and at most 300 characters of the provider's message.
8. **Results file.** The script prints one row per slot and writes everything it measured to `spikes/data/provider_smoke.json` (ignored by Git).
9. **Report (second implementer step).** After the orchestrator has run the script and noted the run in the Handoff, the implementer reads `spikes/data/provider_smoke.json` (never `.env`) and updates `docs/spec/provider-limits.md`: fills the *Structured output* column, writes `EMBED_DIM`, the measured tokens per answer call and per judge call, the batch result, the three similarities, the `finish_reason` findings, and which slots are kept with the reason for dropping any. If measured tokens per answer call (input plus output) or per judge call differ from the estimates (3,300 and 1,500) by more than 20%, propose new ceiling and evaluation-capacity values in the Handoff; do not change `architecture.md` (owner gate).

**Rework round 1 (writer, after the orchestrator's first run on 2026-12-08).** The first run is summarized under the Handoff. It showed a gap in this spec, not a provider failure: on reasoning models the reasoning tokens count toward `max_tokens`, so `free-groq`, `free-openrouter` and `judge-gemini` were cut off (`finish_reason: length`, empty or broken JSON, or Groq `json_validate_failed`). Also, `gemini-3.5-flash-lite` answered `answerable: false` to the two-part question in 7 of 7 runs, so quotes were never exercised. Change the script as follows; everything else in the spec stands.

R1. **Reasoning control per slot.** Send the lowest reasoning setting each provider documents for the OpenAI-compatible endpoint: `reasoning_effort: "low"` for Groq and for Gemini, and `reasoning: {"effort": "low"}` for OpenRouter. Record the setting used per slot in the results file.
R2. **Second question.** Add question B, single-part, in Portuguese, answered by chunk 2 alone (how long general maintenance records must be kept). Each answer slot runs question A and question B the same number of times; record every metric per question.
R3. **Token budget probe.** If a free slot still ends any run with `finish_reason: length` at `max_tokens` = 600 (answers) or 300 (judges), run it 3 more times with `max_tokens` = 1,500 for that question or judge, and record the `completion_tokens` and reasoning tokens it actually used. These extra runs are free-slot calls only.
R4. **Command-line selection and paid cap.** `--slots name1,name2` runs only the named slots (default: all); `--skip-embeddings` skips step 4; `--max-paid N` sets the paid-call guard for this run (default **0**, so a run sends no paid request unless the orchestrator passes a value the owner approved). The guard counts as before.
R5. **Results file per run.** Write `spikes/data/provider_smoke-<UTC timestamp>.json` so a later run does not overwrite an earlier one; keep the first run's file as it is.

R6. **Embedding dimension 768.** With the free key, repeat the three-sentence similarity check with `dimensions: 768` in the request. Record whether the endpoint accepts it, the returned dimension, and the three similarities. Recommend `EMBED_DIM` = 768 if it is accepted and the separation holds (PT↔translation still clearly above PT↔unrelated); otherwise 3,072.
R7. **Largest working batch.** With the free key, send batches of 10, 25 and 50 short sentences (stop at the first refusal), pacing so the key stays under 100 RPM and 30,000 TPM, and record status and latency for each. Drop the batches of 100 and 250 (refused in run 1).
R8. **Findings for T-021 and T-024 (report, step 9).** The report records as findings: each slot needs its own reasoning setting and its own output-token limit (one global `ANSWER_MAX_OUTPUT_TOKENS` does not fit reasoning models); and `gemini-3.5-flash-lite` answered `answerable: false` to the two-part question in 7 of 7 runs in run 1. Any change these findings call for in `architecture.md` or `requirements.md` is proposed in the Handoff, not made (owner gate).

The owner approved 2 extra paid calls on `judge-gemini` (one correct and one wrong candidate). The orchestrator runs the free slots and the embeddings with `--max-paid 0`, then `judge-gemini` alone with `--max-paid 2`.

**Acceptance tests.** None; this is a spike.

**Verification.** `uv run spikes/provider_smoke.py`, run by the orchestrator, prints one row per slot and the embedding numbers; paid-key requests sent are 5 or fewer. `git grep -nE "AIza[0-9A-Za-z_-]{10}|gsk_[0-9A-Za-z]{10}|sk-or-v1-"` returns nothing, and neither the printed output nor `spikes/data/provider_smoke.json` contains a key value (the orchestrator checks by searching for each key value). `provider-limits.md` names the slots kept and the reason for dropping any.

**Headless mode.** AGY runs with `agy -p`. Allowed: read `docs/`, `spikes/` (except `spikes/.venv`) and `AGENTS.md`; write `spikes/`, `docs/tasks/` and `docs/spec/provider-limits.md`; `git status`, `git diff`, `git log`. Reading `.env` is denied. Running the script is not allowed: write `Not run: the orchestrator runs it with the keys` in the Handoff.

**Out of scope.** The provider layer itself (T-021). Prompt tuning. Any change under `apps/`, to `architecture.md` or to `decisions.md`.

## Spec check (implementer, before any code)

1. **Token measurement vs. production ceiling estimates (Items 2, 3 and 8 vs. `provider-limits.md:44,60`).** `provider-limits.md` derives its 3,300-token answer estimate from **8 chunks** (`RETRIEVAL_TOP_K = 8`) of `CHUNK_CHARS = 1,000` characters (~2,700 input + up to 600 output), and its 1,500-token judge estimate from ~1,300 input + 200 output tokens. Item 2 specifies sending **2 fixed chunks** (length unspecified), and Item 3 specifies no target size for the judge prompt, yet Item 8 compares the measured tokens directly against 3,300 and 1,500 (>20% threshold) to propose new ceilings and evaluation capacity. Two short chunks will come in far below 3,300 and understate production usage. Should the script:
   - keep 2 chunks (~1,000 chars each) and have Item 8 scale/extrapolate to 8 chunks (or defer ceiling recomputation to T-029), or
   - send production-sized prompts (e.g., 8 chunks of ~1,000 chars for answers and a ~1,300-token rubric+answers prompt for judges)?
2. **Output token limit and Groq 8,000 TPM pacing (Items 2–3 vs. `architecture.md:162`, `provider-limits.md:14,35`).**
   - Should answer calls pass `max_tokens: 600` (`ANSWER_MAX_OUTPUT_TOKENS`) or omit it? On reasoning models (`openai/gpt-oss-120b`, `gemini-3.5-flash-lite`, `nvidia/nemotron-3.5-super-vl:free`), reasoning tokens can consume `max_tokens` and truncate the JSON if capped at 600.
   - `free-groq` (5 runs) and `judge-groq` (5 runs) share `GROQ_API_KEY` and an 8,000 TPM limit; 10 back-to-back calls can hit HTTP 429 even on a healthy slot. Should the script pace free-slot calls (sleep between Groq requests based on TPM, with no retries on either free or paid calls), or fire them back-to-back and count any 429 as a failure?
3. **Metric definitions for Steps 2 and 3.**
   - Step 3 says "Record the same fields as step 2", but "quotes that are literal substrings of the cited chunk out of N" does not apply to the judge schema `{"correct": boolean, "reason": string}`. What should replace it for judges (e.g., `N/A`, or matching an expected `correct` verdict out of N)?
   - In Step 2: confirm that "valid JSON out of N" means JSON conforming to the full contract schema (required keys and types, not merely parseable JSON), that the quote metric counts runs (out of N) where every citation in the response has a valid chunk index and matching quote (with at least one citation), and whether substring matching should be literal (`quote in chunk`), `R-ANS-02` whitespace-and-case-normalized, or both recorded.
4. **Embedding RPD-per-batch check (`provider-limits.md:54` vs. Item 4).** `provider-limits.md:54` states "T-004 checks whether one request with several texts counts as one request", whereas Item 4 only asks whether batches of 100 and 250 short sentences are accepted. The OpenAI-compatible `/embeddings` response may not expose Google's RPD counter. Should the script log any non-secret rate-limit headers and leave RPD-per-batch confirmation to the owner's dashboard check after the run, or drop that check from `provider-limits.md` in Item 8?

Answered in the Spec section by the writer: question 1 in step 2 (production-sized prompts) and step 3; question 2 in steps 2, 3 and 5; question 3 in steps 2 and 3; question 4 in step 4. Spec check closed.

## Handoff (implementer)

### Step 1 — Smoke script (ready for orchestrator run)

**What changed.**
- `spikes/provider_smoke.py` — throwaway PEP 723 script (`httpx==0.29.0` only) implementing items 1–8 of the spec:
  - Constant `SLOTS` table matching `docs/spec/provider-limits.md` (`free-gemini`, `free-groq`, `free-openrouter`, `paid-gemini`, `judge-groq`, `judge-gemini`) plus `gemini-embedding-001` free/paid constants; runtime `.env` parser keeping keys in memory only.
  - Answer smoke test: Portuguese aircraft maintenance records question with 8 numbered ~1,000-character chunks (chunk 2 in PT with the main answer, chunk 6 in EN with the supporting fact, 6 mixed-language distractors), `response_format` JSON schema matching `architecture.md` section 5, `max_tokens=600`, 5 runs per free slot and 2 on `paid-gemini`, recording full-schema validity, literal and `R-ANS-02`-normalized quote verification, per-run `finish_reason`, `usage.completion_tokens_details.reasoning_tokens` when present, and medians for latency, `prompt_tokens`, and `completion_tokens`.
  - Judge smoke test: ~5,000-character rubric + question + excerpts + reference answer + alternating correct/wrong candidate answers (starting with correct), `response_format` JSON schema `{"correct": boolean, "reason": string}`, `max_tokens=300`, 5 runs on `judge-groq` and 2 on `judge-gemini`, recording schema validity, expected-verdict matches, `finish_reason`, reasoning tokens, and medians.
  - Embedding smoke test (`gemini-embedding-001`): free key (`EMBED_API_KEY`) dimension, three cosine similarities (PT vs EN translation, PT vs unrelated EN, EN translation vs unrelated EN), batches of 100 and 250 short sentences with batch-100 latency, and `x-ratelimit*` response header capture (with the non-observability note when absent), followed by 1 paid-key call (`EMBED_PAID_API_KEY`) confirming the same dimension.
  - Per-key pacing (`max(60 / RPM, tokens * 60 / TPM)` with shared Groq key pacing across `free-groq` and `judge-groq`), zero retries, central `SmokeClient` paid-call guard capped at `MAX_PAID_CALLS = 5` (incremented before sending so failed paid requests count; planned total: 2 answer + 2 judge + 1 embedding = 5), secret redaction across all errors, previews, stdout, and `spikes/data/provider_smoke.json` (HTTP errors truncated to 300 chars after redaction).
- `docs/spec/provider-limits.md` — not yet updated (deferred to step 9 once the orchestrator runs the script and writes `spikes/data/provider_smoke.json`).

**Verification output.**
- `uv run spikes/provider_smoke.py`: Not run: the orchestrator runs it with the keys.
- Secret-pattern `git grep` check: Not run (outside headless command allowlist; `spikes/provider_smoke.py` contains only env var names, no key patterns or values).
- `git status -uall` (before this Handoff edit):
  ```
  On branch chore/T-004-provider-smoke-test
  Untracked files:
    (use "git add <file>..." to include in what will be committed)
  	spikes/provider_smoke.py

  nothing added to commit but untracked files present (use "git add" to track)
  ```

**Deviations from the spec.** None.

**Notes.**
- `.env` was never opened and `spikes/provider_smoke.py` was never executed (per Owner conditions and Headless mode). Because Python execution is not permitted in this session, the script was verified by manual line-by-line review rather than runtime execution; the orchestrator's run of `uv run spikes/provider_smoke.py` will be the first live execution.
- `SLOTS` orders `free-openrouter` and `paid-gemini` between `free-groq` and `judge-groq` so Groq's 8,000 TPM budget naturally refills while other providers run; `SmokeClient` still enforces full per-key RPM/TPM waits (keyed by SHA-256 of the loaded key value) if less time has elapsed.
- `spikes/provider_smoke.py` keeps total planned paid-key calls at exactly 5 (`paid-gemini`: 2, `judge-gemini`: 2, `EMBED_PAID_API_KEY`: 1), and refuses any 6th paid request before sending.
- Unstaged changes (`spikes/provider_smoke.py` and this task file) are left in the working tree for the orchestrator.

### Orchestrator run 1 (2026-12-08, all slots, 5 of 5 paid calls)

No key value in the printed output, in `spikes/data/provider_smoke.json`, in the script or in this file (checked by searching for each key value). Summary of the printed table:

| Slot | Valid | Quotes ok | Finish | Median tokens in / out (reasoning) |
|---|---|---|---|---|
| `free-gemini` | 5/5 | 0/5 (all `answerable: false`) | stop:5 | 1,767 / 25 |
| `free-groq` | 1/5 | 1/5 | 4 × HTTP 400 `json_validate_failed`, length:1 | 1,989 / 600 (395) |
| `free-openrouter` | 0/5 | 0/5 | length:5, empty content | 1,853 / 600 (600) |
| `paid-gemini` | 2/2 | 0/2 (all `answerable: false`) | stop:2 | 1,767 / 25 |
| `judge-groq` | 2/5, verdict 2/5 | — | 3 × HTTP 400 `json_validate_failed`, stop:2 | 1,091 / 250 (182) |
| `judge-gemini` | 0/2 | — | length:2 (about 285 hidden reasoning tokens) | 955 / 26 |

Embeddings: dimension 3,072 (free and paid keys); batch of 100 refused with HTTP 429, batch of 250 refused with HTTP 400; no `x-ratelimit` headers; cosine PT↔EN translation 0.919, PT↔unrelated 0.466, EN translation↔unrelated 0.479.

### Rework round 1 — Smoke script updated (ready for orchestrator run 2)

**What changed.**
- `spikes/provider_smoke.py` — updated for Rework round 1 items R1–R7 (still PEP 723 with `httpx==0.29.0` only; no new dependencies):
  - **R1 (Reasoning control per slot):** Added `reasoning_params` per `Slot`, unpacked into chat payloads and recorded as `reasoning_setting` in the JSON output: `{"reasoning_effort": "low"}` for `free-gemini`, `paid-gemini`, `judge-gemini`, `free-groq`, and `judge-groq`; `{"reasoning": {"effort": "low"}}` for `free-openrouter`.
  - **R2 (Second question):** Split into `ANSWER_QUESTION_A` (two-part, chunks 2 + 6) and `ANSWER_QUESTION_B` (single-part in Portuguese, answered by chunk 2 alone: how long general maintenance records must be kept). Each answer slot runs both questions for `slot.runs` runs and records all metrics per question under `questions["A"]` and `questions["B"]` (including `answerable_true`, schema validity, literal/normalized quote counts, `finish_reasons`, `completion_tokens_per_run`, `reasoning_tokens_per_run`, and medians).
  - **R3 (Token budget probe):** On free slots only (`not smoke.is_paid_request(...)`), if any run for a question or judge ends with `finish_reason == "length"` at `max_tokens=600` (answers) or `300` (judges), runs `PROBE_RUNS = 3` extra calls with `max_tokens=1500` and records `completion_tokens_per_run`, `reasoning_tokens_per_run`, medians, and full run details under `token_budget_probe`. Paid slots never trigger the probe.
  - **R4 (CLI selection and paid cap):** Added `--slots name1,name2` (default: all), `--skip-embeddings`, and `--max-paid N` (default `0`). `SmokeClient` enforces `max_paid_calls` before sending (counting failed paid calls as before).
  - **R5 (Timestamped results file):** Writes `spikes/data/provider_smoke-<YYYYMMDDTHHMMSSZ>.json` (collision-safe, Windows-safe) so earlier runs and `spikes/data/provider_smoke.json` are never overwritten.
  - **R6 (Embedding dimension 768):** Added a free-key 3-sentence similarity call with `dimensions: 768` alongside the default-dimension call, recording whether the endpoint accepted and honored `dimensions=768`, returned dimension, all three cosine similarities, separation margin (`PT↔EN_trans - PT↔EN_unrel`), and `recommended_embed_dim` (`768` if accepted at dim 768 with margin `>= 0.20`, otherwise `3072`).
  - **R7 (Largest working batch):** Dropped batches of 100 and 250; added free-key batches of 10, 25, and 50 short sentences, stopping at the first refusal and recording status, latency, error, `batches_skipped_after_refusal`, and `largest_accepted_batch`. Extended `SmokeClient` pacing with `request_units=len(texts)` on embedding calls so batches pace strictly under 100 RPM and 30,000 TPM even if the provider counts each text in a batch as a request.
  - **R8 (Report findings):** Deferred to step 9 (report update to `docs/spec/provider-limits.md`) after the orchestrator completes run 2.
- `docs/spec/provider-limits.md` — unchanged (deferred to step 9 after run 2).

**Verification output.**
- `uv run spikes/provider_smoke.py`: Not run: the orchestrator runs it with the keys.
- Suggested orchestrator commands matching the owner approval:
  - Free slots + embeddings: `uv run spikes/provider_smoke.py --slots free-gemini,free-groq,free-openrouter,judge-groq --max-paid 0`
  - Paid judge (`judge-gemini` alone, 2 calls): `uv run spikes/provider_smoke.py --slots judge-gemini --skip-embeddings --max-paid 2`
- Secret-pattern `git grep` check: Not run (outside headless command allowlist; verified by line-by-line review that `spikes/provider_smoke.py` contains only env var names, no keys, and passes stdout, errors, previews, and JSON through `redact_secrets`).
- `git status -uall` (before this Handoff edit):
  ```
  On branch chore/T-004-provider-smoke-test
  Changes not staged for commit:
    (use "git add <file>..." to update what will be committed)
    (use "git restore <file>..." to discard changes in working directory)
  	modified:   spikes/provider_smoke.py

  no changes added to commit (use "git add" and/or "git commit -a")
  ```

**Deviations from the spec.** None.

**Notes.**
- `.env` was never opened and `spikes/provider_smoke.py` was never executed (per Owner conditions and Headless mode). The entire modified script was verified by manual line-by-line review; the orchestrator's run will be the first live execution of the updated script.
- In `run_embeddings`, when `smoke.paid_calls_sent >= smoke.max_paid_calls` (such as `--max-paid 0`), stdout logs `[embeddings-paid] skipped (paid-call cap 0 reached)` while `call_embeddings` still routes through `SmokeClient`, which refuses the request before sending so `paid_calls_sent` remains `0 / 0` and the JSON schema stays consistent.
- In `run_judge_batch`, `content_preview` is now also captured (redacted, truncated to 300 chars) when a valid judge response's verdict disagrees with `expected_correct`, making any false verdict inspectable in the JSON output.
- Unstaged changes (`spikes/provider_smoke.py` and this task file) are left in the working tree for the orchestrator.

### Orchestrator run 2 (2026-12-08, after rework round 1)

Two invocations: `uv run spikes/provider_smoke.py --slots free-gemini,free-groq,free-openrouter,judge-groq --max-paid 0` (results `spikes/data/provider_smoke-20261208T231405Z.json`, 0 paid calls) and `uv run spikes/provider_smoke.py --slots judge-gemini --skip-embeddings --max-paid 2` (results `spikes/data/provider_smoke-20261208T232348Z.json`, 2 of 2 paid calls, approved by the owner). Paid calls in T-004: 5 in run 1 plus 2 here, 7 in total. No key value in either printed output, in the two results files, in the script or in this file (checked by searching for each key value).

Summary of the printed tables (reasoning set to low on every slot):

| Slot | Question or mode | Valid | Answerable | Quotes literal / normalized | Finish | Median tokens in / out (reasoning) |
|---|---|---|---|---|---|---|
| `free-gemini` | A | 5/5 | 5/5 | 5/5 / 5/5 | stop:5 | 1,767 / 290 |
| `free-gemini` | B | 5/5 | 5/5 | 5/5 / 5/5 | stop:5 | 1,753 / 179 |
| `free-groq` | A | 5/5 | 5/5 | 3/5 / 4/5 | stop:5 | 1,941 / 361 (65) |
| `free-groq` | B | 5/5 | 5/5 | 2/5 / 2/5 | stop:5 | 1,927 / 202 (40) |
| `free-openrouter` | A at 600 | 0/5 | 0/5 | 0/5 / 0/5 | length:5 | 1,853 / 600 (600) |
| `free-openrouter` | A at 1,500 | 1/3 | 1/3 | 1/3 / 1/3 | length:2, stop:1 | 1,853 / 1,500 (1,500) |
| `free-openrouter` | B at 600 | 1/5 | 1/5 | 1/5 / 1/5 | length:4, stop:1 | 1,837 / 600 (600) |
| `free-openrouter` | B at 1,500 | 3/3 | 3/3 | 3/3 / 3/3 | stop:3 | 1,837 / 878 (750) |
| `judge-groq` | 300 | 5/5, verdict 5/5 | — | — | stop:5 | 1,062 / 98 (25) |
| `judge-gemini` | 300 | 2/2, verdict 2/2 | — | — | stop:2 | 955 / 48 |

Embeddings (free key): default dimension 3,072, margin PT↔translation minus PT↔unrelated 0.453; `dimensions: 768` accepted (returned 768), similarities 0.916 / 0.426 / 0.440, margin 0.490; batches of 10, 25 and 50 accepted (latency 1.2 s, 1.5 s, 2.8 s); no `x-ratelimit` headers. The paid embedding check was refused by the guard in this run (cap 0); run 1 confirmed the paid key returns 3,072 dimensions.

Next step: the implementer does step 9 (report) from the three results files: `spikes/data/provider_smoke.json` (run 1), and the two files above (run 2). Run 2 supersedes run 1 for every slot it ran; `paid-gemini` uses the same model as `free-gemini` and was not rerun.

### Step 2 — Report (ready for review)

**What changed.**
- `docs/spec/provider-limits.md` — completed step 9 and R6–R8 from `spikes/data/provider_smoke.json` (run 1), `spikes/data/provider_smoke-20261208T231405Z.json` (run 2, free slots + embeddings), and `spikes/data/provider_smoke-20261208T232348Z.json` (run 2, `judge-gemini`), with run 2 superseding run 1 for every slot it ran:
  - Filled the *Structured output* column for all kept answer slots (`free-gemini`, `free-groq`, `paid-gemini`) and judge slots (`judge-groq`, `judge-gemini`).
  - Dropped `free-openrouter` (`nvidia/nemotron-3.5-super-vl:free`) from the active `LLM_SLOTS` table and documented the exact failure and latency evidence under *Dropped slots* (0/5 Q-A and 1/5 Q-B at `max_tokens=600` even with `reasoning: {"effort": "low"}`; still 1/3 on Q-A at `max_tokens=1,500` with 14.8 s median latency, 18.1 s on the lone passing run, and 9.2 s on Q-B, above D-003's ~5 s non-streaming threshold).
  - Recorded `EMBED_DIM` (default `3,072` confirmed on free and paid keys in run 1; **`768` recommended** per R6 after `dimensions: 768` was accepted on the free key with 0.4896 separation margin vs 0.4525 at 3,072), all three cosine similarities at 3,072 and 768, batch results (10 / 25 / 50 accepted in 1,249 / 1,500 / 2,755 ms; run 1 batch of 100 refused HTTP 429 and 250 refused HTTP 400 `at most 100 requests can be in one batch`; largest working tested batch = **50**), and the absence of `x-ratelimit*` headers.
  - Added *Smoke-test measurements (T-004, 2026-12-08)* with measured median latency, `finish_reason`, and median tokens (in / out / reasoning / total) per slot and question, plus the `finish_reason` findings contrasting run 1 truncation against run 2 clean `stop` across all kept slots.
  - Added R8 findings under *Notes for later tasks* for T-021, T-024, T-027, and T-029 (per-slot reasoning control and output-token limits; `gemini-3.5-flash-lite` 7/7 `answerable: false` in run 1 flipping to 5/5 `answerable: true` + 5/5 literal quotes in run 2 under `reasoning_effort: "low"`; `free-groq` quote fidelity 4/5 normalized Q-A and 2/5 Q-B; explicit `dimensions: EMBED_DIM` and batch cap ≤ 50).
  - Kept the active T-002 / D-015 ceilings (`GLOBAL_LLM_CALLS_PER_DAY = 420`, `GLOBAL_EMBED_CALLS_PER_DAY = 700`, evaluation target `90` questions/day, paid caps `$0.50` / `$0.01`) unchanged pending owner gates, while showing the recomputed T-004 values alongside them.
- `docs/tasks/T-004-provider-smoke-test.md` — added this Step 2 report handoff. No changes under `apps/`, `spikes/`, `docs/spec/architecture.md`, `docs/spec/requirements.md`, or `docs/decisions.md`.

**Verification output.**
- `uv run spikes/provider_smoke.py`: Not run: the orchestrator runs it with the keys (completed in orchestrator runs 1 and 2 above; 7 paid calls total: 5 in run 1 + 2 owner-approved in run 2).
- Secret-pattern `git grep` check: Not run (outside headless command allowlist; verified by line-by-line review that `docs/spec/provider-limits.md` and this file name only env vars and contain no key values or key prefixes).
- `git status -uall` and `git diff --stat` (after editing `docs/spec/provider-limits.md`, before this Handoff edit):
  ```
  On branch chore/T-004-provider-smoke-test
  Changes not staged for commit:
    (use "git add <file>..." to update what will be committed)
    (use "git restore <file>..." to discard changes in working directory)
  	modified:   docs/spec/provider-limits.md

  no changes added to commit (use "git add" and/or "git commit -a")
   docs/spec/provider-limits.md | 110 +++++++++++++++++++++++++++++++------------
   1 file changed, 79 insertions(+), 31 deletions(-)
  ```

**Proposed spec and limit changes (owner gates — not applied in T-004).**
1. **`docs/spec/architecture.md` (sections 3, 7, 9):**
   - Section 7 (`LLM_SLOTS`, line 130): drop `free-openrouter`; active free answer slots become `free-gemini` and `free-groq`, paid slot `paid-gemini`, judges `judge-groq` and `judge-gemini`, embeddings `gemini-embedding-001`.
   - Section 7 (`LLM_SLOTS` and `JUDGE_SLOTS`, lines 124, 128): add optional per-slot `reasoning_params` (JSON object merged into chat requests, e.g., `{"reasoning_effort": "low"}` for Google and Groq) and optional per-slot `max_output_tokens` (int overriding the global default when a reasoning slot needs more headroom).
   - Sections 3, 7, 9 (`EMBED_DIM`, lines 44, 127, 170): fix `EMBED_DIM` to **`768`** (sent explicitly via `dimensions: EMBED_DIM` on every `/embeddings` request), and add `EMBED_BATCH_SIZE` (default **`50`**, ≤ 100 hard API limit) to section 9 so batch size is configured, not hard-coded.
   - Section 9 (`GLOBAL_LLM_CALLS_PER_DAY`, line 163): change from **`420`** to **`410`**. Measured answer tokens differed by >20% from the 3,300 estimate on every kept slot (`free-gemini`: 2,057 Q-A / 1,932 Q-B, −37.7% / −41.5%; `free-groq`: 2,302 Q-A / 2,129 Q-B, −30.2% / −35.5%). With `free-openrouter` dropped (−50 RPD) and `free-groq` recomputed at `200,000 / 2,302 = 86` calls/day, total free capacity is `500 + 86 = 586` calls/day; 70% = `410.2`, rounded down to **`410`**. (`GLOBAL_EMBED_CALLS_PER_DAY = 700`, `PAID_DAILY_CAP_USD = 0.50`, and `PAID_MAX_REQUEST_USD = 0.01` remain unchanged.)
2. **Evaluation capacity per day (for T-013, T-014, T-028):**
   - Both judge slots measured >20% below the 1,500-token estimate (`judge-groq`: median `1,141`, −23.9%; `judge-gemini`: median `1,003.5`, −33.1%). Recomputing `judge-groq` (`200,000 / 1,141 = 175` judged questions/day max) raises the 70% daily planning capacity from **`90`** to **`120`** questions/day (or **`105`** using the 5-run mean of `1,299` that includes run 5's `1,830`-prompt-token outlier). Curators may plan conservatively with `105–120` until T-029 measures on real golden-set prompts.
3. **`docs/spec/requirements.md` (`R-ABU-08`, line 101):**
   - Clarify `R-ABU-08` so a slot's optional `max_output_tokens` may override `ANSWER_MAX_OUTPUT_TOKENS` for reasoning models, while keeping `ANSWER_MAX_OUTPUT_TOKENS = 600` as the default (which passed 20/20 on both kept answer slots under `reasoning_effort: "low"`).
4. **`docs/decisions.md` (new entry `D-016`, amending `D-015`):**
   - Record dropping `free-openrouter`, keeping `free-gemini` / `free-groq` / `paid-gemini` / `judge-groq` / `judge-gemini`, setting `EMBED_DIM = 768` and `EMBED_BATCH_SIZE = 50`, adding per-slot reasoning/output-token config, and updating `GLOBAL_LLM_CALLS_PER_DAY` from `420` to `410`.

**Deviations from the spec.** None.

**Notes.**
- `.env` was never opened and `spikes/provider_smoke.py` was never executed (per Owner conditions and Headless mode).
- **Open owner dashboard check (embeddings RPD):** Neither run returned any `x-ratelimit*` header on `/embeddings`. Confirm on the Google AI Studio dashboard whether one batched call of 50 texts counts as 1 request or 50 requests toward the 1,000 RPD free quota. Run 1's HTTP 429 on a 100-item batch immediately following a 3-sentence call and the HTTP 400 error wording (`at most 100 requests can be in one batch`) indicate per-text request counting against RPM at minimum; if RPD is also per-text, T-021 / T-041 should meter `GLOBAL_EMBED_CALLS_PER_DAY` by embedded texts rather than HTTP requests.
- `paid-gemini` was not rerun in run 2 (staying within the paid cap) and `dimensions: 768` was tested on `EMBED_API_KEY` only; both use the same models and OpenAI-compatible Google endpoint as their free counterparts.
- Unstaged changes (`docs/spec/provider-limits.md` and `docs/tasks/T-004-provider-smoke-test.md`) are left in the working tree for the orchestrator to commit and review.

## Review (reviewer)

Reviewed in a new session from the files: `git diff main...HEAD` (commits `0cf1441`..`58f0ea3`), `spikes/provider_smoke.py`, `docs/spec/provider-limits.md`, and the three gitignored results files `spikes/data/provider_smoke.json` (run 1), `spikes/data/provider_smoke-20261208T231405Z.json` (run 2, free slots and embeddings) and `spikes/data/provider_smoke-20261208T232348Z.json` (run 2, `judge-gemini`). I did not run the script against providers and did not open `.env`.

### Requirements

| ID | Result | Evidence |
|---|---|---|
| `R-LLM-01` | pass | Every call goes through one OpenAI-compatible `/chat/completions` path (`provider_smoke.py:914-991`), and the slots are data (`SLOTS`, `:72-145`). The report names the kept slots and says why `free-openrouter` was dropped (`provider-limits.md:7,17-21`). |
| `R-LLM-05` | pass | One embedding model with a free and a paid key (`:147-154`, `:1314-1430`). Run 1 JSON: free and paid both return 3,072 dimensions, `same_dimension_as_free: true`. See minor m5: `dimensions: 768` was not checked on the paid key. |
| `R-ANS-01` | pass | The answer schema matches `architecture.md` section 5 (`:309-347`) and is checked in full (`:628-654`). Run 2 JSON: `free-gemini` and `free-groq` give 5/5 valid on both Q-A and Q-B. |
| `R-EVL-05` | pass | Judges on two providers (`judge-groq`, `judge-gemini`). Run 2 JSON: 5/5 and 2/2 valid, with 5/5 and 2/2 verdicts matching. The candidates alternate starting with the correct one (`:1138`). |

### Spec items and rework items

| Item | Result | Evidence |
|---|---|---|
| 1. Slots and `.env` | pass | Six slots whose RPM and TPM match `provider-limits.md` (`:72-145`). `.env` is parsed with no dependency and kept in memory (`:487-508`). PEP 723 with `httpx==0.29.0` only (`:1-6`). |
| 2. Answer slots | pass | 8 chunks of 966-1,021 chars, chunk 2 PT and chunk 6 EN (`:176-291`; `prompt_stats` in the JSON). Full-schema validity (`:628-654`). Quotes counted both literal and normalized as `R-ANS-02`, needing at least one citation and a chunk that was sent (`:657-689`). Records `finish_reason`, reasoning tokens and medians (`:994-1013`). |
| 3. Judges | pass | Judge prompt 4,914 / 4,854 chars. Strict schema (`:441-456`, `:692-701`), `max_tokens` 300 (`:34`, `:1192`), verdict matches recorded (`:1172-1183`). |
| 4. Embeddings | pass | Dimension, the three similarities, `x-ratelimit*` capture with the note when none come back (`:574-580`, `:1400-1414`), and the paid check (`:1423-1432`). |
| 5. Pacing, no retries | pass | Per-key wait of `max(60/RPM, tokens×60/TPM)`, keyed by a hash of the key value, so `free-groq` and `judge-groq` share one budget (`:804-829`). One `post` per run and no retry loop (`:892`). See minor m7. |
| 6. Paid-call guard | pass | The count goes up before sending, so a failed request counts (`:876-884`). The guard refuses once the cap is reached (`:855-882`). |
| 7. No secrets in output | pass | `Authorization: Bearer` header only, never the key in the URL (`:886-889`). Every saved or printed string is redacted, including URL-encoded variants (`:511-536`, `:571`, `:579`, `:896`, `:1701`, `:1772`). Errors are cut to 300 chars (`:38`, `:571`). |
| 8. Results file | pass | One row per slot (`:1579-1702`). The JSON goes under `spikes/data/`, which `.gitignore:46` ignores (`git check-ignore` confirms). |
| 9. Report | pass | Structured output column, `EMBED_DIM`, tokens per call, batches, similarities, `finish_reason` findings, kept and dropped slots (`provider-limits.md:13-76`). Ceiling and capacity proposals are in the Handoff only. |
| R1 reasoning per slot | pass | `reasoning_effort: "low"` for Groq and Gemini, `reasoning: {"effort": "low"}` for OpenRouter (`:83-143`). Merged into the payload (`:1032`, `:1145`) and recorded as `reasoning_setting` (`:1123`, `:1213`; present in the run 2 JSON). |
| R2 question B | pass | `ANSWER_QUESTION_B` (`:167-174`). Each question gets the same runs and its own metrics (`:1089-1114`). |
| R3 token budget probe | pass | Free slots only, triggered by any `length`, 3 runs at 1,500 tokens (`:1098-1108`, `:1195-1204`). Exercised on `free-openrouter` Q-A and Q-B (run 2 JSON). |
| R4 CLI and paid cap | pass | `--slots`, `--skip-embeddings`, `--max-paid` with default 0 (`:37`, `:1500-1546`). `uv run --script spikes/provider_smoke.py --help` works without keys and prints all three options with "default: 0". |
| R5 file per run | pass | `provider_smoke-<UTC>.json`, made collision-safe (`:1487-1497`). The run 1 file is unchanged (mtime 20:00, before both run 2 files). |
| R6 dimension 768 | pass | `:1329-1342`, `:1374-1398`. Run 2 JSON: accepted, 768 returned, 0.9157 / 0.4261 / 0.4402, margin 0.4896, recommendation 768. |
| R7 batches 10/25/50 | pass | `:158`, `:1344-1365`, pacing per text (`:1242`, `:819-820`). Run 2 JSON: all three HTTP 200 in 1,248.5 / 1,499.8 / 2,755.0 ms. |
| R8 findings | pass | Per-slot reasoning and output limit (`provider-limits.md:100`). The 7-of-7 `answerable: false` from run 1 (`:102`). Changes to `architecture.md` and `requirements.md` are proposed in the Handoff only. |
| Verification: paid calls | pass, with a note | 5 in run 1 plus 2 in run 2, 7 in total, above the original 5. The 2 extra calls on `judge-gemini` are recorded in the Spec as owner-approved, and run 2's JSON shows `paid_calls_sent` 0/0 and 2/2. |
| Verification: no key | pass | The `git grep -nE "AIza…|gsk_…|sk-or-v1-…"` given in the brief returns nothing (exit 1). The same pattern finds 0 matches in `git log main..HEAD -p` and in all three results files (`Bearer` also 0). I printed counts only. |

### Report against the results files

Spot-checked against the JSON, and all of these match: valid counts, answerable counts, literal and normalized quotes, finish reasons per run, median latency and tokens per slot and question (for example `free-groq` Q-A per-run totals 2,186 / 2,334 / 2,302 / 2,239 / 2,343, median 2,302), the probe figures (1,418 out and 1,167 reasoning in 18,067 ms; Q-B probe 853 / 1,009 / 878), the `judge-groq` run 5 outlier of 1,830 prompt tokens with a 5-run mean of 1,299, `judge-gemini` run 1 hidden tokens of 284 and 234 (total minus prompt minus completion), and the embedding similarities, margins, latencies and batch results.

Arithmetic recomputed: 200,000 / 2,302 = 86.9, so 86. 500 + 86 = 586. 70% of 586 = 410.2, so 410. 200,000 / 1,141 = 175.3, so 175. 70% of 175 = 122.5, so 120 when rounded down to the ten as T-002 did. Paid Q-A answer = $0.0012551, Q-B = $0.0009734, `judge-gemini` call = $0.000623. Percentages: −37.7 / −41.5 / −30.2 / −35.5 / −23.9 / −33.1 %. All correct except m2 and m3 below.

### Checks run

```
$ cd apps/api && uv run ruff check ../../spikes/provider_smoke.py
E501 Line too long (102 > 100)
   --> E:\Portfolio\projetos\01-crosscheck-ai\spikes\provider_smoke.py:881:101
Found 1 error.
$ uv run ruff format --check ../../spikes/provider_smoke.py
1 file would be reformatted
```

The repository root has no ruff config, so ruff was run from `apps/api` using its config.

### Must not contain

- Secrets: none (see above).
- `docs/spec/architecture.md`, `docs/spec/requirements.md`, `docs/decisions.md`, `apps/`: not in the diff (`git diff main...HEAD --name-only` on those paths is empty).
- New dependencies: none in `apps/`. The script uses only `httpx==0.29.0`, as the spec says.
- `.gitignore`: not changed. `spikes/data/` was already ignored on `main`.

### Findings

No blockers. No majors.

- **m1 (minor):** ruff fails on the script: 1 × E501 at `provider_smoke.py:881`, and `ruff format` would rewrite 10 places. `spikes/` is not part of CI and the spec waives tests. `spikes/pdf_extraction.py` from T-003 fails the same way and was merged.
- **m2 (minor):** `provider-limits.md:116`: "or **105** at the 5-run mean" breaks the rounding used everywhere else. 70% of 153 = 107.1, which gives 100 rounded down to the ten (as for 410, 120 and 90), or 107 rounded down to the unit. Also, "122.5, rounded down" gives 120 only under the ten rule, and the line should say so.
- **m3 (minor):** `provider-limits.md:118`: 120 × $0.000623 = $0.0748, which rounds to **$0.07**, not $0.08.
- **m4 (minor):** `provider-limits.md:104` says "the `vector(768)` column". `architecture.md:44` defines `vector(EMBED_DIM)`, so the column is 768 only if the proposal is approved.
- **m5 (minor):** `EMBED_DIM` = 768 is recommended, but `dimensions: 768` was checked only on the free key. The paid fallback (`R-LLM-05`) at 768 is not confirmed. The Handoff Notes say this, but `provider-limits.md:33` does not list it as an open check. It needs one paid call, which is an owner gate.
- **m6 (minor):** `paid-gemini` is marked **Kept** from run 1 evidence, which was 2/2 `answerable: false`, the failure mode the rework fixed. That it works with `reasoning_effort: "low"` is inferred from `free-gemini` (same model), not measured. The table cell says so. T-021 should confirm it on the first paid call.
- **m7 (minor, note for T-021):** Embedding pacing waits on the *previous* call's text count (`:819-820`), not the next one's. A 1-text call followed by a 100-text batch would go out after 0.6 s, which is the run 1 failure pattern. Run 2's order (3, 3, 10, 25, 50) stayed under the limit. The provider layer should pace on the batch about to be sent.
- **m8 (minor):** The branch also flips T-003 to `done` (`docs/PLAN.md`, `docs/tasks/T-003-pdf-extraction-spike.md`, commit `632ae8d`). This is orchestrator housekeeping unrelated to T-004 and harmless.

### Verdict

`approved`. The owner still has to decide the proposals in the Handoff (`EMBED_DIM` 768, `EMBED_BATCH_SIZE` 50, per-slot reasoning and output limits, `GLOBAL_LLM_CALLS_PER_DAY` 410, evaluation capacity 120, D-016, and the `R-ABU-08` wording). They are owner gates under `AGENTS.md` section 6 and are not part of this approval.

### Owner-requested fixes before merge (orchestrator, 2026-12-08)

The owner asked for these before merging PR #7. They are trivial and change no logic, so they were made by the orchestrator, not sent back as a rework round.
- Review m2, m3, m4 in `docs/spec/provider-limits.md`: the 5-run-mean alternative is now 100 questions per day (70% of 153, rounded down to the ten); the 120-question `judge-gemini` cost is $0.07; the embedding column is `vector(EMBED_DIM)`.
- Review m1: `uv run ruff format` on `spikes/provider_smoke.py` and one long line split. `uv run ruff check ../../spikes/provider_smoke.py` (from `apps/api`): `All checks passed!`; `uv run ruff format --check`: `1 file already formatted`.
- Review m5: one owner-approved paid call on `EMBED_PAID_API_KEY` with `dimensions: 768` returned 768 dimensions (HTTP 200, 856 ms). Paid calls in T-004: 8 in total. No key value in the output (checked).

