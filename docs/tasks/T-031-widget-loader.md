# T-031 — `widget.js` loader and allowed origins

- **Status:** in-progress (implementation)
- **Milestone:** M3
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-031-widget-loader`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** A website installs the assistant with one script tag. `GET /widget.js` adds a launcher and opens the panel of T-030 in an iframe, and `/embed/<key>` sends a `frame-ancestors` header built from the tenant's allowed origins.

**Requirements covered.** IDs from `docs/spec/requirements.md`.
- `R-WID-01`
- `R-WID-02`
- `R-WID-03` — in part: the loader and the panel set no cookie and the panel runs on the widget's own origin. The full second-origin test with a real conversation is T-036.
- `R-WID-04`
- `R-WID-05` — the iframe: 400 × 640 px at 480 px and wider, full screen below 480 px. The panel inside it is T-030.

**Read first.**
- `docs/decisions.md` D-007 and D-035 (this task's rules: the new route, the header rules, the launcher label).
- `docs/spec/architecture.md` section 6 (routes) and section 8 (Widget).
- `docs/spec/ui-brief.md` section 2 (panel size, launcher) and section 7 (`widget.launcher`).
- `docs/tasks/T-030-embed-chat.md`, Spec item 5: the panel posts `{ type: "crosscheck:close" }` to `window.parent` on Close and Esc.
- Existing code: `apps/api/app/main.py` (`tenant_connection`, `assistant_config`, `resolve_tenant`, `set_tenant`, `tenant_scope`), `apps/web/proxy.ts`, `apps/web/components/embed-chat.tsx`, `apps/web/tests/fake-api.mjs`, `apps/web/playwright.config.ts`.
- `docs/PLAN.md`, the paragraph "Open minors from the T-030 review", item (2).

**What to build.**

1. **API route** `GET /v1/assistants/{key}/allowed-origins` in `apps/api/app/main.py` (D-035 point 1).
   - No visitor token: it must not depend on `VisitorDep` or `tenant_connection`, which checks the token.
   - Connect with `settings.database_url` (the `app` role, never the maintenance role, `R-TEN-05`), resolve the key with `resolve_tenant`, `404` when it returns no id, then `set_tenant` and read `allowed_origins` with `WHERE id = <resolved id>` (as T-026b did for every tenant read) inside `tenant_scope`. A row gone between the two reads is `404`.
   - Response body is exactly `{"allowed_origins": [...]}`, the stored list in stored order, nothing else from the tenant row.

2. **API URL helper** `apps/web/lib/api-url.ts` exporting `apiUrl(base: string, pathAndSearch: string): URL`. It keeps any path prefix of `base` (`http://api:8000/base` + `/v1/x?y=1` → `http://api:8000/base/v1/x?y=1`), with or without a trailing slash on `base`, and throws on an invalid `base`. `proxy.ts` uses it for the `/v1` rewrite (this closes T-030 minor (2)) and for the call in item 3.

3. **Header on `/embed/<key>`**, in `apps/web/proxy.ts` (extend `config.matcher` to `/embed/:key`; a page cannot set response headers). For each request (D-035 point 2):
   - Read `API_URL` as the `/v1` branch does (missing or invalid: `502`, see below). Call `GET <API_URL>/v1/assistants/<encodeURIComponent(key)>/allowed-origins` with no `Authorization` header and no cache.
   - `200` with a body whose `allowed_origins` is an array of strings: build the directive.
     - Any entry equal to `*` → `frame-ancestors *`.
     - Otherwise `frame-ancestors 'self'` followed by each valid entry in stored order. Valid means the whole string is `http://` or `https://`, then a host made of letters, digits, dots and hyphens, then an optional `:` and 1 to 5 digits, and nothing else (no path, no trailing slash, no spaces, no `;`, no control characters). Drop every other entry and log one `console.warn` with the key and the number dropped.
     - An empty list, or one with no valid entry, gives `frame-ancestors 'self'`.
     - Respond with `NextResponse.next()` carrying `Content-Security-Policy: <directive>`.
   - API `404` → respond `404` with `Content-Security-Policy: frame-ancestors 'none'`; do not render the page.
   - Any other status, a network error, a body that is not JSON, or a body whose `allowed_origins` is not an array of strings → respond `502` with `frame-ancestors 'none'` and log the reason with `console.error` (the key, never the response body).
   - The `/v1` branch keeps its current behaviour.

4. **Loader** `apps/web/public/widget.js`, served by Next.js at `/widget.js` (`R-WID-01`, `R-WID-02`).
   - Plain JavaScript in one IIFE: no `import`, no `export`, no package, no build step, no global variable left on the host's `window`. It makes no network request of its own; the only request is the iframe's.
   - It reads `document.currentScript` while it runs (the tag has `async`). `data-assistant` missing or blank → `console.error` with a message that contains `data-assistant`, and nothing is added to the page.
   - The widget origin is the origin of the script's own `src`. The iframe URL is `<widget origin>/embed/<encodeURIComponent(key)>`.
   - Launcher: one `<button type="button">` appended to `document.body` (wait for `DOMContentLoaded` if `body` is not there yet), with `aria-expanded="false"` while closed. Label (D-035 point 3): `Pergunte` when `document.documentElement.lang` starts with `pt` (case-insensitive), otherwise `Ask us` (ui-brief section 7, `widget.launcher`).
   - The iframe is created on the first open only, with a non-empty `title` (the launcher label). Later closes hide it and later opens show the same element, so the conversation is kept.
   - Open: show the iframe, set `aria-expanded="true"`, move focus into the iframe. A click on the launcher while open closes the panel.
   - Close: accept a `message` event only when `event.source` is the iframe's `contentWindow`, `event.origin` is the widget origin and `event.data.type` is `"crosscheck:close"`; read nothing else from the message. Then hide the iframe, set `aria-expanded="false"` and focus the launcher.
   - Nothing from the iframe or from the API is inserted into the host page (`R-WID-02`).
   - Styles are set on the loader's own elements only (inline styles, or one `<style>` whose selectors match only ids or classes the loader owns, with a `crosscheck-` prefix). Launcher and iframe are `position: fixed` with `z-index: 2147483647`, the iframe above the launcher, no border.
   - Width 480 px and wider: iframe 400 × 640 px, 16 px from the right edge, bottom right, above the launcher, inside the viewport at 1440 × 900. Below 480 px: the iframe fills the viewport (`0, 0`, viewport width and height). Neither size adds a horizontal scroll to the host page (`R-WID-05`).
   - The loader sets no cookie and writes no storage on the host page (`R-WID-03`).

5. **Container image.** In `apps/web/Dockerfile`, replace the placeholder comment after the `.next/static` copy with `COPY --from=builder --chown=node:node /app/public ./public`, so `/widget.js` is served by the standalone image too. Nothing else in the Dockerfile changes (answer to the spec check, 2026-12-10).

6. **Fake API.** `apps/web/tests/fake-api.mjs` already answers the new route for the browser tests (committed with the acceptance tests); any key it does not list allows `*`, so the T-030 tests keep working.

No new configuration key, no new dependency. Nothing in this task touches prompts, retrieval, the evidence threshold or search (the T-029 clinic round runs on 2026-12-11).

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/api/tests/test_allowed_origins_db.py`
  - `test_returns_only_the_stored_list_without_a_visitor_token` — no `Authorization`, body is exactly the stored list.
  - `test_showcase_star_is_returned_as_stored` — `["*"]` comes back as is.
  - `test_column_default_gives_an_empty_list` — a trial with the column default gets `[]`.
  - `test_unknown_key_is_404`, `test_expired_sandbox_is_404` — follow `resolve_tenant` (these two pass before the route exists, as guards).
  - `test_each_key_reads_its_own_tenant_even_without_row_level_security` — as superuser, two tenants each get their own list.
- `apps/web/tests/widget.spec.ts`
  - `widget.js loader`: served as JavaScript; a static page with only the tag gets a launcher and the iframe only on first open, at the right URL, with a title; the key is encoded; Close in the panel hides it, keeps the same frame and focuses the launcher; the launcher toggles; a close message from the host page itself is ignored; the label follows `lang` (`pt-BR` → `Pergunte`, none → `Ask us`); a tag without `data-assistant` adds nothing and logs; no cookie.
  - `panel size`: 400 × 640 bottom right at 1440 and at exactly 480; full screen at 479 and 360; no horizontal scroll.
  - `frame-ancestors on /embed/<key>`: origin A only (so B is excluded, `R-WID-04`); several origins in order; `*`; `*` inside a list; empty list; invalid entries dropped with no injected directive or header; unknown key `404` and `'none'`; API `500`, non-JSON and wrong shape give `502` and `'none'`; the panel renders inside a page on an allowed origin.
- `apps/web/tests/widget-unit.spec.ts` — `apiUrl` with and without a path prefix, and with an invalid base.

**Verification.**
- `apps/api`: `uv run ruff check .`, `uv run ruff format --check .`, `uv run --env-file ../../.env.test pytest tests/test_allowed_origins_db.py`, then the full `uv run --env-file ../../.env.test pytest`. All pass.
- `apps/web` image: if Docker is reachable from your sandbox, `docker compose build web` from the repository root succeeds; if not, say so in the Handoff and the reviewer runs it.
- `apps/web`: `npm run lint`, `npm run typecheck`, `npm run build`, `npm run test:e2e` (ports 3100 and 3101 must be free; if one is busy, stop and say so in the Handoff). All pass, the T-030 tests included.

**Out of scope.**
- The second-origin test with a real conversation and the external demo page (T-036); the showcase sites that install the tag (T-032); the `/install` snippet page (T-035).
- Any change to `embed-chat.tsx`, `widget-strings.ts` or `app/embed/[key]/page.tsx`, and to the API route `GET /v1/assistants/{key}`.
- Caching the allowed-origins answer, a timeout for that call, or any new configuration key.
- Validating `allowed_origins` when it is written (seed, trials).
- Any change to prompts, retrieval, the evidence threshold or search.

## Spec check (implementer, before any code)

1. **`apps/web/Dockerfile` does not copy `public/` into the standalone runtime image.** Spec item 4 adds `apps/web/public/widget.js`, which is the app's first file under `public/`. `apps/web/Dockerfile:30-32` copies only `.next/standalone` and `.next/static`, with a placeholder comment on line 32: `# When the app gains a public/ folder, copy it here as well.` Because Next.js `output: "standalone"` does not include `public/` inside `.next/standalone`, `GET /widget.js` will return `404` in `docker compose up --build` and in the `web` container image published by CI (`.github/workflows/ci.yml:131-139`) unless `COPY --from=builder --chown=node:node /app/public ./public` is added. Since `apps/web/Dockerfile` is listed in neither **What to build** nor **Out of scope**, should T-031 update `apps/web/Dockerfile` to copy `/app/public` to `./public`, or leave it out of scope for a later task (e.g. T-050)?

No other questions or contradictions between the spec, `docs/decisions.md` (D-007, D-035), `docs/spec/architecture.md` (sections 6 and 8), `docs/spec/ui-brief.md` (sections 2 and 7), `docs/PLAN.md`, the existing code, and the committed acceptance tests (`apps/api/tests/test_allowed_origins_db.py`, `apps/web/tests/widget.spec.ts`, `apps/web/tests/widget-unit.spec.ts`).

## Handoff (implementer)

**What changed.** Files and a line on each.

**Verification output.** The tail of the real output of each command.

**Deviations from the spec.** Or `None`.

**Notes.** Ideas, risks, anything the reviewer should look at first.

## Review (reviewer)

| Requirement | Result | Evidence |
|---|---|---|
| `R-XXX-00` | pass / fail | file:line or command output |

**Commands run by the reviewer.** With the tail of the output.

**Findings.**
- `blocker` / `major` / `minor` — description, file:line

**Verdict.** approved | changes-requested
