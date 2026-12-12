# T-035a — `GET /v1/quality`: latest complete evaluation per showcase

- **Status:** in-progress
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
     - `meta.tenant`: a valid tenant slug (`app.text.is_valid_slug`); `meta.date`: a real ISO date (`YYYY-MM-DD`); `meta.answer_models`: list of strings; `meta.embedding_model`, `meta.golden_version`: strings; `meta.items`: integer ≥ 0; `meta.complete`: boolean; `meta.limit`: `null` or integer.
     - `summary.metrics`: exactly the five names of `METRIC_NAMES`, each with integers `count` and `n`, 0 ≤ `count` ≤ `n`; when `n` is 0, `rate`, `low` and `high` are `null`; otherwise each is a number in [0, 1].
     - `summary.cross_language`: the five names, each with integers `count` and `n`, 0 ≤ `count` ≤ `n`.
     - `summary.disagreements`: integer ≥ 0.
     - A boolean is never accepted where an integer or a number is required. Other keys (`items`, `summary.errors`, and so on) are not read and not validated.
   - The name must match the content: `<YYYY-MM-DD>` equals `meta.date` and `<rest>` equals `meta.tenant`.
   - A candidate that cannot be read, is not valid UTF-8 JSON, fails validation or does not match its name is skipped, with one `WARNING` log line that names the file and the exception type only, never the file's content.
   - A valid candidate qualifies only when `meta.complete` is `true` and `meta.limit` is `null`. A valid file that does not qualify is skipped without a log line.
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
- `test_latest_complete_result_per_showcase_tenant` — among complete, older, `-partial`, `-accents`, `complete: false`, `--limit` and Markdown files, each tenant gets its latest complete full run, sorted by tenant.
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

## Handoff (implementer)

## Review (reviewer)
