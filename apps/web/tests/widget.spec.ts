import { type APIResponse, expect, type Frame, type Page, test } from "@playwright/test";

// Acceptance tests for T-031: the widget.js loader (R-WID-01, R-WID-02, R-WID-05) and the
// embed page's frame-ancestors header (R-WID-04, D-035). Host pages live on made-up origins
// (http://host-a.test) answered inside the browser; the widget is the web app on 127.0.0.1:3100.
// The web server reads allowed origins from the fake API (tests/fake-api.mjs). Every /v1 call
// made by the panel and the Turnstile script are answered inside the browser.

const WIDGET_ORIGIN = "http://127.0.0.1:3100";
const HOST_A = "http://host-a.test";
const KEY = "pk_t031_only_a";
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
const CONFIG = {
  name: "Ridgeline Aero Maintenance",
  locale: "en",
  suggested_questions: ["How long must maintenance records be kept?"],
  notices: [],
};

// Host pages are answered by route.fulfill, so Chromium sees a page with no real address
// loading a script from loopback and its Local Network Access check blocks it before any
// request leaves the browser. Real hosts load widget.js from a public HTTPS origin.
test.use({ launchOptions: { args: ["--disable-features=LocalNetworkAccessChecks"] } });

type HostOptions = { origin?: string; key?: string | null; lang?: string | null };

function hostHtml({ key = KEY, lang = "en" }: HostOptions): string {
  const langAttr = lang === null ? "" : ` lang="${lang}"`;
  const keyAttr = key === null ? "" : ` data-assistant="${key}"`;
  return `<!doctype html><html${langAttr}><head><title>Host</title></head><body>
<script src="${WIDGET_ORIGIN}/widget.js"${keyAttr} async></script>
</body></html>`;
}

// A static page with only the script tag, served from `origin`.
async function openHost(page: Page, options: HostOptions = {}) {
  const origin = options.origin ?? HOST_A;
  const key = options.key === undefined ? KEY : options.key;
  const context = page.context();
  await context.route(`${origin}/`, (route) =>
    route.fulfill({ contentType: "text/html", body: hostHtml(options) }),
  );
  await context.route(TURNSTILE_SCRIPT, (route) =>
    route.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );
  await context.route("**/v1/visitors", (route) =>
    route.fulfill({ status: 201, json: { visitor_token: "v1.widget-test" } }),
  );
  if (key) {
    await context.route(`**/v1/assistants/${key}`, (route) => route.fulfill({ json: CONFIG }));
  }
  await page.goto(`${origin}/`);
}

function launcher(page: Page, name = "Ask us") {
  return page.getByRole("button", { name });
}

function embedFrame(page: Page): Frame {
  const frame = page.frames().find((f) => f.url().startsWith(`${WIDGET_ORIGIN}/embed/`));
  if (!frame) throw new Error("no embed frame");
  return frame;
}

// Waits for the assistant's title, which appears only after the panel has hydrated and
// loaded its config, so a click on Close reaches React's handler.
async function openPanel(page: Page) {
  await launcher(page).click();
  await expect(page.frameLocator("iframe").getByTestId("panel")).toBeVisible();
  await expect(
    page.frameLocator("iframe").getByText(`${CONFIG.name} assistant`),
  ).toBeVisible();
}

function frameAncestors(response: APIResponse): string[] {
  const header = response.headers()["content-security-policy"];
  expect(header, "Content-Security-Policy header").toBeTruthy();
  const directives = header
    .split(";")
    .map((d) => d.trim())
    .filter((d) => d.toLowerCase().startsWith("frame-ancestors"));
  expect(directives, header).toHaveLength(1);
  return directives[0].split(/\s+/).slice(1);
}

test.describe("widget.js loader", () => {
  test("GET /widget.js is served as JavaScript", async ({ request }) => {
    const response = await request.get("/widget.js");
    expect(response.status()).toBe(200);
    expect(response.headers()["content-type"]).toMatch(/javascript/);
  });

  test("a static page with only the script tag gets a launcher; the iframe is created on first open", async ({
    page,
  }) => {
    await openHost(page);
    await expect(launcher(page)).toBeVisible();
    await expect(launcher(page)).toHaveAttribute("aria-expanded", "false");
    await expect(page.locator("iframe")).toHaveCount(0);

    await openPanel(page);
    const iframe = page.locator("iframe");
    await expect(iframe).toHaveCount(1);
    await expect(iframe).toHaveAttribute("src", `${WIDGET_ORIGIN}/embed/${KEY}`);
    await expect(iframe).toHaveAttribute("title", /\S/);
    await expect(launcher(page)).toHaveAttribute("aria-expanded", "true");
  });

  test("the key in the iframe URL is encoded", async ({ page }) => {
    await openHost(page, { key: "pk t031/x" });
    await launcher(page).click();
    await expect(page.locator("iframe")).toHaveAttribute(
      "src",
      `${WIDGET_ORIGIN}/embed/pk%20t031%2Fx`,
    );
  });

  test("Close in the panel hides it, keeps the same frame and returns focus to the launcher", async ({
    page,
  }) => {
    await openHost(page);
    await openPanel(page);
    await embedFrame(page).evaluate(() => {
      (window as unknown as { __kept: number }).__kept = 1;
    });

    await page.frameLocator("iframe").getByRole("button", { name: "Close" }).click();
    await expect(page.locator("iframe")).toBeHidden();
    await expect(launcher(page)).toBeVisible();
    await expect(launcher(page)).toHaveAttribute("aria-expanded", "false");
    await expect(launcher(page)).toBeFocused();

    await openPanel(page);
    await expect(page.locator("iframe")).toHaveCount(1);
    expect(
      await embedFrame(page).evaluate(() => (window as unknown as { __kept?: number }).__kept),
    ).toBe(1);
  });

  test("the launcher toggles the panel", async ({ page }) => {
    await openHost(page);
    await openPanel(page);
    await launcher(page).click();
    await expect(page.locator("iframe")).toBeHidden();
    await expect(launcher(page)).toHaveAttribute("aria-expanded", "false");
  });

  test("a close message that does not come from the panel's frame is ignored", async ({ page }) => {
    await openHost(page);
    await openPanel(page);

    await page.evaluate(() => window.postMessage({ type: "crosscheck:close" }, "*"));
    await page.evaluate(() => new Promise((resolve) => setTimeout(resolve, 100)));

    await expect(page.locator("iframe")).toBeVisible();
    await expect(launcher(page)).toHaveAttribute("aria-expanded", "true");
  });

  test("launcher label follows the host page language", async ({ page }) => {
    await openHost(page, { origin: "http://host-pt.test", lang: "pt-BR" });
    await expect(launcher(page, "Pergunte")).toBeVisible();
  });

  test("a host page without lang gets the English label", async ({ page }) => {
    await openHost(page, { origin: "http://host-nolang.test", lang: null });
    await expect(launcher(page, "Ask us")).toBeVisible();
  });

  test("a script tag without data-assistant adds nothing and logs an error", async ({ page }) => {
    const errors: string[] = [];
    page.on("console", (message) => {
      if (message.type() === "error") errors.push(message.text());
    });
    await openHost(page, { key: null });

    await expect(page.getByRole("button")).toHaveCount(0);
    await expect(page.locator("iframe")).toHaveCount(0);
    expect(errors.some((text) => text.includes("data-assistant"))).toBe(true);
  });

  test("the loader and the panel set no cookie", async ({ page }) => {
    await openHost(page);
    await openPanel(page);
    expect(await page.context().cookies()).toEqual([]);
  });
});

test.describe("panel size", () => {
  test("at 1440 px the panel is 400 x 640 at the bottom right", async ({ page }) => {
    await page.setViewportSize({ width: 1440, height: 900 });
    await openHost(page);
    await openPanel(page);

    const box = await page.locator("iframe").boundingBox();
    expect(box).not.toBeNull();
    expect(box!.width).toBe(400);
    expect(box!.height).toBe(640);
    expect(box!.x + box!.width).toBeLessThanOrEqual(1440);
    expect(box!.x + box!.width).toBeGreaterThanOrEqual(1440 - 32);
    expect(box!.y).toBeGreaterThanOrEqual(0);
    expect(box!.y + box!.height).toBeLessThanOrEqual(900);
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
      1440,
    );
  });

  test("at exactly 480 px the panel is still 400 x 640", async ({ page }) => {
    await page.setViewportSize({ width: 480, height: 800 });
    await openHost(page);
    await openPanel(page);

    const box = await page.locator("iframe").boundingBox();
    expect(box!.width).toBe(400);
    expect(box!.height).toBe(640);
  });

  for (const viewport of [
    { width: 360, height: 740 },
    { width: 479, height: 800 },
  ]) {
    test(`below 480 px the panel fills the screen (${viewport.width} px)`, async ({ page }) => {
      await page.setViewportSize(viewport);
      await openHost(page);
      await openPanel(page);

      const box = await page.locator("iframe").boundingBox();
      expect(box).toEqual({ x: 0, y: 0, width: viewport.width, height: viewport.height });
      expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(
        viewport.width,
      );
    });
  }
});

test.describe("frame-ancestors on /embed/<key>", () => {
  test("a restricted tenant allows its own site and origin A, so origin B is excluded", async ({
    request,
  }) => {
    const response = await request.get(`/embed/${KEY}`);
    expect(response.status()).toBe(200);
    expect(frameAncestors(response)).toEqual(["'self'", HOST_A]);
  });

  test("every listed origin is kept, in order", async ({ request }) => {
    const response = await request.get("/embed/pk_t031_two");
    expect(response.status()).toBe(200);
    expect(frameAncestors(response)).toEqual([
      "'self'",
      "http://host-a.test",
      "https://shop.example:8443",
    ]);
  });

  test("a showcase tenant (*) allows any origin", async ({ request }) => {
    const response = await request.get("/embed/pk_aviation_demo");
    expect(response.status()).toBe(200);
    expect(frameAncestors(response)).toEqual(["*"]);
  });

  test("a list that holds * allows any origin", async ({ request }) => {
    const response = await request.get("/embed/pk_t031_star_mixed");
    expect(frameAncestors(response)).toEqual(["*"]);
  });

  test("an empty list allows only the site itself", async ({ request }) => {
    const response = await request.get("/embed/pk_t031_empty");
    expect(response.status()).toBe(200);
    expect(frameAncestors(response)).toEqual(["'self'"]);
  });

  test("invalid entries are dropped and cannot add a directive or a header", async ({
    request,
  }) => {
    const response = await request.get("/embed/pk_t031_mixed");
    expect(response.status()).toBe(200);
    expect(frameAncestors(response)).toEqual([
      "'self'",
      "https://ok.example:8443",
      "http://localhost:3000",
    ]);
    expect(response.headers()["content-security-policy"]).not.toContain("script-src");
    expect(response.headers()["x-evil"]).toBeUndefined();
  });

  test("an unknown key gets 404 and frame-ancestors 'none'", async ({ request }) => {
    const response = await request.get("/embed/pk_t031_missing");
    expect(response.status()).toBe(404);
    expect(frameAncestors(response)).toEqual(["'none'"]);
  });

  for (const key of ["pk_t031_api_error", "pk_t031_not_json", "pk_t031_bad_shape"]) {
    test(`an API failure gets 502 and frame-ancestors 'none' (${key})`, async ({ request }) => {
      const response = await request.get(`/embed/${key}`);
      expect(response.status()).toBe(502);
      expect(frameAncestors(response)).toEqual(["'none'"]);
    });
  }

  test("the browser shows the panel inside a page on an allowed origin", async ({ page }) => {
    await openHost(page);
    await openPanel(page);
    await expect(page.frameLocator("iframe").getByText("Ridgeline Aero Maintenance assistant")).toBeVisible();
  });
});
