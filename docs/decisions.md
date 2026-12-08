# Decision log

One entry per decision that shapes the product or the way it is built. Newest at the bottom.
An entry is added before the change it describes, and changing a past decision means adding a new entry, not editing the old one.

| ID | Date | Decision | Why |
|---|---|---|---|
| D-001 | 2026-12-08 | Next.js + FastAPI + Postgres with pgvector, three containers. | The project template already proves CI, image publishing, deploy and backup for this trio. Python has the stronger PDF and evaluation tooling. |
| D-002 | 2026-12-08 | Citations are verified in code, statement by statement. A statement with no verified citation is removed; nothing left means refusal. | The product promise is "verifiable". A prompt alone cannot guarantee it. |
| D-003 | 2026-12-08 | No token-by-token streaming in `v0.1`. | Showing text before verifying it contradicts D-002. Revisit if measured latency exceeds about 5 s. |
| D-004 | 2026-12-08 | A free-trial session is a temporary tenant. | One isolation mechanism to build and test instead of two. |
| D-005 | 2026-12-08 | Chunks never cross a page. The page number is the position in the PDF file, starting at 1. | Guarantees the cited page is exact and that the golden set, the metric and the link agree. |
| D-006 | 2026-12-08 | `pypdf` for extraction; switch to `pdfplumber` only if the evaluation shows loss on tables or columns. PyMuPDF is excluded. | Permissive license in an MIT repository. Confirmed or revised by T-003. |
| D-007 | 2026-12-08 | Widget is a script that opens an iframe; the visitor token is kept in the iframe's storage, not in a cookie. | Isolation both ways, and browsers block third-party cookies in iframes. |
| D-008 | 2026-12-08 | Exact vector search, no approximate index. | A tenant holds a few thousand chunks. Add HNSW when a tenant passes about 50,000. |
| D-009 | 2026-12-08 | Own provider layer over the OpenAI-compatible protocol. Free slots from different providers take turns; one paid slot runs last, with caps. Embeddings use a single model. | Switching the answer model is configuration. Vectors from different models are not comparable. |
| D-010 | 2026-12-08 | Usage limits are measured in extracted characters as well as files and pages. | Characters are what the AI provider charges for. |
| D-011 | 2026-12-08 | Turnstile is required before a visitor token is issued, from `v0.1`. | Stops scripts from spending quota through the API directly. |
| D-012 | 2026-12-08 | Golden sets are produced and checked by AI agents, with a mechanical check of page and quote. Answer correctness is judged by two models from different providers. No human review, and the published table says so. | Owner decision. The size of each golden set is set during curation. |
| D-013 | 2026-12-08 | The demo is served at `crosscheck.viewboxlabs.com`. The owner's personal site only hosts the case study. | Owner decision. |
| D-014 | 2026-12-08 | Work is done by two agents under `AGENTS.md`: Claude Code writes specs and reviews, AGY implements; on critical tasks the roles swap. | A reviewer from a different model family catches what the author misses. The spec author is also blind to its own spec errors, which matters most on security-critical tasks. |
| D-015 | 2026-12-08 | Provider slots: free Gemini (`gemini-3.5-flash-lite`), Groq (`openai/gpt-oss-120b`) and OpenRouter (`nvidia/nemotron-3.5-super-vl:free`); paid slot `gemini-3.5-flash-lite` on a separate prepaid Google project with reload off; embeddings `gemini-embedding-001`. `GLOBAL_LLM_CALLS_PER_DAY` = 420 and `GLOBAL_EMBED_CALLS_PER_DAY` = 700. | Real dashboard limits (T-002, `docs/spec/provider-limits.md`): 610 free answer calls per day, Groq bound by tokens per day; 70% leaves margin for evaluation runs and retries. Free tiers may use the data, which the trial notice of R-SBX-01 already discloses. T-004 confirms each slot. |
