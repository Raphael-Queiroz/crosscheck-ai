# T-034 — `/try` page

- **Status:** ready-for-review
- **Milestone:** M3
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-034-try-page`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A visitor opens `/try`, accepts the notice, starts a free trial, uploads PDFs, sees each file's status and the page budget, and asks questions about the files in the same chat panel as the widget. The page only uses the trial routes of T-033 and the existing visitor and message routes.

**Requirements covered.**
- `R-UI-03` — `/try`: notice, upload, per-file status, page budget meter, chat.
- `R-SBX-04` — the status of each file, the page budget used, and the reason of a rejected file.
- Also kept: `R-SBX-01` (the notice is accepted before a trial exists), `R-UI-06` (the trial notice is visible), D-011 (Turnstile before a visitor token), D-036 (EN/PT through `?lang=pt`).

**Read first.**
- `docs/decisions.md`: **D-038** (owner-free decisions for this task: configuration, new strings, reason mapping), D-036, D-037 point 8.
- `docs/spec/ui-brief.md` section 4 (layout of `/try`), section 2 (the chat panel) and section 7 (strings `try.*`).
- `docs/tasks/T-033-sandbox-api.md`, Spec points 3, 5, 6 and 8 (routes, bodies, reason codes, why a fresh visitor token).
- `apps/web/app/(main)/page.tsx` (page with `?lang`), `apps/web/app/(main)/embed/[key]/page.tsx` and `apps/web/lib/embed-config.ts` (runtime configuration), `apps/web/components/embed-chat.tsx`, `apps/web/lib/turnstile.ts`, `apps/web/lib/site-strings.ts`, `apps/web/components/site-shell.tsx`, `apps/web/playwright.config.ts`, `apps/web/tests/embed.spec.ts` (Turnstile stub).

**Freeze.** The T-029 clinic evaluation runs today, 2026-12-11, at 18:20. Nothing under `apps/api/` changes in this task.

**What to build.**

1. **Configuration** (D-038 point 1). New `apps/web/lib/try-config.ts` with `parseTryConfig()`, read at request time like `parseEmbedConfig()`: `SBX_MAX_FILES`, `SBX_MAX_FILE_MB`, `SBX_MAX_PAGES_PER_FILE`, `SBX_MAX_PAGES_TOTAL`, `SBX_MAX_CHARS_PER_PAGE`, `SBX_TTL_HOURS`. Each must be a positive integer written in decimal digits; a missing or invalid value throws an `Error` that names the key and not the value. No default in code. Add the six keys to `apps/web/.env.example` (one comment line each, with the default of architecture section 9) and to the `web` service of `docker-compose.yml` with the same defaults as the `api` service (`${SBX_MAX_FILES:-5}` and so on).

2. **Route** `apps/web/app/(main)/try/page.tsx`. Same pattern as the embed page: `connection()`, then `parseEmbedConfig()` and `parseTryConfig()`, `?lang` through `resolveSiteLang`, inside `SiteShell`. It renders a client component `apps/web/components/try-page.tsx`. Strings `try.*` of ui-brief section 7 and D-038 point 2 go in `lib/site-strings.ts`, English and Portuguese. Numbers in the texts are written as plain digits, with no thousands separator (`5000`).

3. **Notice** (ui-brief 4.1). Heading `try.title`, text `try.notice` with `{hours}` = `SBX_TTL_HOURS`, a checkbox labelled `try.accept`, a button `try.start` disabled until the box is ticked. Nothing else of the page (upload, files, chat) is shown before a trial exists.

4. **Start** (D-037 point 8, T-033 point 8). On `try.start`:
   1. Always get a **new** visitor token, even when one is stored: run Turnstile with `TURNSTILE_SITE_KEY`, then `POST /v1/visitors` with `{"turnstile_token": …}`. Store the new token with `setStoredVisitorToken` (the chat reuses it).
   2. `POST /v1/sandboxes` with `Authorization: Bearer <new token>` and the body exactly `{"accept_notice": true, "locale": "<en|pt>"}`, the page language.
   3. On `201`, keep the trial key and `expires_at` in page state and load the status (point 6). Any failure in steps 1 and 2: show `try.error`, keep the notice, and let the visitor press Start again.
   Reuse `lib/turnstile.ts`. If you move the Turnstile and visitor-token code out of `embed-chat.tsx` to share it, the widget's behavior and its tests must not change.

5. **Upload** (ui-brief 4.2). A drop zone that also opens the file picker: an `<input type="file" multiple accept=".pdf,application/pdf">` whose accessible name is `try.drop`; dropping files on the zone does the same as choosing them. Under it, `try.limits` filled from the configuration. Files are sent **one at a time** in the order chosen (never two requests in flight from the page):
   - A file larger than `SBX_MAX_FILE_MB × 1024 × 1024` bytes is rejected by the page with reason `file_too_large` and **no request** is sent.
   - Otherwise `POST /v1/sandboxes/{key}/documents`, multipart, one part named `file` (with the file name), `Authorization: Bearer <token>`.
   - `201`: the file is now a stored document; reload the status.
   - Any other answer: a rejected row with the file's name and the reason from the JSON body `{"reason": "<code>"}` (D-038 point 3); a body that is not JSON or has no `reason` uses the generic reason. `401` and `404` are handled by point 8 instead.
   - While a file waits for an earlier one it shows `try.status.waiting`; while its request is in flight, `try.status.reading`.

6. **Files and budget** (ui-brief 4.3, `R-SBX-04`). From `GET /v1/sandboxes/{key}` with the token:
   - **Page budget meter**: an element with `role="progressbar"`, accessible name `try.pages`, `aria-valuemin="0"`, `aria-valuenow` = `budget.pages.used`, `aria-valuemax` = `budget.pages.max`, and the visible text `try.pages.value` with those two numbers.
   - **Files**: label `try.files` with `try.pages.value` filled from `budget.files.used` and `budget.files.max`; and `try.expires` with `{hours}` = the hours left until `expires_at`, rounded up, never below 0.
   - **One row per file** in a list (`<ul>`/`<li>` or `role="list"`/`role="listitem"`) whose accessible name is `try.files`: the stored documents from `files` (title and status) in the API's order, then the rows of point 5 that are rejected, waiting or reading. Status text: `pending` → `try.status.waiting`, `processing` → `try.status.reading`, `ready` → `try.status.ready` with `{pages}` = `page_count`, `failed` → `try.status.rejected` with the reason of `failure_reason` (D-038 point 3). Rejected rows from point 5 also use `try.status.rejected`.
   - File names and reasons are rendered as text, never as HTML.
   - **Polling**: while any stored file is `pending` or `processing`, reload the status every `TRY_POLL_MS` milliseconds (named constant in `try-page.tsx`, 2000, D-038 point 4); stop when none is, and when the page unmounts.

7. **Chat** (ui-brief 4.4). Once at least one stored file is `ready`, render the widget's chat panel inline: `EmbedChat` with `assistantKey` = the trial key, the same `TURNSTILE_SITE_KEY` and `QUESTION_MAX_CHARS`. Add two optional props to `EmbedChat`, off by default so the widget is unchanged: `inline` (no close button, and Escape does not post `crosscheck:close`) and `emptyText` (shown when the panel is ready, has no turns and no suggested questions). The page passes `inline` and `emptyText = try.chat.empty`. Suggested questions are not shown (a trial has none). Before a file is ready there is no question box.

8. **Lost trial.** If the status or an upload answers `401` or `404` (the token expired, or the trial expired or was deleted), stop polling, show `try.lost`, and show the notice again so the visitor can start a new trial.

9. **Layout.** Four parts top to bottom; at 1024 px and wider the chat sits to the right of parts 2 and 3 (ui-brief 4). Use the existing components (`Button`, `Card`) and theme variables; no new dependency.

**Acceptance tests.** Committed on the branch by the writer before implementation. All in `apps/web/tests/try.spec.ts`; every `/v1` call and the Turnstile script are answered in the browser (`page.route`), US$ 0. `playwright.config.ts` gives the web server non-default `SBX_*` values, so the tests prove they come from configuration.
- `the notice comes first and Start needs the box ticked` — `R-UI-03`, `R-SBX-01`, `R-UI-06`: notice with the configured hours; Start disabled until ticked; no upload or chat before a trial.
- `start asks for a new visitor token and creates the trial with it` — D-037 point 8: a stored old token is not used; `POST /v1/sandboxes` gets the new token and the exact body; the new token is stored.
- `the Portuguese page creates a Portuguese trial` — D-036: `?lang=pt` shows Portuguese strings and sends `locale: "pt"`.
- `a start that fails shows an error and can be retried` — point 4.3.
- `limits under the drop zone come from configuration` — ui-brief 4.2.
- `uploads go one at a time with the token and show each file status` — `R-SBX-04`: multipart with the token, never two uploads in flight, rows `Waiting`, `Reading…`, `Ready · N pages`, budget meter and files line from the API, hours left.
- `a rejected file shows its reason` — `R-SBX-04`, D-038 point 3: each reason code gets its text, configured numbers filled in; unknown code and non-JSON body get the generic reason.
- `a file over the size limit is rejected without a request` — point 5.
- `a file the worker failed shows as rejected` — `failure_reason` mapped.
- `the status is polled until no file is waiting or reading` — point 6.
- `the chat appears once a file is ready and asks the trial` — point 7: empty text, no close button, question sent to `/v1/assistants/<trial key>/messages` with the trial token.
- `a lost trial asks to start again` — point 8.
- `file names are shown as text` — a name with HTML is not rendered as HTML.

**Verification.** From `apps/web`:
- `npm ci` — clean.
- `npm run lint`, `npm run typecheck`, `npm run build` — clean.
- `npm run test:e2e` — all pass (the T-030, T-031 and T-032 tests included).
- `git diff main...HEAD -- apps/web/tests/try.spec.ts apps/web/playwright.config.ts` shows only the writer's commit.

**Out of scope.**
- Any change under `apps/api/` (freeze above). If the page needs something the API does not give, stop and say so in the Spec check.
- `<html lang>` on Portuguese pages and the 404 page (T-035); per-IP limits (T-040); cleanup of trials (T-043).
- Keeping the trial across a page reload (the trial stays on the server until it expires; the page forgets it).
- Retrying a `busy` upload automatically; resuming a trial from another tab.
- A live test against the real API or any provider.

**Answers to the spec check (writer, 2026-12-11).** These are part of the spec; numbers follow the Spec check below.

1. Leave `SiteShell` unchanged. D-036 point 1 (an owner decision) says the switch links to `/` and `/?lang=pt`; changing that is the owner's call, not this task's. The writer records it as a question for the owner.
2. (a) Once a trial exists, keep `try.title` and `try.notice` visible above parts 2 to 4 (`R-UI-06`); hide only the `try.accept` checkbox and the `try.start` button. (b) On a lost trial (point 8), hide upload, files and chat, forget the trial key, and show the checkbox **unticked** with `try.start` disabled: each new trial needs a fresh acceptance (`R-SBX-01`).

## Spec check (implementer, before any code)

Checked against `docs/spec/requirements.md` (`R-UI-03`, `R-SBX-01`, `R-SBX-04`, `R-UI-06`, `R-OPS-04`), `docs/spec/architecture.md` (sections 2, 6, 8, 9), `docs/decisions.md` (D-011, D-019, D-036, D-037 point 8, D-038), `docs/spec/ui-brief.md` (sections 1, 2, 3, 4, 6, 7), `docs/tasks/T-033-sandbox-api.md`, `apps/api/app/main.py`, the existing `apps/web/` files, `docker-compose.yml`, `apps/web/playwright.config.ts`, `apps/web/tests/try.spec.ts`, and the Next.js 16.5.0 `connection` guide. Nothing under `apps/api/` is needed (freeze respected), all strings and reason mappings align across `ui-brief.md`, D-038, and `try.spec.ts`, and no bug was found in the acceptance tests.

Two questions before coding:

1. **`SiteShell` EN/PT switch target on `/try` (`apps/web/components/site-shell.tsx:71-85`, D-036, Spec point 2).** `SiteShell` currently hardcodes the header `EN` and `PT` switch links to `/` and `/?lang=pt` (matching D-036 point 1's wording from T-032). On `/try`, clicking `PT` or `EN` in the header would therefore navigate back to the home page instead of toggling `/try` and `/try?lang=pt`. Confirm whether `SiteShell` should stay unchanged (linking to `/` and `/?lang=pt`) or accept an optional `path` prop (default `"/"`) so `/try` switches between `/try` and `/try?lang=pt` (leaving `/` unchanged).
2. **Part 1 (Notice) while a trial is active, and state on a lost trial (Spec points 3, 8, 9; `R-UI-06`; `ui-brief.md` section 4).** Point 3 hides upload/files/chat before a trial exists, point 8 says on `401`/`404` to "show `try.lost`, and show the notice again so the visitor can start a new trial", and point 9 + `ui-brief.md` section 4 describe four parts top to bottom while `R-UI-06` requires the trial notice to stay visible. Confirm:
   - *(a)* Once a trial is active, should Part 1 keep `try.title` and `try.notice` visible above parts 2–4 (hiding only the `try.accept` checkbox and `try.start` button), or hide `try.notice` too (keeping only `try.title`) until a trial is lost?
   - *(b)* On a lost trial (point 8), should upload/files/chat be hidden again and `try.accept` reset to unchecked (requiring a fresh tick before starting a new trial), or stay checked?

## Handoff (implementer)

**What changed.**
- `apps/web/lib/try-config.ts` (new): added `TryRuntimeConfig` and `parseTryConfig(env)` reading `SBX_MAX_FILES`, `SBX_MAX_FILE_MB`, `SBX_MAX_PAGES_PER_FILE`, `SBX_MAX_PAGES_TOTAL`, `SBX_MAX_CHARS_PER_PAGE`, and `SBX_TTL_HOURS` as required positive decimal integers with no code defaults; logs and throws an `Error` naming only the key (never the value) on missing or invalid input (D-038 point 1).
- `apps/web/.env.example`, `docker-compose.yml`: added all six `SBX_*` keys empty with one-line architecture section 9 default comments in `apps/web/.env.example`, and passed `${SBX_*:-default}` (matching the `api` service defaults) to `services.web.environment` in `docker-compose.yml`.
- `apps/web/lib/site-strings.ts`: added all 29 `try.*` keys (EN and PT) from `docs/spec/ui-brief.md` section 7 and D-038 point 2.
- `apps/web/lib/try-helpers.ts` (new): added payload guards (`isSandboxCreateResponse`, `isSandboxStatus`, `extractReasonCode`), localized API/worker reason mapping (`formatTryReason`, D-038 point 3, plain digits without thousands separators, safe `switch` fallback to `try.reason.other`), and `hoursLeft` (rounded up, clamped to `>= 0`).
- `apps/web/lib/turnstile.ts`: added shared `runTurnstileChallenge(container, sitekey)` and `createVisitorToken(turnstileToken)` (calling `POST /v1/visitors` and storing with `setStoredVisitorToken`).
- `apps/web/app/globals.css`: added `--state-ready` (`#166534` light / `#4ade80` dark, WCAG AA on card/background) for the `Ready` status line (`ui-brief.md` section 6).
- `apps/web/components/embed-chat.tsx`: reused `runTurnstileChallenge` and `createVisitorToken` from `lib/turnstile.ts`; added optional `inline` and `emptyText` props (off/unset by default so `/embed/<key>` is unchanged). When `inline` is true, renders in-flow instead of `fixed inset-0`, omits the Close button, skips the Escape `crosscheck:close` listener and mount auto-focus, and uses `<h2>`/`<h3>` to keep a single `<h1>` on `/try`. When ready with no turns and no suggested questions, displays `emptyText`.
- `apps/web/components/try-page.tsx` (new): client component implementing Parts 1–4 of `/try`:
  - Part 1: `try.title` and `try.notice` (`{hours}` from `SBX_TTL_HOURS`) stay visible while active; `try.accept` checkbox and `try.start` button (disabled until ticked) hide once a trial starts (Spec Answer 2a). Start always gets a fresh visitor token via Turnstile + `POST /v1/visitors`, then calls `POST /v1/sandboxes` with `{"accept_notice": true, "locale": "<en|pt>"}`; any failure shows `try.error` and allows immediate retry.
  - Part 2: accessible drop zone + `<input type="file" multiple accept=".pdf,application/pdf">` labelled `try.drop` supporting both file picker and drag-and-drop, with `try.limits` under it; sequential single-in-flight upload queue rejecting files over `SBX_MAX_FILE_MB × 1024 × 1024` bytes client-side (`file_too_large`, zero request), showing `Waiting` / `Reading…`, reloading status on `201`, and mapping any other non-`401`/`404` status (JSON `reason`, missing `reason`, non-JSON, or network error) to a rejected row.
  - Part 3: `role="progressbar"` (`try.pages`, `aria-valuemin="0"`, `aria-valuenow`/`aria-valuemax` from API `budget.pages`), `try.files` count from API `budget.files`, `try.expires` (`hoursLeft`), and `<ul role="list" aria-label={try.files}>` showing stored files in API order followed by local rows, all rendered strictly as text; polls every `TRY_POLL_MS` (`2000`, D-038 point 4) while any stored file is `pending` or `processing` and stops when settled, lost, or unmounted.
  - Part 4: mounts `<EmbedChat inline emptyText={try.chat.empty} />` once at least one stored file is `ready`, stacked below Part 3 under 1024 px and placed to the right of Parts 2–3 at `>= 1024 px`.
  - Lost trial (`401`/`404` on status or upload): stops polling and queued uploads, clears trial state, hides Parts 2–4, resets `try.accept` to unticked (`try.start` disabled), and displays `try.lost` (Spec Answer 2b).
- `apps/web/app/(main)/try/page.tsx` (new): Server Component calling `await connection()`, `parseEmbedConfig()`, `parseTryConfig()`, and `resolveSiteLang(params.lang)` inside `<Suspense>` and `SiteShell`, rendering `<TryPage />`.
- New implementer tests (leaving `apps/web/tests/try.spec.ts` and `apps/web/playwright.config.ts` untouched):
  - `apps/web/tests/try-unit.spec.ts` (11 unit tests): `parseTryConfig` valid trimmed inputs and missing/invalid rejection across all 6 keys without leaking values, `.env.example` and `docker-compose.yml` key checks, Portuguese and fallback/prototype-key `formatTryReason`, `hoursLeft` edge cases, and `extractReasonCode` / payload type guards.
  - `apps/web/tests/try-details.spec.ts` (4 browser tests): active notice visibility + lost-trial checkbox reset and fresh restart, failed `POST /v1/visitors` retry, drag-and-drop upload, and inline chat Escape suppression + responsive layout at 360 px, 1024 px, and 1440 px with zero horizontal overflow.

**Verification output.**
- Ports `3100` and `3101` verified free before and after E2E runs (`Get-NetTCPConnection -LocalPort 3100,3101` returned no bindings).
- From `apps/web`: `npm ci --dry-run` (no dependency change; `package.json` and `package-lock.json` untouched; full `npm ci` was not run inside the offline sandbox to avoid deleting `node_modules` without network access):
  ```
  up to date in 2s

  141 packages are looking for funding
    run `npm fund` for details
  ```
- From `apps/web`: `npm run lint`, `npm run typecheck`, `npm run build` (all exit 0):
  ```
  > web@0.1.0 lint
  > eslint

  > web@0.1.0 typecheck
  > next typegen && tsc --noEmit

  Generating route types...
  ✓ Types generated successfully

  > web@0.1.0 build
  > next build

  ▲ Next.js 16.5.0 (Turbopack)
  ✓ Running next.config.ts took 51ms
  - Cache Components enabled
  - Partial Prefetching enabled

    Creating an optimized production build ...
  ✓ Compiled successfully in 857ms
    Running TypeScript ...
    Finished TypeScript in 2.0s ...
    Collecting page data using 8 workers ...
  ✓ Generating static pages using 8 workers (7/7) in 331ms
    Finalizing page optimization ...

  Route (app)
  ┌ ◐ /
  ├ ○ /_not-found
  ├ ○ /demo/aviation
  ├ ○ /demo/clinic
  ├   /embed/[key]
  │ └ ◐ /embed/[key]
  └ ◐ /try

  ƒ Proxy (Middleware)
  ```
- From `apps/web`: `$env:NO_PROXY='127.0.0.1,localhost'; $env:no_proxy='127.0.0.1,localhost'; npm run test:e2e` against the unmodified `playwright.config.ts` — all **115/115 tests passed** (all 14 acceptance tests in `tests/try.spec.ts`, 15 new tests in `tests/try-unit.spec.ts` and `tests/try-details.spec.ts`, and all 86 T-030/T-031/T-032 tests) before the known Windows-sandbox Playwright `webServer` teardown hang (task stopped cleanly and ports verified free):
  ```
  > web@0.1.0 test:e2e
  > playwright test

  Running 115 tests using 6 workers

    ok  11 [chromium] › tests\try-unit.spec.ts:50:1 › parseTryConfig reads valid trimmed positive integers for all six keys (4ms)
    ...
    ok  17 [chromium] › tests\try.spec.ts:266:1 › the notice comes first and Start needs the box ticked (1.1s)
    ok  32 [chromium] › tests\try.spec.ts:284:1 › start asks for a new visitor token and creates the trial with it (1.3s)
    ok  34 [chromium] › tests\try.spec.ts:298:1 › the Portuguese page creates a Portuguese trial (1.3s)
    ok   4 [chromium] › tests\try-details.spec.ts:160:1 › notice stays visible while active, hides accept/start, and lost trial resets checkbox for a fresh start (4.6s)
    ok  42 [chromium] › tests\try-details.spec.ts:203:1 › failed POST /v1/visitors shows try.error and lets the visitor retry (1.8s)
    ok  41 [chromium] › tests\try.spec.ts:310:1 › a start that fails shows an error and can be retried (2.3s)
    ok  50 [chromium] › tests\try.spec.ts:329:1 › limits under the drop zone come from configuration (1.8s)
    ok  49 [chromium] › tests\try-details.spec.ts:215:1 › dropping a PDF onto the drop zone uploads it like choosing files (2.1s)
    ok  56 [chromium] › tests\try-details.spec.ts:232:1 › inline chat does not post crosscheck:close on Escape and sits to the right at 1024 px and 1440 px (2.3s)
    ok  55 [chromium] › tests\try.spec.ts:335:1 › uploads go one at a time with the token and show each file status (4.6s)
    ok  65 [chromium] › tests\try.spec.ts:393:1 › a rejected file shows its reason (1.9s)
    ok  73 [chromium] › tests\try.spec.ts:407:1 › a file over the size limit is rejected without a request (2.0s)
    ok  78 [chromium] › tests\try.spec.ts:417:1 › a file the worker failed shows as rejected (927ms)
    ...
    ok 109 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 360 px the panel fills the frame with no horizontal scroll (698ms)
    ok 110 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 400 px the panel fills the frame with no horizontal scroll (650ms)
    ok 111 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 1440 px the panel fills the frame with no horizontal scroll (642ms)
    ok  82 [chromium] › tests\try.spec.ts:434:1 › the status is polled until no file is waiting or reading (10.5s)
    ok 112 [chromium] › tests\try.spec.ts:452:1 › the chat appears once a file is ready and asks the trial (649ms)
    ok 113 [chromium] › tests\try.spec.ts:472:1 › a lost trial asks to start again (7.9s)
    ok 114 [chromium] › tests\try.spec.ts:485:1 › an upload refused with 401 also asks to start again (566ms)
    ok 115 [chromium] › tests\try.spec.ts:494:1 › file names are shown as text (597ms)
  ```
- Standalone production server probe (`apps/web/.next/standalone/server.js` on port `3199`, started and stopped in one command):
  ```
  OK_PROBE {"results":[{"path":"/try","status":200,"hasEnTitle":true,"hasPtTitle":false,"hasEnNotice12":true,"hasPtNotice12":false,"hasPtWrapper":false},{"path":"/try?lang=pt","status":200,"hasEnTitle":false,"hasPtTitle":true,"hasEnNotice12":false,"hasPtNotice12":true,"hasPtWrapper":true},{"path":"/try?lang=xx","status":200,"hasEnTitle":true,"hasPtTitle":false,"hasEnNotice12":true,"hasPtNotice12":false,"hasPtWrapper":false}],"stderr":""}
  MISSING_PROBE {"status":200,"hasEnTitle":false,"loggedKey":true}
  ```
- Guarded diff check (`git diff main...HEAD --stat -- apps/web/tests/try.spec.ts apps/web/playwright.config.ts` and `git diff -- apps/web/tests/try.spec.ts apps/web/playwright.config.ts apps/api/ apps/web/components/site-shell.tsx apps/web/package.json apps/web/package-lock.json docs/spec/ docs/decisions.md docs/PLAN.md`):
  ```
   apps/web/playwright.config.ts |   8 +
   apps/web/tests/try.spec.ts    | 503 ++++++++++++++++++++++++++++++++++++++++++
   2 files changed, 511 insertions(+)
  ```
  Only the writer's commit touches `try.spec.ts` and `playwright.config.ts`; working-tree diff on all guarded files and `apps/api/` is empty.

**Deviations from the spec.**
None. (`npm ci` was verified with `npm ci --dry-run` inside the offline sandbox rather than deleting `node_modules` without network; `package.json` and `package-lock.json` are unchanged.)

**Notes.**
1. `SiteShell` was left unchanged per Spec Answer 1; header EN/PT links continue pointing to `/` and `/?lang=pt` until the owner decides otherwise.
2. In `EmbedChat`, `runTurnstileChallenge` now cleans up via `api.remove` + fresh `api.render` instead of reusing a widget id with `api.reset`, avoiding stale callback collisions if Turnstile runs in both `TryPage` and `EmbedChat` on the same page. All 86 pre-existing widget/embed/home tests pass unchanged.
3. With `cacheComponents: true`, missing `SBX_*` env vars on `/try` log the missing key name on the server and fall back to the Next.js error boundary with HTTP 200, matching `/embed/[key]` (noted in `docs/PLAN.md`).
4. Nothing under `apps/api/` was modified (T-029 clinic evaluation freeze respected).

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-UI-03` | | |
| `R-SBX-04` | | |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**

**Verdict.**
