# T-032 — Home and the two showcase sites

- **Status:** in-progress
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

## Review (reviewer)
