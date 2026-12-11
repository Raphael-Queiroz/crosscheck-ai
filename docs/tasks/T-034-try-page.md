# T-034 — `/try` page

- **Status:** in-progress (implementation)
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

**What changed.** Files and a line on each.

**Verification output.** The tail of the real output of each command.

**Deviations from the spec.** Or `None`.

**Notes.** Ideas, risks, anything the reviewer should look at first.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-UI-03` | | |
| `R-SBX-04` | | |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**

**Verdict.**
