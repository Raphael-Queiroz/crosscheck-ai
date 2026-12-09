# T-027 — Seed command

- **Status:** ready-for-review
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
