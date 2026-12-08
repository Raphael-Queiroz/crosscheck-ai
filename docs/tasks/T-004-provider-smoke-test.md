# T-004 — Provider smoke test: structured output and embeddings

- **Status:** in-progress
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

## Review (reviewer)
