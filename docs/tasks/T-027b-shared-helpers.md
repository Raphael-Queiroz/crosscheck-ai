# T-027b — One copy of each duplicated helper (audit A5)

- **Status:** in-progress (implementation)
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

**Verification output.**

**Deviations from the spec.**

**Notes.**

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| | | |

**Commands run by the reviewer.**

**Findings.**

**Verdict.**
