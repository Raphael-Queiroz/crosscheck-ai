# Provider limits

Real limits of each AI provider, read by the owner on each provider's dashboard on 2026-12-08 (T-002). Published limits on third-party sites are not used.
Prices of the paid project come from the official Gemini API pricing page (`https://ai.google.dev/gemini-api/docs/pricing`, which redirects to `https://aistudio.google.com/docs/pricing`), Standard tier, read on 2026-12-08.
Keys live only in the local `.env` and on the server. This file names the variables, never the values.

The rows below are the **proposed** slots. T-004 runs the smoke test on each one and fills the *Structured output* column; a slot that fails is dropped and this file is updated.

## Answer slots (`LLM_SLOTS`)

| Slot | Provider and tier | Key variable | Model | Base URL | RPM | RPD | TPM | Structured output | Data use of the tier | Price per 1M tokens (in / out) | Checked |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `free-gemini` | Google AI Studio, free tier (Default Gemini Project) | `GEMINI_FREE_API_KEY` | `gemini-3.5-flash-lite` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 15 | 500 | 250,000 | T-004 | Prompts and responses may be used by Google to improve its products. | $0 / $0 | 2026-12-08 |
| `free-groq` | Groq, Free plan | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `https://api.groq.com/openai/v1` | 30 | 1,000 (and 200,000 tokens per day) | 8,000 | T-004 | Zero data retention off: inputs and outputs may be kept up to 30 days for reliability and compliance; not used for training. | $0 / $0 | 2026-12-08 |
| `free-openrouter` | OpenRouter, free variants (less than 10 credits bought) | `OPENROUTER_API_KEY` | `nvidia/nemotron-3.5-super-vl:free` | `https://openrouter.ai/api/v1` | 20 | 50 (resets 00:00 UTC) | Not fixed; depends on the upstream provider | T-004 | Account allows free endpoints that train on request data; publishing prompts is off; zero data retention off. Upstream providers may keep and train on prompts and responses. | $0 / $0 | 2026-12-08 |
| `paid-gemini` | Google AI Studio, paid tier "Pago 1" (separate project `crosscheck-paid`) | `GEMINI_PAID_API_KEY` | `gemini-3.5-flash-lite` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 4,000 | 150,000 | 4,000,000 | T-004 | Paid tier: Google does not use the data for training. | $0.30 / $2.50 | 2026-12-08 |

## Embeddings (`EMBED_*`)

One model, free key first and paid key second (`R-LLM-05`).

| Key variable | Provider and tier | Model | Base URL | RPM | RPD | TPM | Data use of the tier | Price per 1M tokens (in) | Checked |
|---|---|---|---|---|---|---|---|---|---|
| `EMBED_API_KEY` | Google AI Studio, free tier (same key as `GEMINI_FREE_API_KEY`) | `gemini-embedding-001` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 100 | 1,000 | 30,000 | Prompts may be used by Google to improve its products. | $0 | 2026-12-08 |
| `EMBED_PAID_API_KEY` | Google AI Studio, paid tier "Pago 1" (same key as `GEMINI_PAID_API_KEY`) | `gemini-embedding-001` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 3,000 | Unlimited | 1,000,000 | Not used for training. | $0.15 | 2026-12-08 |

`EMBED_DIM` is not shown on the pricing page. T-004 measures it from a real call and writes it here.

## Judges (`JUDGE_SLOTS`)

Two slots from different providers (`R-EVL-05`). T-004 confirms both return the judge schema.

| Slot | Provider and tier | Key variable | Model | Base URL | RPM | RPD | TPM | Structured output | Data use of the tier | Price per 1M tokens (in / out) | Checked |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `judge-groq` | Groq, Free plan | `GROQ_API_KEY` | `openai/gpt-oss-120b` | `https://api.groq.com/openai/v1` | 30 | 1,000 (and 200,000 tokens per day, shared with `free-groq`) | 8,000 | T-004 | As `free-groq`. | $0 / $0 | 2026-12-08 |
| `judge-gemini` | Google AI Studio, paid tier "Pago 1" | `GEMINI_PAID_API_KEY` | `gemini-3-flash-preview` | `https://generativelanguage.googleapis.com/v1beta/openai/` | 1,000 | 10,000 | 2,000,000 | T-004 | Paid tier: not used for training. | $0.50 / $3.00 | 2026-12-08 |

## Paid billing

The `crosscheck-paid` project is isolated from the free project. Billing is Cloud Prepay with R$ 30.00 prepaid and automatic reload **off**, plus about US$ 10 per month of Google Developer Program credits, which are consumed first. `PAID_DAILY_CAP_USD` (0.50) and `PAID_MAX_REQUEST_USD` (0.01) are unchanged: one answer on `paid-gemini` costs about $0.0023 (2,700 × $0.30 + 600 × $2.50 per million; estimate below), so the daily cap allows about 215 paid answers.

## Global daily ceilings

Estimate of one answer call: input about 2,700 tokens (`RETRIEVAL_TOP_K` 8 chunks of `CHUNK_CHARS` 1,000 characters, about 2,000 tokens, plus the system prompt and the question) and output at most `ANSWER_MAX_OUTPUT_TOKENS` 600, so about 3,300 tokens. T-004 and T-029 measure the real figure; the ceilings are recomputed if it differs by more than 20%.

| Free slot | Binding daily limit | Calls per day |
|---|---|---|
| `free-gemini` | 500 RPD | 500 |
| `free-groq` | 200,000 tokens per day / 3,300 | 60 |
| `free-openrouter` | 50 RPD | 50 |
| **Total** | — | **610** |

- `GLOBAL_LLM_CALLS_PER_DAY` = 70% of 610 = 427, rounded down to **420**.
- `GLOBAL_EMBED_CALLS_PER_DAY` = 70% of the free embedding limit of 1,000 RPD = **700**. T-004 checks whether one request with several texts counts as one request.

## Notes for later tasks

**Daily quota exhaustion (for T-021).** `free-groq` (about 60 answers per day, bound by tokens per day) and `free-openrouter` (50 requests per day) run out of daily quota early. When a provider's error says the daily quota is exhausted (as opposed to a per-minute limit), the slot must rest until that quota resets (OpenRouter: 00:00 UTC; Groq and Google: the reset time the provider reports), not only for `LLM_SLOT_COOLDOWN_SECONDS`. T-021 tells the two cases apart from the provider's response and tests both.

**Evaluation capacity per day (for T-013, T-014, T-028).** One evaluated question costs one answer call and two judge calls, one on `judge-groq` and one on `judge-gemini`. Estimate of one judge call: about 1,300 input tokens (question, reference answer, system answer and rubric) and 200 output tokens, so about 1,500 tokens; T-004 measures it.

| Resource | Binding daily limit | Questions per day |
|---|---|---|
| `judge-groq` | 200,000 tokens per day / 1,500, shared with `free-groq` | 133 |
| `judge-gemini` | 10,000 RPD | 10,000 |
| Answer slot pinned to `free-gemini` | 500 RPD, shared with the demo | 500 |

- `judge-groq` is the bound: at most **133** judged questions per day, and only if `free-groq` serves no demo traffic that day. Plan with **90** questions per day (70%, the same margin as the global ceilings).
- A golden set larger than 90 questions needs a run spread over several days, or a third judge on another provider; the curation report (T-013, T-014) states which.
- Paid cost of a 90-question run: `judge-gemini` about $0.11 (1,300 × $0.50 + 200 × $3.00 per million, per call); with the answer slot pinned to `paid-gemini` instead of `free-gemini`, about $0.21 more. Both stay within the prepaid budget. Whether the judges' spend counts toward `PAID_DAILY_CAP_USD` is decided in T-028.

## Models seen and not used

- Gemma 4 (31B, 26B) on the free tier: 14,400 RPD but 16,000 TPM (about 4 answers per minute), and the pricing page gives no API model ID. Candidate to add after T-004 if it can be called through the OpenAI-compatible endpoint.
- Other OpenRouter free models with structured output: `meta/muse-ember-1.1:free`, `particle-ai/particle-1:free`, `liquid/lfm-3-1.7b:free`. Replacements if `free-openrouter` fails T-004.
- Groq `openai/gpt-oss-20b`, `qwen/qwen3.8-27b` (same limits as the chosen model), `allam-2-7b` (7,000 RPD, 6,000 TPM, 500,000 tokens per day).
- Other Gemini free models (3.1 Flash Lite at 500 RPD; 4 Hydrogen, 3.8 Flash, 3.6 Flash, 3 Flash and 2.5 Flash Lite at 20 RPD).
- Paid alternative for `paid-gemini`: `gemini-2.5-flash-lite` ($0.10 / $0.40, unlimited RPD), about four times cheaper per answer. Kept as an alternative; the proposal keeps the same model as `free-gemini` so a fallback to the paid slot does not change answer behavior.
