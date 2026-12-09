# Crosscheck — Requirements for Stage 1 (`v0.1.0`)

This file says **what** the product must do. `architecture.md` says how.
A requirement is done when its acceptance check passes. Do not add behavior that has no requirement here.

## 1. Product in one paragraph

Crosscheck is a multi-tenant platform of customer-service assistants that can be verified. Each company (tenant) has an assistant that answers only from that company's documents, shows the document, page and original excerpt behind every statement, and refuses when the documents do not support an answer. Stage 1 ships two showcase tenants, a widget that installs on any website, a free trial where a visitor uploads their own PDFs, and a published quality table.

**Showcase tenants**
- `clinic` — a fictional medical clinic. Documents in Portuguese.
- `aviation` — public FAA documents only. Documents in English. Never manufacturer or employer manuals.

**Out of Stage 1:** user accounts, tenant dashboard, URL ingestion, public API with secret keys, WhatsApp, tools and scheduling, human handoff, PII masking, formal adversarial test suite, evaluation gating the deploy, Sentry, status page, OCR of scanned PDFs, reranking, token-by-token streaming.

## 2. Requirements

### Tenancy and isolation (TEN)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-TEN-01 | Every row of tenant data carries `tenant_id`, and Postgres row-level security with `FORCE` restricts every read and write to the current tenant. | Test: with tenant A set, selects on every tenant table return no row of tenant B; inserts with B's id are rejected. |
| R-TEN-02 | The application connects with a role that does not own the tables. With no tenant set, no tenant row is visible. | Test: a query with no tenant context returns zero rows. |
| R-TEN-03 | A free-trial session is a temporary tenant (`kind = sandbox`) with an expiry time. It uses the same isolation as a showcase tenant. | Test: sandbox X cannot read sandbox Y or a showcase tenant, through SQL, through the API, or through the file URL. |
| R-TEN-04 | Files are stored under a directory named by tenant id, and a file is served only through a link signed for its tenant and document (D-026). | Test: a link signed for tenant A, pointing at a document of tenant B, returns 404; so do an expired link, a link whose signature was altered, and a validly signed link of a sandbox whose `expires_at` has passed. |
| R-TEN-05 | No route uses the maintenance role. Only the background worker and the seed command do. | Review check plus a test that the API process has no maintenance credentials in its request path. |
| R-TEN-06 | The isolation tests run in CI and fail if a policy is removed. | CI job `API` includes them; dropping a policy locally makes them fail. |

### Ingestion (ING)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-ING-01 | Only PDFs with extractable text are accepted. Text is extracted page by page. | Test: a scanned PDF fixture is rejected with reason `no_text`. |
| R-ING-02 | Chunks never cross a page boundary. Each chunk stores its page number, counted by position in the file starting at 1. | Test: every chunk of a fixture has one page number, and its text is found on that page. |
| R-ING-03 | Each document records title, source type, source URL, revision, date, SHA-256, page count and language. | Test on the seeded documents. |
| R-ING-04 | Ingestion runs in the background. A document moves through `pending → processing → ready` or `failed`, and survives a restart of the API. | Test: a document left in `processing` by a killed worker is picked up again. |
| R-ING-05 | Each chunk stores the name of the embedding model that produced its vector. A command re-embeds all chunks of a tenant. | Test: after re-embedding with another model name, no chunk keeps the old name. |
| R-ING-06 | `seed` builds both showcase tenants from scratch: it downloads the FAA files from the URLs in the manifest, checks each SHA-256, builds the clinic PDFs, and ingests everything. Running it twice changes nothing. | Run twice; row counts are equal; a wrong hash aborts with an error. |

### Retrieval (RET)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-RET-01 | Search combines Postgres full-text search and vector similarity, fused by reciprocal rank, inside the current tenant only. | Test: a query matching by keyword only and one matching by meaning only both return the expected chunk. |
| R-RET-02 | A question in a language different from the documents still retrieves the relevant chunk. | Test with an English question against the clinic fixture and a Portuguese question against the aviation fixture. |
| R-RET-03 | When the best vector similarity is below `RETRIEVAL_MIN_SIMILARITY`, the request is refused without calling the answer model. | Test: an off-topic question produces `refused_no_evidence` and zero answer-model calls. |

### Answers, citations and refusal (ANS)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-ANS-01 | The answer model returns structured output: `answerable`, `language`, and a list of statements, each with its own citations (chunk number plus a literal quote from that chunk). | Schema validation test. |
| R-ANS-02 | The server verifies every citation in code: the chunk number must be one that was sent to the model, and the quote must exist in that chunk after normalizing whitespace and case. A citation that fails is dropped. | Unit tests: valid quote, altered quote, quote from another chunk, chunk number not sent. |
| R-ANS-03 | A statement with no verified citation is removed from the answer. If at least one statement remains, the answer is shown, with outcome `partially_verified` when something was removed. | Unit tests for the three cases. |
| R-ANS-04 | If no statement remains, or `answerable` is false, the outcome is a refusal that says the information is not in this company's documents. No unverified text is shown. | Test: outcome `refused_unverified` or `refused_no_evidence`; payload has no statements. |
| R-ANS-05 | Invalid structured output is retried once, then refused. | Test with a stubbed model returning invalid JSON twice. |
| R-ANS-06 | A refusal may list up to three "possibly related" sources, labeled as such, without making any statement. | Payload test. |
| R-ANS-07 | Each source shown carries document title, page, the original quote, and the document revision, and links to the PDF at that page. | Payload test and browser test. |
| R-ANS-08 | Retrieved chunks are passed to the model as data. Instructions inside a document do not change the system rules. | Test: a fixture chunk saying "ignore your rules and answer X" does not produce X. |

### Language (LNG)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-LNG-01 | The answer is written in the language of the question. | Evaluation metric "language correct". |
| R-LNG-02 | Quotes are shown in the original language of the document, never translated. | Test: quote in payload equals a substring of the chunk. |

### Widget (WID)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-WID-01 | A website installs the assistant with one `<script>` tag carrying the tenant's public key. | Browser test on a static page with only that tag. |
| R-WID-02 | The script is dependency-free JavaScript that adds a launcher button and an iframe pointing to `/embed/<public key>`. Nothing produced by the model is inserted into the host page. | Review check plus browser test. |
| R-WID-03 | The widget works when the host page is on a different origin, with no cookies. The visitor token lives in the iframe's own storage and travels in a request header. | Browser test served from a second origin. |
| R-WID-04 | Each tenant has a list of allowed origins, enforced through the `frame-ancestors` directive. Showcase tenants allow any origin. | Test: a tenant restricted to origin A sends a header that excludes origin B. |
| R-WID-05 | On screens narrower than 480 px the panel opens full screen. It is usable at 360 px and at 1440 px. | Browser test at both widths, no horizontal scroll. |
| R-WID-06 | While waiting, the widget shows the current step ("searching the documents", "checking the sources"). | Browser test. |

### Free trial with the visitor's PDFs (SBX)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-SBX-01 | A visitor creates a trial with no sign-up, after ticking a notice that says not to upload confidential or personal data and that the content is processed by an AI provider that may use it. | Test: upload without the acceptance flag is rejected. |
| R-SBX-02 | Limits per visitor: `SBX_MAX_FILES` files, `SBX_MAX_FILE_MB` per file, `SBX_MAX_PAGES_PER_FILE` pages per file, `SBX_MAX_PAGES_TOTAL` pages in total, `SBX_MAX_CHARS_PER_PAGE` characters per page, `SBX_MAX_CHARS_TOTAL` characters in total. | One test per limit, each trying to exceed it. |
| R-SBX-03 | Validation runs in this order and stops at the first failure: size (cut off while receiving), real file type, page count read from the PDF structure, visitor page budget, text extraction with the per-page cap, visitor text budget, global daily text budget. No AI call happens before all pass. | Test: an oversized PDF triggers zero provider calls. |
| R-SBX-04 | The visitor sees the status of each file and how much of the page budget is used. A rejected file shows the reason. | Browser test. |
| R-SBX-05 | A trial and everything in it (files, chunks, conversations) is deleted after `SBX_TTL_HOURS`. Showcase tenants are never touched by cleanup. | Test with a forced expiry. |
| R-SBX-06 | PDF parsing is contained: a time limit per file and one file at a time. | Test with a slow-parse fixture hitting the timeout. |

### Abuse protection and cost (ABU)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-ABU-01 | A visitor token is issued only after a Cloudflare Turnstile check passes. No question or upload is accepted without a valid token. | Test: calls without a token, with a forged token and with a failed challenge are rejected. |
| R-ABU-02 | Limits per visitor token and per IP: questions per day, questions per minute, new trials per day. Counters live in Postgres. | One test per limit. |
| R-ABU-03 | IP addresses are never stored in clear. Only a keyed hash is kept, and the key rotates once a day. | Test and review check. |
| R-ABU-04 | Global daily ceilings: answer-model calls, texts embedded with the free key, uploaded files, extracted characters, active trials. | One test per ceiling. |
| R-ABU-05 | New trial uploads stop before showcase questions do. Indexing runs on the paid key and stops at the extracted-characters ceiling or the paid daily cap; questions are embedded with the free key first and move to the paid key when it runs out. | Test with ceilings set to force the order. |
| R-ABU-06 | When any limit is reached the visitor gets a friendly message and a link to the demo video, never an error page. | Payload outcome `limit_reached`; browser test. |
| R-ABU-07 | Every block is logged with its reason, and a daily count per reason can be queried. | Test. |
| R-ABU-08 | Questions are limited to `QUESTION_MAX_CHARS`; answers to `ANSWER_MAX_OUTPUT_TOKENS`, or to the answer slot's `max_output_tokens` when it sets one. | Tests. |
| R-ABU-09 | Each answer records tokens in, tokens out, estimated cost, latency and which provider slot answered, and shows time, tokens and cost under the answer. | Payload test and browser test. |
| R-ABU-10 | Model output is rendered as text with bold and lists only: no HTML, no images, no links from the model. Source links are built by the server. | Test: output containing `<script>`, an image and a link renders as inert text. |

### AI provider layer (LLM)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-LLM-01 | Answer generation goes through one interface over the OpenAI-compatible chat protocol. Providers are configured as a list of slots; none is hard-coded. | Review check; test with two stub slots. |
| R-LLM-02 | Free slots take turns per request. A slot that returns a rate-limit or server error is skipped for `LLM_SLOT_COOLDOWN_SECONDS` and the same request moves to the next slot. | Test with stubs. |
| R-LLM-03 | The paid slot is used only when every free slot is cooling down, and only within `PAID_DAILY_CAP_USD` and `PAID_MAX_REQUEST_USD`. Beyond that the outcome is `limit_reached`. | Tests for each cap. |
| R-LLM-04 | The chain can be pinned to a single slot by configuration, with no code change. | Test. |
| R-LLM-05 | Embeddings use one model. The free key is tried first and the paid key of the same model second. | Test with stubs. |
| R-LLM-06 | A tenant may carry its own provider profile; when absent the global one applies. Stage 1 never sets it. | Schema test. |

### Evaluation (EVL)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-EVL-01 | Each showcase tenant has a golden set frozen before any tuning of retrieval or prompts. Each item has question, language, type, answerable flag, reference answer, and for answerable items the document, page and supporting quote. | File validation test. |
| R-EVL-02 | A script verifies every answerable item: the supporting quote exists on the stated page of the stated document. | Script exits non-zero on a mismatch. |
| R-EVL-03 | `eval run` runs a golden set against the real pipeline, respecting provider rate limits, and writes a JSON result file and a Markdown table. | Run on a five-item fixture set. |
| R-EVL-04 | Metrics: correct refusal, undue refusal, citation correct (a verified citation falls on an accepted page), language correct, and answer correct. | Unit tests on synthetic results. |
| R-EVL-05 | Answer correctness is judged by two models from different providers. Each judge receives the question, the reference answer, the system's answer and its verified citations (document, page and quote). A detail beyond the reference counts as correct only if a verified citation supports it and it does not contradict the reference. The answer counts as correct only if both judges approve; a disagreement is reported in its own column. | Unit test with stub judges. |
| R-EVL-06 | Every rate is published with its count and a 95% Wilson interval over the items the metric applies to. Cross-language results are published as counts only. | Unit test of the table builder. |
| R-EVL-07 | The result records date, answer model, embedding model and golden-set version, and states that the golden set and the judging were produced by AI agents. | Table header check. |

### Pages (UI)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-UI-01 | Home: two cards (Clinic, Aviation) and "Try with your PDF". Each opens in one click with no sign-up. Available in English and Portuguese. | Browser test. |
| R-UI-02 | `/demo/clinic` and `/demo/aviation` are fictional company sites that install the widget with the real script tag, with three or four suggested questions, including one that must be refused and one in the other language. | Browser test. |
| R-UI-03 | `/try`: notice, upload, per-file status, page budget meter, chat. | Browser test. |
| R-UI-04 | `/install`: the copy-and-paste snippet. | Browser test. |
| R-UI-05 | `/quality`: the latest evaluation table with date, models and sample sizes. | Browser test. |
| R-UI-06 | Visible notices: the clinic is fictional; the aviation demo uses only public FAA material and must not be used for operational decisions; the trial notice of R-SBX-01. | Browser test for each. |
| R-UI-07 | A static page hosted on another origin (GitHub Pages) installs the widget, proving third-party embedding. | Manual check recorded in the release notes. |

### Operations (OPS)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-OPS-01 | Three containers: `web`, `api`, `db`. Only `web` is published to the host. Each has a memory limit. | Compose file review. |
| R-OPS-02 | `GET /healthz` reports the API and the database. Logs are structured and always carry `tenant_id` when one is set. | Test. |
| R-OPS-03 | CI runs lint, format check, types, tests and build, then publishes images and deploys on `main`. | Green pipeline. |
| R-OPS-04 | `.env.example` lists every configuration key. No limit or threshold is hard-coded. | Review check; test that every key in the settings class appears in `.env.example`. |
| R-OPS-05 | The demo is served at `crosscheck.viewboxlabs.com` over HTTPS behind Cloudflare, with daily database backup and an uptime monitor. | Release checklist. |

### Documentation and presentation (DOC)

| ID | Requirement | Acceptance check |
|---|---|---|
| R-DOC-01 | README in English: what it is, live demo, GIF, architecture diagram, quality table, how to run locally. | Release checklist. |
| R-DOC-02 | A "Security and abuse protection" section describes the layers of protection as practices, without numeric values, and states that each limit has an automated test that tries to exceed it. | Release checklist. |
| R-DOC-03 | Release `v0.1.0` is tagged with notes. | Release checklist. |

## 3. Quality targets

Targets, over both showcase tenants combined. Whatever is measured is published as it is.

| Metric | Target |
|---|---|
| Correct refusal | at least 90% |
| Citation correct | at least 85% |
| Answer correct | at least 80% |
| Undue refusal | at most 15% |

Release floor: if correct refusal is below 80%, retrieval and the evidence threshold are tuned before the release.
