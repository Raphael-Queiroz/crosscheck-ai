# T-027 — Seed command

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-027-seed`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** `python -m app.seed` builds both showcase tenants from scratch:
- the clinic tenant from the Markdown sources;
- the aviation tenant from the pinned FAA files.

It refuses bad inputs before it touches the database, and a second run changes nothing. `--estimate` reports the cost of the paid indexing without spending anything.

**Requirements covered.**
- `R-ING-06`
- `R-ING-03`, checked on the seeded documents
- `R-TEN-05`: `seed` is one of the two maintenance-role users

**Read first.**
- `docs/decisions.md`: D-027 (the rules of this task), D-020 (clinic pages), D-017 (paid indexing), D-005 (page numbers).
- `docs/spec/architecture.md`, sections 3, 9 and 10.
- `seed/tenants.yaml`, `seed/manifest.yaml`, `seed/clinic/documents.yaml` and one `seed/clinic/*.md`.
- `apps/api/app/ingest.py`: `add_document`, `DocumentMeta`, `Ingestor`, `main`. Follow how it reads `DATABASE_URL` and `DATABASE_URL_MAINTENANCE`.
- `apps/api/app/golden_check.py`: `check_golden_file`.
- `apps/api/app/chunking.py`, `apps/api/app/pdf.py`, `apps/api/app/providers.py` (`ProviderLayer.embed_documents`).
- `apps/api/tests/pdf_fixtures.py`: a PDF writer with no dependency, to build on.

**What to build.**

1. **New module `apps/api/app/seed.py`.**
   - `class SeedError(Exception)` for every refusal. The message names the file, document or check at fault.
   - `build_clinic_pdfs(clinic_dir: Path, out_dir: Path) -> list[Path]` writes `<out_dir>/<slug>.pdf` for each entry of `documents.yaml`, in file order, following D-027 point 3. Raise `SeedError` in two cases:
     - a source page does not fit one PDF page (say which file and which page);
     - the page count differs from the entry's `pages`.
   - `estimate_seed(*, seed_dir, golden_dir, cache_dir, fetch, chunk_chars, chunk_overlap, price_in) -> Estimate` runs D-027 points 2 and 6 for both tenants and touches no database.
     - `Estimate` has `documents`, `pages`, `characters`, `chunks`, `tokens`, `cost_usd`, and `by_document` (slug to cost in USD; the values add up to `cost_usd`), so the cost of a retry after a failure can be read off.
     - `characters` is the total length of the chunk texts that would be embedded.
     - `tokens = characters // 4`.
     - `cost_usd = tokens * price_in / 1_000_000`.
   - `run_seed(*, seed_dir, golden_dir, cache_dir, data_dir, maintenance_url, app_url, embed, embedding_model, chunk_chars, chunk_overlap, fetch) -> SeedReport` runs D-027 points 1 to 5.
     - `SeedReport` has at least `added`, `skipped` and `ready`; `ready` is the number of seed documents in `ready` at the end of the run (spec check 2, answer a: 7 on both runs of the tests).
     - It processes the pending documents with `Ingestor.run_once` until no pending document is left.
     - If any document of the seed ends `failed`, it raises `SeedError`.
     - `retry_failed: bool = False` (D-027 point 4). Without it, a seed document found `failed` or `processing` at the start stops the run with a `SeedError` that names each such document and says to rerun with `--retry-failed`. With it, those documents go back to `pending` (maintenance role) and are processed again; nothing else is retried.
   - `fetch(url: str, destination: Path) -> None` downloads one file. The command passes a real downloader. Use `urllib`, with the `User-Agent` of `app.providers.USER_AGENT`, writing to a temporary name, then renaming. Tests pass a fake.
   - Cache layout:
     - `<cache_dir>/aviation/<slug>.pdf` for the downloads;
     - `<cache_dir>/clinic/<slug>.pdf` for the built PDFs.
     - `golden_check` runs on each of these folders.
     - A tenant's `documents:` field in `tenants.yaml` says where its documents come from: `clinic` for `seed/clinic/`, `manifest` for `seed/manifest.yaml`.
   - `DocumentMeta` takes `title`, `source_url` (the `url`, aviation only), `revision`, `effective_date` and `language` from the YAML.
2. **Command.** `python -m app.seed [--estimate] [--retry-failed] [--data-dir PATH] [--cache-dir PATH]`, run from `apps/api`. `--estimate` prints the per-document costs as well as the totals.
   - Defaults: `DATA_DIR` from `Settings`, and `<repository>/seed/.cache`. The seed and golden folders are those of the repository.
   - Configuration (spec check 1 answer a, changed by the owner, D-027 point 8): move `chunk_chars`, `chunk_overlap` and `data_dir`, with their validators, from `Settings` into a new base class `IndexingSettings(BaseSettings)` in `config.py`; `Settings` extends it, so the API keeps the same fields. The seed builds `IndexingSettings()` (it never builds `Settings()`, which needs API-only keys) and copies no default. A full run also reads `DATABASE_URL`, `DATABASE_URL_MAINTENANCE` and `ProviderSettings()`. `--estimate` reads `IndexingSettings()` and `EMBED_PAID_PRICE_IN` only (required, finite, `>= 0`).
   - Embedding uses `ProviderLayer.embed_documents` with a `PgUsageStore`, like `ingest.main`.
   - It prints a short summary. It never prints a URL with credentials or any key.
   - `--estimate` needs no database URL and no provider key.
3. **Dependency.** Add `pyyaml` (MIT) with `uv add pyyaml`; it is the only new dependency.
4. **`AGENTS.md`, section 8.** Add the rows for `uv run --env-file ../../.env python -m app.seed --estimate` and `uv run --env-file ../../.env python -m app.seed --data-dir ../../data`.
   - On Windows, `DATA_DIR` comes from `--data-dir`.
   - Mark the second command as paid: it indexes with the paid key (D-017), and the orchestrator runs it only after the owner sees the estimate.
5. **Tests by the writer, already committed:**
   - `seed/tenants.yaml`;
   - `.gitignore` entries for `seed/.cache/` and `data/`;
   - in `tests/test_isolation.py`, `seed.py` added to `CREDENTIAL_READERS`, because `R-TEN-05` names `seed`.

Nothing is hard-coded except the D-027 layout constants: page size, margins, font size and leading are fixed by the decision and named at the top of `seed.py`. Chunk sizes and the embedding price come from settings.

**Acceptance tests.** The writer commits them on the branch before implementation. They use the test Postgres (`db` fixture), a fake `fetch` and a fake `embed`, so no network and no provider.
- `apps/api/tests/test_seed.py`:
  - D-020 and D-027 point 3: `test_the_clinic_pdfs_have_the_listed_pages_and_pass_the_golden_check`, `test_clinic_pages_carry_no_markdown_marks`, `test_the_same_sources_build_the_same_bytes`, `test_a_source_page_too_long_for_one_pdf_page_is_an_error`.
  - `R-ING-06`: `test_seed_builds_both_showcase_tenants`, `test_running_seed_twice_changes_nothing`, `test_seed_brings_an_edited_tenant_back_to_the_file`.
  - `R-ING-03`: `test_seeded_documents_record_their_metadata`.
  - D-027 points 2 and 4: `test_a_wrong_hash_aborts_with_an_error_and_writes_nothing`, `test_a_cached_file_with_a_wrong_hash_is_downloaded_again`, `test_a_golden_quote_missing_from_the_pdfs_aborts_before_the_database`, `test_a_failed_seed_document_stops_a_rerun`.
  - D-027 point 4: `test_only_the_retry_flag_processes_a_stopped_document_again` (`failed` and `processing`).
  - D-027 point 6: `test_the_estimate_writes_nothing_and_calls_no_provider`.
  - D-027 point 8: `test_the_seed_reads_the_api_setting_definitions`.
- `apps/api/tests/test_isolation.py`: `seed.py` is allowed to read the maintenance credentials.

**Verification.** From `apps/api`, with `docker compose up -d db`:
- `uv run --env-file ../../.env pytest`: every test passes.
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- The implementer does not run the real seed or the real estimate: both download about 123 MB from faa.gov, and the full seed makes paid calls. The orchestrator runs `--estimate`, shows the result to the owner, and runs the paid seed only after the owner approves.

**Out of scope.**
- A compose service or production job for `seed` (M5).
- Starting the worker in the API (T-033).
- The `ready`/`failed` race between two workers (T-033).
- Any change to `Ingestor`, `golden_check`, the golden sets or the sources: they are frozen.
- The evaluation runner (T-028).

## Spec check (implementer, before any code)

1. **Reading `Settings` and `ProviderSettings` in `--estimate` (and full `seed`) conflicts with "`--estimate` needs no database URL and no provider key".** Spec item 2 states that `python -m app.seed` reads `DATABASE_URL`, `DATABASE_URL_MAINTENANCE`, `ProviderSettings`, and `Settings` (chunk sizes, plus default `DATA_DIR`), while also stating that `--estimate` needs no database URL and no provider key. However:
   - `Settings` (`apps/api/app/config.py:9-25`) requires `DATABASE_URL`, `SESSION_SECRET`, `TURNSTILE_SECRET`, and `VISITOR_TOKEN_TTL_HOURS` (none have defaults). Calling `Settings()` in `app.seed` therefore makes `--estimate` fail whenever `DATABASE_URL` or those three API-only keys are unset — and on a full run it would also require `SESSION_SECRET`, `TURNSTILE_SECRET`, and `VISITOR_TOKEN_TTL_HOURS`, which `seed` never uses (compare `apps/api/app/ingest.py:421-453`, which reads `DATABASE_URL` and `DATABASE_URL_MAINTENANCE` from `os.environ` without instantiating `Settings()`).
   - `ProviderSettings` (`apps/api/app/providers.py:72-88`) requires `LLM_SLOTS`, `LLM_SLOT_COOLDOWN_SECONDS`, `LLM_REQUEST_TIMEOUT_SECONDS`, `EMBED_BASE_URL`, and `EMBED_MODEL` in addition to `EMBED_PAID_PRICE_IN`, none of which `--estimate` uses (though it requires no API keys).
   Which resolution should `app.seed` use?
   - **(a)** Do not instantiate `Settings()` in `app.seed` (matching `ingest.main`): read `CHUNK_CHARS`, `CHUNK_OVERLAP`, and (when `--data-dir` is omitted) `DATA_DIR` from `os.environ`, taking their defaults from `Settings.model_fields[...].default` (no hard-coded limits; validating chunk parameters and rejecting blank `DATA_DIR` as `Settings` does). In `--estimate` mode, read only `CHUNK_CHARS`, `CHUNK_OVERLAP`, and `EMBED_PAID_PRICE_IN` (required, finite `>= 0`) — no `DATABASE_URL`, no API-only keys, no `LLM_SLOTS`, and no provider keys. On a full run, read `DATABASE_URL`, `DATABASE_URL_MAINTENANCE`, `ProviderSettings()`, `CHUNK_CHARS`, `CHUNK_OVERLAP`, and `DATA_DIR` (if `--data-dir` is omitted).
   - **(b)** Same as (a) for avoiding `Settings()`, except `--estimate` still instantiates `ProviderSettings()` (so `--estimate` requires `LLM_SLOTS`, `EMBED_BASE_URL`, `EMBED_MODEL`, `LLM_SLOT_COOLDOWN_SECONDS`, `LLM_REQUEST_TIMEOUT_SECONDS`, and `EMBED_PAID_PRICE_IN`, just no database URL and no provider API keys).
2. **Meaning of `SeedReport.ready` on a rerun.** Spec item 1 requires `SeedReport` to have at least `added`, `skipped`, and `ready`, and `apps/api/tests/test_seed.py:242,288` asserts only `added` and `skipped` (`7, 0` on the first run; `0, 7` on the second). On a second run where all 7 seed documents are already `ready`, should `report.ready` be:
   - **(a)** the total number of seed documents in `status = 'ready'` at the end of the run (`7` on run 1, `7` on run 2), or
   - **(b)** the number of documents transitioned to `ready` during this run (`7` on run 1, `0` on run 2)?

**Writer's answers (2026-12-09).** 1: (a), then changed by the owner to one shared definition (`IndexingSettings`, D-027 point 8). 2: (a). Spec items 1 and 2 updated. The owner also renamed the aviation tenant, set the public keys and notices (D-027 point 9) and asked for `--retry-failed` (D-027 point 4).

## Handoff (implementer)

**What changed.**
- `apps/api/pyproject.toml`, `apps/api/uv.lock` — declares `pyyaml>=6.0.4` (MIT, already present transitively via `uvicorn[standard]`) as a direct dependency of `api`, verified clean with `uv lock --check` and `uv sync --locked`.
- `apps/api/app/config.py` — extracts `IndexingSettings(BaseSettings)` holding `chunk_chars`, `chunk_overlap`, and `data_dir` with their validators (`data_dir_not_blank`, `positive_chunk_chars`, `valid_chunk_overlap`); `Settings` now subclasses `IndexingSettings`, keeping all API fields and defaults identical.
- `apps/api/app/seed.py` — implements `SeedError`, `DocumentEstimate`, `Estimate`, `SeedReport`, deterministic clinic PDF builder `build_clinic_pdfs` (D-027 point 3 layout constants at module top, Helvetica WinAnsi widths from `pypdf._codecs.core_font_metrics`, word-boundary wrapping without hyphenation, `#` stripped, `- ` converted to `• `, page-count and single-page line-limit checks, atomic writes), `fetch_file` (`urllib` with `app.providers.USER_AGENT`, HTTP/HTTPS scheme check, atomic `.part` rename), pre-DB verification (`_prepare_seed`: YAML validation, cache-preserving download + SHA-256/byte-count/page-count checks, clinic PDF build, `check_golden_file` on every tenant before any DB write), `estimate_seed` (totals and per-document costs summing to `cost_usd`, no DB/provider calls), `run_seed` (inspects existing seed documents before writing; refuses `failed`/`processing` seed documents unless `retry_failed=True`; upserts tenants and resets only stopped seed documents via maintenance role; registers missing documents via `add_document`; drives `Ingestor.run_once`; raises `SeedError` if any seed document fails), and `main` CLI (`python -m app.seed [--estimate | --retry-failed] [--data-dir PATH] [--cache-dir PATH]`, using `IndexingSettings()` only in `--estimate` with `EMBED_PAID_PRICE_IN`, and redacting DB URLs, passwords, and provider API keys from any error output).
- `AGENTS.md` — adds the `--estimate` and paid `--data-dir ../../data` rows for `python -m app.seed` to section 8.
- `apps/api/tests/test_seed_unit.py` — 30 unit tests covering clinic PDF line-limit boundary (52 vs 53), page-count mismatch atomicity, Markdown/WinAnsi handling, YAML validation, manifest byte/page/hash/no-text checks, `fetch_file` `User-Agent`/atomic write/cleanup/redirect checks, `IndexingSettings`, `estimate_seed` rounding/zero-price/cache reuse, and `--estimate`/secret-redaction CLI paths.
- `apps/api/tests/test_seed_db.py` — 4 Postgres tests using the real `db` fixture (no fake database) covering `SeedReport.ready == 7` on both runs and pre-existing `pending` handling, ingestion failure raising `SeedError` + `--retry-failed` recovery, isolation of unrelated sandbox `failed`/`processing` documents under `--retry-failed`, and full `main()` execution against Postgres without leaking credentials.

**Verification output.**
- `Set-Location apps/api; uv lock --check; uv sync --locked; uv run ruff check .; uv run ruff format --check .` (exit 0):
  ```
  Resolved 37 packages in 0.65ms
  Resolved 37 packages in 0.83ms
  Checked 34 packages in 4ms
  All checks passed!
  57 files already formatted
  ```
- `Set-Location apps/api; uv run pytest tests/test_seed.py tests/test_seed_db.py --collect-only` (exit 0):
  ```
  ========================= 20 tests collected in 0.55s =========================
  ```
- `Set-Location apps/api; uv run pytest tests/test_seed_unit.py tests/test_seed.py::<5 non-DB acceptance tests> <all other non-DB test modules>` (exit 0):
  ```
  tests\test_seed_unit.py ..............................                   [  5%]
  tests\test_seed.py .....                                                 [  6%]
  ...
  tests\test_isolation.py .....                                            [ 94%]
  tests\test_ingest_unit.py .................................              [100%]
  ======================= 579 passed, 1 warning in 6.03s ========================
  ```
  Includes all 5 non-DB acceptance tests in `tests/test_seed.py` (clinic PDF page counts + 50/50 `clinic.jsonl` `golden_check`, no Markdown marks, byte determinism, source-page overflow error, `IndexingSettings` hierarchy/validation) and `tests/test_isolation.py::test_only_the_migration_command_reads_admin_or_maintenance_credentials` and `tests/test_env_example.py`.
- `Set-Location apps/api; uv run --env-file ../../.env pytest tests/test_seed.py -v` (exit 1 in headless sandbox):
  ```
  error: Failed to read environment file `../../.env`: Acesso negado. (os error 5)
  ```
  Database-backed tests (`tests/test_seed.py` DB tests and `tests/test_seed_db.py`) cannot run inside the headless sandbox because `.env` is denied; left for the reviewer to run with Postgres up (`docker compose up -d db`).

**Deviations from the spec.**
None.

**Notes.**
- **Bug in committed acceptance test fixture (`apps/api/tests/test_seed.py:48`):** `tree(tmp_path)` calls `write_pdf(tmp_path / "src" / f"{slug}.pdf", pages)` without creating `tmp_path / "src"`, and `apps/api/tests/pdf_fixtures.py:50` calls `path.write_bytes(...)` without creating parent directories. Every test in `tests/test_seed.py` that uses `tree` will fail with `FileNotFoundError` until `(tmp_path / "src").mkdir()` is added in `tests/test_seed.py` (or `path.parent.mkdir(parents=True, exist_ok=True)` in `tests/pdf_fixtures.py`). Per `AGENTS.md` section 4, neither `tests/test_seed.py` nor `tests/pdf_fixtures.py` was modified.
- `uv add pyyaml` failed in the headless sandbox with `os error 5` when creating a random temp file directly inside `apps/api/`, so `pyyaml>=6.0.4` was added directly to `apps/api/pyproject.toml` and `apps/api/uv.lock` (where `pyyaml==6.0.4` was already locked transitively under `uvicorn[standard]`) and verified with `uv lock --check` and `uv sync --locked` (both exit 0).
- `estimate_seed` computes `cost_usd = (characters // 4) * price_in / 1_000_000` and allocates `by_document[slug]` proportionally by chunk character count (`cost_usd * doc_chars / total_chars`) so `sum(by_document.values())` matches `cost_usd` within float precision rather than drifting by up to `N - 1` tokens of integer floor truncation across documents.
- `app/seed.py` reads the standard Adobe Type 1 Helvetica metrics from `pypdf._codecs.core_font_metrics.CORE_FONT_METRICS["Helvetica"]` (shipped with `pypdf`, locked in `uv.lock`) to avoid hard-coding 200+ glyph widths.
- Real `--estimate` and paid `seed` were not run, per Verification instructions. No acceptance tests, `Ingestor`, `golden_check`, golden sets, sources, `docs/spec/*`, or `docs/decisions.md` were modified; changes are unstaged on `feat/T-027-seed` for the orchestrator to commit.

## Review (reviewer)

**Verdict: approved.** Reviewed from `git diff main...HEAD` (commits `968883f`..`1529eab`) and the checks below, run by the reviewer. No blocker, no major; four minors, none sends the task back.

**Requirements and decision points.**

| Item | Result | Evidence |
|---|---|---|
| `R-ING-06` builds both showcases from scratch | pass | `app/seed.py:825-1003`; `test_seed_builds_both_showcase_tenants` (2 aviation + 5 clinic, all `ready`, chunks > 0) |
| `R-ING-06` twice changes nothing | pass | skip by SHA-256 per tenant `seed.py:884-889, 959-969`; `test_running_seed_twice_changes_nothing` (counts and document rows equal, no download); `test_seed_db.py:120` (`ready == 7` on both runs, a `pending` seed document is not duplicated) |
| `R-ING-06` wrong hash aborts | pass | `seed.py:691-698` (file removed, `SeedError` names the slug); `test_a_wrong_hash_aborts_with_an_error_and_writes_nothing`, `test_a_cached_file_with_a_wrong_hash_is_downloaded_again` |
| `R-ING-03` metadata on seeded documents | pass | `DocumentMeta` from YAML `seed.py:310-316, 359-367`; `page_count` set by `Ingestor`; `test_seeded_documents_record_their_metadata` |
| `R-TEN-05` seed is a maintenance-role user | pass | tenant upsert and reset on `maintenance_url` `seed.py:902-948`; documents via `add_document` (app role) and `Ingestor`; `seed.py` added to `CREDENTIAL_READERS` (`tests/test_isolation.py:23`), isolation tests pass |
| D-027 (1) inputs | pass | `_load_tenants`, `_load_manifest_documents`, `_load_clinic_documents` `seed.py:219-374`; `documents: clinic|manifest` `seed.py:259-261` |
| D-027 (2) order, no DB write before every check | pass | `_prepare_seed` (`seed.py:629-745`): download + SHA-256 + bytes + page count, then clinic build, then `check_golden_file` for every tenant; `run_seed` calls it at `seed.py:850` before any connection. The `Ingestor` constructor (`seed.py:841`) opens no connection (`ingest.py:123-142`). After the checks only reads happen (`seed.py:854-889`), the stopped-document refusal (`seed.py:891-898`) comes before the tenant upsert (`seed.py:902`), the reset (`seed.py:937`) and `add_document` (`seed.py:962`). Tests: wrong hash and missing golden quote leave counts unchanged |
| D-027 (3) clinic PDFs | pass | constants `seed.py:44-54` (52 lines per page), word wrap by Helvetica widths `seed.py:380-398`, `#` dropped and `- ` to `• ` `seed.py:401-418`, WinAnsi with escaping `seed.py:421-435`, no date or id in `_render_pdf` `seed.py:438-478`, overflow error names file and page `seed.py:528-534`; the four D-020/D-027 acceptance tests pass (50/50 clinic golden items, identical bytes) |
| D-027 (4) rerun, `--retry-failed` | pass | without the flag: `SeedError` naming title, slug and status and saying `--retry-failed` (`seed.py:891-898`). With it: only rows whose SHA-256 matches a seed document of a showcase tenant, read under that tenant's RLS (`seed.py:870-889`), are reset by id with the maintenance role (`seed.py:937-948`). `test_only_the_retry_flag_processes_a_stopped_document_again[failed|processing]`, `test_ingestion_failure_raises_seed_error_and_retry_recovers_only_failed_document` (one text re-embedded), `test_retry_failed_leaves_unrelated_sandbox_documents_untouched` |
| D-027 (5) roles, paid key | pass | `embed=providers.embed_documents` (`seed.py:1174`), which uses `EMBED_PAID_API_KEY` only and reserves against the paid cap (`providers.py:522-537`); `PgUsageStore` as in `ingest.main` |
| D-027 (6) estimate | pass | `seed.py:751-819`: `characters` = sum of chunk text lengths, the same texts `Ingestor` embeds (`ingest.py:244`); `tokens = characters // CHARS_PER_TOKEN` (4); `cost = tokens * price / MICRO_USD` (1,000,000); `by_document` split by characters so it sums to `cost_usd`; table per document and total `seed.py:1048-1062`; `test_the_estimate_writes_nothing_and_calls_no_provider` |
| D-027 (7) PyYAML | pass | `yaml.safe_load` `seed.py:211`; `pyyaml>=6.0.4` (MIT) is the only new dependency (`pyproject.toml`, `uv.lock`: two lines; it was already locked through `uvicorn[standard]`) |
| D-027 (8) `IndexingSettings` | pass | `config.py:9-35` holds the three fields, defaults and validators unchanged; `Settings(IndexingSettings)` `config.py:38` keeps the same fields and validation (full suite green). `seed.py` never builds `Settings()` (only `IndexingSettings()` `seed.py:1101-1103` and `ProviderSettings()` on a full run `seed.py:1155`); `--estimate` returns at `seed.py:1131` before any `DATABASE_URL*` or provider read; `test_cli_estimate_needs_no_db_or_provider_keys_and_prints_table` |
| D-027 (9) names, keys, notices | pass | `seed/tenants.yaml` matches `ui-brief.md:11-12, 277-278` and `pk_clinic_demo` in `architecture.md:141` |
| Spec item 1 `fetch_file` | pass | `urllib` with `USER_AGENT`, http(s) only before and after redirects, temp `.part` then `os.replace`, cleanup on error, credentials stripped from the message (`seed.py:551-606`); unit tests `test_seed_unit.py:365-444` |
| Spec item 4 `AGENTS.md` | pass | two rows in section 8, the second marked paid, Windows `--data-dir` note |
| Security | pass | no secret printed: `Seed failed` and `Invalid provider configuration` pass through `_redact_text` (URL and libpq passwords, paid/free embed keys, slot keys) `seed.py:1147-1188`; tests `test_cli_full_run_requires_database_urls_and_redacts_secrets_on_error`, `test_cli_full_run_seeds_postgres_and_prints_no_credentials`. Slugs reject `/`, `\`, `:`, NUL, `.` and `..` (`seed.py:153-163`), so cache paths stay under `<cache_dir>/<tenant>/`; stored files go through `add_document` (`<data_dir>/<tenant id>/<uuid>.pdf`). No secret, no model output, no unrelated change in the diff |
| Hard-coded limits | pass | only the D-027 layout constants; chunk sizes from `IndexingSettings`, price from `EMBED_PAID_PRICE_IN` |

**Findings.**

1. **minor**: `seed.py:26, 57` import `pypdf._codecs.core_font_metrics`, a private pypdf module. The data is safe: these are the standard Adobe Helvetica AFM widths, which do not change. `uv.lock` pins pypdf 7.3.1. The risk is an upgrade allowed by `pypdf>=7.3.1` that moves or renames the module. That would fail loudly: `ImportError` on `import app.seed`, and every seed test fails. It would not silently change the PDF bytes. The silent case would matter, because a changed clinic SHA-256 makes the next seed add the clinic documents a second time. When the file is next touched, either vendor the 316 widths or add a test that pins the SHA-256 of one built clinic PDF.
2. **minor**: `fetch_file` calls `urlopen(request)` with no timeout (`seed.py:574`). A stalled 92 MB download blocks the run forever. No data is at risk: the cache write is atomic and nothing reaches the database. A fix needs a configuration key, so leave it until the seed runs unattended (M5).
3. **minor**: `_wrap_line` (`seed.py:384-398`) puts a single word wider than the text width (about 90 characters with no space, for example a long URL) on a line of its own past the right margin, without an error. The current sources have no such word, since the clinic golden check passes 50/50.
4. **minor**, from the writer's commit `968883f` and not the implementer's: the `.gitignore` entry `data/` has no anchor, so it ignores every `data/` folder in the repository. Example: `git check-ignore -v apps/web/src/data/x.ts` matches `.gitignore:50`. Use `/data/`.

**Notes for the orchestrator (no finding).**
- `run_seed` runs `Ingestor.run_once` until nothing is `pending`, as the spec asks. If any other tenant has `pending` documents at that moment, the seed embeds them on the paid key. Nothing uploads in M2; T-033 should keep this in mind.
- Edit a clinic source or change a manifest file, and the next seed adds a document with the new SHA-256 and keeps the old one: D-027 point 4 matches only by hash. If sources are ever edited after the paid seed, remove the old document by hand. That deletion needs the owner gate.
- The estimate rounds tokens down over the total, as D-027 says. The provider reserves by rounding up per batch (`providers.py:279-280`). The difference is under one token per batch.
- The handoff's fixture bug in `tests/test_seed.py` was fixed by the writer in `1529eab` (one `mkdir`). No acceptance test was weakened.

**Checks run by the reviewer** (from `apps/api`, Postgres up through `docker compose`, 2026-12-09):

```
> uv lock --check
Resolved 37 packages in 0.73ms
> uv run ruff check .
All checks passed!
> uv run ruff format --check .
57 files already formatted
> uv run --env-file ../../.env pytest -q -p no:cacheprovider
...............................................                          [100%]
-- Docs: https://docs.pytest.org/en/stable/how-to/capture-warnings.html
837 passed, 2 skipped, 1 warning in 79.90s (0:01:19)
> uv run --env-file ../../.env pytest -q -p no:cacheprovider -rs tests/test_seed.py tests/test_seed_db.py tests/test_seed_unit.py tests/test_isolation.py
100 passed in 24.48s
```

The 2 skips are in `tests/test_answer_live.py` (live tests, off without `CROSSCHECK_LIVE_TESTS`). None of the seed tests was skipped. The reviewer did not run the real `--estimate` or the paid seed.
