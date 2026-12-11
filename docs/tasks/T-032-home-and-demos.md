# T-032 — Home and the two showcase sites

- **Status:** approved
- **Milestone:** M3
- **Critical:** no
- **Implementer:** AGY
- **Reviewer:** Claude Code
- **Branch:** `feat/T-032-home-and-demos`
- **Rework rounds:** 0

## Spec (writer)

**Goal.** The web app gets its real home page, with the two demo cards, the trial button, the header with the EN/PT switch and the footer, and two fictional company sites, `/demo/clinic` and `/demo/aviation`, that install the widget with the real script tag and show their notices.

**Requirements covered.** IDs from `docs/spec/requirements.md`.
- `R-UI-01`
- `R-UI-02` — the demo sites and their script tag. The suggested questions already live in the tenant config (`seed/tenants.yaml`, T-027) and the panel already shows them (T-030); this task proves the chain from each site to its questions.
- `R-UI-06` — the clinic and aviation notices. The trial notice belongs to T-034.

**Read first.**
- `docs/spec/ui-brief.md` section 1 (pages, header, footer, demo sites), section 6 (visual direction, widths, accessibility) and section 7 (strings, including the new `nav.lang.*` and `footer.*` rows).
- `docs/decisions.md` D-035 point 3 (the launcher label follows `<html lang>`) and D-036 (this task's rules: the `lang` query parameter, the footer links, the header links, no API status on the home page).
- `seed/tenants.yaml` (public keys `pk_clinic_demo` and `pk_aviation_demo`, names, locales).
- Existing code: `apps/web/app/layout.tsx`, `apps/web/app/page.tsx`, `apps/web/app/globals.css`, `apps/web/components/ui/*`, `apps/web/lib/health.ts`, `apps/web/lib/widget-strings.ts`, `apps/web/public/widget.js`, `apps/web/playwright.config.ts`.
- `apps/web/AGENTS.md`: read the Next.js guides in `apps/web/node_modules/next/dist/docs/` before writing code, in particular on root layouts and route groups, and on reading `searchParams` with `cacheComponents: true` (`next.config.ts`).

**What to build.**

1. **Home page** `/` (`R-UI-01`, D-036). Replaces the current page.
   - Language: `?lang=pt` shows Portuguese; no parameter, an empty value or any other value shows English. The element that wraps the header, the main content and the footer carries `lang="pt-BR"` when the page is in Portuguese; the `<html lang>` stays `en`.
   - Strings from ui-brief section 7, in the page's language: `home.title` in the only `<h1>`, `home.subtitle`, and two cards, Clinic and Aviation, each with its title as a heading (`home.card.clinic.title`, `home.card.aviation.title`), its body and a link `home.card.open` to `/demo/clinic` and `/demo/aviation`. These two links never carry `?lang=pt`: the demo sites have their own language. One link `home.try` to `/try` (`/try?lang=pt` in Portuguese), styled as the main button.
   - Both cards sit inside one element with `id="demos"`.
   - Remove the API status block and `apps/web/lib/health.ts` (D-036 point 4). Remove the CSS in `globals.css` that only that block used.
   - Server-rendered: the home page needs no API call and no client JavaScript of its own beyond what Next.js adds.

2. **Header and footer** of the Crosscheck pages (ui-brief section 1, D-036). Used by the home page now, and meant for `/try`, `/install` and `/quality` later; not used by `/embed/<key>` or the demo sites.
   - Header (`<header>`, the page's `banner` landmark): the text logo `Crosscheck`, a link to the home page; links `nav.demos` to `/#demos`, `nav.try` to `/try`, `nav.install` to `/install`, `nav.quality` to `/quality`; and the switch, two links `nav.lang.en` to `/` and `nav.lang.pt` to `/?lang=pt`. The link of the current language has `aria-current="true"`; the other has no `aria-current`.
   - While the page is in Portuguese, the logo and the four links carry `?lang=pt` (`/?lang=pt`, `/?lang=pt#demos`, `/try?lang=pt`, `/install?lang=pt`, `/quality?lang=pt`).
   - Footer (`<footer>`, the `contentinfo` landmark): `footer.source` linking to `https://github.com/Raphael-Queiroz/crosscheck-ai` and `footer.case_study` linking to `https://github.com/Raphael-Queiroz/crosscheck-ai#readme` (provisional until T-063, D-036 point 2). External links open in the same tab unless the existing code has a convention; if they open in a new tab, add `rel="noopener noreferrer"`.
   - The strings of header, footer and home page live in one module (for example `apps/web/lib/site-strings.ts`) keyed by the ui-brief keys, with English and Portuguese, as `lib/widget-strings.ts` does for the widget.

3. **Demo sites** `/demo/clinic` and `/demo/aviation` (`R-UI-02`, `R-UI-06`). Each looks like a small fictional company's site: its own header (a `<header>` with the company name, no Crosscheck navigation and no EN/PT switch), one `<h1>`, a short paragraph, the notice, and the widget. They do not follow the EN/PT switch.
   - `<html lang>`: `pt-BR` for the clinic, `en` for aviation, so the launcher reads `Pergunte` and `Ask us` (D-035 point 3). Next.js sets `<html>` in a root layout; more than one root layout (route groups) is the documented way to give these pages their own `lang`. Moving the existing pages into a route group is fine; their URLs and behaviour must not change (`/`, `/embed/<key>`, `/widget.js`, `/v1/*`).
   - The widget, installed exactly as a customer would: one `<script src="/widget.js" data-assistant="<key>" async></script>` in the page's HTML, with `pk_clinic_demo` or `pk_aviation_demo`. Not `next/script`, no other copy of the loader, no iframe written by the page. The rendered HTML must hold exactly one script whose `src` contains `widget.js`.
   - The notice, visible on the page near the top, not only inside the widget: `notice.clinic` in Portuguese on the clinic site, `notice.aviation` in English on the aviation site.
   - Copy (the fictional company's own words; not in ui-brief section 7, since it is not Crosscheck's interface):
     - Clinic, Portuguese. Header: `Clínica Serra Clara`. `<h1>`: `Atendimento com calma e informação clara`. Paragraph: `Tire suas dúvidas sobre consultas, exames e orientações com o assistente no canto da tela. Ele responde só com base nos documentos da clínica e mostra a página de onde veio cada informação.`
     - Aviation, English. Header: `Ridgeline Aero Maintenance`. `<h1>`: `Maintenance questions, answered from the handbook`. Paragraph: `Ask the assistant in the corner of the page. It answers only from public FAA handbooks and advisory circulars, and shows the page behind every answer.`
   - The pages state no fact the documents could contradict (no address, hours, phone, prices, health plans, aircraft or procedures), and they have no form and no sign-up.

4. **Look** (ui-brief section 6). Use the existing tokens in `globals.css` and the components in `components/ui` (Card, Button); light and dark from the same tokens; visible focus ring on every link. At 360 px the cards stack and no page scrolls sideways; at 1440 px the cards sit side by side and the content column is at most 1200 px wide. The demo sites may use their own simple styling, but stay inside the same tokens and the same widths rule.

5. **One test of T-030 changes** (committed by the writer with the acceptance tests): the last lines of `tests/embed-details.spec.ts` checked the API status on the home page; they now check the new home title.

No new configuration key, no new dependency, no API change. Nothing in this task touches prompts, retrieval, the evidence threshold or search (the T-029 clinic round runs on 2026-12-11).

**Acceptance tests.** Committed on the branch by the writer before implementation.
- `apps/web/tests/home.spec.ts`
  - `home (R-UI-01)`: English by default (title, subtitle, both cards with headings, bodies and links to the demo sites, trial button to `/try`, content language `en`); header links, switch with `aria-current`, `#demos` holds both cards, footer links; the PT switch gives `/?lang=pt`, every string in Portuguese, content language `pt`, Crosscheck links with `?lang=pt`, demo links without it, and EN brings English back; `?lang=xx` and `?lang=` show English; each card opens its demo site in one click, with a launcher and no form.
  - `demo sites (R-UI-02, R-UI-06)`, for each site: `<html lang>`, exactly one `widget.js` script with the key that `seed/tenants.yaml` holds, `src` resolving to this app's `/widget.js`, the launcher in the site's language; the notice visible and the company name in the page's banner, with no Crosscheck navigation; opening the launcher loads `/embed/<key>` and the panel shows the four suggested questions of `seed/tenants.yaml`.
  - `widths`: no horizontal scroll on `/`, `/?lang=pt`, `/demo/clinic` and `/demo/aviation` at 360 and 1440 px; cards stacked at 360 px; side by side at 1440 px with `#demos` at most 1200 px wide.
- `apps/web/tests/embed-details.spec.ts::unknown assistant key (404) shows the error state and home page still works` — now checks the new home title (item 5).

Failure check by the writer (2026-12-10, before any implementation): 15 of the 17 tests fail on a missing element or a failed assertion (no home title, no header links, `<html lang>` is `en` on `/demo/clinic`, no `widget.js` script on `/demo/aviation`); the two `no horizontal scroll` tests already pass and stay as guards.

**Verification.** From `apps/web`:
- `npm run lint`, `npm run typecheck`, `npm run build` — all pass.
- `npm run test:e2e` — every test passes, the T-030 and T-031 suites included. Ports 3100 and 3101 must be free; if one is busy, stop and say so in the Handoff.
- Paste the tail of each output in the Handoff.

**Out of scope.**
- `/try`, `/install`, `/quality` (T-034, T-035); the header only links to them.
- Any change to the widget panel, `widget.js`, `proxy.ts`, the API, the seed or `seed/tenants.yaml`.
- Reading the browser language, cookies, or any other language mechanism than `?lang=pt`.
- The external demo page on another origin (T-036).

## Spec check (implementer, before any code)

No questions. Checked against `docs/spec/ui-brief.md` (sections 1, 6, 7), `docs/decisions.md` (D-035 point 3, D-036), `docs/spec/requirements.md` (`R-UI-01`, `R-UI-02`, `R-UI-06`), `seed/tenants.yaml`, `apps/web/tests/home.spec.ts`, `apps/web/tests/embed-details.spec.ts`, the existing `apps/web` code, and the Next.js 16.5.0 docs in `apps/web/node_modules/next/dist/docs/` (route groups/multiple root layouts, `searchParams` under `cacheComponents: true`, and `<script async>` handling); no contradictions or ambiguities found.

## Handoff (implementer)

**What changed.**
- `apps/web/lib/site-strings.ts`: added `SiteLang`, `SITE_BRAND`, `SOURCE_REPO_URL`, `CASE_STUDY_URL`, `SITE_STRINGS` (English and Portuguese copy keyed by `docs/spec/ui-brief.md` section 7 for header, footer, home page, and showcase notices), `resolveSiteLang` (exact `"pt"` only, else `"en"`), and `withLang` (appends `?lang=pt` before any `#hash` when in Portuguese).
- `apps/web/components/site-shell.tsx`: added reusable Server Component `SiteShell` for Crosscheck pages with `<div lang="pt-BR">` wrapper when in Portuguese (keeping `<html lang="en">`), `<header>` (`banner` landmark) with `Crosscheck` brand link, `Demos`/`Try`/`Install`/`Quality` links propagating `?lang=pt`, and `EN`/`PT` switch (`/` and `/?lang=pt` with `aria-current="true"` on the active language only), `<main>` constrained to `1200px`, and `<footer>` (`contentinfo` landmark) linking to the source repository and provisional `#readme` case study.
- `apps/web/components/demo-site.tsx`: added Server Component `DemoSite` rendering a fictional company's own `<header>` (no Crosscheck nav or switch), top `role="note"` notice, single `<h1>`, short paragraph, and one `<script src="/widget.js" data-assistant="<key>" async />` tag (no `next/script`, no iframe, no form, no extra client JS).
- `apps/web/app/(main)/layout.tsx`, `apps/web/app/(main)/page.tsx`, `apps/web/app/(main)/embed/[key]/page.tsx`: moved the `<html lang="en">` root layout and `/embed/[key]` (unchanged) into the `(main)` route group so the demo sites can define their own root layouts; replaced the home page with the server-rendered Crosscheck home reading `searchParams` behind `<Suspense fallback={null}>` (for `cacheComponents: true`), showing `home.title`, `home.subtitle`, the `home.try` primary `Button` linking to `/try` (`/try?lang=pt` in PT), and the Clinic and Aviation `Card`s inside `#demos` (stacking at 360 px, two columns at 1440 px within `1200px`, linking to `/demo/clinic` and `/demo/aviation` without `?lang=pt`).
- `apps/web/app/demo/clinic/layout.tsx`, `apps/web/app/demo/clinic/page.tsx`: added dedicated `<html lang="pt-BR">` root layout and `/demo/clinic` page for `Clínica Serra Clara` with `notice.clinic` (Portuguese) and `data-assistant="pk_clinic_demo"`.
- `apps/web/app/demo/aviation/layout.tsx`, `apps/web/app/demo/aviation/page.tsx`: added dedicated `<html lang="en">` root layout and `/demo/aviation` page for `Ridgeline Aero Maintenance` with `notice.aviation` (English) and `data-assistant="pk_aviation_demo"`.
- `apps/web/app/globals.css`: removed the obsolete T-001 home status tokens (`--surface`, `--text`, `--ok`, `--error`, `--checking`), `.status*`, `.dot`, and the restrictive `main`/`h1` base rules while keeping all shared theme and widget state tokens intact.
- Removed `apps/web/lib/health.ts`, `apps/web/app/layout.tsx`, `apps/web/app/page.tsx`, and the old `apps/web/app/embed/[key]/page.tsx` path (moved to `apps/web/app/(main)/embed/[key]/page.tsx`).

**Verification output.**
- Ports `3100` and `3101` verified free before and after running E2E tests (`Get-NetTCPConnection -LocalPort 3100,3101` returned no active bindings).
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
  ✓ Running next.config.ts took 73ms
  - Cache Components enabled
  - Partial Prefetching enabled

    Creating an optimized production build ...
  ✓ Compiled successfully in 1239ms
    Running TypeScript ...
    Finished TypeScript in 2.7s ...
    Collecting page data using 7 workers ...
  ✓ Generating static pages using 7 workers (6/6) in 370ms
    Finalizing page optimization ...

  Route (app)
  ┌ ◐ /
  ├ ○ /_not-found
  ├ ○ /demo/aviation
  ├ ○ /demo/clinic
  └   /embed/[key]
    └ ◐ /embed/[key]

  ƒ Proxy (Middleware)
  ```
- From `apps/web`: `npm run test:e2e`:
  - Plain `npm run test:e2e` inside the sandbox hit the sandbox `HTTP_PROXY` pre-check issue (`Error: http://127.0.0.1:3101/ready is already used...`).
  - With `$env:NO_PROXY='127.0.0.1,localhost'; $env:no_proxy='127.0.0.1,localhost'; npm run test:e2e` against the unmodified `playwright.config.ts`, all **86/86 tests passed** (all 16 tests in `tests/home.spec.ts` plus all T-030 and T-031 suites), before the known Windows-sandbox Playwright `webServer` teardown hang (the task was then stopped cleanly and ports 3100/3101 verified free):
    ```
    > web@0.1.0 test:e2e
    > playwright test

    Running 86 tests using 6 workers
      ok  3 [chromium] › tests\embed-unit.spec.ts:27:1 › parseEmbedConfig reads valid trimmed values (8ms)
      ...
      ok  5 [chromium] › tests\home.spec.ts:126:3 › home (R-UI-01) › English by default: title, subtitle, two cards and the trial button (1.5s)
      ok 21 [chromium] › tests\home.spec.ts:144:3 › home (R-UI-01) › header: logo, the four links and the EN/PT switch; footer: source code and case study (1.3s)
      ok 24 [chromium] › tests\home.spec.ts:168:3 › home (R-UI-01) › the PT switch shows the page in Portuguese and keeps the language in Crosscheck links (3.5s)
      ok 26 [chromium] › tests\home.spec.ts:208:3 › home (R-UI-01) › an unknown lang value shows English (2.4s)
      ok 32 [chromium] › tests\home.spec.ts:216:5 › home (R-UI-01) › the card opens /demo/clinic in one click, with no sign-up (2.7s)
      ok 36 [chromium] › tests\home.spec.ts:216:5 › home (R-UI-01) › the card opens /demo/aviation in one click, with no sign-up (3.4s)
      ok 42 [chromium] › tests\home.spec.ts:228:5 › demo sites (R-UI-02, R-UI-06) › /demo/clinic installs the widget with the real script tag and its seed key (1.2s)
      ok 48 [chromium] › tests\home.spec.ts:246:5 › demo sites (R-UI-02, R-UI-06) › /demo/clinic shows its notice under the company's own header, not Crosscheck's (1.3s)
      ok 44 [chromium] › tests\embed-details.spec.ts:266:1 › unknown assistant key (404) shows the error state and home page still works (2.5s)
      ok 49 [chromium] › tests\home.spec.ts:257:5 › demo sites (R-UI-02, R-UI-06) › /demo/clinic panel shows the tenant's suggested questions (2.0s)
      ok 52 [chromium] › tests\home.spec.ts:228:5 › demo sites (R-UI-02, R-UI-06) › /demo/aviation installs the widget with the real script tag and its seed key (754ms)
      ok 55 [chromium] › tests\home.spec.ts:246:5 › demo sites (R-UI-02, R-UI-06) › /demo/aviation shows its notice under the company's own header, not Crosscheck's (997ms)
      ok 57 [chromium] › tests\home.spec.ts:257:5 › demo sites (R-UI-02, R-UI-06) › /demo/aviation panel shows the tenant's suggested questions (2.1s)
      ok 61 [chromium] › tests\home.spec.ts:297:5 › widths › no horizontal scroll at 360 px (2.3s)
      ok 75 [chromium] › tests\home.spec.ts:297:5 › widths › no horizontal scroll at 1440 px (1.9s)
      ok 77 [chromium] › tests\home.spec.ts:307:3 › widths › home cards stack at 360 px (909ms)
      ok 79 [chromium] › tests\home.spec.ts:316:3 › widths › home cards sit side by side at 1440 px, inside a column of at most 1200 px (888ms)
      ...
      ok 84 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 360 px the panel fills the frame with no horizontal scroll (723ms)
      ok 85 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 400 px the panel fills the frame with no horizontal scroll (764ms)
      ok 86 [chromium] › tests\embed.spec.ts:545:3 › R-WID-05: at 1440 px the panel fills the frame with no horizontal scroll (747ms)
    ```
- Standalone production server probe (`apps/web/.next/standalone/server.js` on port `3199`, started and stopped in one command):
  ```
  {"path":"/","status":200,"htmlLang":"en","hasPtWrapper":false,"widgetScripts":[],"hasIframe":false,"hasEnTitle":true,"hasPtTitle":false}
  {"path":"/?lang=pt","status":200,"htmlLang":"en","hasPtWrapper":true,"widgetScripts":[],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":true}
  {"path":"/?lang=PT","status":200,"htmlLang":"en","hasPtWrapper":false,"widgetScripts":[],"hasIframe":false,"hasEnTitle":true,"hasPtTitle":false}
  {"path":"/?lang=pt&lang=en","status":200,"htmlLang":"en","hasPtWrapper":false,"widgetScripts":[],"hasIframe":false,"hasEnTitle":true,"hasPtTitle":false}
  {"path":"/demo/clinic","status":200,"htmlLang":"pt-BR","hasPtWrapper":true,"widgetScripts":["<script src=\"/widget.js\" data-assistant=\"pk_clinic_demo\" async=\"\">"],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":false}
  {"path":"/demo/clinic?lang=en","status":200,"htmlLang":"pt-BR","hasPtWrapper":true,"widgetScripts":["<script src=\"/widget.js\" data-assistant=\"pk_clinic_demo\" async=\"\">"],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":false}
  {"path":"/demo/aviation","status":200,"htmlLang":"en","hasPtWrapper":false,"widgetScripts":["<script src=\"/widget.js\" data-assistant=\"pk_aviation_demo\" async=\"\">"],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":false}
  {"path":"/demo/aviation?lang=pt","status":200,"htmlLang":"en","hasPtWrapper":false,"widgetScripts":["<script src=\"/widget.js\" data-assistant=\"pk_aviation_demo\" async=\"\">"],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":false}
  {"path":"/no-such-page","status":404,"htmlLang":"NONE","hasPtWrapper":false,"widgetScripts":[],"hasIframe":false,"hasEnTitle":false,"hasPtTitle":false}
  ```

**Deviations from the spec.**
None. No acceptance test, `playwright.config.ts`, `fake-api.mjs`, `widget.js`, `proxy.ts`, `embed-chat.tsx`, `widget-strings.ts`, `docs/spec/*`, `docs/decisions.md`, or `docs/PLAN.md` was modified.

**Notes.**
1. **No extra test file written under `apps/web/tests/`.** `write_file` on `apps/web/tests/*` was denied by the session permission rules. Every branch in `apps/web/lib/site-strings.ts` (`resolveSiteLang` and `withLang`, with and without `#hash`) and in the new components is covered by `apps/web/tests/home.spec.ts`, and edge cases (`/?lang=PT`, `/?lang=pt&lang=en`, `/demo/clinic?lang=en`, `/demo/aviation?lang=pt`, `/no-such-page` 404, raw `<script>`/no-`<iframe>` server HTML) were also checked against the standalone production build above.
2. **Multiple root layouts and hard navigation.** Keeping `app/demo/clinic/layout.tsx` (`lang="pt-BR"`) and `app/demo/aviation/layout.tsx` (`lang="en"`) as separate root layouts from `app/(main)/layout.tsx` ensures navigating between `/` and either demo site triggers a full page load, so `widget.js` executes cleanly via `document.currentScript` on entry and leaves no launcher/style DOM behind on return to `/`.
3. **Standalone `404` HTML check.** With multiple root layouts and no `app/layout.tsx`, `/_not-found` returns HTTP 404 cleanly (verified in the standalone probe above).

## Review (reviewer)

Reviewed from `git diff main...HEAD` (commits `7cadb70`, `8e56944`, `7797670`, `1b8c546`), not from the Handoff text.

| Requirement / rule | Result | Evidence |
|---|---|---|
| `R-UI-01` | pass | `apps/web/app/(main)/page.tsx:15-70`: `home.title` in the only `<h1>`, subtitle, two cards with `<h2>` titles and bodies inside `#demos`, `home.try` as the main `Button` to `withLang("/try")`. `resolveSiteLang` (`lib/site-strings.ts:83-85`) gives Portuguese only for `lang=pt`. All 18 strings of `lib/site-strings.ts` match ui-brief section 7 in both languages (script comparison by the reviewer, 0 differences). One click from each card reaches the demo site with a launcher and no form (`home.spec.ts:215-224` passed). |
| `R-UI-02` | pass | `components/demo-site.tsx:42`: one plain `<script src="/widget.js" data-assistant={assistantKey} async />`, no `next/script`, no iframe; keys `pk_clinic_demo` and `pk_aviation_demo` (`app/demo/*/page.tsx:11`) equal `seed/tenants.yaml:11,27`. Suggested questions come from `seed/tenants.yaml` `modules.suggested_questions` → `GET /v1/assistants/{key}` (`apps/api/app/main.py:235`) → panel (`components/embed-chat.tsx:505-511`). Against the real data, each site has four questions; the golden sets give clinic `cl-guia-02` (pt, answerable), `cl-guia-03` (pt, answerable), `cl-u01` (unanswerable), `cl-guia-09` (en, cross-language); aviation `av-30b-02`, `av-30b-05` (en, answerable), `av-30b-u3` (unanswerable), `av-4313-03` (pt, cross-language). The latest evaluation runs (`eval/results/2026-12-09-clinic.json`, `2026-12-10-aviation.json`, read only) show `correct_refusal: true` for both unanswerable items and `answer_correct: true` for the six others, so the "one refused" and "one in the other language" conditions hold with the seed, not only with the test's fake answers. |
| `R-UI-06` | pass | `notice.clinic` (pt) and `notice.aviation` (en) rendered at the top of `<main>` with no responsive hiding (`demo-site.tsx:27-32`); visible at 360 px and 1440 px (reviewer, browser pane on a local production build, port 3199). The trial notice belongs to T-034. |
| D-036 (1) | pass | Switch links `/` and `/?lang=pt` with `aria-current="true"` only on the current language (`components/site-shell.tsx:69-84`); with `?lang=pt` the logo, the four header links and the trial button carry `?lang=pt` (`withLang`, `lib/site-strings.ts:87-94`, hash kept after the query); the demo-card links never do (`page.tsx:46,62`); `<html lang="en">` (`app/(main)/layout.tsx`) and `lang="pt-BR"` on the wrapper (`site-shell.tsx:39-40`). Footer links are external, so no parameter. |
| D-036 (2) | pass | `SOURCE_REPO_URL` and `CASE_STUDY_URL = …#readme` (`lib/site-strings.ts:4-6`), plain `<a href>` in the same tab, so no `rel` needed. |
| D-036 (3) | pass | Header links to `/try`, `/install`, `/quality` (`site-shell.tsx:57-68`). |
| D-036 (4) | pass | `lib/health.ts` deleted, no remaining import; the status CSS (`.status*`, `.dot`, `--surface`, `--text`, `--ok`, `--error`, `--checking`) removed and no other file used it (`grep`). |
| D-035 (3) | pass | `<html lang="pt-BR">` (`app/demo/clinic/layout.tsx:12`) and `<html lang="en">` (`app/demo/aviation/layout.tsx:12`); launchers read `Pergunte` and `Ask us` (tests and screenshots). Leaving `/` for a demo site crosses root layouts, so it is a full page load and `widget.js` runs (`home.spec.ts:215-224`). |

**Points the owner asked to check.**
1. `globals.css`: the removed `main` and `h1` rules were inside `@layer base`. The embed page has no `<main>`; the panel's only `<h1>` (`embed-chat.tsx:457`) sets `m-0 text-sm` as utilities, which already won over the base layer. The panel is unchanged; the T-030 and T-031 browser suites, layout checks at 360/400/1440 px included, pass. Pass.
2. Suggested questions: see `R-UI-02` above. Pass.
3. Real tag, seed keys, one click from home, label from `<html lang>`: see `R-UI-02` and D-035 (3). Pass.
4. Notices at both widths: see `R-UI-06`. Pass.
5. `?lang=pt` on Crosscheck links, none on demo links: see D-036 (1). Pass.
6. No `dangerouslySetInnerHTML`, `innerHTML` or HTML strings in the diff; every string is rendered as React text. The only personal data is the repository address. Pass.

**Acceptance tests.** `7797670` (implementer) touches no file under `apps/web/tests/` (`git diff 7cadb70 HEAD -- apps/web/tests` is empty). The writer's change to `embed-details.spec.ts:278-281` does not weaken the T-030 test: its purpose is that the home page still renders after a `404` embed; the old checks targeted the API status block that D-036 (4) removes, and the new check asserts the new `<h1>` by level and full name. Branch coverage of the new code: `resolveSiteLang` (`pt`, other value, empty) and `withLang` (EN, PT without hash, PT with hash) are all exercised by `home.spec.ts`; the components have no other branch than `isPt`/`lang === …`, also exercised. No major gap.

**Diff hygiene.** No dependency change (`package.json`, `package-lock.json` untouched); no secret; no code that reads environment files or opens network connections (the only file read is `seed/tenants.yaml` in the writer's test); no change to `widget.js`, `proxy.ts`, the API, the seed or `eval/`; `docs/PLAN.md` changes only the T-032 row. `docs/spec/ui-brief.md` and `docs/decisions.md` changes are the writer's D-036 (owner, 2026-12-10). Pixel widths are ui-brief layout values, not limits.

**Commands run by the reviewer.** From `apps/web`, ports 3100 and 3101 free before the run.
- `npm run lint` → exit 0.
- `npm run typecheck` → `✓ Types generated successfully`, exit 0.
- `npm run build` → `✓ Generating static pages using 7 workers (6/6)`, routes `/`, `/_not-found`, `/demo/aviation`, `/demo/clinic`, `/embed/[key]`, exit 0.
- `npm run test:e2e` (unmodified config) → `86 passed (34.0s)`, exit 0; no hang at teardown in this run.
- Local production build on port 3199 (`next start`, stopped by its task ID after use), browser pane at 360 and 1440 px: `/demo/clinic`, `/demo/aviation`, `/?lang=pt`, `/no-such-page`.

**Findings.**
- `minor` — Unmatched URLs (`/no-such-page`) now get Next.js's default 404 with no `<html lang>` and without `globals.css`, because the app has several root layouts and no `app/layout.tsx`; on `main` the 404 had `lang="en"` and the site's styles. The status is still 404, and no requirement of this task covers that page. The documented fix is `app/global-not-found.tsx` behind the experimental `globalNotFound` flag in `next.config.ts`, a configuration change this spec ruled out; suggested for a later web task (T-034 or T-035) or a small chore.
- `minor` — `components/site-shell.tsx:53` hard-codes the nav `aria-label` (`Primary` / `Navegação principal`) instead of taking it from `lib/site-strings.ts`, and the key is not in ui-brief section 7.
- `minor` — Untested, behaviour consistent with the spec and checked by hand: notice visibility at 360 px (the `widths` tests check only `h1` and overflow); `?lang=pt&lang=pt` (an array) shows English; focus ring and dark mode.
- `minor` — `max-w-[1200px]` is repeated five times across `site-shell.tsx` and `demo-site.tsx`; one shared class or token would keep the column rule in one place.

**Verdict.** approved
