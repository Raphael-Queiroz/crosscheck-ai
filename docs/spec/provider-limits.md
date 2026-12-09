# Provider limits

Real limits of each AI provider, read by the owner on each provider's dashboard on 2026-12-08 (T-002). Published limits on third-party sites are not used.
Prices of the paid project come from the official Gemini API pricing page (`https://ai.google.dev/gemini-api/docs/pricing`, which redirects to `https://aistudio.google.com/docs/pricing`), Standard tier, read on 2026-12-08.
Keys live only in the local `.env` and on the server. This file names the variables, never the values.

The rows below are the **active** slots confirmed by T-004 on 2026-12-08 (run 1 without reasoning controls; run 2 with each provider's lowest reasoning setting, superseding run 1 for every slot it ran). `free-openrouter` failed T-004 and was dropped (see *Dropped slots* below).

## Answer slots (`LLM_SLOTS`)

| Slot | Provider and tier | Key variable | Model | Base URL | RPM | RPD | TPM | Structured output | Data use of the tier | Price per 1M tokens (in / out) | Checked |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `free-gemini` | Google AI Studio, free tier (Default Gemini Project) | `GEMINI_FREE_API_KEY` | `gemini-3.5-flash-lite` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 15 | 500 | 250,000 | **Kept** (`reasoning_effort: "low"`, `max_tokens=600`): 10/10 valid (5/5 Q-A, 5/5 Q-B), 10/10 `answerable: true`, 10/10 literal & normalized quotes, 10/10 `stop`. Run 1 without reasoning control returned 5/5 valid schema but 5/5 `answerable: false`. | Prompts and responses may be used by Google to improve its products. | $0 / $0 | 2026-12-08 |
| `free-groq` | Groq, Free plan | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `https://api.groq.com/openai/v1` | 30 | 1,000 (and 200,000 tokens per day) | 8,000 | **Kept** (`reasoning_effort: "low"`, `max_tokens=600`): 10/10 valid (5/5 Q-A, 5/5 Q-B), 10/10 `answerable: true`, quotes 3/5 literal & 4/5 normalized (Q-A) and 2/5 literal & 2/5 normalized (Q-B), 10/10 `stop`. Run 1 without reasoning control had 4/5 HTTP 400 `json_validate_failed` and 1/5 `length`. | Zero data retention off: inputs and outputs may be kept up to 30 days for reliability and compliance; not used for training. | $0 / $0 | 2026-12-08 |
| `paid-gemini` | Google AI Studio, paid tier "Pago 1" (separate project `crosscheck-paid`) | `GEMINI_PAID_API_KEY` | `gemini-3.5-flash-lite` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 4,000 | 150,000 | 4,000,000 | **Kept** (run 1 paid key: 2/2 valid schema, 2/2 `stop`, 2/2 `answerable: false` without reasoning control; not rerun in run 2 to stay within the paid cap; same model and endpoint as `free-gemini`, confirmed 10/10 with quotes under `reasoning_effort: "low"`). | Paid tier: Google does not use the data for training. | $0.30 / $2.50 | 2026-12-08 |

### Dropped slots

| Slot | Provider and tier | Key variable | Model | Base URL | RPM | RPD | Reason dropped (T-004) |
|---|---|---|---|---|---|---|---|
| `free-openrouter` | OpenRouter, free variants (<10 credits) | `OPENROUTER_API_KEY` | `nvidia/nemotron-3.5-super-vl:free` | `https://openrouter.ai/api/v1` | 20 | 50 (resets 00:00 UTC) | Fails structured output at `max_tokens=600` even with `reasoning: {"effort": "low"}`: 0/5 Q-A and 1/5 Q-B valid (9/10 `finish_reason: length`, reasoning consuming the budget). In the `max_tokens=1,500` probe it still failed 2/3 on Q-A (`length`, 1,500/1,500 reasoning, empty content) with median latency 14.8 s (18.1 s on the lone passing run) and 9.2 s on Q-B (3/3 `stop`), far above D-003's ~5 s non-streaming threshold. |

### Third free provider candidates (T-021, 2026-12-09)

Run with `uv run spikes/provider_smoke.py --slots free-openrouter-muse,free-openrouter-particle --skip-embeddings --max-paid 0` (same prompts as T-004; 0 paid calls). Both on OpenRouter free variants (`OPENROUTER_API_KEY`, 20 RPM, 50 RPD shared by all `:free` models of the account, resets 00:00 UTC), `reasoning: {"effort": "low"}`.

| Candidate | Model | Mode / `max_tokens` | Valid / N | Quotes (lit / norm) | `finish_reason` | Median latency | Median tokens in / out (reasoning) | Result |
|---|---|---|---|---|---|---|---|---|
| `free-openrouter-muse` | `meta/muse-ember-1.1:free` | Q-A / 600 | 0/5 | 0/5 / 0/5 | `length: 5` | 2,471 ms | 1,727 / 600 (548) | Fails at 600: reasoning uses the budget |
| `free-openrouter-muse` | `meta/muse-ember-1.1:free` | Q-A / 1,500 | 3/3 | 3/3 / 3/3 | `stop: 3` | 2,442 ms | 1,727 / 959 (691) | Passes |
| `free-openrouter-muse` | `meta/muse-ember-1.1:free` | Q-B / 600 | 5/5 | 4/5 / 4/5 | `stop: 5` | 1,740 ms | 1,843 / 481 (348) | Passes |
| `free-openrouter-particle` | `particle-ai/particle-1:free` | Q-A, Q-B / 600 | 0/10 | — | HTTP 429 ×10 ("Provider returned error") | — | — | Not measurable: the upstream provider refused every call |

**Outcome.** `free-openrouter-muse` works as a third free slot only with its own `max_output_tokens` = 1,500 (T-021 supports per-slot limits); latency is about 2.4 s, under D-003's 5 s. Its capacity is small (50 requests per day). Adding it to `LLM_SLOTS`, with that output limit, and recomputing `GLOBAL_LLM_CALLS_PER_DAY` is an owner decision (limit change, `AGENTS.md` section 6). `free-openrouter-particle` is not added; it can be re-tested another day.

## Embeddings (`EMBED_*`)

One model, free key first and paid key second (`R-LLM-05`).

| Key variable | Provider and tier | Model | Base URL | RPM | RPD | TPM | Data use of the tier | Price per 1M tokens (in) | Checked |
|---|---|---|---|---|---|---|---|---|---|
| `EMBED_API_KEY` | Google AI Studio, free tier (same key as `GEMINI_FREE_API_KEY`) | `gemini-embedding-001` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 100 | 1,000 | 30,000 | Prompts may be used by Google to improve its products. | $0 | 2026-12-08 |
| `EMBED_PAID_API_KEY` | Google AI Studio, paid tier "Pago 1" (same key as `GEMINI_PAID_API_KEY`) | `gemini-embedding-001` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 3,000 | Unlimited | 1,000,000 | Not used for training. | $0.15 | 2026-12-08 |

**T-004 embedding findings (`gemini-embedding-001`):**
- **`EMBED_DIM` = `768`** (D-016) (default when `dimensions` is omitted is **3,072**, confirmed on both `EMBED_API_KEY` and `EMBED_PAID_API_KEY` in run 1; paid call latency 741 ms, free 3-sentence latency 648 ms in run 1 / 975 ms in run 2). In run 2, passing `dimensions: 768` on the free key was accepted (HTTP 200, returned 768 dimensions, 416 ms); one owner-approved paid call on `EMBED_PAID_API_KEY` with `dimensions: 768` also returned 768 dimensions (HTTP 200, 856 ms) and slightly widened cross-language separation while cutting vector storage by 4×. T-021 must send `dimensions: EMBED_DIM` explicitly on every embedding call.
- **Cross-language cosine similarities (3-sentence check, free key):**

| Dimension | PT ↔ EN translation | PT ↔ unrelated EN | EN translation ↔ unrelated EN | Separation margin (PT↔trans − PT↔unrel) |
|---|---|---|---|---|
| 3,072 (default, runs 1 & 2) | 0.9186 | 0.4661 | 0.4789 | 0.4525 |
| 768 (`dimensions: 768`, run 2) | 0.9157 | 0.4261 | 0.4402 | 0.4896 |

- **Batch sizes (free key):** Run 1 batch of **100** was refused with HTTP 429 (`RESOURCE_EXHAUSTED`, 348 ms) and batch of **250** was refused with HTTP 400 (`INVALID_ARGUMENT: at most 100 requests can be in one batch`, 413 ms). Run 2 (paced under 100 RPM and 30,000 TPM) accepted batches of **10** (HTTP 200, 1,249 ms), **25** (HTTP 200, 1,500 ms), and **50** (HTTP 200, 2,755 ms). Largest tested working batch: **50**.
- **Rate-limit headers and RPD counting:** No `x-ratelimit*` headers were returned on any embedding response in run 1 or run 2. The owner checked the *Rate limit* screen of the free project on 2026-12-08, after both runs: **each text counts as one request**, for RPM and for RPD.

  | Model (free project) | RPM used / limit | TPM used / limit | RPD used / limit |
  |---|---|---|---|
  | Gemini Embedding 1 (`gemini-embedding-001`) | 50 / 100 | 1K / 30K | 94 / 1,000 |
  | Gemini 3.5 Flash Lite | 6 / 15 | 11.51K / 250K | 15 / 500 |

  RPD 94 equals the texts in the six accepted embedding calls of the two runs (3 + 3 + 3 + 10 + 25 + 50); the two refused batches (100 and 250 texts) were not counted. RPD 15 equals the Flash Lite answer calls on the free key (5 in run 1, 10 in run 2). The *Usage* screen agrees: 23 requests in its total (15 Flash Lite plus 8 embedding HTTP calls, 2 of them errors), while its per-model chart counts about 94 embedding requests. So the free key embeds at most **1,000 texts per day and 100 per minute**.

## Judges (`JUDGE_SLOTS`)

Two slots from different providers (`R-EVL-05`). T-004 confirmed both return the judge schema and match expected verdicts under `reasoning_effort: "low"`.

| Slot | Provider and tier | Key variable | Model | Base URL | RPM | RPD | TPM | Structured output | Data use of the tier | Price per 1M tokens (in / out) | Checked |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `judge-groq` | Groq, Free plan | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `https://api.groq.com/openai/v1` | 30 | 1,000 (and 200,000 tokens per day, shared with `free-groq`) | 8,000 | **Kept** (`reasoning_effort: "low"`, `max_tokens=300`): 5/5 valid schema, 5/5 expected verdicts (3/3 correct, 2/2 wrong), 5/5 `stop`. Run 1 without reasoning control had 3/5 HTTP 400 `json_validate_failed` and 2/5 valid/verdict. | As `free-groq`. | $0 / $0 | 2026-12-08 |
| `judge-gemini` | Google AI Studio, paid tier "Pago 1" | `GEMINI_PAID_API_KEY` | `gemini-3-flash-preview` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 1,000 | 10,000 | 2,000,000 | **Kept** (`reasoning_effort: "low"`, `max_tokens=300`): 2/2 valid schema, 2/2 expected verdicts (1/1 correct, 1/1 wrong), 2/2 `stop`. Run 1 without reasoning control had 0/2 valid and 2/2 `length` (234–284 hidden thinking tokens). | Paid tier: not used for training. | $0.50 / $3.00 | 2026-12-08 |

## Smoke-test measurements (T-004, 2026-12-08)

Run 2 (with low reasoning per slot) supersedes run 1 for every slot it ran. Answer prompt: 8 numbered chunks (~1,000 chars each; 9,040 chars for two-part Q-A, 8,974 chars for single-part Q-B). Judge prompt: ~4,900 chars (4,914 correct / 4,854 wrong).

| Slot | Status | Mode / `max_tokens` | Reasoning setting | Valid / N | Quotes (lit / norm) or Verdict | `finish_reason` | Median latency | Median tokens in / out (reasoning) / total |
|---|---|---|---|---|---|---|---|---|
| `free-gemini` | Kept | Q-A / 600 | `reasoning_effort: "low"` | 5/5 | 5/5 / 5/5 | `stop: 5` | 1,651 ms | 1,767 / 290 (n/a) / **2,057** |
| `free-gemini` | Kept | Q-B / 600 | `reasoning_effort: "low"` | 5/5 | 5/5 / 5/5 | `stop: 5` | 1,414 ms | 1,753 / 179 (n/a) / **1,932** |
| `paid-gemini` | Kept | Q-A / 600 (run 1) | *(none; not rerun)* | 2/2 | 0/2 / 0/2 (`answerable: false`) | `stop: 2` | 857 ms | 1,767 / 25 (n/a) / **1,792** |
| `free-groq` | Kept | Q-A / 600 | `reasoning_effort: "low"` | 5/5 | 3/5 / 4/5 | `stop: 5` | 1,254 ms | 1,941 / 361 (65) / **2,302** |
| `free-groq` | Kept | Q-B / 600 | `reasoning_effort: "low"` | 5/5 | 2/5 / 2/5 | `stop: 5` | 965 ms | 1,927 / 202 (40) / **2,129** |
| `free-openrouter` | Dropped | Q-A / 600 | `reasoning: {"effort": "low"}` | 0/5 | 0/5 / 0/5 | `length: 5` | 4,774 ms | 1,853 / 600 (600) / **2,453** |
| `free-openrouter` | Dropped | Q-A probe / 1,500 | `reasoning: {"effort": "low"}` | 1/3 | 1/3 / 1/3 | `length: 2, stop: 1` | 14,768 ms | 1,853 / 1,500 (1,500) / **3,353** |
| `free-openrouter` | Dropped | Q-B / 600 | `reasoning: {"effort": "low"}` | 1/5 | 1/5 / 1/5 | `length: 4, stop: 1` | 6,319 ms | 1,837 / 600 (600) / **2,437** |
| `free-openrouter` | Dropped | Q-B probe / 1,500 | `reasoning: {"effort": "low"}` | 3/3 | 3/3 / 3/3 | `stop: 3` | 9,245 ms | 1,837 / 878 (750) / **2,715** |
| `judge-groq` | Kept | Judge / 300 | `reasoning_effort: "low"` | 5/5 | verdict 5/5 | `stop: 5` | 609 ms | 1,062 / 98 (25) / **1,141**\* |
| `judge-gemini` | Kept | Judge / 300 | `reasoning_effort: "low"` | 2/2 | verdict 2/2 | `stop: 2` | 1,706 ms | 955 / 48.5 (n/a) / **1,003.5** |

\*`judge-groq` runs 1–4 reported 1,043–1,062 prompt tokens (1,139–1,141 total); run 5 reported an outlier of 1,830 prompt tokens (1,933 total) on the identical `correct` prompt (5-run mean: 1,299 total). Google's OpenAI-compatible `usage` payload does not populate `completion_tokens_details.reasoning_tokens` (`n/a`); on `judge-gemini` run 2, `total_tokens - prompt_tokens - completion_tokens = 0` on both calls.

**`finish_reason` findings:**
- Without reasoning controls (run 1), reasoning tokens counted toward `max_tokens` on every reasoning-capable slot: `free-groq` hit 4/5 HTTP 400 `json_validate_failed` and 1/5 `length` (395 reasoning of 600); `free-openrouter` hit 5/5 `length` (600/600 reasoning, empty content); `judge-groq` hit 3/5 HTTP 400 `json_validate_failed` (2/5 `stop`, 161–204 reasoning of 300); and `judge-gemini` hit 2/2 `length` (234–284 hidden thinking tokens out of 300, truncating JSON mid-string).
- With `reasoning_effort: "low"` (run 2), every kept slot finished cleanly with `finish_reason: stop` on 100% of runs (`free-gemini` 10/10, max 395 out; `free-groq` 10/10, max 402 out / 30–114 reasoning; `judge-groq` 5/5, max 103 out / 18–38 reasoning; `judge-gemini` 2/2, max 53 out).
- `free-openrouter` (`nvidia/nemotron-3.5-super-vl:free`) still hit `length` in 9/10 runs at `max_tokens=600` under `reasoning: {"effort": "low"}` and in 2/3 Q-A probe runs at `max_tokens=1,500` (spending all 1,500 tokens on reasoning; the lone passing Q-A run used 1,418 output tokens, 1,167 reasoning, in 18.1 s).

## Paid billing

The `crosscheck-paid` project is isolated from the free project. Billing is Cloud Prepay with R$ 30.00 prepaid and automatic reload **off**, plus about US$ 10 per month of Google Developer Program credits, which are consumed first. `PAID_DAILY_CAP_USD` (0.50) and `PAID_MAX_REQUEST_USD` (0.01) are unchanged: at the T-002 estimate one answer on `paid-gemini` costs about $0.0023 (2,700 × $0.30 + 600 × $2.50 per million, about 215 paid answers per daily cap). At T-004 measured tokens on `gemini-3.5-flash-lite` (Q-A median 1,767 in / 290 out; Q-B 1,753 in / 179 out), one answer costs about **$0.0013** (Q-A) to **$0.0010** (Q-B), well within both caps.

## Global daily ceilings

**Active ceilings (D-016):** `GLOBAL_LLM_CALLS_PER_DAY` = **410**, `GLOBAL_EMBED_CALLS_PER_DAY` = **700**.

T-002 estimated 3,300 tokens per answer call (~2,700 in + 600 out). T-004 measured **2,057** total tokens on `free-gemini` (Q-A; 1,932 on Q-B) and **2,302** on `free-groq` (Q-A; 2,129 on Q-B) — **30% to 41% below** the 3,300 estimate (>20% threshold) — and dropped `free-openrouter` (−50 RPD). The recomputed table below was approved by the owner (D-016); T-029 re-checks it on real golden-set prompts:

| Free slot | Binding daily limit | T-002 calls/day | T-004 recomputed calls/day |
|---|---|---|---|
| `free-gemini` | 500 RPD | 500 | 500 |
| `free-groq` | 200,000 tokens per day (/ 3,300 T-002; / 2,302 T-004 Q-A median) | 60 | 86 |
| `free-openrouter` | 50 RPD (dropped in T-004) | 50 | 0 |
| **Total** | — | **610** | **586** |

- `GLOBAL_LLM_CALLS_PER_DAY` = **410** (70% of 586 = 410.2, rounded down; D-016). Before T-004 it was 420 (70% of 610).
- `GLOBAL_EMBED_CALLS_PER_DAY` = **700** (70% of 1,000 RPD). The free quota counts texts, not calls (owner dashboard check, 2026-12-08); since D-017 the ceiling counts texts embedded with the free key.

## Notes for later tasks

**Per-slot reasoning control and output-token limits (for T-021; in `architecture.md` section 7 and `R-ABU-08` since D-016).** T-004 showed that one global `ANSWER_MAX_OUTPUT_TOKENS` with no per-slot reasoning setting does not fit reasoning models: reasoning tokens (including hidden thinking tokens on Gemini) count toward `max_tokens`, and providers expose different parameter shapes (`reasoning_effort: "low"` on Google and Groq; `reasoning: {"effort": "low"}` on OpenRouter). Each slot in `LLM_SLOTS` and `JUDGE_SLOTS` needs its own optional reasoning parameters and its own optional output-token limit (defaulting to `ANSWER_MAX_OUTPUT_TOKENS` = 600 for answers, which worked 20/20 times on the two kept answer slots once `reasoning_effort: "low"` was passed, and 300 for judges).

**`gemini-3.5-flash-lite` false refusals and `free-groq` quote fidelity (for T-021, T-024, T-029).** In run 1 (no `reasoning_effort` parameter), `gemini-3.5-flash-lite` returned `answerable: false` on the two-part cross-language question (Q-A) in **7 of 7 runs** (5/5 `free-gemini`, 2/2 `paid-gemini`) even though chunks 2 and 6 answered it. Passing `reasoning_effort: "low"` in run 2 on the identical prompt flipped `free-gemini` to **5/5 `answerable: true`** with 5/5 literal quotes verified (and 5/5 on Q-B). T-021 must set `reasoning_effort: "low"` on both Gemini answer slots, and T-024 / T-029 should verify undue-refusal rates on multi-part and cross-language queries. Separately, `free-groq` (`openai/gpt-oss-120b`) passed 10/10 schema checks with `reasoning_effort: "low"` but verified quotes in only 4/5 normalized (3/5 literal) on Q-A and 2/5 normalized (2/5 literal) on Q-B on the un-tuned smoke prompt; T-025's code verifier drops unverified quotes safely, and T-024 / T-029 should emphasize exact quoting and monitor Groq's citation/refusal rate.

**Embeddings in ingestion and retrieval (for T-021, T-022, T-027).** Send `dimensions: EMBED_DIM` (`768`) on every `/embeddings` call so vectors match the `vector(EMBED_DIM)` column instead of defaulting to 3,072. Cap ingestion batches at **50** texts per call (hard API cap is 100; 100 hit HTTP 429 on the free key; 50 succeeded in 2.76 s). The free quota counts each text as a request (1,000 per day, 100 per minute), which is far too little to index the showcases or trial uploads; see the cost estimate below and D-017.

**Daily quota exhaustion (for T-021).** `free-groq` (about 86 answers per day at T-004's measured 2,302 tokens, or 60 at the T-002 estimate, bound by 200,000 tokens per day) runs out of daily quota early. When a provider's error says the daily quota is exhausted (as opposed to a per-minute limit), the slot must rest until that quota resets (Groq and Google: the reset time the provider reports; OpenRouter if re-added later: 00:00 UTC), not only for `LLM_SLOT_COOLDOWN_SECONDS`. T-021 tells the two cases apart from the provider's response and tests both.

**Evaluation capacity per day (for T-013, T-014, T-028).** One evaluated question costs one answer call and two judge calls, one on `judge-groq` and one on `judge-gemini`. T-002 estimated 1,500 tokens per judge call (~1,300 in + 200 out). T-004 measured **1,141** median total tokens on `judge-groq` (−23.9%; 5-run mean 1,299 due to a run-5 1,830-prompt-token outlier) and **1,003.5** on `judge-gemini` (−33.1%) — both more than 20% below the estimate.

| Resource | Binding daily limit | T-002 questions/day | T-004 recomputed questions/day |
|---|---|---|---|
| `judge-groq` | 200,000 tokens per day (/ 1,500 T-002; / 1,141 T-004 median), shared with `free-groq` | 133 | 175 (153 at 5-run mean 1,299) |
| `judge-gemini` | 10,000 RPD | 10,000 | 10,000 |
| Answer slot pinned to `free-gemini` | 500 RPD, shared with the demo | 500 | 500 |

- `judge-groq` remains the bound: plan with **100** questions per day (D-016; the owner chose the 5-run mean, 70% of 153 = 107.1, rounded down to the ten, over 120 at the median; before T-004 it was 90), assuming `free-groq` serves no demo traffic that day.
- A golden set larger than the daily planning capacity needs a run spread over several days, or a third judge on another provider; the curation report (T-013, T-014) states which.
- Paid cost of an evaluation run at T-004 measured tokens: `judge-gemini` costs about **$0.00062** per call (955 × $0.50 + 48.5 × $3.00 per million), so about **$0.06** for 100 questions (vs $0.11 T-002 estimate for 90). Pinning the answer slot to `paid-gemini` adds about **$0.13** for 100 questions at Q-A's $0.00126/answer. Both stay well within the prepaid budget. Whether the judges' spend counts toward `PAID_DAILY_CAP_USD` is decided in T-028.

## Models seen and not used

- Gemma 4 (31B, 26B) on the free tier: 14,400 RPD but 16,000 TPM (about 4 answers per minute), and the pricing page gives no API model ID. Candidate to add after T-004 if it can be called through the OpenAI-compatible endpoint.
- Other OpenRouter free models with structured output: `meta/muse-ember-1.1:free`, `particle-ai/particle-1:free`, `liquid/lfm-3-1.7b:free`. Untested replacement candidates now that `nvidia/nemotron-3.5-super-vl:free` was dropped in T-004; smoke-test before adding.
- Groq `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` (same limits as the chosen model), `allam-2-7b` (7,000 RPD, 6,000 TPM, 500,000 tokens per day).
- Other Gemini free models (3.1 Flash Lite at 500 RPD; 4 Hydrogen, 3.8 Flash, 3.6 Flash, 3 Flash and 2.5 Flash Lite at 20 RPD).
- Paid alternative for `paid-gemini`: `gemini-2.5-flash-lite` ($0.10 / $0.40, unlimited RPD), about four times cheaper per answer. Kept as an alternative; the active setup keeps the same model as `free-gemini` so a fallback to the paid slot does not change answer behavior.

## Embedding cost of indexing on the paid key (estimate, 2026-12-08)

Price: `gemini-embedding-001` paid, $0.15 per million input tokens. Assumptions: chunks of `CHUNK_CHARS` 1,000 with `CHUNK_OVERLAP` 150 embed about 1,000 / 850 = 1.18 times the extracted characters; 4 characters per token (the T-002 rule; the T-004 answer prompts measured about 5, so this errs high). T-027 replaces the estimate with the provider's reported usage.

| Case | Extracted characters | Tokens embedded | Texts (chunks) | Cost |
|---|---|---|---|---|
| Aviation seed (the three T-003 candidates: FAA-H-8083-30, AC 43.13-1B, AC 43-9D) | 3,878,729 (measured with `pypdf`) | about 1,141,000 | about 4,600 | $0.17 |
| Clinic seed (not written yet; assumed at most one trial budget) | at most 300,000 | about 88,000 | about 350 | $0.01 |
| **Full seed** | about 4,180,000 | about 1,229,000 | about 4,950 | **$0.18** |
| One visitor using the whole trial budget (`SBX_MAX_CHARS_TOTAL`) | 300,000 | about 88,000 | about 350 | $0.013 |
| Worst day at the current `GLOBAL_UPLOAD_CHARS_PER_DAY` | 6,000,000 | about 1,765,000 | about 7,060 | **$0.26** |
| Worst day at a proposed 5,000,000 | 5,000,000 | about 1,471,000 | about 5,880 | $0.22 |

The worst day at 6,000,000 characters is above half of `PAID_DAILY_CAP_USD` ($0.25), so D-017 set it to 5,000,000. One question embedded on the paid key (about 30 tokens) costs about $0.000005.

