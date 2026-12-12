# T-035a — `GET /v1/quality`: latest complete evaluation per showcase

- **Status:** done
- **Milestone:** M3
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-035a-quality-route`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The API has the route `GET /v1/quality` of architecture section 6. It returns, for each showcase tenant, the summary of its latest complete `eval run` result, with only the fields the `/quality` page of ui-brief section 5 needs. T-035 builds the page on it.

**Requirements covered.**
- `R-UI-05` (the data behind the page: date, models, sample sizes)
- `R-EVL-05` (judge disagreements in their own field), `R-EVL-06` (each rate with its count and Wilson interval; cross-language as counts only), `R-EVL-07` (date, models, golden-set version, and the statement that AI agents produced the golden set and the judging)

**Read first.**
- `docs/decisions.md`: **D-040** (every rule of this task), D-028.
- `docs/spec/architecture.md`: section 6 (route table), section 9 (`EVAL_RESULTS_DIR`, `DATA_DIR`), section 10 (result file names).
- `docs/spec/ui-brief.md`: section 5 and the `quality.*` strings of section 7.
- `apps/api/app/eval.py`: `run_eval` (`_base_meta`, the `-partial` stem), `summarize` (shape of `summary`), `METRIC_NAMES`.
- `apps/api/app/accent_check.py`: writes `<date>-<tenant>-accents.json` into the same folder.
- `eval/results/2026-12-10-aviation.json` and `eval/results/2026-12-12-clinic.json`: the two baseline results; read `meta` and `summary` only.
- `apps/api/app/config.py` (`IndexingSettings.data_dir` and its blank check), `apps/api/app/main.py` (`assistant_allowed_origins`: a route with no visitor token).

**What to build.**
1. **Configuration.** `Settings.eval_results_dir: Path`, default `/eval-results`. A blank or `.` value is refused, as `data_dir` is. Add `EVAL_RESULTS_DIR=/eval-results` with a one-line comment to `.env.example` (`tests/test_env_example.py` requires every setting there).
2. **Compose (development).** In `docker-compose.yml`, service `api`: environment `EVAL_RESULTS_DIR: /eval-results`, and the volume `./eval/results:/eval-results:ro`, with a one-line comment that production is decided in M5 (T-050). `docker-compose.prod.yml`, if it exists, does not change.
3. **Reading the results** (a new module, for example `app/quality.py`; D-040 points 2 and 4):
   - List the files directly inside `EVAL_RESULTS_DIR` (no subfolders). A candidate is a regular file whose name is `<YYYY-MM-DD>-<rest>.json` and does not end in `-partial.json` or `-accents.json`. Other names are ignored without a log line.
   - Read each candidate as UTF-8 JSON and validate the parts the response uses:
     - `meta.tenant`: a valid tenant slug (`app.text.is_valid_slug`); `meta.date`: a real ISO date (`YYYY-MM-DD`); `meta.answer_models`: list of strings; `meta.embedding_model`, `meta.golden_version`: strings; `meta.items`: integer ≥ 0; `meta.complete`: boolean, or absent (results written before T-028b, such as the two `2026-12-09-*.json` files); `meta.limit`: `null` or integer. Absent `complete` means not complete (answer to spec check point 2).
     - `summary.metrics`: exactly the five names of `METRIC_NAMES`, each with integers `count` and `n`, 0 ≤ `count` ≤ `n`; when `n` is 0, `rate`, `low` and `high` are `null`; otherwise each is a number in [0, 1].
     - `summary.cross_language`: the five names, each with integers `count` and `n`, 0 ≤ `count` ≤ `n`.
     - `summary.disagreements`: integer ≥ 0.
     - A boolean is never accepted where an integer or a number is required. Other keys (`items`, `summary.errors`, and so on) are not read and not validated.
   - The name must match the content: `<YYYY-MM-DD>` equals `meta.date` and `<rest>` equals `meta.tenant`.
   - A candidate that cannot be read, is not valid UTF-8 JSON, fails validation or does not match its name is skipped, with one `WARNING` log line that names the file and the exception type only, never the file's content.
   - A valid candidate qualifies only when `meta.complete` is `true` and `meta.limit` is `null`. A valid file that does not qualify (including one with no `complete` key) is skipped without a log line.
   - For each tenant, the qualifying file with the latest `meta.date` wins. A tenant with no qualifying file is left out.
   - A missing or unreadable folder gives no results, with one `WARNING` log line.
4. **Route** `GET /v1/quality` in `app/main.py`. No visitor token. It reads no path, query parameter, header or body: the folder comes only from `Settings.eval_results_dir`, the file names only from listing it (D-040 point 5). It answers `200` with:

```json
{
  "statement": "The golden sets and the judging were produced by AI agents. No person reviewed them.",
  "results": [
    {
      "tenant": "aviation",
      "date": "2026-12-10",
      "answer_models": ["free-gemini (gemini-3.5-flash-lite)", "free-groq (openai/gpt-oss-120b)"],
      "embedding_model": "gemini-embedding-001",
      "golden_version": "f45a818ed304",
      "items": 50,
      "metrics": {
        "correct_refusal": { "count": 15, "n": 15, "rate": 1.0, "low": 0.796, "high": 1.0 },
        "undue_refusal": { "…": "…" },
        "citation_correct": { "…": "…" },
        "language_correct": { "…": "…" },
        "answer_correct": { "…": "…" }
      },
      "disagreements": 1,
      "cross_language": {
        "correct_refusal": { "count": 0, "n": 0 },
        "undue_refusal": { "count": 0, "n": 5 },
        "citation_correct": { "count": 5, "n": 5 },
        "language_correct": { "count": 5, "n": 5 },
        "answer_correct": { "count": 5, "n": 5 }
      }
    }
  ]
}
```

   - `statement` is exactly the English `quality.statement` string of ui-brief section 7 (`R-EVL-07`), one constant in code.
   - `results` is sorted by `tenant` (ascending) and is `[]` when nothing qualifies.
   - Every number and string is copied from the file as stored; nothing is recomputed or rounded.
   - Each result has exactly the keys above, each metric exactly `count`, `n`, `rate`, `low`, `high`, and each cross-language entry exactly `count` and `n`. No golden item, question, answer, quote or judge reason is in the response.
   - The route reads the folder on each request; no cache.

**Acceptance tests.** Committed on the branch by the writer before implementation. All in `apps/api/tests/test_quality_unit.py` (new; no database):
- `test_latest_complete_result_per_showcase_tenant` — among complete, older, `-partial`, `-accents`, `complete: false`, no `complete` key, `--limit` and Markdown files, each tenant gets its latest complete full run, sorted by tenant, with no warning.
- Changed by the writer (answer to spec check point 1): `tests/test_worker_config.py::test_api_mounts_the_repository_data_folder_with_write_access` now checks only that the `./data:/data` mount has no mode suffix, so the read-only results mount is allowed.
- `test_response_holds_only_the_page_fields` — exact keys at every level, the statement string, and no golden-item text in the body.
- `test_baseline_results_are_served_as_stored` — the two committed baseline files (copied to a temporary folder) come back with `meta` and `summary` values unchanged.
- `test_bad_newest_file_is_skipped_with_a_warning` (parametrized, 12 cases) — a newest file that is not JSON, not UTF-8, the wrong shape, missing a metric, with `count` > `n`, a boolean count, an impossible date, a name that does not match `meta.date` or `meta.tenant`, an interval without `n`, or a rate above 1 is skipped; the older complete file is served and a warning names the bad file without its content.
- `test_no_qualifying_result_gives_an_empty_list` — empty folder and missing folder both give `200` with the statement and `[]`.
- `test_the_request_cannot_choose_the_folder` — query parameters naming another folder change nothing.
- `test_eval_results_dir_defaults_and_refuses_blank` — default `/eval-results`; blank and `.` refused.
- `test_compose_mounts_the_results_read_only` — `EVAL_RESULTS_DIR` and the `:ro` mount in the `api` service.

Also `tests/test_env_example.py::test_every_setting_is_listed` (existing) must pass once the key is in `.env.example`.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`: clean.
- `uv run --env-file ../../.env.test pytest tests/test_quality_unit.py tests/test_env_example.py`: all pass.
- `uv run --env-file ../../.env.test pytest`: the full suite passes.
- Do not start the `api` service of the compose file and do not run `docker compose config`.

**Out of scope.**
- The `/quality` and `/install` pages and their strings (T-035).
- Production: `docker-compose.prod.yml`, where the results live on the VPS (M5, T-050).
- A per-IP limit for this route (M4, as for `allowed-origins`).
- `app/eval.py`, `app/accent_check.py`, the files in `eval/results/`, `docs/spec/*`, `docs/decisions.md`.
- Any provider call, evaluation, seed or database access.

## Spec check (implementer, before any code)

Checked against `docs/spec/requirements.md` (`R-UI-05`, `R-EVL-05..07`, `R-OPS-04`), `docs/spec/architecture.md` (sections 6, 9, 10), `docs/decisions.md` (D-028, D-040), `docs/spec/ui-brief.md` (sections 5 and 7), `apps/api/app/eval.py`, `apps/api/app/accent_check.py`, `apps/api/app/config.py`, `apps/api/app/main.py`, `apps/api/app/text.py`, `eval/results/`, `.env.example`, `docker-compose.yml`, and `apps/api/tests/` (`test_quality_unit.py`, `test_env_example.py`, and existing compose/config tests). `test_quality_unit.py` itself matches the spec and `ui-brief.md` section 7 (`quality.statement`).

One contradiction with an existing acceptance test and one confirmation before coding:

1. **Contradiction with `apps/api/tests/test_worker_config.py:95-100` (Spec point 2, `test_quality_unit.py:287`).** The existing T-033a acceptance test `test_api_mounts_the_repository_data_folder_with_write_access` asserts `assert not any(str(volume).endswith(":ro") for volume in volumes)` across all volumes of `services.api` in `docker-compose.yml`. Adding `./eval/results:/eval-results:ro` (required by Spec point 2 and `test_quality_unit.py:287`) will make that test fail in the full `pytest` run. Because `AGENTS.md` section 4 forbids the implementer from editing acceptance tests, please narrow `test_worker_config.py:100` on the branch (for example, checking only volumes targeting `/data`) before implementation starts.
2. **Pre-T-028b files in `eval/results/` (`2026-12-09-aviation.json` and `2026-12-09-clinic.json`) lack `meta.complete` (Spec point 3, D-040 point 2).** Both files are committed in `eval/results/` (which `docker-compose.yml` mounts at `/eval-results:ro`), match `<YYYY-MM-DD>-<rest>.json` without `-partial.json` or `-accents.json`, and have no `complete` key in `meta`. Because Spec point 3 requires `meta.complete` to be a boolean, reads the folder on every request with no cache, and validates every candidate file (confirmed by `test_bad_newest_file_is_skipped_with_a_warning[impossible_date]` at `test_quality_unit.py:227-230`, where an older-dated bad file `2026-02-30-clinic.json` must still emit a `WARNING` even though `2026-12-12-clinic.json` is valid), every `GET /v1/quality` request against `./eval/results` will emit two `WARNING` lines for the two `2026-12-09-*.json` files while serving the `2026-12-10-aviation.json` and `2026-12-12-clinic.json` baselines. Confirm that `meta.complete` stays strictly required and those two warnings on pre-T-028b files in development are expected/accepted.

**Answers (writer, 2026-12-12).** (1) Done: the T-033a test now checks only the `./data:/data` mount (see Acceptance tests). (2) A missing `meta.complete` is valid and means not complete: the file is skipped without a log line (see What to build, point 3, and the new case in `test_latest_complete_result_per_showcase_tenant`). Spec check closed.

## Handoff (implementer)

**What changed.**
- `apps/api/app/config.py`:
  - Added `Settings.eval_results_dir: Path = Path("/eval-results")` with `eval_results_dir_not_blank` refusing blank values and current-directory forms (`""`, whitespace, `"."`, `"./"`, `Path("")`, `Path(".")`), matching `data_dir` (D-040 point 1).
- `.env.example`:
  - Added `EVAL_RESULTS_DIR=/eval-results` with a one-line comment under the Evaluation section.
- `docker-compose.yml`:
  - Added `EVAL_RESULTS_DIR: /eval-results` to `services.api.environment` and `./eval/results:/eval-results:ro` to `services.api.volumes` with a one-line comment noting that production is decided in M5 (T-050).
- `apps/api/app/quality.py` (new):
  - Added `QUALITY_STATEMENT` (exact English `quality.statement` string from `docs/spec/ui-brief.md` section 7, `R-EVL-07`) and `load_latest_results(results_dir: Path)`.
  - Lists direct children of `results_dir` (missing or unreadable directory logs one `WARNING` and returns `[]`), ignores non-regular files, `-partial.json`, `-accents.json`, and names not matching `<YYYY-MM-DD>-<rest>.json` (ASCII digits) without a log line.
  - Parses each candidate as strict UTF-8 JSON (rejecting `NaN`/`Infinity`/`-Infinity`), validates `meta` (`tenant` via `is_valid_slug`, real ISO `YYYY-MM-DD` `date` matching filename, `answer_models`, `embedding_model`, `golden_version`, non-negative int `items`, optional bool `complete` defaulting to `False` when absent, `limit` as `None` or int) and `summary` (exact `METRIC_NAMES` in `metrics` and `cross_language`, `0 <= count <= n` ints, `null` rate/low/high when `n == 0` and finite numbers in `[0, 1]` otherwise, non-negative int `disagreements`; rejecting booleans everywhere an int or number is required).
  - Skips unreadable or invalid candidates with one `WARNING` naming only the file name and exception type (never file content), skips valid non-qualifying runs (`not complete` or `limit is not None`) without a log line, picks the latest `meta.date` per tenant, copies stored values unchanged with only the response fields, and returns results sorted ascending by `tenant`.
- `apps/api/app/main.py`:
  - Added Pydantic response models (`QualityMetricResponse`, `QualityCrossLanguageMetricResponse`, `QualityResultResponse`, `QualityResponse`) and `GET /v1/quality` depending only on `SettingsDep` (no visitor token, no path/query/header/body input, no cache, no database or provider access).
- `apps/api/tests/test_quality_extra_unit.py` (new; 53 unit tests, no database):
  - Covers `eval_results_dir` validation and env override, `.env.example` and compose comment, reading the real committed `eval/results/` directory with zero warnings, missing/non-directory/empty folders, silent ignoring of corrupt `-partial.json`/`-accents.json`/non-matching names/matching subdirectories, unreadable candidate warning hygiene (`PermissionError` without leaking error text), uncached per-request reads, valid edge cases (`n=0`, `items=0`, empty `answer_models`, leap day, hyphenated slug, integer rates, extra keys stripped, multi-tenant sorting, omitting tenants with only non-qualifying runs), and 37 additional validation failure branches (`NaN`/`Infinity`, missing/extra metrics, negative/float/bool values, invalid slug, incomplete-yet-invalid files).

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  100 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_quality_unit.py tests/test_env_example.py` (exit 0):
  ```
  tests\test_quality_unit.py ...................                           [ 95%]
  tests\test_env_example.py .                                              [100%]
  ======================== 20 passed, 1 warning in 1.69s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_quality_unit.py tests/test_quality_extra_unit.py tests/test_env_example.py` (exit 0):
  ```
  tests\test_quality_unit.py ...................                           [ 26%]
  tests\test_quality_extra_unit.py ....................................... [ 79%]
  ..............                                                           [ 98%]
  tests\test_env_example.py .                                              [100%]
  ======================== 73 passed, 1 warning in 2.80s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_quality_extra_unit.py ....................................... [ 61%]
  ..............                                                           [ 62%]
  tests\test_quality_unit.py ...................                           [ 63%]
  ...
  tests\test_worker_config.py ..............                               [ 99%]
  tests\test_worker_config_extra_unit.py ...........                       [100%]
  =========== 1409 passed, 3 skipped, 1 warning in 143.01s (0:02:23) ============
  ```

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`tests/test_quality_unit.py`, `tests/test_worker_config.py`, `tests/test_env_example.py`), `app/eval.py`, `app/accent_check.py`, `eval/results/`, `docker-compose.prod.yml`, `docs/spec/*`, `docs/decisions.md`, and `docs/PLAN.md` are untouched.
- Neither the `api` compose service nor `docker compose config` was run; no provider call, evaluation, seed, or new database test was added (the 3 skipped tests in the full run are the opt-in live tests in `tests/test_answer_live.py`, US$ 0 spend).
- Changes remain unstaged on `feat/T-035a-quality-route` for the orchestrator.

## Review (reviewer)

Reviewed on 2026-12-12 from `git diff main...HEAD` (commits `e3d0d8b`..`c256fb3`), not from the Handoff text. **Verdict: approved.** No blocker, no major.

**Requirements.**
- `R-UI-05` — pass. Each result carries `date`, `answer_models`, `embedding_model`, `items` and each metric's `n` (`app/quality.py:150-160`, `app/main.py:145-155`).
- `R-EVL-05` — pass. `summary.disagreements` is validated as an integer ≥ 0 and served in its own field (`app/quality.py:143-145`).
- `R-EVL-06` — pass. Each of the five metrics has `count`, `n`, `rate`, `low`, `high`; cross-language has `count` and `n` only (`app/quality.py:46-76`, `app/main.py:132-142`).
- `R-EVL-07` — pass. `date`, answer models, embedding model, `golden_version` and `QUALITY_STATEMENT`, which equals the English `quality.statement` of ui-brief section 7 word for word (`app/quality.py:19-21`).

**D-040.**
- (1) pass. `Settings.eval_results_dir` defaults to `/eval-results` and refuses blank and `.` (`app/config.py:67-77`); `.env.example`, architecture section 9 and the compose `api` service (`EVAL_RESULTS_DIR`, `./eval/results:/eval-results:ro`) are updated; `docker-compose.prod.yml` is untouched.
- (2) pass. `-partial.json` and `-accents.json` are skipped before any read; the name must match `meta.date` and `meta.tenant`; only `complete: true` and `limit: null` qualify; the latest `meta.date` wins (`app/quality.py:163-199`).
- (3) pass. The response is copied from the file as stored, only the page fields; no item, question, answer, quote or judge reason (`test_response_holds_only_the_page_fields`).
- (4) pass. No visitor token; missing folder or no qualifying file gives `200` with `[]`; a bad file is skipped with one warning naming the file and the exception type only, and the older file is used.
- (5) pass. The route takes only `SettingsDep` (`app/main.py:768-774`); query parameters change nothing (`test_the_request_cannot_choose_the_folder`).

**Commands run by the reviewer** (from `apps/api`):
```
uv run --env-file ../../.env.test pytest tests/test_quality_unit.py tests/test_quality_extra_unit.py tests/test_worker_config.py tests/test_env_example.py -q
87 passed, 1 warning in 4.37s
uv run ruff check .            -> All checks passed!
uv run ruff format --check .   -> 100 files already formatted
```
Full suite not rerun; the Handoff shows `1409 passed, 3 skipped` (the 3 skipped are the opt-in live tests). CI is the independent check.

**Real results folder.** `load_latest_results(Path("../../eval/results"))` returns `aviation` 2026-12-10 and `clinic` 2026-12-12 with no warning (the two `2026-12-09-*.json` files have no `complete` key and are skipped silently). Every count, `n`, rate, Wilson bound, cross-language count, disagreement count, model, golden-set version and item count equals the tables of `2026-12-10-aviation.md` and `2026-12-12-clinic.md` (aviation: 15/15, 1/30, 28/29, 29/29, 28/30, 1 disagreement; clinic: 15/15, 2/30, 28/28, 28/28, 25/30, 2 disagreements). No provider call.

**T-033a test change** (`tests/test_worker_config.py:100-101`). Still guards the write access to `./data`: the exact entry `./data:/data` must be present, and any `./data:/data:<mode>` form (`:ro` included) fails. A second, read-only mount on `/data` would be a duplicate mount point, which Docker refuses. The read-only results mount is now allowed, as the spec check answer intended.

**What the diff must not contain.** No reading of environment files and no network connection in code or tests: the tests use `TestClient` without lifespan, temporary folders, and a dummy `database_url` that is never opened; `monkeypatch.setenv` only sets `EVAL_RESULTS_DIR`. No secret, no new dependency (no lock or manifest change), no change outside the task. No hard-coded limit added.

**Findings.**
- `minor` — The route lists and parses every candidate file on each request, with no size cap per file, on a public route with no per-IP limit. Today that is about 900 KB of JSON (the two baselines plus the two `2026-12-09` files, which are parsed in full before being skipped) and about 23 ms per request in a worker thread, growing with every new `eval run`. Not a blocker: the folder is filled only by the operator and mounted read-only, so a visitor cannot choose a file or its size, and the spec asks for no cache and puts the per-IP limit in M4 (D-040). Recorded as a note under M4 in `docs/PLAN.md`.
- `minor` — The Handoff says the changes were left unstaged; the orchestrator committed them in `c256fb3`. No action.
