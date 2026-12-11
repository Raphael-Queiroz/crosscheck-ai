import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, type Page, test } from "@playwright/test";

// Acceptance tests for T-032: the home page (R-UI-01, D-036) and the two showcase sites
// (R-UI-02, R-UI-06). Strings come from docs/spec/ui-brief.md section 7. The demo sites load
// the real /widget.js of this web app; the panel's /v1 calls and the Turnstile script are
// answered inside the browser, so no test reaches the API or an AI provider.

const REPO = "https://github.com/Raphael-Queiroz/crosscheck-ai";
const TENANTS_YAML = readFileSync(path.join(__dirname, "..", "..", "..", "seed", "tenants.yaml"), "utf8");

const EN = {
  title: "Customer-service assistants you can check",
  subtitle:
    "Every answer shows the document, the page and the original excerpt behind it. No source, no answer.",
  clinicTitle: "Clinic",
  clinicBody: "A fictional clinic answering patients from its own guides, in Portuguese.",
  aviationTitle: "Aviation",
  aviationBody:
    "A fictional aircraft maintenance shop answering from public FAA handbooks, in English.",
  open: "Open the demo",
  try: "Try with your PDF",
  nav: { demos: "Demos", try: "Try", install: "Install", quality: "Quality" },
  source: "Source code",
  caseStudy: "Case study",
};

const PT = {
  title: "Assistentes de atendimento que você pode conferir",
  subtitle:
    "Cada resposta mostra o documento, a página e o trecho original que a sustentam. Sem fonte, sem resposta.",
  clinicTitle: "Clínica",
  clinicBody:
    "Uma clínica fictícia que responde pacientes com base nos próprios guias, em português.",
  aviationTitle: "Aviação",
  aviationBody:
    "Uma oficina de manutenção aeronáutica fictícia que responde com base em manuais públicos da FAA, em inglês.",
  open: "Abrir a demonstração",
  try: "Testar com o seu PDF",
  nav: { demos: "Demonstrações", try: "Testar", install: "Instalar", quality: "Qualidade" },
  source: "Código-fonte",
  caseStudy: "Estudo de caso",
};

const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";
const TURNSTILE_STUB = `
(() => {
  window.turnstile = {
    render(container, options) { setTimeout(() => options.callback("ts-pass"), 0); return "w1"; },
    reset() {}, remove() {}, getResponse() { return "ts-pass"; },
  };
  const src = document.currentScript && document.currentScript.src;
  const onload = src ? new URL(src).searchParams.get("onload") : null;
  if (onload && typeof window[onload] === "function") window[onload]();
})();
`;

type Site = {
  path: string;
  key: string;
  name: string;
  lang: RegExp;
  launcher: string;
  notice: string;
  locale: string;
  questions: string[];
};

// Public keys, names, locales and suggested questions as in seed/tenants.yaml.
const SITES: Site[] = [
  {
    path: "/demo/clinic",
    key: "pk_clinic_demo",
    name: "Clínica Serra Clara",
    lang: /^pt/i,
    launcher: "Pergunte",
    notice: "Esta clínica é fictícia. Os documentos foram escritos para esta demonstração.",
    locale: "pt",
    questions: [
      "Qual é o endereço da clínica?",
      "Posso mandar mensagem no WhatsApp da clínica para perguntar sobre um sintoma?",
      "Preciso usar máscara dentro da Clínica Serra Clara?",
      "Is parking free when I come to the clinic?",
    ],
  },
  {
    path: "/demo/aviation",
    key: "pk_aviation_demo",
    name: "Ridgeline Aero Maintenance",
    lang: /^en/i,
    launcher: "Ask us",
    notice:
      "Ridgeline Aero Maintenance is fictional. This demo uses only public FAA material. Do not use it for operational decisions.",
    locale: "en",
    questions: [
      "When an Emergency Airworthiness Directive is first issued, who is legally bound by it?",
      "According to Bernoulli's principle, what happens to the static pressure of a fluid at points where its velocity increases?",
      "How often should a turbine engine's compressor be water-washed, and what cleaning solution should be used?",
      "Posso usar água quente ou vapor diretamente para aquecer uma peça de acrílico antes de moldá-la?",
    ],
  },
];

function title(page: Page, text: string) {
  return page.getByRole("heading", { level: 1, name: text });
}

// The language of the h1's nearest element with a lang attribute (<html> included).
async function contentLang(page: Page): Promise<string> {
  return page
    .locator("h1")
    .first()
    .evaluate((h1) => h1.closest("[lang]")?.getAttribute("lang") ?? "");
}

async function expectNoHorizontalScroll(page: Page) {
  const overflow = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  expect(overflow, "horizontal overflow in px").toBeLessThanOrEqual(0);
}

test.describe("home (R-UI-01)", () => {
  test("English by default: title, subtitle, two cards and the trial button", async ({ page }) => {
    await page.goto("/");
    await expect(title(page, EN.title)).toBeVisible();
    await expect(page.getByText(EN.subtitle)).toBeVisible();
    await expect(page.getByRole("heading", { name: EN.clinicTitle, exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: EN.aviationTitle, exact: true })).toBeVisible();
    await expect(page.getByText(EN.clinicBody)).toBeVisible();
    await expect(page.getByText(EN.aviationBody)).toBeVisible();

    const open = page.getByRole("link", { name: EN.open });
    await expect(open).toHaveCount(2);
    const hrefs = await open.evaluateAll((links) => links.map((a) => a.getAttribute("href")));
    expect(hrefs.sort()).toEqual(["/demo/aviation", "/demo/clinic"]);

    await expect(page.getByRole("link", { name: EN.try })).toHaveAttribute("href", "/try");
    expect(await contentLang(page)).toMatch(/^en/i);
  });

  test("header: logo, the four links and the EN/PT switch; footer: source code and case study", async ({
    page,
  }) => {
    await page.goto("/");
    const header = page.getByRole("banner");
    await expect(header.getByRole("link", { name: "Crosscheck" })).toHaveAttribute("href", "/");
    await expect(header.getByRole("link", { name: EN.nav.demos })).toHaveAttribute("href", "/#demos");
    await expect(header.getByRole("link", { name: EN.nav.try, exact: true })).toHaveAttribute("href", "/try");
    await expect(header.getByRole("link", { name: EN.nav.install })).toHaveAttribute("href", "/install");
    await expect(header.getByRole("link", { name: EN.nav.quality })).toHaveAttribute("href", "/quality");
    await expect(header.getByRole("link", { name: "EN", exact: true })).toHaveAttribute("href", "/");
    await expect(header.getByRole("link", { name: "EN", exact: true })).toHaveAttribute("aria-current", "true");
    await expect(header.getByRole("link", { name: "PT", exact: true })).toHaveAttribute("href", "/?lang=pt");
    await expect(header.getByRole("link", { name: "PT", exact: true })).not.toHaveAttribute("aria-current", "true");

    // "Demos" leads to the section that holds both cards.
    const demos = page.locator("#demos");
    await expect(demos.getByRole("link", { name: EN.open })).toHaveCount(2);

    const footer = page.getByRole("contentinfo");
    await expect(footer.getByRole("link", { name: EN.source })).toHaveAttribute("href", REPO);
    await expect(footer.getByRole("link", { name: EN.caseStudy })).toHaveAttribute("href", `${REPO}#readme`);
  });

  test("the PT switch shows the page in Portuguese and keeps the language in Crosscheck links", async ({
    page,
  }) => {
    await page.goto("/");
    await page.getByRole("banner").getByRole("link", { name: "PT", exact: true }).click();
    await expect(page).toHaveURL(/\/\?lang=pt$/);

    await expect(title(page, PT.title)).toBeVisible();
    await expect(page.getByText(PT.subtitle)).toBeVisible();
    await expect(page.getByRole("heading", { name: PT.clinicTitle, exact: true })).toBeVisible();
    await expect(page.getByRole("heading", { name: PT.aviationTitle, exact: true })).toBeVisible();
    await expect(page.getByText(PT.clinicBody)).toBeVisible();
    await expect(page.getByText(PT.aviationBody)).toBeVisible();
    expect(await contentLang(page)).toMatch(/^pt/i);

    // Demo sites keep their own language, so their links carry no lang parameter.
    const open = page.getByRole("link", { name: PT.open });
    await expect(open).toHaveCount(2);
    const hrefs = await open.evaluateAll((links) => links.map((a) => a.getAttribute("href")));
    expect(hrefs.sort()).toEqual(["/demo/aviation", "/demo/clinic"]);
    await expect(page.getByRole("link", { name: PT.try })).toHaveAttribute("href", "/try?lang=pt");

    const header = page.getByRole("banner");
    await expect(header.getByRole("link", { name: "Crosscheck" })).toHaveAttribute("href", "/?lang=pt");
    await expect(header.getByRole("link", { name: PT.nav.demos })).toHaveAttribute("href", "/?lang=pt#demos");
    await expect(header.getByRole("link", { name: PT.nav.try, exact: true })).toHaveAttribute("href", "/try?lang=pt");
    await expect(header.getByRole("link", { name: PT.nav.install })).toHaveAttribute("href", "/install?lang=pt");
    await expect(header.getByRole("link", { name: PT.nav.quality })).toHaveAttribute("href", "/quality?lang=pt");
    await expect(header.getByRole("link", { name: "PT", exact: true })).toHaveAttribute("aria-current", "true");
    await expect(header.getByRole("link", { name: "EN", exact: true })).not.toHaveAttribute("aria-current", "true");

    const footer = page.getByRole("contentinfo");
    await expect(footer.getByRole("link", { name: PT.source })).toHaveAttribute("href", REPO);
    await expect(footer.getByRole("link", { name: PT.caseStudy })).toHaveAttribute("href", `${REPO}#readme`);

    await header.getByRole("link", { name: "EN", exact: true }).click();
    await expect(page).toHaveURL(/\/$/);
    await expect(title(page, EN.title)).toBeVisible();
  });

  test("an unknown lang value shows English", async ({ page }) => {
    await page.goto("/?lang=xx");
    await expect(title(page, EN.title)).toBeVisible();
    await page.goto("/?lang=");
    await expect(title(page, EN.title)).toBeVisible();
  });

  for (const site of SITES) {
    test(`the card opens ${site.path} in one click, with no sign-up`, async ({ page }) => {
      await page.goto("/");
      await page.locator(`a[href="${site.path}"]`).filter({ hasText: EN.open }).click();
      await expect(page).toHaveURL(new RegExp(`${site.path}$`));
      await expect(page.getByRole("button", { name: site.launcher })).toBeVisible();
      await expect(page.locator('input[type="password"], input[type="email"], form')).toHaveCount(0);
    });
  }
});

test.describe("demo sites (R-UI-02, R-UI-06)", () => {
  for (const site of SITES) {
    test(`${site.path} installs the widget with the real script tag and its seed key`, async ({
      page,
    }) => {
      expect(TENANTS_YAML, "key in seed/tenants.yaml").toContain(`public_key: ${site.key}`);

      await page.goto(site.path);
      const lang = await page.evaluate(() => document.documentElement.lang);
      expect(lang).toMatch(site.lang);

      const scripts = page.locator('script[src*="widget.js"]');
      await expect(scripts).toHaveCount(1);
      await expect(scripts).toHaveAttribute("data-assistant", site.key);
      const src = await scripts.getAttribute("src");
      expect(new URL(src ?? "", page.url()).href).toBe(new URL("/widget.js", page.url()).href);

      await expect(page.getByRole("button", { name: site.launcher })).toBeVisible();
    });

    test(`${site.path} shows its notice under the company's own header, not Crosscheck's`, async ({
      page,
    }) => {
      await page.goto(site.path);
      await expect(page.getByText(site.notice)).toBeVisible();
      await expect(page.getByRole("banner")).toContainText(site.name);
      for (const name of [EN.nav.install, EN.nav.quality, PT.nav.install, PT.nav.quality]) {
        await expect(page.getByRole("link", { name, exact: true })).toHaveCount(0);
      }
    });

    test(`${site.path} panel shows the tenant's suggested questions`, async ({ page }) => {
      for (const question of site.questions) {
        expect(TENANTS_YAML, "question in seed/tenants.yaml").toContain(question);
      }
      const context = page.context();
      await context.route(TURNSTILE_SCRIPT, (route) =>
        route.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
      );
      await context.route("**/v1/visitors", (route) =>
        route.fulfill({ status: 201, json: { visitor_token: "v1.home-test" } }),
      );
      let configCalls = 0;
      await context.route(`**/v1/assistants/${site.key}`, (route) => {
        configCalls += 1;
        return route.fulfill({
          json: {
            name: site.name,
            locale: site.locale,
            suggested_questions: site.questions,
            notices: [site.notice],
          },
        });
      });

      await page.goto(site.path);
      await page.getByRole("button", { name: site.launcher }).click();
      await expect(page.locator("iframe")).toHaveAttribute("src", new RegExp(`/embed/${site.key}$`));
      const frame = page.frameLocator("iframe");
      for (const question of site.questions) {
        await expect(frame.getByRole("button", { name: question })).toBeVisible();
      }
      expect(configCalls).toBeGreaterThan(0);
    });
  }
});

test.describe("widths", () => {
  const PAGES = ["/", "/?lang=pt", "/demo/clinic", "/demo/aviation"];

  for (const width of [360, 1440]) {
    test(`no horizontal scroll at ${width} px`, async ({ page }) => {
      await page.setViewportSize({ width, height: 900 });
      for (const url of PAGES) {
        await page.goto(url);
        await expect(page.locator("h1").first()).toBeVisible();
        await expectNoHorizontalScroll(page);
      }
    });
  }

  test("home cards stack at 360 px", async ({ page }) => {
    await page.setViewportSize({ width: 360, height: 800 });
    await page.goto("/");
    const clinic = await page.getByRole("heading", { name: EN.clinicTitle, exact: true }).boundingBox();
    const aviation = await page.getByRole("heading", { name: EN.aviationTitle, exact: true }).boundingBox();
    expect(clinic && aviation).toBeTruthy();
    expect(aviation!.y).toBeGreaterThan(clinic!.y + clinic!.height);
  });

  test("home cards sit side by side at 1440 px, inside a column of at most 1200 px", async ({
    page,
  }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await page.goto("/");
    const clinic = await page.getByRole("heading", { name: EN.clinicTitle, exact: true }).boundingBox();
    const aviation = await page.getByRole("heading", { name: EN.aviationTitle, exact: true }).boundingBox();
    expect(clinic && aviation).toBeTruthy();
    expect(Math.abs(aviation!.y - clinic!.y)).toBeLessThanOrEqual(4);
    expect(aviation!.x).not.toBe(clinic!.x);

    const demos = await page.locator("#demos").boundingBox();
    expect(demos).toBeTruthy();
    expect(demos!.width).toBeLessThanOrEqual(1200);
  });
});
