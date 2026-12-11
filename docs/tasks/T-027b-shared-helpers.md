# T-027b — One copy of each duplicated helper (audit A5)

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `chore/T-027b-shared-helpers`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** Each of three helpers exists once: secret redaction, the slug rule and the vector literal. Every caller imports the single copy, and the copies that differ today disappear.

**Requirements covered.** No requirement changes. The code touched serves these, and each must keep working as it does today except for the three stricter checks listed under "Behavior that changes":
- `R-ING-05` (`python -m app.ingest reembed`), `R-ING-06` (`python -m app.seed`), `R-EVL-02` (`python -m app.golden_check`), `R-EVL-03` (`python -m app.eval run`), `R-RET-01` and `R-RET-03` (search and threshold, which must not change at all).

**No change to the evaluation (owner, 2026-12-10).** This task runs between the aviation rerun and the clinic run of T-029. The two runs must use the same prompt, the same search query and the same evidence threshold. So:
- `apps/api/app/search.py`, `apps/api/app/answer.py`, `apps/api/app/pipeline.py`, `apps/api/app/verify.py` and `apps/api/app/config.py` are not changed at all.
- In `apps/api/app/eval.py` and `apps/api/app/accent_check.py` only the import lines and the renamed call sites change: `_is_valid_slug` becomes `is_valid_slug` and `_redact_text` becomes `redact_text`, with the same arguments (answer to the spec check, 2026-12-10).
- The guard test `test_prompt_search_query_and_threshold_default_are_unchanged` pins the prompt, the search SQL and the threshold default to their values of the aviation rerun of 2026-12-10. The guard tests `test_search_vector_literal_*` pin the output and the messages of `search._vector_literal`. They pass before and after this task, and must not be edited.

**Read first.**
- `docs/audit-2026-12-10-action-plan.md`, item A5.
- `docs/PLAN.md`, M2 notes: the owner rule on `tests/test_ingest_unit.py` (T-022 review finding 5).
- `apps/api/app/seed.py:1041` (`_redact_text`), `apps/api/app/ingest.py:385` (`_redact_url`), `apps/api/app/migrate.py:155-173` (`_secrets_to_redact`, `_redact`).
- `apps/api/app/seed.py:154` and `apps/api/app/golden_check.py:19` (`_is_valid_slug`).
- `apps/api/app/search.py:142` and `apps/api/app/ingest.py:48` (`_vector_literal`).
- Callers that import from `app.seed` today: `apps/api/app/eval.py:36-40`, `apps/api/app/accent_check.py:39`.

**What to build.**
1. **Redaction.** New module `apps/api/app/redact.py` with one public function `redact_text(text: str, *secrets: str) -> str`. Its body is `seed._redact_text` as it is today: it removes each non-empty secret, the password of a secret that is a URL (as written and percent-decoded), and the password of a secret in key=value conninfo form; the longest first; each replaced by `***`.
   - Delete `seed._redact_text`, `ingest._redact_url`, `migrate._secrets_to_redact` and `migrate._redact`.
   - `ingest`, `migrate`, `seed`, `eval` and `accent_check` import it as `from app.redact import redact_text` and call it with the same secrets they pass today. `migrate.main` passes `admin_url`, `app_password` and `maintenance_password`.
2. **Slug rule.** Move the seed version of `_is_valid_slug` (the one that also rejects spaces around the slug) to `apps/api/app/text.py` as the public function `is_valid_slug(value: object) -> bool`, with the comment that it keeps file lookup inside the data folder. Delete the copies in `seed.py` and `golden_check.py`. `golden_check`, `seed`, `eval` and `accent_check` import it as `from app.text import is_valid_slug`.
3. **Vector literal.** Delete `ingest._vector_literal`. `ingest` imports `_vector_literal` from `app.search` (`from app.search import _vector_literal`). `search.py` is not changed.
4. **Existing tests.** Update any test that imports or patches a deleted name so it uses the shared one; do not weaken what it asserts. If a test in `tests/test_ingest_unit.py` breaks only because of the vector-literal messages and repeats what `tests/test_search_unit.py` or the new tests cover, apply the owner rule in `docs/PLAN.md` (delete it, and list it in the Handoff).

**Behavior that changes** (the audit kept the stricter copy each time; nothing else changes):
- `python -m app.ingest` and `python -m app.migrate` also remove a password given in key=value form from error messages.
- `python -m app.golden_check` rejects a document slug with spaces around it. Both frozen golden sets have none (`R-EVL-02` still passes on them).
- `ingest` rejects an all-zero embedding vector, and its vector errors name `query_vector` (the search messages). No provider returns an all-zero vector; the chunks already indexed are not touched.

**Acceptance tests.** Committed on the branch by the writer before implementation, in `apps/api/tests/test_shared_helpers_unit.py`.
- `test_redact_text_removes_every_form_of_a_secret` — URL, URL password (raw and decoded), key=value password and a plain secret are all removed.
- `test_redact_text_ignores_empty_secrets_and_replaces_the_longest_first` — an empty secret changes nothing; a longer secret wins over its prefix.
- `test_every_module_uses_the_shared_redaction` — the five modules hold the same `redact_text` object, and the old names are gone.
- `test_migrate_redacts_a_password_given_in_key_value_form` — `migrate.main` no longer prints a key=value admin password.
- `test_ingest_cli_redacts_a_password_given_in_key_value_form` — the `reembed` CLI no longer prints a key=value maintenance password.
- `test_every_module_uses_one_slug_rule` — four modules hold the same `is_valid_slug` object, and `_is_valid_slug` is gone from each.
- `test_slug_rule_accepts_plain_slugs`, `test_slug_rule_rejects_spaces_around_paths_and_non_strings` — the rule itself.
- `test_ingest_uses_the_search_vector_literal` — `ingest` uses the search copy, which rejects an all-zero vector.
- Guards, passing before and after: `test_search_vector_literal_messages_are_unchanged`, `test_search_vector_literal_output_is_unchanged`, `test_prompt_search_query_and_threshold_default_are_unchanged`.

Before implementation: 23 fail (`ModuleNotFoundError: No module named 'app.redact'`, `ImportError: cannot import name 'is_valid_slug' from 'app.text'`, or an assertion: the key=value password is printed, `ingest._vector_literal` is a different object), 9 guards pass.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .` — clean.
- `uv run --env-file ../../.env.test pytest tests/test_shared_helpers_unit.py` — all pass.
- `uv run --env-file ../../.env.test pytest` — the full suite passes (database tests on the test Postgres).
- `git diff main...HEAD --stat` lists none of `app/search.py`, `app/answer.py`, `app/pipeline.py`, `app/verify.py`, `app/config.py`, and nothing under `app/migrations/` or `eval/`.

**Out of scope.**
- Any change to the prompt, the search query, the threshold, the verifier, the judges or the evaluation metrics.
- Other duplicates not named here; list any you find in the Handoff Notes.
- `chunk_document` (audit A8) and the open minors of earlier reviews.
- No new dependency, no configuration key, no migration.

## Spec check (implementer, before any code)

One contradiction between **No change to the evaluation** and **What to build** items 1–2 (and the acceptance tests):

1. **"Only the import lines change" in `app/eval.py` and `app/accent_check.py` vs. renaming the imported helpers to public names.** The "No change to the evaluation" section states:
   > In `apps/api/app/eval.py` and `apps/api/app/accent_check.py` only the import lines change.

   However, **What to build** items 1 and 2 require both modules to import the public names `from app.redact import redact_text` (and call it) and `from app.text import is_valid_slug`, and `test_every_module_uses_one_slug_rule` (`apps/api/tests/test_shared_helpers_unit.py:111-113`) asserts `not hasattr(module, "_is_valid_slug")` on both modules (preventing an `as _is_valid_slug` alias). Both files currently call the old private names in their bodies:
   - `apps/api/app/eval.py`: `_is_valid_slug` at line 585; `_redact_text` at lines 825, 859, 863.
   - `apps/api/app/accent_check.py`: `_is_valid_slug` at line 298; `_redact_text` at lines 505, 538, 542.
   - Please confirm that updating those call sites from `_is_valid_slug` to `is_valid_slug` and from `_redact_text` to `redact_text` (with no other change to either file) is intended, and update that bullet accordingly.

No other questions or contradictions between the spec, `docs/audit-2026-12-10-action-plan.md` (item A5), `docs/PLAN.md` (M2 owner rule on `tests/test_ingest_unit.py`), the cited requirements (`R-ING-05`, `R-ING-06`, `R-EVL-02`, `R-EVL-03`, `R-RET-01`, `R-RET-03`), the existing modules/tests, and the committed acceptance tests in `apps/api/tests/test_shared_helpers_unit.py`.

## Handoff (implementer)

**What changed.**
- `apps/api/app/redact.py` (new): added `redact_text(text: str, *secrets: str) -> str` using the exact body of the previous `app.seed._redact_text` (removes each non-empty secret, URL passwords raw and percent-decoded, and key=value libpq conninfo passwords, longest first, replacing each with `***`).
- `apps/api/app/text.py`: added `is_valid_slug(value: object) -> bool` using the stricter `app.seed._is_valid_slug` rule (also rejecting leading/trailing whitespace), with the comment that it keeps file lookup inside the data folder.
- `apps/api/app/seed.py`: deleted `_is_valid_slug` and `_redact_text`, removed unused `unquote` and `conninfo_to_dict` imports, imported `redact_text` from `app.redact` and `is_valid_slug` from `app.text`, and updated all call sites (`_require_slug`, download failure error formatting, and CLI error formatting).
- `apps/api/app/ingest.py`: deleted `_vector_literal` and `_redact_url`, removed unused `Sequence`, `unquote`, and `urlsplit` imports, imported `redact_text` from `app.redact` and `_vector_literal` from `app.search`, and updated both `main` error-redaction call sites.
- `apps/api/app/migrate.py`: deleted `_secrets_to_redact` and `_redact`, removed unused `unquote` and `urlsplit` imports, imported `redact_text` from `app.redact`, and updated `main` to call `redact_text(f"{type(exc).__name__}: {exc}", admin_url, app_password, maintenance_password)`.
- `apps/api/app/golden_check.py`: deleted `_is_valid_slug`, imported `is_valid_slug` from `app.text`, and updated `check_golden_file` to call `is_valid_slug(slug)`.
- `apps/api/app/eval.py`: changed only imports and call sites (`_is_valid_slug` -> `is_valid_slug` from `app.text`; `_redact_text` -> `redact_text` from `app.redact`, same arguments).
- `apps/api/app/accent_check.py`: changed only imports and call sites (`_is_valid_slug` -> `is_valid_slug` from `app.text`; `_redact_text` -> `redact_text` from `app.redact`, same arguments).
- `apps/api/tests/test_shared_helpers_extra_db.py` (new): implementer tests covering `redact_text` malformed URL, quoted conninfo password, and passwordless URL branches; `golden_check` rejecting document slugs with surrounding whitespace; and real-Postgres (`db` fixture) checks for `Ingestor.run_once` and `reembed_tenant` rejecting all-zero embedding vectors and `ingest.main` redacting key=value `DATABASE_URL` and `DATABASE_URL_MAINTENANCE` passwords when `reembed_tenant` fails.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .` (exit 0):
  ```
  All checks passed!
  ```
- `Set-Location apps/api; uv run ruff format --check .` (exit 0):
  ```
  81 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_shared_helpers_unit.py` (exit 0):
  ```
  tests\test_shared_helpers_unit.py ................................       [100%]
  ============================= 32 passed in 0.51s ==============================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_shared_helpers_unit.py tests/test_shared_helpers_extra_db.py` (exit 0):
  ```
  tests\test_shared_helpers_unit.py ................................       [ 80%]
  tests\test_shared_helpers_extra_db.py ........                           [100%]
  ============================= 40 passed in 1.53s ==============================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 0):
  ```
  tests\test_seed.py .................                                     [ 80%]
  tests\test_seed_db.py ....                                               [ 80%]
  tests\test_seed_unit.py ..............................                   [ 83%]
  tests\test_shared_helpers_extra_db.py ........                           [ 83%]
  tests\test_shared_helpers_unit.py ................................       [ 86%]
  tests\test_tenant_reads_db.py ....                                       [ 87%]
  tests\test_tenant_reads_extra_db.py ...                                  [ 87%]
  tests\test_threshold_default_extra_unit.py ...........                   [ 88%]
  tests\test_threshold_default_unit.py ........................            [ 90%]
  tests\test_transport_user_agent.py ...                                   [ 90%]
  tests\test_verify.py ..............................                      [ 93%]
  tests\test_verify_unit.py .....                                          [ 94%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ============ 1103 passed, 3 skipped, 1 warning in 79.63s (0:01:19) ============
  ```
- `git diff main --stat` and `git status -s` (exit 0; `git diff main...HEAD --stat` covers only prior commits until the orchestrator commits):
  ```
   apps/api/app/accent_check.py               |  12 +-
   apps/api/app/eval.py                       |  12 +-
   apps/api/app/golden_check.py               |  17 +--
   apps/api/app/ingest.py                     |  42 +------
   apps/api/app/migrate.py                    |  32 ++---
   apps/api/app/seed.py                       |  54 ++------
   apps/api/app/text.py                       |  14 +++
   apps/api/tests/test_shared_helpers_unit.py | 195 +++++++++++++++++++++++++++++
   docs/PLAN.md                               |   1 +
   docs/tasks/T-027b-shared-helpers.md        | 103 +++++++++++++++
   10 files changed, 349 insertions(+), 133 deletions(-)
   M apps/api/app/accent_check.py
   M apps/api/app/eval.py
   M apps/api/app/golden_check.py
   M apps/api/app/ingest.py
   M apps/api/app/migrate.py
   M apps/api/app/seed.py
   M apps/api/app/text.py
  ?? apps/api/app/redact.py
  ?? apps/api/tests/test_shared_helpers_extra_db.py
  ```
  None of `app/search.py`, `app/answer.py`, `app/pipeline.py`, `app/verify.py`, `app/config.py`, `app/migrations/*`, or `eval/*` were touched.

**Deviations from the spec.**
None.

**Notes.**
- Acceptance tests (`tests/test_shared_helpers_unit.py`), `app/search.py`, `app/answer.py`, `app/pipeline.py`, `app/verify.py`, `app/config.py`, `app/migrations/*`, `eval/*`, `docs/spec/*`, `docs/decisions.md`, and `docs/PLAN.md` were not modified.
- Existing tests: no test in `tests/test_ingest_unit.py` or any other existing test file failed after the changes (`test_vector_literal_formats_numbers_and_rejects_bad_values` imports `_vector_literal` from `app.ingest`, which now binds `app.search._vector_literal`, and asserts `ValueError` without matching the old message text), so no existing test was modified or deleted.
- Other duplicates noticed while scanning `apps/api/app/` (out of scope, left untouched):
  - One-line whitespace collapsing (`" ".join(text.split())`): `_single_line` in `apps/api/app/golden_check.py`, `_one_line` in `apps/api/app/eval.py`, and `_collapse_line` in `apps/api/app/providers.py`.
  - Positive-integer validation helper `_require_positive_int` in `apps/api/app/search.py` (raises `ValueError`) and `apps/api/app/seed.py` (raises `SeedError`).
- All 1,103 non-live tests pass (the 3 skipped tests are `tests/test_answer_live.py`). Changes remain uncommitted on `chore/T-027b-shared-helpers` for the orchestrator.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| Redaction: one copy | pass | `app/redact.py:9` is the body of the old `seed._redact_text` line for line; `seed._redact_text`, `ingest._redact_url`, `migrate._secrets_to_redact` and `migrate._redact` are deleted (grep finds no old name in `app/` or `tests/`). Every call site passes the same secrets as before (`ingest.py:418,442`: `maintenance_url, app_url`; `migrate.py:186`: `admin_url, app_password, maintenance_password`; `seed`, `eval`, `accent_check`: unchanged arguments). No call lost redaction. |
| Slug rule: one copy | pass | `app/text.py:6` is the old seed rule (adds `value == value.strip()`), with the data-folder comment; copies in `seed.py` and `golden_check.py` deleted; `golden_check`, `seed`, `eval`, `accent_check` import it. No caller lost a check. |
| Vector literal: one copy | pass | `ingest._vector_literal` deleted; `ingest.py:26` imports it from `app.search`; `search.py` unchanged. Both `ingest` call sites (`ingest.py:243,349`) sit inside the existing broad handlers, so a rejected vector still marks the document `failed` or aborts `reembed` with old chunks kept (`test_shared_helpers_extra_db.py`). |
| `R-RET-01`, `R-RET-03` (search, prompt, threshold unchanged) | pass | `git diff --stat f7acf35 HEAD` (the aviation rerun commit, also the merge base) over `app/search.py`, `answer.py`, `pipeline.py`, `verify.py`, `config.py`, `app/migrations`, `eval/` is empty. Guard tests pass. `eval.py` and `accent_check.py` change only imports and the two renames. |
| `R-EVL-02` (`golden_check`) | pass | Stricter slug rule checked on both frozen sets: aviation 38 sources, clinic 35 sources, 0 slugs with surrounding spaces. |
| `R-ING-05`, `R-ING-06`, `R-EVL-03` | pass | `-k "eval or seed or ingest or migrate or golden or accent"`: 316 passed. |
| Acceptance tests not weakened | pass | `git diff 1396b5c 2f5de9d -- apps/api/tests/test_shared_helpers_unit.py` is empty. No existing test edited or deleted. |
| Out-of-scope content | pass | No new dependency (`pyproject.toml`, `uv.lock` untouched), no config key, no migration, no hard-coded limit, no secret. New code and tests read no environment file and open no network connection (the CLI test replaces `ProviderLayer` with a fake; URLs are `example` hosts). DB tests use only the `db` fixture (test Postgres). |

**Behavior changes named by the orchestrator** (all three are listed in the Spec under "Behavior that changes"; intended, not findings):
- `migrate` and `ingest` now also redact a key=value password: stricter redaction, no loss. Probed `redact_text` with plain passwords, `a=b`, quotes, backslash, `%zz`, NUL, `=`, `host=`, `password=`: each was redacted, none raised, so the redaction itself cannot crash inside an error handler.
- `golden_check` rejects a slug with spaces around it: no frozen golden item affected (see above).
- `ingest` rejects an all-zero vector and names `query_vector` in its errors: covered by `test_ingest_uses_the_search_vector_literal` and the two implementer DB tests.

**Commands run by the reviewer.** From `apps/api`:
- `uv run --env-file ../../.env.test pytest tests/test_shared_helpers_unit.py tests/test_shared_helpers_extra_db.py -q` → `40 passed in 1.25s`
- `uv run --env-file ../../.env.test pytest -q -k "eval or seed or ingest or migrate or golden or accent"` → `316 passed, 790 deselected, 1 warning in 44.13s`
- `uv run ruff check .` → `All checks passed!`; `uv run ruff format --check .` → `81 files already formatted`
- Full suite not rerun; Handoff shows `1103 passed, 3 skipped`. CI is the independent check.

**Findings.**
1. **minor** — The search copy of `_vector_literal` is also stricter than the old ingest copy in two ways the Spec does not list: it rejects numeric strings (the old copy accepted `"0.5"` through `float()`), and it raises `ValueError` instead of `TypeError` for a non-numeric item. No effect in practice: providers return floats, and both `ingest` call sites catch `Exception`. Worth a line in the Spec's list next time.

**Verdict.** approved.
