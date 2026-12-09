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
| T-012 | Tenant resolution, visitor tokens, Turnstile | R-ABU-01, R-WID-03 | yes | approved | 1 |
| T-013 | Curation: aviation sources, manifest and golden set | R-EVL-01, R-ING-03 | no | todo | 0 |
| T-014 | Curation: clinic documents and golden set | R-EVL-01 | no | todo | 0 |
| T-015 | Golden-set verification script | R-EVL-02 | no | todo | 0 |
| T-016 | Visitor token expiry (`VISITOR_TOKEN_TTL_HOURS`, D-019) | R-ABU-01 | yes | ready-for-review | 0 |

Gap found in T-011: no task built `GET /v1/documents/{id}/file`. The owner placed it in M2 as T-026a, which also takes the API and file-URL checks of `R-TEN-03` and all of `R-TEN-04`.

T-016 runs after T-015 and before the curation tasks.

T-013 and T-014 run in parallel with T-010 to T-012 and never see system answers. The curator decides the size of each golden set and justifies it in the curation report (coverage of the documents, margin of error, cost per evaluation run).

## M2 — Verifiable core

Done when: the first evaluation table (baseline) exists.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-020 | PDF text extraction and page-bound chunking | R-ING-01, R-ING-02 | no | todo | 0 |
| T-021 | Provider layer: slots, rotation, cooldown, paid caps, embeddings | R-LLM-01..06 | yes | todo | 0 |
| T-022 | Ingestion worker and document states | R-ING-03..05 | no | todo | 0 |
| T-023 | Hybrid search | R-RET-01..03 | no | todo | 0 |
| T-024 | Answer generation contract and prompt | R-ANS-01, R-ANS-05, R-ANS-08, R-LNG-01 | no | todo | 0 |
| T-025 | Citation verifier and outcomes | R-ANS-02..04, R-ANS-06, R-LNG-02 | yes | todo | 0 |
| T-026 | Messages route, logging and usage | R-ANS-07, R-ABU-09, R-OPS-02 | no | todo | 0 |
| T-026a | Document file route `GET /v1/documents/{id}/file` and its isolation tests | R-TEN-03 (API and file URL), R-TEN-04 | yes | todo | 0 |
| T-027 | Seed command | R-ING-06 | no | todo | 0 |
| T-028 | Evaluation runner, metrics and table | R-EVL-03..07 | no | todo | 0 |
| T-029 | Baseline evaluation and evidence threshold (owner sees the numbers) | R-RET-03 | no | todo | 0 |

Input from T-003 for T-020: `pypdf` stays (D-006 confirmed). It reads the whole FAA-H-8083-30 (698 pages) in about 35 s, over `SBX_PARSE_TIMEOUT_SECONDS` (20 s); 40 pages take under 5 s. The parse timeout applies to trial uploads (R-SBX-06), not to `seed` (R-ING-06), or the showcase handbook will not ingest.

Input from T-004 for T-021 (pending): only two free answer providers are left (`free-gemini`, `free-groq`) after `free-openrouter` was dropped (D-016). Smoke-test one of the OpenRouter replacement candidates listed in `docs/spec/provider-limits.md`, or another provider, with low reasoning, to add a third free slot. Use `spikes/provider_smoke.py`.

## M3 — Experience

Done when: every journey works at 360 px and 1440 px.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-030 | Embed page and chat interface | R-WID-05, R-WID-06, R-ANS-07 | no | todo | 0 |
| T-031 | `widget.js` loader and allowed origins | R-WID-01..04 | no | todo | 0 |
| T-032 | Home and the two showcase sites | R-UI-01, R-UI-02, R-UI-06 | no | todo | 0 |
| T-033 | Free trial API: create, upload validation | R-SBX-01..03, R-SBX-06 | yes | todo | 0 |
| T-034 | `/try` page | R-SBX-04, R-UI-03 | no | todo | 0 |
| T-035 | `/install` and `/quality` pages | R-UI-04, R-UI-05 | no | todo | 0 |
| T-036 | Second-origin browser test and external demo page | R-WID-03, R-UI-07 | no | todo | 0 |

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

## M5 — Live

Done when: the release checklist in `requirements.md` (OPS, DOC) is closed. Every task here is behind an owner gate.

| Task | Title | Requirements | Crit | Status | Rounds |
|---|---|---|---|---|---|
| T-050 | Production compose: memory limits, volumes, only `web` published | R-OPS-01 | no | todo | 0 |
| T-051 | Server, DNS, Cloudflare, Caddy (owner) | R-OPS-05 | no | todo | 0 |
| T-052 | Backup with restore test, uptime monitor (owner) | R-OPS-05 | no | todo | 0 |
| T-053 | Final evaluation with the chain pinned, table published | R-EVL-03..07 | no | todo | 0 |
| T-054 | README and "Security and abuse protection" section | R-DOC-01, R-DOC-02 | no | todo | 0 |
| T-055 | Release `v0.1.0` | R-DOC-03 | no | todo | 0 |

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
