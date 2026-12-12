# Plan — Stage 1 (`v0.1.0`)

This is the status board. The orchestrator updates it at every step of the task loop (`AGENTS.md`, section 3).
Tasks of a milestone get their task file only when that milestone starts, because earlier milestones produce numbers that later ones need.

**Status values:** `todo` · `spec-ready` · `in-progress` · `ready-for-review` · `changes-requested` · `approved` · `done` · `blocked`

**Columns:** *Crit* = critical task, roles swapped (Claude Code implements, AGY reviews). *Rounds* = rework rounds used, kept so the owner can see where the loop struggles.

## M0 — Preparation

Done when: CI is green on the renamed repository, real provider limits are written down, and the PDF extraction choice is confirmed.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-001 | Repository baseline and identity | R-OPS-03, R-OPS-04 | no | done | 0 |
| T-002 | Provider keys and real free-tier limits (owner) | R-LLM-01 | no | done | 0 |
| T-003 | PDF extraction spike on FAA candidates | R-ING-01, R-ING-02 | no | done | 0 |
| T-004 | Provider smoke test: structured output and embeddings | R-LLM-01, R-LLM-05, R-ANS-01 | no | done | 1 |
| T-005 | UI direction brief (owner approves) | R-UI-01..06, R-WID-05 | no | done | 0 |

## M1 — Data model, isolation, curation

Done when: the isolation tests fail if a policy is removed, and both golden sets are frozen with a curation report.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-010 | Schema, migrations and database roles | R-TEN-01, R-TEN-02 | no | done | 1 |
| T-011 | Row-level security and isolation tests | R-TEN-01..06 | yes | done | 1 |
| T-012 | Tenant resolution, visitor tokens, Turnstile | R-ABU-01, R-WID-03 | yes | done | 1 |
| T-013 | Curation: aviation sources, manifest and golden set | R-EVL-01, R-ING-03 | no | done | 1 |
| T-014 | Curation: clinic documents and golden set | R-EVL-01 | no | done | 1 |
| T-015 | Golden-set verification script | R-EVL-02 | no | done | 0 |
| T-016 | Visitor token expiry (`VISITOR_TOKEN_TTL_HOURS`, D-019) | R-ABU-01 | yes | done | 1 |

Gap found in T-011: no task built `GET /v1/documents/{id}/file`. The owner placed it in M2 as T-026a, which also takes the API and file-URL checks of `R-TEN-03` and all of `R-TEN-04`.

T-016 runs after T-015 and before the curation tasks.

T-013 and T-014 run in parallel with T-010 to T-012 and never see system answers. The curator decides the size of each golden set and justifies it in the curation report (coverage of the documents, margin of error, cost per evaluation run).

## M2 — Verifiable core

Done when: the first evaluation table (baseline) exists.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-020 | PDF text extraction and page-bound chunking | R-ING-01, R-ING-02 | no | done | 0 |
| T-021 | Provider layer: slots, rotation, cooldown, paid caps, embeddings | R-LLM-01..06 | yes | done | 1 |
| T-021a | Fix: provider requests carry the app's own User-Agent (Groq refused urllib's default, found in T-024) | R-LLM-01 | yes | done | 0 |
| T-022 | Ingestion worker and document states | R-ING-03..05 | no | done | 0 |
| T-023 | Hybrid search | R-RET-01..03 | no | done | 0 |
| T-024 | Answer generation contract and prompt | R-ANS-01, R-ANS-05, R-ANS-08, R-LNG-01 | no | done | 0 |
| T-025 | Citation verifier and outcomes | R-ANS-02..04, R-ANS-06, R-LNG-02 | yes | done | 0 |
| T-026 | Messages route, logging and usage | R-ANS-07, R-ABU-09, R-OPS-02 | no | done | 1 |
| T-026a | Document file route `GET /v1/documents/{id}/file` and its isolation tests | R-TEN-03 (API and file URL), R-TEN-04 | yes | done | 1 |
| T-026b | Tenant reads name the resolved tenant id (audit A2) | R-TEN-01, R-TEN-02, R-TEN-03 (API) | yes | done | 0 |
| T-027 | Seed command | R-ING-06 | no | done | 0 |
| T-027a | Embedding answers without index, charges after HTTP 200 | R-LLM-05, R-LLM-03 | yes | done | 0 |
| T-028 | Evaluation runner, metrics and table | R-EVL-03..07 | no | done | 0 |
| T-028a | Judges see the verified citations; item interval in the result | R-EVL-05, R-EVL-07 | no | done | 0 |
| T-029 | Baseline evaluation and evidence threshold (owner sees the numbers) | R-RET-03 | no | done | 0 |
| T-029a | Accent check: search with and without accents (diagnostic for T-029) | R-RET-01, R-RET-03 (measured) | no | done | 0 |
| T-029b | Evidence threshold defaults to 0.60, `-1` turns it off (audit A1, D-033) | R-RET-03 | no | done | 0 |
| T-021b | A paid call with no answer keeps its reservation (audit A3, D-034) | R-LLM-03 | yes | done | 0 |
| T-028b | A failed evaluation run keeps its finished items in a partial file (audit A4) | R-EVL-03, R-EVL-07 | no | done | 0 |
| T-027b | One copy of each duplicated helper (audit A5) | none changed (touches R-ING-05, R-ING-06, R-EVL-02, R-EVL-03) | no | done | 0 |

Input from T-003 for T-020: `pypdf` stays (D-006 confirmed). It reads the whole FAA-H-8083-30 (698 pages) in about 35 s, over `SBX_PARSE_TIMEOUT_SECONDS` (20 s); 40 pages take under 5 s. The parse timeout applies to trial uploads (R-SBX-06), not to `seed` (R-ING-06), or the showcase handbook will not ingest.

Open minors from the T-028a review (2026-12-09), for the next task that touches `app/eval.py`: (1) `render_markdown` also leaves out the item-interval line when the value is `None`, which the spec did not name; (2) `test_build_judge_messages_and_render_markdown_edge_cases` is a unit test inside `tests/test_eval_runner_db.py`; move its `0 s` case to `tests/test_eval_unit.py`.

Owner decision (2026-12-09) after T-021: `free-openrouter-muse` is not added now (small test, +50 calls per day, no third model before the baseline). The decision comes back in T-029 with the baseline numbers. `LLM_SLOTS` stays `free-gemini`, `free-groq`, `paid-gemini`; `GLOBAL_LLM_CALLS_PER_DAY` stays 410. Values set (D-022): `LLM_SLOT_COOLDOWN_SECONDS` = 60, `LLM_REQUEST_TIMEOUT_SECONDS` = 10, `EMBED_PAID_PRICE_IN` = 0.15; written to the local `.env` by the orchestrator. The API container does not receive the provider keys yet (`docker-compose.yml` lists its variables one by one); the first task that calls the provider layer inside the API adds them.

For T-026 from the T-022 review (minor): the worker loop must catch an exception from `Ingestor.run_once` (a failure while marking a document `failed` leaves it `processing` until the next start), and the `ready`/`failed` updates assume a single worker (they do not check that the status is still `processing`).

Owner rule (2026-12-09), T-022 review finding 5: if a task changes a query in `apps/api/app/ingest.py` and tests in `apps/api/tests/test_ingest_unit.py` break with no change in behavior, delete the ones that repeat what `tests/test_ingest.py` already covers with real Postgres. Do not spend a rework round fixing the fake database.

For T-026 from the T-023 review (minor): a question with a NUL byte makes `search` raise `DataError` in psycopg (PostgreSQL text cannot hold NUL); the messages route rejects or strips NUL when it validates the question.

Input from T-004 for T-021 (done in T-021): only two free answer providers are left (`free-gemini`, `free-groq`) after `free-openrouter` was dropped (D-016). Smoke-test one of the OpenRouter replacement candidates listed in `docs/spec/provider-limits.md`, or another provider, with low reasoning, to add a third free slot. Use `spikes/provider_smoke.py`.

Pending from the T-020 review (owner, 2026-12-09): `CHUNK_OVERLAP` close to `CHUNK_CHARS` makes a long token without spaces produce many near-identical chunks (hard cuts advance only `CHUNK_CHARS - CHUNK_OVERLAP`). Fix it where the configuration is validated (`Settings` in `apps/api/app/config.py`), with no new task.

Pending (owner, 2026-12-09): investigate whether AGY ran commands outside its permissions in the T-013 review (see the M1 open risks). Not investigated yet. Probable explanation (trial of 2026-12-09, throwaway copy): when a command fails inside the terminal sandbox, headless AGY retries it outside the sandbox on its own, where the sandbox's file and network rules do not apply; and a command rule matches a whole chained line, so a rule ending in `( .*)?` also allows commands chained after the allowed one.

For T-033 from T-026 (owner, 2026-12-09, D-025 point 7): (1) start `ingest.run_worker` inside the API process; (2) only from then on does the API container receive the maintenance database credential (`DATABASE_URL_MAINTENANCE`); (3) the second half of the T-022 review item, which T-026 does not fix: the `ready`/`failed` updates do not check that the document is still `processing`, and from T-033 on `seed` and the worker can run at the same time.

Open minors from the T-026 review (2026-12-09), for the next task that touches each area: uvicorn's own access and error lines are not JSON yet (`R-OPS-02`); on a threshold refusal `message.retrieved` stores the hits found although D-025 point 5 says "each chunk sent" (T-028 may want them; settle it there).

For T-040 from the T-026 review (owner, 2026-12-09): a question holding a lone surrogate character passes validation and fails with `500` after the embedding call. T-040 rejects it with `422` before any provider call, as the NUL character is, and checks that a request that ends in an error still counts toward the visitor's limits.

For T-040 from the T-026b spec check (2026-12-10): a NUL character in the public key of the path (`/v1/assistants/pk_%00x`) makes `resolve_tenant` raise `DataError` (`500` instead of `404`); `eval run` raises `DataError` instead of `EvalError`. Answer `404` before the database call.

For M5 from T-026a (D-026 point 5): the production reverse proxy must drop the query string from its access log, since `?t=` on `/v1/documents/{id}/file` is a short-lived credential.

Open minors from the T-026a review (2026-12-09): (1) no test checks that the expiry of a signed file link follows `VISITOR_TOKEN_TTL_HOURS`; the next task that touches `app/files.py` or link signing adds it (owner); (2) `read_file_token` accepts non-canonical forms of the tenant id (uppercase, braces, 32 hex digits) and leading zeros in the expiry when paired with a valid signature. It is no bypass, since the signature is computed over the canonical form; tighten it when that code is next touched.

Open minors from the T-027 review (2026-12-09), for the next task that touches `app/seed.py`: (1) the clinic PDF builder reads Helvetica widths from the private module `pypdf._codecs.core_font_metrics`; copy the widths or pin one clinic PDF's SHA-256 in a test; (2) `fetch_file` has no download timeout (needs a configuration key; M5 at the latest); (3) a single word wider than the line would run past the right margin without an error (no current source has one). For T-033: the seed's `Ingestor.run_once` loop also processes other tenants' pending documents on the paid key (T-027 reviewer). Still to decide (owner, 2026-12-09): how the API in Docker reads the files the seed writes to `data/` on the host; the API mounts the `files-data` volume at `/data` today, so a seed run from the host is not visible to it.

Open minors from the T-027a review (2026-12-09), for the next task that touches `app/providers.py` or `app/seed.py`: (1) only verbatim echoes of sent texts are scrubbed from provider error messages; a partial echo of a question could reach a log (D-025 point 6); (2) the seed opens one connection per tenant after every `run_once` to check for failures; (3) `has_input` in the paid-slot path is always true when a schema is sent, and the `_Unavailable` docstring does not mention the scrubbed detail.

Open minors from the T-028 review (2026-12-09), for the next task that touches `app/eval.py`: (1) a judge reply with an empty `reason` counts as no verdict; (2) `score_item` skips a golden source whose slug has no title instead of failing (checked by the orchestrator: every golden slug of both tenants maps to a unique seed title today); (3) a run is one open transaction, which a future idle-in-transaction timeout could cut; (4) judge calls advance the free answer-slot rotation, so answer slots do not strictly alternate during an evaluation. `JUDGE_SLOTS` was written to `.env` by script with the owner's approval (2026-12-09).

Owner (2026-12-09), after the first T-029 run aborted at its first item (`text search configuration "public.hybrid_search" does not exist`: the local database had migrations 0001 and 0002 only; `0003_search.sql` was applied with `python -m app.migrate`, documents and the 5,036 chunks unchanged, no paid spend): `seed` and `eval run` must stop at the start, with a clear message, when a migration is pending. For the next task that touches either command.

T-029 runs (owner, 2026-12-09): aviation ran on 2026-12-09 with `EVAL_ITEM_INTERVAL_SECONDS` = 4; 10 items have no `judge-groq` verdict (Groq per-minute limit shared with `free-groq`). Clinic ran on 2026-12-09 (owner moved it up) with `EVAL_ITEM_INTERVAL_SECONDS` = 20, set for that run only (the code default stays 4). The owner decides after the clinic result whether aviation runs again at 20 s; no threshold is proposed and the baseline is not closed before that. Reports show answer correct both by the rule (an unavailable judge counts as wrong) and among items with a defined result (undue refusals count as wrong): aviation 18/30 and 18/22; clinic 22/30 and 22/27. For the next task that touches `app/eval.py`: record the item interval in the result's `meta`. Taken by T-028a (owner, 2026-12-09), with the new judge rule (D-029). The stop on a pending migration stays for a later task (owner): it needs a new migration and read access to `schema_migrations`.

For T-028 from T-025 (owner, 2026-12-09): a very short quote ("the") verifies against almost any chunk (D-024 has no minimum length). The evaluation records, per item, how many citations verification dropped and the length of each accepted citation, so the table shows how many answers passed only with short citations. The owner decides on a minimum quote length in T-029, with those numbers; no rule before that.

Audit of 2026-12-10 (owner): a read-only audit of the repository reported 10 findings; the orchestrator checked all of them against the code. The action plan is `docs/audit-2026-12-10-action-plan.md`; work started on 2026-12-10, and the owner accepted its five recommendations (its section 1). It proposes five tasks (T-026b tenant reads name the tenant id, critical; T-029b threshold default 0.60; T-021b a paid call with no answer keeps its reservation, critical; T-028b a failed evaluation run keeps its finished items; T-027b one copy of each duplicated helper). Each task gets its row in the table above when its task file is written. For T-040 from the audit: its item A6 (transaction open during the model call).

For T-033 and T-041 from the T-021b spec check (2026-12-10): a paid embedding with no answer keeps its reservation (D-034) and, unlike an answer slot, has no rest after it, so during a network outage a worker loop over many trial documents can spend the day's paid cap on kept reservations. Decide there whether paid embeddings need a rest or a stop after a no-answer (owner gate: it is a limit rule). Minor for the next task that touches `app/providers.py`: `embed_query` takes one `now` for the free and the paid key, so a free-key call that ends after 00:00 UTC books the paid reservation on the previous day.

Paid spending in M2 (owner cap: US$ 1.00 for the whole milestone, seed indexing and evaluations). Each paid run is logged here.

| Date | Task | What | Cost (USD) | Running total |
|---|---|---|---:|---:|
| 2026-12-09 | T-027 | Paid seed, failed on all 8 documents (`KeyError: 'index'` after HTTP 200); first batch of each document billed, 47,597 tokens (estimate; the counter refunded it, fixed in T-027a) | 0.0071 | 0.0071 |
| 2026-12-09 | T-027a | Two diagnostic embedding calls (1 sentence; first 14 chunks of `guia-do-paciente`) | 0.0004 | 0.0075 |
| 2026-12-09 | T-027 | Paid seed with `--retry-failed`: 8 documents ready, 5,036 chunks (estimate US$ 0.1622; recorded by the counter) | 0.1623 | 0.1698 |
| 2026-12-09 | T-029 | Baseline evaluation, aviation (50 items): `judge-gemini` and 22 answers on `paid-gemini` while the free slots rested (estimate: typical US$ 0.05 for both tenants, worst US$ 0.17) | 0.0337 | 0.2035 |
| 2026-12-09 | T-029 | Baseline evaluation, clinic (50 items, 20 s interval): `judge-gemini` only, no paid answers | 0.0110 | 0.2145 |
| 2026-12-10 | T-029 | Baseline evaluation, aviation rerun (50 items, 20 s interval, new judge rule): `judge-gemini` only, no paid answers | 0.0151 | 0.2296 |
| 2026-12-12 | T-029 | Baseline evaluation, clinic rerun (50 items, 20 s interval, new judge rule): `judge-gemini` only, no paid answers | 0.0143 | 0.2439 |

## M3 — Experience

Done when: every journey works at 360 px and 1440 px.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-030 | Embed page and chat interface | R-WID-05, R-WID-06, R-ANS-07 | no | done | 0 |
| T-031 | `widget.js` loader and allowed origins | R-WID-01..04, R-WID-05 (iframe full screen below 480 px) | no | done | 0 |
| T-032 | Home and the two showcase sites | R-UI-01, R-UI-02, R-UI-06 | no | done | 0 |
| T-033a | Ingestion worker inside the API, paid embedding rest, shared `data/` folder (D-037) | R-ING-04, R-ING-06, R-LLM-03, R-TEN-05 | yes | done | 0 |
| T-033 | Free trial API: create, upload validation | R-SBX-01..03, R-SBX-06 | yes | done | 0 |
| T-034 | `/try` page | R-SBX-04, R-UI-03 | no | done | 0 |
| T-035a | `GET /v1/quality`: latest complete evaluation per showcase (D-040) | R-UI-05, R-EVL-05..07 | no | done | 0 |
| T-035 | `/install` and `/quality` pages | R-UI-04, R-UI-05 | no | todo | 0 |
| T-036 | Second-origin browser test and external demo page | R-WID-03, R-UI-07 | no | todo | 0 |

Owner (2026-12-11): T-033 is split in two (D-037). T-033a moves the worker into the API process and takes the "For T-033" notes of M2 (worker, maintenance credential, `ready`/`failed` only from `processing`, seed limited to its own tenants, paid embedding rest); T-033 keeps the trial routes. For T-034: test `SBX_MAX_CHARS_PER_PAGE` with real dense PDFs. For T-040: the PDF reader is one for the whole API process (D-037 point 6), so one visitor can keep it busy with back-to-back uploads. For T-033 and M5 (T-033a spec check): the `api` container runs as a non-root user, so on a Linux host it may not be able to write into the bind-mounted `./data` folder; check it before trial uploads write there.

From the T-033 spec check (2026-12-11): (1) for the next task that touches `app/ingest.py`: a PDF whose extracted text holds NUL characters passes the trial upload checks, is embedded on the paid key, and then fails at `INSERT INTO chunk`; strip NUL before chunking. (2) For T-034: a trial belongs to the visitor that created it, and a new visitor token is a new visitor, so the `/try` page should ask for a fresh visitor token just before it creates a trial (T-033 spec, point 8).

From the T-033 review (2026-12-11, minors in the task file): (1) T-040 builds `SBX_NEW_PER_IP_PER_DAY` and T-041 builds `SBX_MAX_ACTIVE` and `GLOBAL_UPLOADS_PER_DAY`; until then one visitor token can create any number of trials (spend stays bounded by `GLOBAL_UPLOAD_CHARS_PER_DAY`), so both land before M5. (2) For T-040 or T-050: the trial key is in the request path, so the uvicorn access log prints it; redact `sbx_…` path segments as the `t` parameter is. (3) For T-040/T-050: bound concurrent uploads (each holds up to `SBX_MAX_FILE_MB` before `busy` is checked) and the title length. (4) For T-050: a child reading a PDF is not killed if the API process dies; writing to `/data` as uid 10001 is still unverified.

From the T-034 spec (2026-12-11): (1) characters per page measured with the API's PDF reader (`app/pdf.py`) on the 8 PDFs in `data/` (1,490 pages): maximum 9,138, 95th percentile 5,197, 99th percentile 6,624, median 2,470; 29 pages (1.9%) pass `SBX_MAX_CHARS_PER_PAGE` = 6,000, all in one aviation handbook (29 of its 677 pages). The limit is unchanged; the owner decides. (2) For M5 (T-050) or any change of `SBX_MAX_FILE_MB`: the Next.js proxy forwards at most 10 MiB of a request body (`proxyClientMaxBodySize`, default 10485760) and cuts the rest, so a value above 10 also needs that setting in `apps/web/next.config.ts`.

Owner decisions (2026-12-11, recorded at the T-034 review): (1) `SBX_MAX_CHARS_PER_PAGE` stays at 6,000 for now. (2) In T-035 the EN/PT switch keeps the current page (`/try` ↔ `/try?lang=pt`, and so on), instead of always linking to `/` and `/?lang=pt`; T-035 adds a new `docs/decisions.md` entry that names D-036, the decision it changes.

From the T-034 review (2026-12-12, minors in the task file): (1) Corrects point (2) of the T-034 spec note above: the default `SBX_MAX_FILE_MB` = 10 is already affected. The multipart body of a file within about 170 bytes plus the file name's length of 10 MiB is over the proxy's 10 MiB; Next.js cuts it and rewrites `Content-Length`, the API answers `422 bad_request`, and `/try` shows the generic reason instead of the size reason (measured with the built server and a fake API). For M5 (T-050): set `proxyClientMaxBodySize` above `SBX_MAX_FILE_MB` × 1 MiB plus a margin for the multipart headers. (2) For T-043 or the next `/try` task: a trial that ends while the visitor only chats shows the chat's generic error, and `try.lost` appears only at the next upload. (3) For the next `/try` task: a failed first status load after Start leaves the meter and the list empty until the next upload.

Open minors from the T-030 review (2026-12-09), for the next task that touches each file: (1) `apps/web/lib/widget-strings.ts` `formatUsage`: when both token counts are `null`, the usage line writes `free`, `gratuito`, `$` and `US$` in code instead of deriving them from the section 7 strings of `ui-brief.md`; (2) `apps/web/proxy.ts`: `new URL(path, API_URL)` drops any path prefix of `API_URL` (none in use today; fix before an `API_URL` with a path, M5 at the latest); (3) `apps/web/app/embed/[key]/page.tsx`: a missing `TURNSTILE_SITE_KEY` or `QUESTION_MAX_CHARS` gives HTTP 200 with the Next.js error boundary instead of a 5xx, because `cacheComponents` streams the shell first (the key name is logged); since T-034 the same holds for `/try` and a missing `SBX_*` key.

## M4 — Protections

Done when: each limit has a test that tries to exceed it, and the provider switch drill is documented.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-040 | Per-visitor and per-IP limits, IP hashing | R-ABU-02, R-ABU-03, R-ABU-08 | yes | todo | 0 |
| T-041 | Global ceilings and degradation order | R-ABU-04..06 | yes | todo | 0 |
| T-042 | Block log and daily counts | R-ABU-07 | no | todo | 0 |
| T-043 | Cleanup of trials and message retention | R-SBX-05 | no | todo | 0 |
| T-044 | Safe rendering of model output | R-ABU-10 | no | todo | 0 |
| T-045 | Provider switch drill: pin to paid and back | R-LLM-04 | no | todo | 0 |
| T-025a | Minimum citation length in the verifier (20 characters, from configuration; D-039) | R-ANS-02..04 | yes | todo | 0 |
| T-028c | The evaluation result keeps the text of dropped citations | R-EVL-03, R-EVL-07 | no | todo | 0 |
| T-013a | Fix `av-4313-10` in the aviation golden set (D-039) | R-EVL-01 | no | todo | 0 |

Added at the T-029 close (owner, 2026-12-12, D-039): T-025a runs before M5. T-028c and T-013a run before the next evaluation, whichever comes first (a rerun or T-053). T-025a builds a new configuration key and adds it to architecture section 9.

Note from T-031 (owner, 2026-12-10): `GET /v1/assistants/{key}/allowed-origins` has no visitor token and needs a per-IP limit; the web server's call to it from `/embed/<key>` (`apps/web/proxy.ts`) has no timeout and no cache.

Note from the T-035a review (2026-12-12): `GET /v1/quality` has no visitor token and needs a per-IP limit too. On each request it lists `EVAL_RESULTS_DIR` and parses every candidate file in full, with no size cap per file and no cache (D-040): about 900 KB and 23 ms per request today, growing with each `eval run`. With the per-IP limit, decide whether to cap the file size or cache by file modification time.

## M5 — Live

Owner (2026-12-09): in production, run the migrations before the seed (`python -m app.migrate`, then `python -m app.seed`).

For T-050 from the audit of 2026-12-10 (`docs/audit-2026-12-10-action-plan.md`, item A7): `docker-compose.prod.yml` logs the API in as the Postgres superuser, which bypasses row-level security; the API must log in as `app`, as in `docker-compose.yml`. The file also lacks the `migrate` service, the files volume and every API setting. The deploy health check in `.github/workflows/ci.yml` reads the web root, which answers HTTP 200 while the API is down; check the `api` service instead.

Done when: the release checklist in `requirements.md` (OPS, DOC) is closed. Every task here is behind an owner gate.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-050 | Production compose: memory limits, volumes, only `web` published | R-OPS-01 | no | todo | 0 |
| T-051 | Server, DNS, Cloudflare, Caddy (owner) | R-OPS-05 | no | todo | 0 |
| T-052 | Backup with restore test, uptime monitor (owner) | R-OPS-05 | no | todo | 0 |
| T-053 | Final evaluation with the chain pinned, table published | R-EVL-03..07 | no | todo | 0 |
| T-054 | README and "Security and abuse protection" section | R-DOC-01, R-DOC-02 | no | todo | 0 |
| T-055 | Release `v0.1.0` | R-DOC-03 | no | todo | 0 |

For M5 from D-031: the third-party license list of the published `web` image must include the libvips notice (LGPL-3.0-or-later, `@img/sharp-libvips-*` through `sharp` and `next`).

## M6 — Presentation package

| Task | Title | Crit | Status | Rounds |
|---|---|---|---|---|
| T-060 | Screenshots (desktop, mobile) and teaching diagram | no | todo | 0 |
| T-061 | GIF: question, cited answer, refusal, PDF trial | no | todo | 0 |
| T-062 | 60–90 s video (owner) | no | todo | 0 |
| T-063 | Case study text, English and Portuguese | no | todo | 0 |
| T-064 | Hours per milestone and proposal paragraph (owner) | no | todo | 0 |

## Milestone summaries

The orchestrator writes one short summary here when a milestone closes: what was delivered, numbers measured, rework rounds, open risks. Then it stops for the owner.

### M0 — Preparation (closed 2026-12-08)

**Delivered.**
- T-001: README, titles and identity for Crosscheck; CI builds the web app; `.env.example` checked by a test.
- T-002: real provider limits in `docs/spec/provider-limits.md`; D-015.
- T-003: `pypdf` confirmed for extraction (D-006).
- T-004: `spikes/provider_smoke.py`; slots confirmed; D-016.
- T-005: `docs/spec/ui-brief.md`, approved by the owner.
- Also: the AGY headless hand-off and its sandbox permissions in `CLAUDE.md`.

**Numbers measured.**
- Answer slots (T-004, reasoning set to low): `free-gemini` 10/10 valid with 10/10 verified quotes, median about 2,000 tokens per call; `free-groq` 10/10 valid but quotes verified 6/10 after normalizing; `free-openrouter` dropped (ran out of output tokens, 9 to 15 s per answer). Judges `judge-groq` 5/5 and `judge-gemini` 2/2 correct verdicts.
- Calls used 30–41% fewer tokens than the T-002 estimate. `GLOBAL_LLM_CALLS_PER_DAY` = 410, `GLOBAL_EMBED_CALLS_PER_DAY` = 700, evaluation planned at 100 questions per day.
- Embeddings: `EMBED_DIM` = 768, accepted on both keys, Portuguese–English margin 0.49 against 0.45 at 3,072; batches up to 50 (`EMBED_BATCH_SIZE`); 100 hit the per-minute limit.
- PDF: `pypdf` reads the 698-page FAA handbook in about 35 s and 40 pages in under 5 s.
- Paid calls in M0: 8, all in T-004, within the owner's caps.

**Rework rounds.** T-004: 1 (reasoning tokens counted toward the output limit; Gemini refused the two-part question). Every other task: 0.

**Open risks.**
- Only two free answer providers are left. T-021 tests a third (note under M2).
- The free embedding quota counts each text as a request: 1,000 texts per day and 100 per minute (owner dashboard check). That cannot index the showcases or trial uploads. D-017 moves indexing to the paid key; the full seed costs about $0.18 and the worst upload day about $0.26 at the current `GLOBAL_UPLOAD_CHARS_PER_DAY`.
- `free-groq` quotes failed verification in 4 of 10 answers. Verification drops them (D-002), but answers from that slot may come out partial more often; T-024 and T-029 measure it.
- `gemini-3.5-flash-lite` refuses multi-part questions unless reasoning is set to low; T-021 must set it per slot.
- Headless AGY cannot commit or run every check; the orchestrator commits its work and runs the checks in review.

### M1 — Data model, isolation, curation (closed 2026-12-09, approved by the owner)

**Delivered.**
- T-010: schema and migrations (`0001_initial.sql`), roles `owner`, `app` and `maintenance`, `python -m app.migrate`; D-018.
- T-011: row-level security on every tenant table (`0002_row_level_security.sql`), `set_tenant`, isolation tests that fail when a policy is removed.
- T-012: `POST /v1/visitors` with Turnstile (fails closed), signed visitor tokens, `GET /v1/assistants/{key}` with tenant resolution; IP stored only as a daily-keyed hash.
- T-016: visitor tokens expire after `VISITOR_TOKEN_TTL_HOURS` = 24 (D-019).
- T-015: `python -m app.golden_check`, which checks every quote of a golden set against the stated PDF page.
- T-013: aviation corpus of three current FAA files (FAA-H-8083-30B, AC 43.13-1B CHG 1 Editorial Update, AC 43-9D Editorial Update; 1,457 pages) pinned in `seed/manifest.yaml`; `eval/golden/aviation.jsonl`; `eval/curation/aviation-report.md`.
- T-014: five fictional Clínica Serra Clara documents in Portuguese (`seed/clinic/`, 33 pages); `eval/golden/clinic.jsonl`; `eval/curation/clinic-report.md`; D-020 (one source page is one PDF page).
- Also: T-026a planned in M2 for the document file route; the `.env` rule in `CLAUDE.md`.

**Numbers measured.**
- Golden sets, frozen: 50 items per showcase (23 direct, 7 hard, 15 unanswerable, 5 cross-language), 35 answerable. `golden_check`: aviation 38 sources, clinic 35 sources, 0 problems each.
- Margins (Wilson 95%, rate near 85–90%): accuracy and citation ±10–12 points per showcase, ±7–8 combined (70 items); correct refusal ±16–18 per showcase, ±11–13 combined (30 items); cross-language reported as counts (10 items).
- Evaluation cost: about 150 AI calls per showcase per round; both showcases fit in one day at 100 evaluated questions per day (D-016).
- API tests: 222 collected; CI green on every merge.

**Rework rounds.** One round each for T-010, T-011, T-012, T-013, T-014 and T-016; T-015: 0. Curation reviews found real faults: a refusal item partly answered by the corpus, manifest values the database would reject, two contradictions between clinic documents, and two health-plan names that were real brands.

**Open risks.**
- T-027 (`seed`) must build the clinic PDFs exactly as D-020 says and re-run `golden_check`, or the clinic page numbers break.
- Some facts are stated on more than one page (listed in both curation reports). T-028 and T-029 must accept a citation on any listed page and should know these overlaps, or correct answers will count as wrong citations.
- AGY's headless permissions may not be enforced as configured: in the T-013 review it reported running `uv run` and `Get-FileHash` before those commands were allowed. Not verified (its output is not read, per `CLAUDE.md`).
- `docker-compose.prod.yml` lacks `SESSION_SECRET`, `TURNSTILE_SECRET` and `VISITOR_TOKEN_TTL_HOURS` (deploy is an owner gate, M5).
- The client IP comes from `request.client.host`; behind the proxy that is the proxy's address until T-040.
- `golden_check` prints a traceback instead of a report on a few extreme inputs (huge numbers, deep nesting, some corrupt PDFs).

### M2 — Verifiable core (closed 2026-12-12, approved by the owner)

**Delivered.**
- T-020: PDF text extraction and chunks that never cross a page (`pypdf`, D-005, D-006).
- T-021, T-021a, T-021b: provider layer with slots, rotation, cooldown, paid caps and embeddings; the app's own User-Agent (Groq refused urllib's); a paid call with no answer keeps its reservation (D-034).
- T-022, T-027, T-027a: ingestion worker and document states; `python -m app.seed` indexes both showcases (8 documents, 5,036 chunks, paid key, D-017); embedding answers without an index no longer break it.
- T-023, T-029a, T-029b: hybrid search; accents measured (D-032, no change); evidence threshold `RETRIEVAL_MIN_SIMILARITY` defaults to 0.60 (D-030, D-033).
- T-024, T-025: answer contract and prompt; citation verifier and outcomes (D-024); a statement with no verified citation is removed (D-002).
- T-026, T-026a, T-026b: messages route with logging and usage; document file route with isolation tests (D-026); tenant reads name the resolved tenant id.
- T-028, T-028a, T-028b: evaluation runner, metrics and table; judges see the verified citations (D-029); a failed run keeps its finished items in a partial file.
- T-027b: one copy of each duplicated helper (audit).
- T-029: baseline on both showcases; decisions in D-030 and D-039.

**Numbers measured** (50 items each, interval 20 s, two free answer slots plus two judges; 100 items, 0 errors, no answer on `paid-gemini`).

| Metric | Aviation (2026-12-10) | Clinic (2026-12-12) |
|---|---:|---:|
| Correct refusal | 15/15 | 15/15 |
| Undue refusal | 1/30 | 2/30 |
| Citation correct | 28/29 | 28/28 |
| Language correct | 29/29 | 28/28 |
| Answer correct (both judges) | 28/30 (93.3%, CI 78.7–98.2) | 25/30 (83.3%, CI 66.4–92.7) |
| Cross-language answer correct | 5/5 | 5/5 |
| Dropped citations | 2 | 4 |
| Unavailable judges | 0 | 1 (`cl-guia-08`) |

- `av-4313-10` is citation correct 28/29 measured, 29/29 real (D-039). Clinic answer correct is 25/29 among the items with a defined result.
- Per slot, both tenants together, over the answerable items: `free-gemini` 30/32 correct, 0 undue refusals, 0 dropped citations; `free-groq` 33/38 correct, 3 undue refusals, 6 dropped citations. No third slot (D-039).
- Evidence threshold 0.60: lowest answerable best similarity 0.643 (aviation) and 0.663 (clinic); all 30 unanswerable items were refused in the two baseline runs (3 clinic items cut by the threshold, 27 by the model). Accents: without accents the reference page stayed in the top 8 in 35/35 clinic items.
- Smallest accepted quote 22 (aviation) and 29 (clinic); no short-quote answers. Minimum quote length 20 (D-039).
- Paid spending in M2: US$ 0.2439 of the US$ 1.00 cap (failed seed 0.0071 and diagnostics 0.0004; seed with `--retry-failed` 0.1623; first baseline runs of 2026-12-09 0.0337 and 0.0110; reruns 0.0151 and 0.0143; the sum of the seven is 0.2439, as in the log above).

**Rework rounds.** T-021, T-026 and T-026a: 1 each. Every other M2 task: 0.

**Open risks.**
- The minimum citation length is decided but not built (T-025a, critical, before M5). Until then a very short quote can verify against almost any chunk; the baseline had none.
- `free-groq` loses citations (6 dropped, against 0 for `free-gemini`) and has 3 undue refusals; the text of the dropped citations is not kept yet (T-028c).
- The golden-set item `av-4313-10` still reads wrong in the next run until T-013a corrects it (D-039).
- Answer correct depends on both judges: one judge down counts the item as wrong (clinic 25/30 against 25/29 among defined results). Only two free answer slots; the margins stay wide (answer correct about ±10–12 points per showcase).
- At 20 s per item both showcases would use the whole Groq daily quota, so they are evaluated on separate days.
- `seed` and `eval run` do not stop when a migration is pending (needs a new migration; a later task).
- Golden sets and judging are done by AI agents, with no human review (D-012).
