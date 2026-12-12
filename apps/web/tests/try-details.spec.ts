import { expect, type Page, type Request, type Route, test } from "@playwright/test";

// Additional edge-case browser tests for T-034 beyond tests/try.spec.ts.
// Every /v1 call and the Turnstile script are answered inside the browser, US$ 0.

const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";
const TRIAL_KEY_1 = "sbx_detailsKeyOneAAAAAAAAA";
const TRIAL_KEY_2 = "sbx_detailsKeyTwoBBBBBBBBB";

const TURNSTILE_STUB = `
(() => {
  let count = 0;
  window.turnstile = {
    render(container, options) {
      setTimeout(() => options.callback("ts-pass-" + ++count), 0);
      return "widget-" + count;
    },
    reset() {},
    remove() {},
  };
})();
`;

const EN = {
  title: "Try Crosscheck with your own PDF",
  notice:
    "Don't upload confidential or personal data. Your files are processed by an AI provider that may use them. Everything is deleted after 12 hours.",
  accept: "I understand",
  start: "Start the trial",
  drop: "Drop PDFs here or choose files",
  files: "Files",
  error: "The trial couldn't be started. Try again.",
  lost: "This trial can no longer be used from this page. Start a new one.",
  chatEmpty: "Ask something your PDF answers.",
};

type SetupState = {
  trialKeys: string[];
  activeKey: string;
  visitorStatuses: number[];
  statusCodes: number[];
  uploads: Request[];
  docs: Array<{
    id: string;
    title: string;
    status: "pending" | "processing" | "ready" | "failed";
    failure_reason: string | null;
    page_count: number;
    char_count: number;
    created_at: string;
  }>;
};

async function setupRoutes(
  page: Page,
  overrides: Partial<Pick<SetupState, "docs" | "visitorStatuses" | "statusCodes">> = {},
): Promise<SetupState> {
  const state: SetupState = {
    trialKeys: [TRIAL_KEY_1, TRIAL_KEY_2],
    activeKey: TRIAL_KEY_1,
    visitorStatuses: [...(overrides.visitorStatuses ?? [])],
    statusCodes: [...(overrides.statusCodes ?? [])],
    uploads: [],
    docs: overrides.docs ?? [],
  };

  let visitorCount = 0;
  const expiresAt = new Date(Date.now() + 11.5 * 3600 * 1000).toISOString();

  await page.route(TURNSTILE_SCRIPT, (route) =>
    route.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );

  await page.route(
    (url) => url.pathname.startsWith("/v1/"),
    async (route: Route) => {
      const request = route.request();
      const path = new URL(request.url()).pathname;
      const method = request.method();

      if (method === "POST" && path === "/v1/visitors") {
        const status = state.visitorStatuses.shift() ?? 201;
        if (status !== 201) {
          return route.fulfill({ status, json: { detail: "challenge_failed" } });
        }
        visitorCount += 1;
        return route.fulfill({ status: 201, json: { visitor_token: `v1.tok-${visitorCount}` } });
      }

      if (method === "POST" && path === "/v1/sandboxes") {
        state.activeKey = state.trialKeys.shift() ?? TRIAL_KEY_2;
        return route.fulfill({ status: 201, json: { key: state.activeKey, expires_at: expiresAt } });
      }

      if (method === "GET" && path === `/v1/sandboxes/${state.activeKey}`) {
        const status = state.statusCodes.shift() ?? 200;
        if (status !== 200) {
          return route.fulfill({ status, json: { detail: "Not Found" } });
        }
        return route.fulfill({
          json: {
            key: state.activeKey,
            expires_at: expiresAt,
            files: state.docs,
            budget: {
              files: { used: state.docs.length, max: 5 },
              pages: { used: state.docs.reduce((sum, d) => sum + d.page_count, 0), max: 100 },
              chars: { used: state.docs.reduce((sum, d) => sum + d.char_count, 0), max: 300000 },
            },
          },
        });
      }

      if (method === "POST" && path === `/v1/sandboxes/${state.activeKey}/documents`) {
        state.uploads.push(request);
        const body = request.postDataBuffer()?.toString("utf8") ?? "";
        const name = /name="file"; filename="([^"]*)"/.exec(body)?.[1] ?? "dropped.pdf";
        const created = {
          id: `doc-${state.uploads.length}`,
          title: name,
          status: "ready" as const,
          failure_reason: null,
          page_count: 4,
          char_count: 2000,
          created_at: new Date().toISOString(),
        };
        state.docs.push(created);
        return route.fulfill({
          status: 201,
          json: {
            id: created.id,
            title: created.title,
            status: "pending",
            page_count: created.page_count,
            char_count: created.char_count,
          },
        });
      }

      if (method === "GET" && path === `/v1/assistants/${state.activeKey}`) {
        return route.fulfill({
          json: { name: "Trial", locale: "en", suggested_questions: [], notices: [] },
        });
      }

      return route.fulfill({ status: 599, json: { detail: `unexpected ${method} ${path}` } });
    },
  );

  return state;
}

async function start(page: Page) {
  await page.goto("/try");
  await page.getByLabel(EN.accept).check();
  await page.getByRole("button", { name: EN.start }).click();
  await expect(page.getByLabel(EN.drop)).toBeAttached();
}

test("notice stays visible while active, hides accept/start, and lost trial resets checkbox for a fresh start", async ({
  page,
}) => {
  const state = await setupRoutes(page, {
    docs: [
      {
        id: "doc-1",
        title: "slow.pdf",
        status: "pending",
        failure_reason: null,
        page_count: 3,
        char_count: 1000,
        created_at: new Date().toISOString(),
      },
    ],
  });
  await start(page);

  // Spec answer 2a: title and notice remain visible; checkbox and Start are hidden.
  await expect(page.getByRole("heading", { level: 1, name: EN.title })).toBeVisible();
  await expect(page.getByText(EN.notice)).toBeVisible();
  await expect(page.getByLabel(EN.accept)).toHaveCount(0);
  await expect(page.getByRole("button", { name: EN.start })).toHaveCount(0);

  // Trigger lost trial on next poll (404).
  state.statusCodes.push(404);
  await expect(page.getByText(EN.lost)).toBeVisible();

  // Spec answer 2b: upload/files/chat hidden; checkbox unticked; Start disabled until ticked again.
  await expect(page.getByLabel(EN.drop)).toHaveCount(0);
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByPlaceholder("Type your question…")).toHaveCount(0);
  await expect(page.getByLabel(EN.accept)).not.toBeChecked();
  await expect(page.getByRole("button", { name: EN.start })).toBeDisabled();

  // Visitor can accept again and start a fresh trial.
  state.docs = [];
  await page.getByLabel(EN.accept).check();
  await page.getByRole("button", { name: EN.start }).click();
  await expect(page.getByLabel(EN.drop)).toBeAttached();
  await expect(page.getByText(EN.lost)).toHaveCount(0);
});

test("failed POST /v1/visitors shows try.error and lets the visitor retry", async ({ page }) => {
  await setupRoutes(page, { visitorStatuses: [403] });
  await page.goto("/try");
  await page.getByLabel(EN.accept).check();
  await page.getByRole("button", { name: EN.start }).click();

  await expect(page.getByText(EN.error)).toBeVisible();
  await expect(page.getByRole("button", { name: EN.start })).toBeEnabled();
  await page.getByRole("button", { name: EN.start }).click();
  await expect(page.getByLabel(EN.drop)).toBeAttached();
});

test("dropping a PDF onto the drop zone uploads it like choosing files", async ({ page }) => {
  const state = await setupRoutes(page);
  await start(page);

  const dataTransfer = await page.evaluateHandle(() => {
    const dt = new DataTransfer();
    dt.items.add(new File(["%PDF-1.4\nhello"], "dropped.pdf", { type: "application/pdf" }));
    return dt;
  });

  await page.locator("label").filter({ hasText: EN.drop }).dispatchEvent("drop", { dataTransfer });
  await expect.poll(() => state.uploads.length).toBe(1);
  await expect(
    page.getByRole("list", { name: EN.files }).getByRole("listitem").filter({ hasText: "dropped.pdf" }),
  ).toContainText("Ready · 4 pages");
});

test("inline chat does not post crosscheck:close on Escape and sits to the right at 1024 px and 1440 px", async ({
  page,
}) => {
  await setupRoutes(page, {
    docs: [
      {
        id: "doc-ready",
        title: "manual.pdf",
        status: "ready",
        failure_reason: null,
        page_count: 5,
        char_count: 2500,
        created_at: new Date().toISOString(),
      },
    ],
  });

  await page.setViewportSize({ width: 1024, height: 900 });
  await start(page);
  await expect(page.getByText(EN.chatEmpty)).toBeVisible();

  // Escape must not post crosscheck:close when EmbedChat is inline.
  await page.evaluate(() => {
    const w = window as unknown as { __closes: unknown[] };
    w.__closes = [];
    window.addEventListener("message", (event) => w.__closes.push(event.data));
  });
  await page.keyboard.press("Escape");
  await page.waitForTimeout(100);
  expect(await page.evaluate(() => (window as unknown as { __closes: unknown[] }).__closes)).toEqual(
    [],
  );

  // At 1024 px, chat panel sits to the right of the drop zone with no horizontal overflow.
  const dropBox1024 = await page.locator("label").filter({ hasText: EN.drop }).boundingBox();
  const chatBox1024 = await page.getByTestId("panel").boundingBox();
  expect(dropBox1024 && chatBox1024).toBeTruthy();
  expect(chatBox1024!.x).toBeGreaterThan(dropBox1024!.x + dropBox1024!.width);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
  ).toBeLessThanOrEqual(0);

  // At 1440 px, chat remains to the right with no horizontal overflow.
  await page.setViewportSize({ width: 1440, height: 900 });
  const dropBox1440 = await page.locator("label").filter({ hasText: EN.drop }).boundingBox();
  const chatBox1440 = await page.getByTestId("panel").boundingBox();
  expect(dropBox1440 && chatBox1440).toBeTruthy();
  expect(chatBox1440!.x).toBeGreaterThan(dropBox1440!.x + dropBox1440!.width);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
  ).toBeLessThanOrEqual(0);

  // At 360 px, chat stacks below files with no horizontal overflow.
  await page.setViewportSize({ width: 360, height: 800 });
  const listBox360 = await page.getByRole("list", { name: EN.files }).boundingBox();
  const chatBox360 = await page.getByTestId("panel").boundingBox();
  expect(listBox360 && chatBox360).toBeTruthy();
  expect(chatBox360!.y).toBeGreaterThan(listBox360!.y + listBox360!.height);
  expect(
    await page.evaluate(() => document.documentElement.scrollWidth - document.documentElement.clientWidth),
  ).toBeLessThanOrEqual(0);
});
