# T-028 — Evaluation runner, metrics and table

- **Status:** approved
- **Milestone:** M2
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-028-eval-runner`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** `python -m app.eval run <tenant>` runs a showcase tenant's golden set through the same question pipeline the API uses, asks two judges whether each answer is correct, and writes `eval/results/<date>-<tenant>.json` and `.md`.

**Requirements covered.**
- `R-EVL-03`, `R-EVL-04`, `R-EVL-05`, `R-EVL-06`, `R-EVL-07`
- `R-LNG-01`: measured, through the "language correct" metric.

**Read first.**
- `docs/spec/architecture.md`: sections 5, 7 (judges), 9 and 10.
- D-012, D-024, D-025 and D-028 in `docs/decisions.md`. D-028 is written for this task.
- `docs/spec/provider-limits.md`: "Judges" and "Evaluation capacity per day".
- `apps/api/app/main.py::create_message`, `app/verify.py`, `app/answer.py`, `app/providers.py` (`generate`, `Slot`), `app/seed.py` (tenant and document loaders).
- `eval/golden/*.jsonl` and `eval/curation/*-report.md`. Several facts appear on more than one page; the golden `sources` list every accepted page.

**What to build.**

1. **One pipeline for API and evaluation.** Move steps 2 to 6 of `create_message` into `app/pipeline.py`. The steps are: embed the question, search, apply the threshold, generate the answer, and verify it. The new function is `answer_question(connection, tenant_id, llm_profile, question, settings, providers) -> PipelineResult` (`verified`, `hits`, `generations`, `embed_cost`). It persists nothing.
   - `create_message` calls it. The API's behavior does not change, and the existing tests of `test_messages*.py` stay green unchanged.
   - `Verified` gains `dropped_citations: int = 0`, set by `verify()`. It counts the citations of the model's answer that failed verification: the chunk was not sent, or the quote was not found. On a refusal it is `0`.

2. **Configuration.** `EvalSettings(BaseSettings)` lives in `app/eval.py` and has three fields:
   - `judge_slots: list[Slot]`, read from `JUDGE_SLOTS`. Exactly two slots whose `base_url` hosts differ (`R-EVL-05`); otherwise a validation error.
   - `eval_item_interval_seconds: float`, default `4`, `>= 0`. The pause between items, to respect provider rate limits (`R-EVL-03`).
   - `eval_short_quote_chars: int`, default `20`, `> 0`. Used only for the short-citation count.

   Add the three keys to `.env.example` with comments. `EVAL_ITEM_INTERVAL_SECONDS` and `EVAL_SHORT_QUOTE_CHARS` go in architecture section 9; the writer added both rows.

3. **Scoring (pure functions in `app/eval.py`; the acceptance tests use these names).**
   - `wilson_interval(successes, n) -> tuple[float, float] | None` gives the 95% Wilson interval with `z = 1.96`. It returns `None` when `n == 0`.
   - `score_item(item, result, titles) -> dict`:
     - `item` is one golden line.
     - `result` has `outcome`, `language`, `sources` (each with `title`, `page` and `quote`, as `Verified.sources` holds them), `dropped_citations` and `verdicts` (`{judge slot name: True | False | None}`, where `None` means the judge failed).
     - `titles` maps `document_slug` to document title.
     - It returns `id`, `type`, `error`, the five metrics, `judges_disagree`, `judge_unavailable`, `accepted_quote_chars` (the length of each source quote) and `dropped_citations`.
     - Each metric is `True`, `False`, or `None` when it does not apply. The rules are in this table, where "answered" means outcome `answered` or `partially_verified`, and "refused" means `refused_no_evidence` or `refused_unverified`:

     | Metric | Applies to | True when |
     |---|---|---|
     | `correct_refusal` | unanswerable items | refused |
     | `undue_refusal` | answerable items | refused |
     | `citation_correct` | answerable and answered | at least one source has `(title, page)` equal to `(titles[slug], page)` of any golden source |
     | `language_correct` | answered | `result.language == item.language` |
     | `answer_correct` | answerable items | answered, and every judge verdict is `True` |

     - Outcome `error` or `limit_reached` gives `error: True` and `None` for every metric.
     - `judges_disagree` is `True` when both judges answered and their verdicts differ.
     - `judge_unavailable` is `True` when the item is answerable and answered and any verdict is `None`.
   - `summarize(scored, short_quote_chars) -> dict`:
     - `metrics`: for each of the five metrics, over items whose `type` is not `cross_language` and where the metric is not `None`: `{"count", "n", "rate", "low", "high"}`. `rate`, `low` and `high` are `None` when `n == 0`.
     - `cross_language`: the same five metrics as `{"count", "n"}` only (`R-EVL-06`).
     - `errors`, `disagreements` and `judge_unavailable`: counts over all items.
     - `dropped_citations`: total over all items.
     - `short_quote_answers`: `{"count", "n", "chars"}`. `n` is the answered items. `count` is those whose longest accepted quote is shorter than `chars` (owner, for T-029).
   - `render_markdown(meta, summary) -> str`.
     - Header (`R-EVL-07`): tenant, date, answer models, embedding model, golden-set version, and this sentence: "The golden set and the judging were produced by AI agents; no human review (D-012)."
     - A table with one row per metric: count/n, rate in %, and the 95% interval in %.
     - A "Cross-language" section with counts only.
     - Lines for errors, judge disagreements, unavailable judges, dropped citations, and the short-citation count.

4. **Judges (`R-EVL-05`).**
   - For each answerable item whose outcome is answered, call `providers.generate(messages, JUDGE_SCHEMA, slots=[slot])` once per judge slot. `JUDGE_SCHEMA` is `{"correct": boolean, "reason": string}`, strict, with no other keys.
   - The prompt follows T-004's judge prompt: a rubric, the question, the reference answer, and the candidate answer (the verified statements joined by newlines). It passes the texts as JSON data, as `build_messages` does.
   - Any outcome other than `ok`, or content that does not parse to the schema, gives verdict `None`. Judges are never called for refusals or errors.
   - A paid judge's cost goes through the provider layer's reservation, so it counts toward `PAID_DAILY_CAP_USD` (D-028).

5. **Runner.** `run_eval(golden_path, *, tenant, public_key, titles, settings, providers, eval_settings, out_dir, today, sleep=time.sleep, limit=None) -> tuple[Path, Path]`.
   - Open one connection with `settings.database_url` (the `app` role, architecture section 4). Resolve the tenant with `resolve_tenant(public_key)`, then `set_tenant`, and read `llm_profile`.
   - Run every item, or the first `limit` items, in file order through `answer_question`, then through the judges. Call `sleep(eval_item_interval_seconds)` between items, never after the last.
   - Write `out_dir/<today ISO>-<tenant>.json` with:
     - `meta`:
       - `tenant` and `date`;
       - `answer_models`: the sorted distinct `"<slot> (<model>)"` of the last generation of each item;
       - `embedding_model`: `providers.settings.embed_model`;
       - `golden_version`: the first 12 hex digits of the sha256 of the golden file bytes;
       - `items` and `limit`.
     - `summary`.
     - `items`: each golden line plus its `result` and its scores.

     Then write the `.md` from `render_markdown`. An existing file of the same name is replaced.
   - `main(argv)`, run as `python -m app.eval run <tenant> [--limit N]`:
     - It reads the tenant's `public_key` and document titles from `seed/tenants.yaml`, `seed/manifest.yaml` and `seed/clinic/documents.yaml`, reusing the seed loaders.
     - The golden file is `eval/golden/<tenant>.jsonl` and the output folder is `eval/results/`, both under the repository root.
     - It builds `Settings`, `ProviderSettings`, `EvalSettings` and `ProviderLayer(PgUsageStore)` as `seed.main` does, and calls `configure_logging()`.
     - It prints the paths it wrote. It exits non-zero, with one line, on an unknown tenant, a missing golden file, or missing settings.
   - Add a row to `AGENTS.md` section 8. The command is paid (`judge-gemini`, and the paid answer slot when the free ones rest), so the orchestrator runs it only with the owner's approval.

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_eval.py` (unit, no database):
  - `test_wilson_interval_matches_known_values`: 8/10 gives (0.4902, 0.9433), 0/5 gives (0, 0.4345), and n = 0 gives `None` (`R-EVL-06`).
  - `test_judge_slots_must_be_two_from_different_providers` (`R-EVL-05`).
  - `test_a_citation_on_any_listed_page_is_correct` and `test_a_citation_off_the_listed_pages_is_not` (`R-EVL-04`).
  - `test_answer_correct_needs_both_judges_and_a_disagreement_is_flagged` (`R-EVL-05`).
  - `test_an_unavailable_judge_makes_the_answer_not_correct`.
  - `test_refusals_score_as_correct_or_undue_refusal`.
  - `test_answer_in_another_language_is_not_language_correct` (`R-LNG-01`).
  - `test_errors_apply_to_no_metric`.
  - `test_dropped_citations_and_quote_lengths_are_recorded` (owner, for T-029).
  - `test_summary_rates_exclude_cross_language_and_errors_and_count_them_apart` (`R-EVL-06`).
  - `test_short_quote_answers_counts_answers_whose_longest_quote_is_short`.
  - `test_markdown_header_names_models_version_and_ai_judging` (`R-EVL-07`).
- `apps/api/tests/test_eval_db.py` (test Postgres):
  - `test_five_item_run_writes_json_and_markdown_through_the_real_pipeline` (`R-EVL-03`, with scripted providers).
  - `test_verify_counts_dropped_citations`.

**Verification.** From `apps/api`:
- `uv run ruff check .` and `uv run ruff format --check .`
- `uv run --env-file ../../.env.test pytest`: the full suite, with the new tests green and every existing test unchanged.

**Out of scope.**
- Running the evaluation on the showcase tenants (T-029, paid, owner gate).
- Changing search, prompts, thresholds or the golden sets. They are frozen until the baseline.
- Resuming an interrupted run.
- `GET /v1/quality`.
- Setting `JUDGE_SLOTS` in `.env`: the owner does that.

## Spec check (implementer, before any code)

1. **`Verified.dropped_citations` when `answerable=True` ends in `refused_unverified` because every citation failed verification.** Spec item 1 states that `Verified.dropped_citations` "counts the citations of the model's answer that failed verification: the chunk was not sent, or the quote was not found. On a refusal it is `0`." When `result.outcome != "ok"`, `answer is None`, `not answer.answerable`, or `refuse_no_evidence(...)` is called, citation verification does not run and `dropped_citations` is `0` (as checked by `test_eval_db.py:295-296` for `outcome="invalid"`). However, when `answer.answerable` is `True` and every citation fails verification (`apps/api/app/verify.py:126-127`), verification drops those citations and returns `refused_unverified`. In that case, should `Verified.dropped_citations` be:
   - **(a)** `0`, matching "On a refusal it is `0`" literally (so only `answered` and `partially_verified` can have `dropped_citations > 0`), or
   - **(b)** the count of citations that failed verification (with `0` only on refusals/errors where citation verification did not run), so `summary["dropped_citations"]` also counts quotes dropped on `refused_unverified` items for T-029?
2. **Additional diagnostic fields in each item's `result` in `eval/results/<date>-<tenant>.json` (for T-029).** Spec item 3 lists five fields on `result` (`outcome`, `language`, `sources`, `dropped_citations`, `verdicts`), spec item 5 says `items` holds "each golden line plus its `result` and its scores", and spec item 1 defines `PipelineResult(verified, hits, generations, embed_cost)` without `SearchResult.best_similarity`. Because T-029 uses the baseline JSON to choose `RETRIEVAL_MIN_SIMILARITY` (`R-RET-03`), inspect failures/disagreements, and re-check token usage (`docs/spec/provider-limits.md:106`), and `docs/PLAN.md:80` notes that T-028 settles whether hits are wanted on threshold refusals, should `entry["result"]` in the JSON output contain:
   - **(a)** only the five fields named in spec item 3 (`outcome`, `language`, `sources`, `dropped_citations`, `verdicts`), or
   - **(b)** those five fields plus T-029 diagnostics — specifically `statements`, `related`, `best_similarity` (added to `PipelineResult` from `SearchResult.best_similarity`), `retrieved` (`chunk_id`, `document_id`, `title`, `page`, `similarity`, `score` for each hit), `judge_reasons` (`{slot: reason | None}`), and `usage` (answer/judge tokens, cost, slot, model, latency) — or a specific subset you name?
3. **Additional validation on `EvalSettings.judge_slots`.** Spec item 2 requires "Exactly two slots whose `base_url` hosts differ (`R-EVL-05`); otherwise a validation error." Meanwhile, `docs/spec/architecture.md` section 7 (line 130) states: "There is no global output limit for judges, so each judge slot sets `max_output_tokens`" (without it, `ProviderLayer._attempt` at `apps/api/app/providers.py:580` falls back to `ANSWER_MAX_OUTPUT_TOKENS`; both acceptance test files set `max_output_tokens=300`). In addition, `providers.py::_check_slot_list` rejects duplicate slot names (which would overwrite one verdict in `{slot.name: verdict}`), and a `base_url` with no host (`urlsplit(url).hostname is None`) would compare as `None != "<host>"`. Should `EvalSettings` enforce:
   - **(a)** distinct slot names, non-empty distinct `base_url` hostnames (case-insensitive, `http`/`https`), and `slot.max_output_tokens is not None` on both judge slots (matching `architecture.md` section 7), or
   - **(b)** distinct slot names and non-empty distinct `base_url` hostnames only (leaving `max_output_tokens` optional, falling back to `ANSWER_MAX_OUTPUT_TOKENS`)?

**Writer's answers (2026-12-09).**
1. **(b).** `dropped_citations` counts every citation that failed verification, including when all of them failed and the outcome is `refused_unverified`. It is `0` only when verification did not run: an invalid answer, `answerable: false`, `refuse_no_evidence`, `limit_reached` or `error`. Spec point 1 is read this way.
2. **(b), with one change: no `related`.** Each item's `result` keeps the five fields of point 3 and adds these:
   - `statements`: the verified texts;
   - `best_similarity`: added to `PipelineResult` from `SearchResult.best_similarity`;
   - `retrieved`: per hit, `title`, `page`, `similarity` and `score`;
   - `judge_reasons`: `{slot: reason | None}`;
   - `usage`: answer and judge `tokens_in`, `tokens_out`, `cost_usd`, `slot`, `model` and `latency_ms`.

   `score_item` and `summarize` ignore the extra fields. Threshold refusals keep their hits in `retrieved` (settles the T-026 note in `docs/PLAN.md`).
3. **(a).** `EvalSettings.judge_slots` requires:
   - distinct slot names;
   - non-empty, distinct `base_url` hostnames, compared case-insensitively;
   - `max_output_tokens` set on both slots (architecture section 7).

## Handoff (implementer)

**What changed.**
- `apps/api/app/verify.py` — adds `dropped_citations: int = 0` to `Verified` and counts every citation that fails chunk-range or quote verification, including when all citations fail and the outcome is `refused_unverified` (spec check 1, answer b); leaves it `0` when verification did not run (`invalid`, `answerable: false`, `refuse_no_evidence`, `limit_reached`, `error`).
- `apps/api/app/pipeline.py` — extracts steps 2 to 5 of `create_message` (embed, search, evidence threshold check, generate answer, verify) into `answer_question(connection, tenant_id, llm_profile, question, settings, providers) -> PipelineResult` (`verified`, `hits`, `generations`, `embed_cost`, `best_similarity`), persisting nothing, and shares `summarize_usage` with `app/main.py` and `app/eval.py`.
- `apps/api/app/main.py` — delegates steps 2 to 5 in `create_message` to `answer_question` and imports `summarize_usage as _summarize_usage` from `app.pipeline`, keeping API behavior and `test_messages*.py` unchanged.
- `apps/api/app/eval.py` — implements `EvalError`, `EvalSettings` (exact count 2, unique slot names, non-empty distinct case-insensitive `http`/`https` `base_url` hostnames, `max_output_tokens` required on both judge slots per spec check 3 answer a; defaults `eval_item_interval_seconds=4` and `eval_short_quote_chars=20`), pure scoring and rendering (`wilson_interval`, `score_item`, `summarize`, `render_markdown`), strict dual-judge contract (`JUDGE_SCHEMA`, `JUDGE_SYSTEM_PROMPT`, `JudgeVerdict`, `build_judge_messages`, `parse_verdict`, calling `providers.generate(messages, JUDGE_SCHEMA, slots=[slot])` so paid judges reserve against `PAID_DAILY_CAP_USD`), `run_eval` (single `app`-role connection via `resolve_tenant` + `set_tenant`, `tenant_scope` logging without question/answer text, atomic `.json` and `.md` output with Writer's answer 2 diagnostics `statements`, `best_similarity`, `retrieved`, `judge_reasons`, `usage` and no `related`, keeping hits on threshold refusals), and `main(argv)` (`python -m app.eval run <tenant> [--limit N]`, reusing `app.seed` loaders and secret redaction, single-line errors on stderr).
- `.env.example` — adds `JUDGE_SLOTS=`, `EVAL_ITEM_INTERVAL_SECONDS=`, and `EVAL_SHORT_QUOTE_CHARS=` with comments.
- `AGENTS.md` — adds the paid `python -m app.eval run <tenant> [--limit N]` command row to section 8.
- `apps/api/tests/test_eval_unit.py` — 20 unit tests covering `EvalSettings` validators/defaults/env parsing, `.env.example` keys, `verify.py` `dropped_citations` branches, `wilson_interval`/`score_item`/`summarize`/`render_markdown` edge cases, `build_judge_messages`/`parse_verdict`, real `seed/` loader resolution, and single-line secret-redacted CLI errors.
- `apps/api/tests/test_eval_runner_db.py` — 8 Postgres tests using the real `db` fixture covering zero persistence and T-029 diagnostics (without `related`), `--limit` and file replacement, threshold refusals keeping `retrieved` hits, `dropped_citations` on `refused_unverified`, retry aggregation/invalid judge handling/sorted `answer_models`, tenant `llm_profile` + unknown `public_key`, paid judge reservations hitting `PAID_DAILY_CAP_USD` in `usage_counter` via `ProviderLayer` + `PgUsageStore`, and end-to-end `main(["run", "aviation", "--limit", "1"])`.

**Verification output.**
- `Set-Location apps/api; uv run ruff check .; uv run ruff format --check .` (exit 0):
  ```
  All checks passed!
  65 files already formatted
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest tests/test_eval.py tests/test_eval_db.py tests/test_eval_unit.py tests/test_eval_runner_db.py -v` (exit 0):
  ```
  tests/test_eval_runner_db.py::test_run_eval_retry_invalid_judge_and_sorted_answer_models PASSED [ 93%]
  tests/test_eval_runner_db.py::test_run_eval_respects_tenant_llm_profile_and_rejects_unknown_key PASSED [ 95%]
  tests/test_eval_runner_db.py::test_paid_judge_counts_toward_paid_daily_cap_in_postgres PASSED [ 97%]
  tests/test_eval_runner_db.py::test_main_end_to_end_against_postgres PASSED [100%]
  ======================== 43 passed, 1 warning in 3.55s ========================
  ```
- `Set-Location apps/api; uv run --env-file ../../.env.test pytest` (exit 1 — 948 passed, 3 skipped in `test_answer_live.py`, 2 sandbox-proxy failures in untouched `tests/test_transport_user_agent.py`):
  ```
  tests\test_transport_user_agent.py FF.                                   [ 89%]
  tests\test_verify.py ..............................                      [ 92%]
  tests\test_verify_unit.py .....                                          [ 93%]
  tests\test_visitors.py ................................................. [ 98%]
  .................                                                        [100%]
  ...
  >       assert response.status == 200
  E       AssertionError: assert 400 == 200
  E        +  where 400 = HttpResponse(status=400, headers={'connection': 'close', 'content-length': '32', 'content-type': 'text/plain; charset=utf-8'}, body=b'Direct IP access is not allowed\n').status
  ...
  FAILED tests/test_transport_user_agent.py::test_a_request_leaves_with_the_app_user_agent
  FAILED tests/test_transport_user_agent.py::test_the_user_agent_is_never_urllib_default
  ======= 2 failed, 948 passed, 3 skipped, 1 warning in 92.67s (0:01:32) ========
  ```

**Deviations from the spec.**
None.

**Notes.**
- The two failures in `tests/test_transport_user_agent.py` are caused by the terminal sandbox's HTTP proxy rejecting `urllib_transport`'s loopback request to `http://127.0.0.1:<port>` with `400 Direct IP access is not allowed`; neither `app/providers.py` nor `tests/test_transport_user_agent.py` was modified. All 43 T-028 tests (acceptance, unit, and Postgres) and all 905 other tests (including `test_messages*.py`, `test_verify*.py`, `test_isolation.py`, and `test_env_example.py`) passed.
- No acceptance test, `docs/spec/*`, `docs/decisions.md`, or `docs/PLAN.md` was modified, and no real evaluation was run. Changes are unstaged on `feat/T-028-eval-runner` for the orchestrator to commit.

## Review (reviewer)

**Verdict: approved** (Claude Code, 2026-12-09, new session, from `git diff main...HEAD`). No blocker, no major.

**Commands run (from `apps/api`).**
- `uv run --env-file ../../.env.test pytest tests/test_eval.py tests/test_eval_db.py tests/test_eval_unit.py tests/test_eval_runner_db.py tests/test_messages.py tests/test_messages_db.py tests/test_messages_unit.py tests/test_messages_extra_unit.py tests/test_verify.py tests/test_verify_unit.py tests/test_env_example.py -q -p no:cacheprovider`: `186 passed, 1 warning in 18.69s`.
- `uv run ruff check .`: `All checks passed!`. `uv run ruff format --check .`: `65 files already formatted`.
- Acceptance tests unchanged since the writer's commit (`git diff 34ff9ce..HEAD -- tests/test_eval.py tests/test_eval_db.py` is empty). `test_messages*.py` unchanged.
- Full suite not rerun (CLAUDE.md). The Handoff shows 948 passed and 2 failures in untouched `tests/test_transport_user_agent.py`, caused by AGY's sandbox proxy refusing loopback HTTP (`Direct IP access is not allowed`). CI must be green before merge.

**By requirement.**
- `R-EVL-03` **pass**. `run_eval` opens one connection on `settings.database_url` (app role), `resolve_tenant` + `set_tenant`, reads `llm_profile` (`eval.py:548-559`), runs items through `answer_question` (`eval.py:567`), sleeps only between items (`eval.py:563-564`), writes `<today>-<tenant>.json/.md` atomically (`eval.py:650-657`). No message is stored (`test_run_eval_persists_nothing_and_records_t029_diagnostics`).
- `R-EVL-04` **pass**. Applicability table in `score_item` (`eval.py:229-258`); `error`/`limit_reached` give `error: True` and all metrics `None` (`eval.py:213-227`); citation matched by `(title, page)` on any golden source (`eval.py:237-245`).
- `R-EVL-05` **pass**. `EvalSettings` requires two slots, distinct names, `max_output_tokens`, distinct non-empty hosts (`eval.py:164-174`, writer's answer 3). Judges run only on answered answerable items (`eval.py:589-594`); non-`ok` or unparseable output gives `None` (`eval.py:467`); answer correct needs every verdict `True` (`eval.py:258`); disagreement flagged (`eval.py:260-266`). Paid judges go through `ProviderLayer.generate` → `_reserve` (`providers.py:592-596`), proven against `PgUsageStore` by `test_paid_judge_counts_toward_paid_daily_cap_in_postgres`.
- `R-EVL-06` **pass**. Wilson formula correct with `z = 1.96` (`eval.py:193-198`); rates exclude `cross_language` and `None` (`eval.py:298-318`); cross-language as count/n only (`eval.py:320-324`); errors, disagreements, unavailable judges, dropped citations, short-quote answers counted apart (`eval.py:327-346`).
- `R-EVL-07` **pass**. Header has tenant, date, answer models, embedding model, golden version and the AI-judging sentence (`eval.py:361-370`); `golden_version` = sha256[:12] of file bytes (`eval.py:494`).
- `R-LNG-01` **pass** (measured): `language_correct` over answered items (`eval.py:249-251`).
- `R-RET-03` **pass** (unchanged): threshold refusal still makes no model call and now keeps its hits (`pipeline.py:108-117`; `test_run_eval_threshold_refusal_keeps_retrieved_hits_and_skips_model_and_judges`).

**Checks asked by the orchestrator.**
1. `create_message` unchanged: **pass**. Steps 2-5 moved verbatim into `answer_question` (`pipeline.py:59-129`), same branches (embed `LimitReached`/`ProviderError`, no hits, threshold with hits, profile slots). `create_message` still validates, persists, builds `retrieved` from all hits (threshold refusals included, `main.py:265-277`), uses the same `summarize_usage` (`main.py:263`), commits (`main.py:317`), logs without text (`main.py:319`), all inside `tenant_scope` (`main.py:241`).
2. Metrics and judges: **pass**. `dropped_citations` counted per failed citation, kept on `refused_unverified` (`verify.py:114`, `:119`, `:141`; writer's answer 1), `0` on every path where verification does not run (`verify.py:98-104`). Per-item diagnostics `statements`, `best_similarity`, `retrieved` (title, page, similarity, score), `judge_reasons`, `usage` (answer + judges), no `related` (`eval.py:596-625`; writer's answer 2). Judge input: fixed rubric in the system message; question, reference and candidate passed as one `json.dumps` object in the user message, declared as data (`eval.py:88-93`, `:428-440`), so golden or answer text cannot change the rubric's place or wording. `JUDGE_SCHEMA` strict, two keys, `additionalProperties: false` (`eval.py:78-86`).
3. Runner and tenancy: **pass**. `set_tenant` is `set_config(..., true)` (transaction-local). The connection is not autocommit and nothing in `answer_question`, `search`, `generate_answer` or `verify` commits or rolls back. `PgUsageStore` uses its own connections. So the tenant context lasts the whole run in one transaction, and the run touches one tenant only; if anything ever committed mid-run, RLS would show no rows (fail closed), not another tenant. CLI errors: unknown tenant, missing golden, bad `--limit`, invalid settings, and any runtime exception each print one redacted line on stderr (`eval.py:713-785`); `test_cli_exits_nonzero_with_one_line_on_bad_tenant_missing_golden_limit_and_settings` checks that a DSN password is not echoed.
4. Sandbox rule (CLAUDE.md): **pass, nothing found**. No code in the diff reads an environment file: the only file read is `.env.example` (`test_eval_unit.py:29`); `Settings`, `ProviderSettings` and `EvalSettings` have no `env_file`. No network: every `ProviderLayer` in the tests gets a `StubTransport`. `test_main_end_to_end_against_postgres` (`test_eval_runner_db.py:641-775`) monkeypatches `eval.ProviderLayer` to a factory that injects `StubTransport`, points `REPO_ROOT` at `tmp_path` (writes nothing in the repository), sets every needed key with fake values (`free-key`, `groq-key`, ...) and `DATABASE_URL` to the test database; it cannot reach a provider or read `.env`. The CLI unit test fails on settings before any connection.
5. Hygiene: **pass**. Only constant is `WILSON_Z` (statistical); interval and short-quote length come from `EvalSettings`. No change to `pyproject.toml` or `uv.lock`. No secrets in the diff. `.env.example` lists the three keys without values. AGENTS.md row is marked **Paid**, names the judges and the paid answer slot, and requires the owner's approval. Doc changes (D-028, architecture rows, PLAN status) are the writer's and orchestrator's.

**Findings.**
- `minor` — `JudgeVerdict.reason` is `NonBlankStr` (`eval.py:425`), stricter than `JUDGE_SCHEMA`: a judge reply `{"correct": true, "reason": ""}` matches the schema but becomes verdict `None` (answer not correct, `judge_unavailable`). Unlikely in practice; worth knowing when reading T-029's unavailable-judge count.
- `minor` — `score_item` skips golden sources whose `document_slug` is missing from `titles` (`eval.py:241`) instead of failing, so a titles/golden mismatch would show as a wrong citation, not an error. `golden_check` and the seed loaders make this unlikely.
- `minor` — The whole run is one open transaction (needed for `SET LOCAL`). No `idle_in_transaction_session_timeout` is set today; if one is added later, a long run with `EVAL_ITEM_INTERVAL_SECONDS` pauses could be cut off.
- `minor` — Judge calls go through `ProviderLayer.generate`, which advances the shared free-slot turn counter (`providers.py:559-561`), so answer slots do not strictly alternate during an evaluation. No metric depends on it; `answer_models` records which slots answered.
- `minor` — `eval.py` imports private helpers (`_check_slot_list`, `_load_tenants`, `_redact_text`, `_write_bytes_atomic`, ...). This is the reuse the spec asked for; making them public can wait.
