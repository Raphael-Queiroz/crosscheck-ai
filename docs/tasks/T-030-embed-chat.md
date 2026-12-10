# T-030 — Embed page and chat interface

- **Status:** ready-for-review
- **Milestone:** M3
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-030-embed-chat`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The web app serves `/embed/<key>`: the widget panel that gets a visitor token through Turnstile, asks questions, and shows every outcome of the messages route, with source cards. The web server forwards `/v1/*` to the API, so the panel and the source links work on the web app's own origin.

**Requirements covered.**
- `R-WID-05`: the panel content at 360 px, 400 px (the panel on a wide screen) and 1440 px. The rule "full screen below 480 px" sizes the iframe, which `widget.js` creates: that part is T-031.
- `R-WID-06`
- `R-ANS-07`
- Also built here, from `docs/spec/ui-brief.md` (approved by the owner, T-005): the widget states of section 2 for every outcome (`R-ANS-03`, `R-ANS-04`, `R-ANS-06`, `R-ABU-06`, `R-ABU-08`, `R-ABU-09` as display only), and the visitor token flow of D-007 and D-019.

**Read first.**
- `docs/spec/ui-brief.md`: sections 2, 3, 6 and 7 (the strings are binding, in English and Portuguese).
- `docs/spec/architecture.md`: section 2 (the web server forwards `/v1/*`), section 5 (response payload), section 6 (routes, visitor token).
- `docs/decisions.md`: D-003 (no streaming), D-007, D-019, D-025 point 3, D-026 point 4 (source urls carry `?t=`).
- `apps/api/app/main.py`: `VisitorRequest`, `VisitorResponse`, `AssistantConfig`, `MessageRequest`, `MessageResponse`. `GET /v1/assistants/{key}` also requires the visitor token.
- `apps/web/AGENTS.md` if present, and the Next.js 16 docs in `apps/web/node_modules/next/dist/docs/` (Proxy: `app/getting-started/proxy.md`; this version renamed Middleware to Proxy).
- The acceptance tests below: they fix the selectors, the storage key and the strings.

**What to build.**

1. **Forwarding `/v1/*`.** Requests to `/v1/*` on the web server go to `API_URL` + the same path and query string, with method, headers (`Authorization`, `Range` included), body, status code and response headers passed through. `API_URL` is read when the server runs, not when it is built: the Docker image is built without it (see `apps/web/lib/health.ts`). Suggested mechanism: `apps/web/proxy.ts` with `NextResponse.rewrite` to the external URL, matcher `/v1/:path*`. Nothing else is forwarded.

2. **Page `apps/web/app/embed/[key]/page.tsx`.** A server part reads `TURNSTILE_SITE_KEY` and `QUESTION_MAX_CHARS` from the environment at request time (after `await connection()`, as `lib/health.ts` does) and passes them to a client component. If either is missing, or `QUESTION_MAX_CHARS` is not a positive integer, the page fails with a server error and logs the key name; there is no default in code. The key comes from the URL and is passed to the API as it is.

3. **Visitor token.** Stored in `localStorage` under `crosscheck.visitor_token`, never in a cookie.
   - No stored token: load `https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit`, call `turnstile.render(container, { sitekey, callback })`, then `POST /v1/visitors` with `{"turnstile_token": <token>}`, store `visitor_token`.
   - Every `/v1/assistants/...` request sends `Authorization: Bearer <token>`.
   - A `401` on any of them: remove the stored token, get a new one as above (render again or `turnstile.reset`), and retry that request once. A new token is a new visitor, and the API answers `404` to another visitor's conversation, so replacing the token also clears the conversation id: a retried question is sent without `conversation_id` and starts a new conversation (spec check, point 3). A second `401`, or a failed `POST /v1/visitors`, shows the error state.
   - When Turnstile shows a visible challenge, it appears in place of the suggestions (ui-brief 2.2).

4. **Config.** `GET /v1/assistants/<key>`. `locale` `"pt"` selects the Portuguese strings of ui-brief section 7, any other value the English ones. `name` fills `{name}`. `notices` are not shown in the panel (the demo pages show them, T-032). An unknown key (`404`) or another failure shows the error state.

5. **Panel.** One root element with `data-testid="panel"` that fills the viewport exactly (the iframe in real use), header with `widget.title`, `widget.intro` and a Close button (`widget.close`), a scrolling list of turns, and the input row at the bottom.
   - Empty state: `widget.suggestions` and one button per suggested question; a click sends that question.
   - Input: a text box with `widget.placeholder`, a Send button (`widget.send`), and the counter `widget.counter` with `{max}` = `QUESTION_MAX_CHARS`. Send is disabled when the question is blank after trimming or longer than the maximum (counted in characters, as the API does, D-025). Enter sends; Shift+Enter adds a new line.
   - Each turn shows the question after `widget.you`.
   - `POST /v1/assistants/<key>/messages` body: `{"question": ...}` for the first question of the panel, then `{"question": ..., "conversation_id": <from the last response>}`. Every `200` response sets the conversation id, `outcome: "error"` included: the API stores that turn in the conversation it names (spec check, point 2). The conversation id lives in memory only.
   - Close and Esc both post `{ type: "crosscheck:close" }` to `window.parent` with target origin `"*"` (the message carries no data). `widget.js` (T-031) will listen for it.
   - Focus: every control reachable by keyboard with a visible focus ring; the input gets focus once the panel is ready.

6. **Working state (`R-WID-06`).** While the messages request is pending: an element with `data-testid="working"` and `role="status"` that contains `widget.working`, `widget.step.search` and `widget.step.check`, as a fixed list with one loading indicator (ui-brief 2.3: no timer, nothing ticked off). It goes away when the response arrives. Send is disabled while it is shown.

7. **Outcomes** (ui-brief 2.4 to 2.8, strings of section 7):
   - `answered`: each statement, followed by the numbers of its sources as `[n]`; each `[n]` links to its card in the same turn, and following it scrolls to that card and highlights it. Then `widget.sources` and one source card per source. Then the usage line.
   - `partially_verified`: as `answered`, with `widget.partial` above the statements.
   - `refused_no_evidence` and `refused_unverified`: `widget.refused`; if `related` is not empty, `widget.related` and one link per item, text `<title> · <source.page>`, to its `url` in a new tab. No statement, no source card.
   - `limit_reached`: `widget.limit` and a link `widget.limit.home` to the home page of the web app (`/`) in a new tab (the video does not exist yet, so `widget.limit.video_hint` and `widget.limit.video` are not shown). The input is disabled and shows `widget.limit.paused` as its placeholder; Send is disabled.
   - `error` in a `200` response, any other status, or a network failure: `widget.error` and a Try again button (`widget.retry`) that sends the same question again; the question is put back in the input.
   - Usage line, under `answered`, `partially_verified` and refusals: `widget.usage`, or `widget.usage.free` when `cost_usd` is 0. `{seconds}` is `latency_ms / 1000` with one decimal; `{tokens}` is `tokens_in + tokens_out` (a `null` counts as 0; when both are `null` the tokens part is left out); numbers use the locale's separators (`en-US`: `1.8`, `3,160`; `pt-BR`: `1,8`, `3.160`); a non-zero `{cost}` has up to 6 decimals without trailing zeros.

8. **Source card (`R-ANS-07`, ui-brief section 3).** One element with `data-testid="source-card"` per source, in payload order: the number `n`, the title, `source.page`, the quote in quotation marks in the text face, italic, with a left rule, `source.revision` (left out when `revision` is `null`), and a link `source.open` to `url` with `target="_blank"` and `rel="noopener noreferrer"`. The `url` is used exactly as the API sends it (relative, with `?t=` and `#page=`). A quote longer than three lines is cut, with a `source.more` button that shows the rest.

9. **Text only.** Every value from the payload or the config (statements, titles, quotes, names, suggested questions) is rendered as text through React. No `dangerouslySetInnerHTML`, no Markdown in this task (bold and lists are T-044). Source and related links are built only from `url`.

10. **Layout (`R-WID-05`).** The panel fills the viewport at any width; long unbroken words wrap (no horizontal scroll at 360, 400 and 1440 px); the input row stays inside the viewport. Light and dark follow the system setting from the same tokens (ui-brief section 6); colors meet WCAG AA in both.

11. **Components.** shadcn/ui (architecture section 1) on Tailwind CSS v4: set them up with `shadcn init` and add only the components the panel uses. Keep the home page working. Allowed new runtime packages: those `shadcn init` and `shadcn add` install (`tailwindcss`, `@tailwindcss/postcss`, `class-variance-authority`, `clsx`, `tailwind-merge`, `lucide-react`, `tw-animate-css`, `radix-ui` or `@radix-ui/*`). List each package you add with its license in the Handoff; if a license is not MIT, BSD, Apache-2.0, ISC or PostgreSQL, stop and say so. No font package and no `next/font/google` (it downloads at build time); the system font stack stays.

12. **Configuration.** `TURNSTILE_SITE_KEY` (new, public site key) and `QUESTION_MAX_CHARS` (existing) reach the `web` service in `docker-compose.yml`: `TURNSTILE_SITE_KEY: ${TURNSTILE_SITE_KEY:-1x00000000000000000000AA}` (Cloudflare's always-pass test site key, development only) and `QUESTION_MAX_CHARS: ${QUESTION_MAX_CHARS:-500}`. Add `TURNSTILE_SITE_KEY` with a comment to the root `.env.example`, and `TURNSTILE_SITE_KEY` and `QUESTION_MAX_CHARS` (default 500, architecture section 9), each with a comment, to `apps/web/.env.example` (spec check, point 4). Do not touch `docker-compose.prod.yml`. Keep `apps/api/tests/test_env_example.py` passing.

**Acceptance tests.** Committed on the branch by the writer before implementation. They run with `npm run test:e2e` (Playwright, `apps/web/playwright.config.ts`): `next dev` on port 3100 with `QUESTION_MAX_CHARS=120`, and a fake API (`apps/web/tests/fake-api.mjs`) on port 3101 that echoes each request.
- `apps/web/tests/proxy.spec.ts` — `/v1` requests reach `API_URL` with method, path, query, `Authorization`, `Range`, body; status and headers come back (2 tests).
- `apps/web/tests/embed.spec.ts`:
  - Turnstile → `POST /v1/visitors` → token stored and sent; a stored token skips Turnstile; a `401` gets a new token and retries once.
  - Suggested questions shown and sent on click; counter `n / 120` and Send disabled when blank or over the limit; the second question carries `conversation_id`.
  - `R-WID-06`: both steps and `widget.working` in a `role="status"` element while waiting, in English and in Portuguese; gone after the answer.
  - `R-ANS-07`: two source cards with title, page, quote, revision (none when `null`), Open PDF link to the exact `url` in a new tab; `[1]` and `[2]` in the answer.
  - Usage line `1.8 s · 3,160 tokens · free`; model text with HTML tags shown as inert text.
  - `partially_verified`, both refusals with related links, `limit_reached` with the input disabled, `error` outcome and HTTP 500 with Try again.
  - Close and Esc post `crosscheck:close`.
  - A `401` on a question gets a new token and retries once without the old `conversation_id`.
  - `R-WID-05`: at 360×640, 400×640 and 1440×900 the panel fills the viewport, no horizontal scroll with 240-character words, input and Send inside the viewport.

Confirmed before implementation: `24 failed` (after the spec check answers; `23 failed` before) (the proxy answers `404`; `getByTestId('panel')` is not found because `/embed/<key>` does not exist). `npm run lint` and `npm run typecheck` pass with the tests in place.

**Verification.** From `apps/web`:
- `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build`: clean.
- `npm run test:e2e`: all pass. Chromium is already installed on this machine (`npx playwright install chromium` otherwise). If the sandbox stops the browser or the dev server, say so in the Handoff with the error; the reviewer runs it.
- From `apps/api`: `uv run --env-file ../../.env.test pytest tests/test_env_example.py`: passes.

**Out of scope.**
- `widget.js`, the launcher, iframe sizing and the full-screen rule below 480 px, `frame-ancestors` (T-031). The demo pages and their notices (T-032). The second-origin test (T-036).
- Markdown in answers (T-044); limits and counters (T-040, T-041).
- Any change to `apps/api` code, `apps/api/app/eval.py`, `apps/api/app/migrations/`, the database, `docs/spec/*` or `docs/decisions.md`.
- Any call to a real provider, the real API or Cloudflare from tests.

## Spec check (implementer, before any code)

1. **`R-WID-05` acceptance tests send a 249-character question while `QUESTION_MAX_CHARS=120` disables Send.** `apps/web/playwright.config.ts:38` sets `QUESTION_MAX_CHARS: "120"`, and spec item 5 plus `apps/web/tests/embed.spec.ts:244-246` require `Send` to be disabled whenever the question exceeds 120 characters. However, `apps/web/tests/embed.spec.ts:65` sets `LONG_WORD = "x".repeat(240)` and line 530 runs ``await ask(page, `Question ${LONG_WORD}`)`` (249 characters) across all three `R-WID-05` tests (360, 400 and 1440 px). Because `ask()` (`embed.spec.ts:162-165`) clicks `Send`, which is disabled at 249 > 120 characters, those three tests cannot pass as written (and the implementer cannot edit acceptance tests). Which fix should be applied?
   - **(a)** Keep `LONG_WORD` (240 chars) in the mocked `statements`, `title` and `quote`, and shorten the question sent at `embed.spec.ts:530` to fit within `QUESTION_MAX_CHARS=120` (for example `` `Question ${"x".repeat(100)}` ``, 109 chars, which is still far wider than 400 px if unwrapped), or
   - **(b)** Raise `QUESTION_MAX_CHARS` in `playwright.config.ts:38` (and the `120`/`121` assertions in `embed.spec.ts:237-246`) to at least 260 (still distinct from the 500 default).

2. **`conversation_id` on an `outcome: "error"` response.** Spec item 5 states that `POST /v1/assistants/<key>/messages` sends `{"question": ...}` for the first question, then `{"question": ..., "conversation_id": <from the last response>}`. The real API (`apps/api/app/main.py:278-341`) returns a `conversation_id` even when `outcome` is `"error"`, and `apps/web/tests/embed.spec.ts:469` returns `answered({ outcome: "error", ... })`, which includes `conversation_id: "11111111-1111-4111-8111-111111111111"`. Yet `embed.spec.ts:479` asserts that clicking `Try again` sends `{ question: "What about records?" }` without `conversation_id`. Which behavior is expected?
   - **(a)** Do not store or overwrite `conversation_id` from a response with `outcome === "error"` (leaving it unset if turn 1 errored, and keeping any earlier `conversation_id` if a later turn errored), matching `embed.spec.ts:479`, or
   - **(b)** Store `conversation_id` from every `200` response (including `outcome: "error"`) and update `embed.spec.ts:479`.

3. **Retrying `POST /v1/assistants/<key>/messages` after a `401` token refresh when `conversation_id` is set.** Spec item 3 states that on a `401` from any `/v1/assistants/...` request, the panel removes the stored token, gets a new one via Turnstile and `POST /v1/visitors`, and retries that request once. In `apps/api/app/main.py:142-146`, `POST /v1/visitors` always inserts a new `visitor` row with a new `visitor_id`; in `main.py:245-251`, `POST /v1/assistants/{key}/messages` checks `WHERE id = %s AND tenant_id = %s AND visitor_id = %s` and returns `404` if the conversation belongs to a different visitor. So if a token expires mid-session after turn 1 and the panel retries `POST /v1/assistants/<key>/messages` with the new token and the old `conversation_id`, the API will return `404`. Should the `401` refresh:
   - **(a)** Clear the in-memory `conversation_id` when replacing the visitor token so the retried `POST /v1/assistants/<key>/messages` omits `conversation_id` and starts a new conversation under the new visitor, or
   - **(b)** Keep the old `conversation_id` in the retry (accepting a `404` error state when a token expires mid-conversation)?

4. **`QUESTION_MAX_CHARS` in `apps/web/.env.example`.** Spec item 2 requires `/embed/<key>` to fail with a server error when either `TURNSTILE_SITE_KEY` or `QUESTION_MAX_CHARS` is missing ("there is no default in code"). Spec item 12 asks to add `TURNSTILE_SITE_KEY` to root `.env.example` (which already lists `QUESTION_MAX_CHARS=` on line 39) and to `apps/web/.env.example` (which currently lists only `API_URL=`). Should `QUESTION_MAX_CHARS=` also be added with a comment to `apps/web/.env.example` so running `npm run dev` from that file can load `/embed/<key>`?

**Writer's answers to the spec check (2026-12-09).** The Spec above is edited to match.
1. Option (a). The test bug was the writer's: the `R-WID-05` tests now send `Question ` plus 100 characters (within 120); the mocked statement, title and quote keep the 240-character word.
2. Option (b). Every `200` response sets the conversation id, `outcome: "error"` included. `embed.spec.ts` now expects the Try again request to carry it.
3. Option (a). Replacing the token clears the conversation id. New test: `a 401 on a question gets a new token and retries once without the old conversation id`.
4. Yes: `apps/web/.env.example` gets `QUESTION_MAX_CHARS` as well, with a comment.

## Handoff (implementer)

**What changed.**
- `apps/web/proxy.ts`: added Next.js 16 Proxy matching `/v1/:path*` that reads `API_URL` at request time and forwards `/v1/*` requests (method, path, query string, headers including `Authorization` and `Range`, body, status, and response headers) via `NextResponse.rewrite`, returning `502` and logging if `API_URL` is missing or invalid.
- `apps/web/lib/embed-config.ts`: added `parseEmbedConfig` to validate `TURNSTILE_SITE_KEY` (non-empty) and `QUESTION_MAX_CHARS` (strict positive safe integer) with no defaults in code, logging the key name and throwing on missing or invalid values.
- `apps/web/app/embed/[key]/page.tsx`: added the `/embed/[key]` Server Component page wrapped in `<Suspense>`, awaiting `connection()` and `params` so `TURNSTILE_SITE_KEY` and `QUESTION_MAX_CHARS` are read at request time and passed to `<EmbedChat>` alongside the URL `key`.
- `apps/web/lib/widget-strings.ts`: added API payload types, binding EN/PT strings from `docs/spec/ui-brief.md` section 7 (`locale === "pt"` selects Portuguese, any other value English), template interpolation, Unicode code-point character counting (`countChars`), locale-aware usage line formatting (`formatUsage`), and link scheme guard (`safeHref`).
- `apps/web/lib/turnstile.ts`: added `localStorage` helpers under `crosscheck.visitor_token` (never cookies) and a single-load explicit Turnstile script loader (`https://challenges.cloudflare.com/turnstile/v0/api.js?render=explicit`).
- `apps/web/components/source-card.tsx`: added the `SourceCard` component (`data-testid="source-card"`) rendering source number, title, page, italic quoted excerpt with left border rule and 3-line clamping with `source.more` toggle, optional revision (omitted when `null`), exact `Open PDF` link in a new tab, and jump highlight ring.
- `apps/web/components/embed-chat.tsx`: added the full-viewport `EmbedChat` panel (`data-testid="panel"`) implementing Turnstile + `POST /v1/visitors` visitor-token acquisition, single-retry `401` refresh (clearing the stored token and `conversation_id`), visible Turnstile challenge in place of suggestions, suggested questions empty state, character counter and `Enter` / `Shift+Enter` textarea input with auto-focus on ready, `R-WID-06` working state (`data-testid="working"`, `role="status"`), all outcomes (`answered`, `partially_verified`, `refused_no_evidence`, `refused_unverified`, `limit_reached`, `error` / HTTP / network error with `Try again` restoring the question), `[n]` citation jump and highlight within the same turn, and `Close` / `Esc` posting `{ type: "crosscheck:close" }` to `window.parent` with `"*"`.
- `apps/web/components/ui/{button,card,textarea}.tsx`, `apps/web/lib/utils.ts`, `apps/web/components.json`, `apps/web/postcss.config.mjs`, `apps/web/app/globals.css`, `apps/web/app/layout.tsx`: initialized Tailwind CSS v4 + shadcn/ui (`button`, `card`, `textarea`) with system-following light/dark CSS tokens (`@media (prefers-color-scheme: dark)`) verified >= 5.9:1 WCAG AA contrast, kept the system font stack (no font package, no `next/font/google`), and preserved the `/` home page status view.
- `docker-compose.yml`, `.env.example`, `apps/web/.env.example`: wired `TURNSTILE_SITE_KEY` (dev default `1x00000000000000000000AA`) and `QUESTION_MAX_CHARS` (dev default `500`) to `web` in `docker-compose.yml` and documented them with comments in both `.env.example` files.
- `apps/web/tests/embed-unit.spec.ts` and `apps/web/tests/embed-details.spec.ts`: added implementer unit and browser tests for `parseEmbedConfig`, `formatUsage` (PT/EN, paid non-zero cost, null tokens), `countChars`, `safeHref`, `[n]` citation highlight jump, 3-line quote clamping + `Show more`, input auto-focus + `Shift+Enter`/`Enter`, visible Turnstile challenge in place of suggestions, `POST /v1/visitors` error recovery, second-`401` stop on config and messages, unknown key `404`, and the `/` home page.

**Added npm packages and licenses (`apps/web/package.json`):**
- `tailwindcss` `4.3.5` (devDependency) — MIT
- `@tailwindcss/postcss` `4.3.5` (devDependency) — MIT
- `class-variance-authority` `0.7.1` — Apache-2.0
- `clsx` `2.1.1` — MIT
- `tailwind-merge` `3.7.3` — MIT
- `lucide-react` `1.89.0` — ISC
- `radix-ui` `1.8.4` — MIT
- `tw-animate-css` `1.4.0` — MIT

**Verification output.**
- From `apps/web`: `npm ci`, `npm run lint`, `npm run typecheck`, `npm run build` (all exit 0):
  ```
  added 430 packages, and audited 437 packages in 1m
  found 0 vulnerabilities

  > web@0.1.0 lint
  > eslint

  > web@0.1.0 typecheck
  > next typegen && tsc --noEmit
  Generating route types...
  ✓ Types generated successfully

  > web@0.1.0 build
  > next build
  ▲ Next.js 16.5.0 (Turbopack)
  ✓ Compiled successfully in 809ms
  ✓ Generating static pages using 5 workers (4/4) in 205ms
  Route (app)
  ┌ ◐ /
  ├ ○ /_not-found
  └   /embed/[key]
    └ ◐ /embed/[key]

  ƒ Proxy (Middleware)
  ```
- From `apps/web`: `npm run test:e2e`:
  - Plain `npm run test:e2e` inside the sandbox failed immediately during Playwright's `webServer` pre-check because the sandbox sets `HTTP_PROXY=http://127.0.0.1:61995` with empty `NO_PROXY`, causing Playwright's probe to `http://127.0.0.1:3101/ready` to hit the proxy:
    ```
    Error: http://127.0.0.1:3101/ready is already used, make sure that nothing is running on the port/url or set reuseExistingServer:true in config.webServer.
    ```
  - Re-running inside the sandbox with `$env:NO_PROXY = "127.0.0.1,localhost"; $env:no_proxy = "127.0.0.1,localhost"; npm run test:e2e` ran all 35 tests (all 24 acceptance tests in `proxy.spec.ts` + `embed.spec.ts` and all 11 implementer tests in `embed-unit.spec.ts` + `embed-details.spec.ts`), and all 35 passed before Playwright's `webServer` teardown hung inside the Windows sandbox (cancelled after 60s):
    ```
    Running 35 tests using 4 workers
      ok  1 [chromium] › tests\embed-unit.spec.ts:27:1 › parseEmbedConfig reads valid trimmed values (6ms)
      ...
      ok  4 [chromium] › tests\proxy.spec.ts:5:1 › forwards /v1 requests to the API with method, path, query, headers and body (171ms)
      ok  9 [chromium] › tests\proxy.spec.ts:23:1 › forwards GET requests without a body (45ms)
      ok  2 [chromium] › tests\embed.spec.ts:169:1 › without a stored token, runs Turnstile, stores the visitor token and loads the config with it (1.5s)
      ...
      ok 31 [chromium] › tests\embed.spec.ts:510:1 › an HTTP failure shows the error state (617ms)
      ok 32 [chromium] › tests\embed.spec.ts:521:1 › Close and Esc post crosscheck:close to the parent window (510ms)
      ok 33 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 360 px the panel fills the frame with no horizontal scroll (610ms)
      ok 34 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 400 px the panel fills the frame with no horizontal scroll (719ms)
      ok 35 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 1440 px the panel fills the frame with no horizontal scroll (580ms)
    ```
    The reviewer should run plain `npm run test:e2e` outside the sandbox to confirm clean process exit.
- From `apps/api`: `uv run --env-file ../../.env.test pytest tests/test_env_example.py` (exit 0):
  ```
  tests\test_env_example.py .                                              [100%]
  ============================== 1 passed in 1.89s ==============================
  ```

**Deviations from the spec.**
None.

**Notes.**
- `shadcn@4.24.1 init --base radix --preset nova` added `next/font/google` (`Geist`) to `app/layout.tsx` and installed `shadcn` + `cn` into `dependencies`. Both `shadcn` and `cn` (and `next/font/google`) were removed and replaced with `clsx` + `tailwind-merge` (in `lib/utils.ts`) and the system font stack so only the packages listed in spec item 11 are added.
- Verified the standalone production server (`.next/standalone/server.js`) built without env vars: with `TURNSTILE_SITE_KEY` / `QUESTION_MAX_CHARS` missing at request time it logs `Missing required environment variable: TURNSTILE_SITE_KEY` and throws in SSR; with them set at request time it serves `/embed/<key>` and `/` cleanly. Note that with `cacheComponents: true`, Next.js streams the shell (`HTTP 200`) before the `<Suspense>`-wrapped server component throws on missing env, triggering the Next.js server error boundary.
- No acceptance test (`proxy.spec.ts`, `embed.spec.ts`, `playwright.config.ts`, `fake-api.mjs`), `docker-compose.prod.yml`, `apps/api` code, `docs/spec/*`, `docs/decisions.md`, or `docs/PLAN.md` was modified.

## Review (reviewer)
