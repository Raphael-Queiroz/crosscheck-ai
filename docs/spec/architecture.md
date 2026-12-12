# Crosscheck — Architecture for Stage 1

This file says **how** the product is built. It is binding. To change something here, add an entry to `docs/decisions.md` first (owner gate).

Items marked **TBD-M0** are fixed by a task in milestone M0 and then written here.

## 1. Stack

| Layer | Choice |
|---|---|
| Web, widget, showcase sites | Next.js 16 (App Router), React 19, TypeScript, shadcn/ui components |
| API, ingestion, evaluation | Python 3.12, FastAPI, Pydantic, psycopg 3, managed with `uv` |
| Database, search, queue, counters | Postgres 18 with `pgvector` |
| PDF text extraction | `pypdf` (see decision D-006) |
| AI | External APIs through the provider layer in section 7. No model runs on the server. |
| Tests | `pytest` against a real Postgres; one Playwright test for the widget on a second origin |
| Delivery | Docker Compose, images on ghcr.io, deploy over SSH from CI, Caddy and Cloudflare in front |

Not used: a separate vector database, Redis, LLM orchestration frameworks, PyMuPDF (AGPL).

## 2. Repository layout

```
apps/web/        Next.js app: pages, /embed, widget.js, proxy of /v1 to the API
apps/api/        FastAPI app
  app/           routes, services, provider layer, worker
  tests/         pytest
eval/            golden sets, eval results
seed/            manifest of FAA sources, clinic document sources
docs/            spec, plan, tasks, decisions
```

Only `web` is reachable from outside. The Next.js server forwards `/v1/*` and `/healthz` to the API on the internal network.

## 3. Data model

`document`, `chunk`, `conversation` and `message` have `tenant_id uuid not null` and row-level security with `FORCE`. `tenant` is under row-level security by its own `id` (below). `visitor`, `usage_counter` and `block_log` have no `tenant_id` and hold no tenant content (D-018).

| Table | Columns (besides `id`, `tenant_id`, `created_at`) |
|---|---|
| `tenant` | `slug`, `name`, `kind` (`showcase` \| `sandbox`), `default_locale`, `modules jsonb`, `public_key`, `allowed_origins text[]`, `llm_profile jsonb null`, `owner_visitor_id null`, `expires_at null` |
| `visitor` | `ip_hash`. Not tenant-scoped. |
| `document` | `title`, `source_type` (`pdf`), `source_url`, `revision`, `effective_date`, `sha256`, `page_count`, `char_count`, `language`, `status` (`pending` \| `processing` \| `ready` \| `failed`), `failure_reason`, `file_path` |
| `chunk` | `document_id`, `page`, `ordinal`, `text`, `tsv tsvector`, `embedding vector(EMBED_DIM)`, `embedding_model` |
| `conversation` | `visitor_id`, `channel` (`web_widget`) |
| `message` | `conversation_id`, `role`, `text`, `outcome`, `language`, `statements jsonb`, `sources jsonb`, `retrieved jsonb`, `provider_slot`, `model`, `tokens_in`, `tokens_out`, `cost_usd`, `latency_ms` |
| `usage_counter` | `scope`, `key`, `window_start`, `count`. Not tenant-scoped; holds no tenant content. |
| `block_log` | `reason`, `scope`, `created_at`. Not tenant-scoped. |

The `tenant` table itself is under RLS (`id = current tenant`). Resolving a tenant from a public key goes through one `SECURITY DEFINER` function, `resolve_tenant(public_key)`, which returns the id only.

No approximate vector index in Stage 1: search is exact within one tenant (decision D-008).

## 4. Database roles

| Role | Used by | Rights |
|---|---|---|
| `owner` | migrations only | owns the tables |
| `app` | every API request, and the evaluation | no ownership; bound by RLS; sets `app.tenant_id` with `SET LOCAL` inside each transaction |
| `maintenance` | background worker (finding pending documents and expired sandboxes) and `seed` | bypasses RLS |

The worker uses `maintenance` only to find work. It processes each document inside that document's tenant context with the `app` role.

## 5. Request flow for a question

1. Check the visitor token, then the per-visitor, per-IP and global limits. On a limit: outcome `limit_reached`, no AI call.
2. Embed the question. Run full-text search and vector search inside the tenant; fuse with reciprocal rank; keep the top `RETRIEVAL_TOP_K`.
3. If the best vector similarity is below `RETRIEVAL_MIN_SIMILARITY`: outcome `refused_no_evidence`, no answer-model call.
4. Call the answer model with the question and the numbered chunks. It must return:

```json
{
  "answerable": true,
  "language": "pt",
  "statements": [
    { "text": "…", "citations": [ { "chunk": 2, "quote": "literal text from chunk 2" } ] }
  ]
}
```

5. Verify each citation in code. Drop failed citations, then statements with none left. Decide the outcome.
6. Store the message. Return the payload below.

**Response payload of `POST /v1/assistants/{key}/messages`**

```json
{
  "conversation_id": "uuid",
  "outcome": "answered | partially_verified | refused_no_evidence | refused_unverified | limit_reached | error",
  "language": "pt",
  "statements": [ { "text": "…", "sources": [1] } ],
  "sources": [
    { "n": 1, "document_id": "uuid", "title": "…", "page": 3, "quote": "…", "revision": "…", "url": "/v1/documents/{id}/file#page=3" }
  ],
  "related": [ { "title": "…", "page": 5, "url": "…" } ],
  "usage": { "latency_ms": 1840, "tokens_in": 2950, "tokens_out": 210, "cost_usd": 0.0, "provider_slot": "…" }
}
```

`statements` is empty for every outcome except `answered` and `partially_verified`.

## 6. API routes

All under `/v1`, called by the web app and the widget. Tenant-scoped routes require the header `Authorization: Bearer <visitor token>`.

| Method and path | Purpose |
|---|---|
| `GET /healthz` | Liveness of API and database |
| `POST /v1/visitors` | Body: Turnstile token. Returns a visitor token. |
| `GET /v1/assistants/{key}` | Public config: name, locale, suggested questions, notices |
| `GET /v1/assistants/{key}/allowed-origins` | No visitor token. The tenant's `allowed_origins`, for the embed page's `frame-ancestors` header (D-035). |
| `POST /v1/assistants/{key}/messages` | Ask a question (section 5) |
| `POST /v1/sandboxes` | Create a trial. Body: acceptance flag. Returns its public key and expiry. |
| `GET /v1/sandboxes/{key}` | Files with status, and budget used |
| `POST /v1/sandboxes/{key}/documents` | Upload one PDF (multipart) |
| `GET /v1/documents/{id}/file` | The PDF, only inside its tenant |
| `GET /v1/quality` | Latest evaluation summary |

The visitor token is `v1.<visitor id>.<issued at>.<HMAC>` signed with `SESSION_SECRET`. It is stored in the iframe's `localStorage`, never in a cookie. It expires `VISITOR_TOKEN_TTL_HOURS` after `issued at`: an expired token gets `401`, and the widget runs the Turnstile check again for a new one (D-019).

## 7. AI provider layer

One module exposes `generate(messages, schema)` and `embed(texts)`.

- **Answer slots** come from `LLM_SLOTS`, a JSON list. Each slot: `name`, `base_url`, `model`, `api_key_env`, `paid` (bool), `price_in`, `price_out` (USD per million tokens), and two optional fields: `reasoning_params` (a JSON object merged into each request, for example `{"reasoning_effort": "low"}`) and `max_output_tokens` (overrides `ANSWER_MAX_OUTPUT_TOKENS` for that slot). Reasoning tokens count toward the output limit, so each reasoning model needs its own setting (T-004).
- Free slots take turns per request. On HTTP 429 or 5xx the slot cools down for `LLM_SLOT_COOLDOWN_SECONDS` and the request moves on. The paid slot runs only when all free slots are cooling down, within the paid caps.
- `LLM_PIN_SLOT` forces a single slot (used for the final evaluation and for recording the video).
- **Embeddings** use `EMBED_BASE_URL`, `EMBED_MODEL`, `EMBED_DIM`. Every request sends `dimensions: EMBED_DIM` and at most `EMBED_BATCH_SIZE` texts. There is no fallback to another embedding model. The free quota counts each text as a request, so the two keys have different jobs (D-017):
  - **Questions** (one text each) use `EMBED_API_KEY` first. They move to `EMBED_PAID_API_KEY` when the free key has embedded `GLOBAL_EMBED_CALLS_PER_DAY` texts today, when it has embedded `EMBED_FREE_TEXTS_PER_MINUTE` texts in the last 60 seconds, or when it answers HTTP 429. A question never waits for the free key. The 60-second count lives in Postgres, like the other counters.
  - **Indexing** (seed and trial uploads) uses `EMBED_PAID_API_KEY` only, and its cost counts toward `PAID_DAILY_CAP_USD`.
- **Judges** for the evaluation come from `JUDGE_SLOTS`, same shape, two slots from different providers. There is no global output limit for judges, so each judge slot sets `max_output_tokens`.

Which providers and models fill the slots: `docs/spec/provider-limits.md` (T-002). Free slots: `free-gemini`, `free-groq`; paid slot: `paid-gemini`; embeddings: `gemini-embedding-001` on the free and paid Google keys; judges: `judge-groq` and `judge-gemini`. T-004 confirmed each slot and dropped `free-openrouter` (D-016).

## 8. Ingestion and widget

**Ingestion.** Validate (order in R-SBX-03) → extract text per page → split each page into chunks of about `CHUNK_CHARS` with `CHUNK_OVERLAP` → embed in batches on the paid key (section 7) → store. The worker is a loop inside the API process: it takes one `pending` document at a time with `FOR UPDATE SKIP LOCKED`, and once an hour deletes expired sandboxes.

**Widget.** `GET /widget.js` is plain JavaScript with no dependencies. It reads `data-assistant` from its own tag, adds a launcher, and opens an iframe to `/embed/<key>`. The embed page sends `Content-Security-Policy: frame-ancestors` built from the tenant's `allowed_origins`. The web server reads the list from `GET /v1/assistants/{key}/allowed-origins` on each request; the rules for `*`, `'self'`, invalid entries and failures are in D-035.

```html
<script src="https://crosscheck.viewboxlabs.com/widget.js" data-assistant="pk_clinic_demo" async></script>
```

## 9. Configuration keys

Every limit is a key. The defaults below are development defaults; production values live only on the server.

| Key | Default | Meaning |
|---|---|---|
| `SBX_MAX_FILES` | 5 | Files per trial |
| `SBX_MAX_FILE_MB` | 10 | Size per file |
| `SBX_MAX_PAGES_PER_FILE` | 40 | Pages per file |
| `SBX_MAX_PAGES_TOTAL` | 100 | Pages per trial |
| `SBX_MAX_CHARS_PER_PAGE` | 6000 | Extracted characters per page |
| `SBX_MAX_CHARS_TOTAL` | 300000 | Extracted characters per trial |
| `SBX_TTL_HOURS` | 24 | Life of a trial |
| `SBX_PARSE_TIMEOUT_SECONDS` | 20 | Time limit to read one PDF |
| `SBX_NEW_PER_IP_PER_DAY` | 2 | New trials per IP per day |
| `SBX_MAX_ACTIVE` | 50 | Trials alive at once |
| `QUESTIONS_PER_VISITOR_PER_DAY` | 20 | |
| `QUESTIONS_PER_VISITOR_PER_MINUTE` | 6 | |
| `QUESTIONS_PER_IP_PER_DAY` | 40 | |
| `QUESTION_MAX_CHARS` | 500 | |
| `ANSWER_MAX_OUTPUT_TOKENS` | 600 | |
| `GLOBAL_LLM_CALLS_PER_DAY` | 410 | 70% of the real free daily limit (`provider-limits.md`) |
| `GLOBAL_EMBED_CALLS_PER_DAY` | 700 | Texts embedded with the free key per day, 70% of its real daily limit (`provider-limits.md`, D-017) |
| `EMBED_FREE_TEXTS_PER_MINUTE` | 90 | Texts embedded with the free key per 60 seconds, 90% of its real limit (D-017) |
| `GLOBAL_UPLOADS_PER_DAY` | 60 | |
| `GLOBAL_UPLOAD_CHARS_PER_DAY` | 5000000 | Keeps a full day of indexing on the paid key under half of `PAID_DAILY_CAP_USD` (D-017) |
| `PAID_DAILY_CAP_USD` | 0.50 | |
| `PAID_MAX_REQUEST_USD` | 0.01 | |
| `LLM_SLOTS`, `LLM_PIN_SLOT` | — | Section 7 |
| `LLM_SLOT_COOLDOWN_SECONDS` | 60 | Rest of a slot after a rate limit, server error or no answer (D-022) |
| `LLM_REQUEST_TIMEOUT_SECONDS` | 10 | Time limit of one provider request (D-021, D-022) |
| `EMBED_DIM` | 768 | Vector size requested from the embedding model (D-016) |
| `EMBED_BATCH_SIZE` | 50 | Texts per embedding request; the provider refuses more than 100 (D-016) |
| `PROVIDER_ERROR_MAX_CHARS` | 200 | Longest provider error message kept in an exception or a log line (T-027a) |
| `EMBED_BASE_URL`, `EMBED_MODEL`, `EMBED_API_KEY`, `EMBED_PAID_API_KEY` | — | Section 7 |
| `EMBED_PAID_PRICE_IN` | 0.15 | USD per million input tokens on the paid embedding key; counts toward the paid caps (D-021) |
| `JUDGE_SLOTS` | — | Section 7 |
| `EVAL_ITEM_INTERVAL_SECONDS` | 4 | Pause between golden items in `eval run`, for provider rate limits (T-028) |
| `EVAL_SHORT_QUOTE_CHARS` | 20 | Evaluation only: an answer whose longest accepted quote is shorter is counted apart (T-028); not a product limit |
| `RETRIEVAL_TOP_K` | 8 | Chunks sent to the model |
| `RETRIEVAL_MIN_SIMILARITY` | 0.60 (D-030); empty means 0.60, `-1` turns the check off (D-033) | Evidence threshold |
| `RETRIEVAL_CANDIDATES` | 30 | Chunks taken from each of the full-text and vector lists before fusion (D-023) |
| `RETRIEVAL_RRF_K` | 60 | Constant of reciprocal-rank fusion (D-023) |
| `CHUNK_CHARS`, `CHUNK_OVERLAP` | 1000, 150 | |
| `MESSAGE_RETENTION_DAYS` | 7 | Showcase conversations |
| `SESSION_SECRET` | — | Signs visitor tokens |
| `VISITOR_TOKEN_TTL_HOURS` | 24 | Life of a visitor token |
| `TURNSTILE_SITE_KEY`, `TURNSTILE_SECRET` | — | Use Cloudflare's documented test keys in development and CI |
| `DATABASE_URL`, `DATABASE_URL_MAINTENANCE` | — | `app` and `maintenance` roles |
| `DATA_DIR` | `/data` | Root of tenant files |
| `WORKER_POLL_SECONDS` | 2 | Wait of the ingestion worker when it finds no work or after an error (D-037) |
| `EVAL_RESULTS_DIR` | `/eval-results` | Folder of `eval run` results read by `GET /v1/quality`, read-only (D-040) |

## 10. Evaluation files

- `seed/manifest.yaml` — one entry per FAA document: `slug`, `title`, `url`, `sha256`, `revision`, `effective_date`, `language`, `pages`. FAA PDFs are not committed.
- `eval/golden/<tenant>.jsonl` — one item per line: `id`, `question`, `language`, `type` (`direct` \| `hard` \| `unanswerable` \| `cross_language`), `answerable`, `reference_answer`, `sources` (`document_slug`, `page`, `supporting_quote`).
- `eval/results/<date>-<tenant>.json` and `.md` — written by `eval run`.

Page numbers everywhere are positions in the PDF file starting at 1, not printed page labels.
