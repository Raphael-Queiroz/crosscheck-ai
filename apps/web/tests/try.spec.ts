import { expect, type Page, type Request, type Route, test } from "@playwright/test";

// Acceptance tests for T-034: the /try page (R-UI-03, R-SBX-04, D-038, docs/spec/ui-brief.md
// sections 4 and 7). Every /v1 call and the Turnstile script are answered inside the
// browser; nothing reaches the API, the database, Cloudflare or an AI provider.
// playwright.config.ts gives the web server SBX_MAX_FILES=4, SBX_MAX_FILE_MB=2,
// SBX_MAX_PAGES_PER_FILE=30, SBX_MAX_PAGES_TOTAL=90, SBX_MAX_CHARS_PER_PAGE=5000 and
// SBX_TTL_HOURS=12 (not the defaults), so the texts below prove they come from configuration.

const TOKEN_KEY = "crosscheck.visitor_token";
const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";
const TRIAL_KEY = "sbx_t034TrialKeyAAAAAAAAAA";
const MIB = 1024 * 1024;

const TURNSTILE_STUB = `
(() => {
  let last = null;
  let count = 0;
  window.turnstile = {
    render(container, options) {
      last = options;
      setTimeout(() => options.callback("ts-pass-" + ++count), 0);
      return "widget-1";
    },
    reset() { if (last) setTimeout(() => last.callback("ts-pass-" + ++count), 0); },
    remove() {},
    getResponse() { return "ts-pass-" + count; },
  };
  const src = document.currentScript && document.currentScript.src;
  const onload = src ? new URL(src).searchParams.get("onload") : null;
  if (onload && typeof window[onload] === "function") window[onload]();
})();
`;

const EN = {
  title: "Try Crosscheck with your own PDF",
  notice:
    "Don't upload confidential or personal data. Your files are processed by an AI provider that may use them. Everything is deleted after 12 hours.",
  accept: "I understand",
  start: "Start the trial",
  drop: "Drop PDFs here or choose files",
  limits: "Up to 4 files, 2 MB and 30 pages each, 90 pages in total.",
  pages: "Pages used",
  files: "Files",
  waiting: "Waiting",
  reading: "Reading…",
  error: "The trial couldn't be started. Try again.",
  lost: "This trial can no longer be used from this page. Start a new one.",
  chatEmpty: "Ask something your PDF answers.",
  other: "it couldn't be processed. Try another file.",
};

const PT = {
  title: "Teste o Crosscheck com o seu PDF",
  notice:
    "Não envie dados confidenciais ou pessoais. Seus arquivos são processados por um provedor de IA que pode usá-los. Tudo é apagado depois de 12 horas.",
  accept: "Entendi",
  start: "Começar o teste",
  drop: "Solte os PDFs aqui ou escolha os arquivos",
};

type Doc = {
  id: string;
  title: string;
  status: "pending" | "processing" | "ready" | "failed";
  failure_reason: string | null;
  page_count: number;
  char_count: number;
  created_at: string;
};

type UploadAnswer = { status: number; json?: unknown; body?: string; pages?: number };

type Fake = {
  docs: Doc[];
  visitors: Request[];
  creates: Request[];
  statuses: Request[];
  uploads: Request[];
  configs: Request[];
  messages: Request[];
  inFlight: number;
  maxInFlight: number;
  createAnswers: number[];
  statusAnswers: number[];
  onUpload: (name: string, index: number) => Promise<UploadAnswer> | UploadAnswer;
  expiresAt: string;
};

function doc(title: string, status: Doc["status"], pageCount: number, failure: string | null = null): Doc {
  return {
    id: `d0000000-0000-4000-8000-${String(Math.floor(Math.random() * 1e12)).padStart(12, "0")}`,
    title,
    status,
    failure_reason: failure,
    page_count: pageCount,
    char_count: pageCount * 1000,
    created_at: new Date().toISOString(),
  };
}

function statusBody(fake: Fake) {
  return {
    key: TRIAL_KEY,
    expires_at: fake.expiresAt,
    files: fake.docs,
    budget: {
      // Not the configured maxima: the page must show the API's numbers.
      files: { used: fake.docs.length, max: 5 },
      pages: { used: fake.docs.reduce((sum, d) => sum + d.page_count, 0), max: 100 },
      chars: { used: fake.docs.reduce((sum, d) => sum + d.char_count, 0), max: 300000 },
    },
  };
}

function uploadedName(request: Request): string {
  const body = request.postDataBuffer()?.toString("utf8") ?? "";
  return /name="file"; filename="([^"]*)"/.exec(body)?.[1] ?? "";
}

function answered() {
  return {
    conversation_id: "11111111-1111-4111-8111-111111111111",
    outcome: "answered",
    language: "en",
    statements: [{ text: "The warranty lasts two years.", sources: [1] }],
    sources: [
      {
        n: 1,
        document_id: "d0000000-0000-4000-8000-000000000001",
        title: "handbook.pdf",
        page: 2,
        quote: "the warranty lasts two years",
        revision: null,
        url: "/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.abc#page=2",
      },
    ],
    related: [],
    usage: { latency_ms: 900, tokens_in: 1000, tokens_out: 50, cost_usd: 0, provider_slot: "free-gemini" },
  };
}

async function setup(
  page: Page,
  options: { storedToken?: string; docs?: Doc[]; onUpload?: Fake["onUpload"] } = {},
): Promise<Fake> {
  const fake: Fake = {
    docs: options.docs ?? [],
    visitors: [],
    creates: [],
    statuses: [],
    uploads: [],
    configs: [],
    messages: [],
    inFlight: 0,
    maxInFlight: 0,
    createAnswers: [],
    statusAnswers: [],
    onUpload: options.onUpload ?? (() => ({ status: 201, pages: 3 })),
    expiresAt: new Date(Date.now() + 11.5 * 3600 * 1000).toISOString(),
  };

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
        fake.visitors.push(request);
        return route.fulfill({ status: 201, json: { visitor_token: `v1.new-${fake.visitors.length}` } });
      }
      if (method === "POST" && path === "/v1/sandboxes") {
        fake.creates.push(request);
        const status = fake.createAnswers.shift() ?? 201;
        return status === 201
          ? route.fulfill({ status, json: { key: TRIAL_KEY, expires_at: fake.expiresAt } })
          : route.fulfill({ status, json: { detail: "error" } });
      }
      if (method === "GET" && path === `/v1/sandboxes/${TRIAL_KEY}`) {
        fake.statuses.push(request);
        const status = fake.statusAnswers.shift() ?? 200;
        return status === 200
          ? route.fulfill({ json: statusBody(fake) })
          : route.fulfill({ status, json: { detail: "Not Found" } });
      }
      if (method === "POST" && path === `/v1/sandboxes/${TRIAL_KEY}/documents`) {
        const index = fake.uploads.push(request) - 1;
        fake.inFlight += 1;
        fake.maxInFlight = Math.max(fake.maxInFlight, fake.inFlight);
        const name = uploadedName(request);
        try {
          const answer = await fake.onUpload(name, index);
          if (answer.status === 201) {
            const stored = doc(name, "pending", answer.pages ?? 3);
            fake.docs.push(stored);
            return await route.fulfill({
              status: 201,
              json: {
                id: stored.id,
                title: stored.title,
                status: "pending",
                page_count: stored.page_count,
                char_count: stored.char_count,
              },
            });
          }
          if (answer.body !== undefined) {
            return await route.fulfill({ status: answer.status, contentType: "text/html", body: answer.body });
          }
          return await route.fulfill({ status: answer.status, json: answer.json });
        } finally {
          fake.inFlight -= 1;
        }
      }
      if (method === "GET" && path === `/v1/assistants/${TRIAL_KEY}`) {
        fake.configs.push(request);
        return route.fulfill({
          json: { name: "Trial", locale: "en", suggested_questions: [], notices: [] },
        });
      }
      if (method === "POST" && path === `/v1/assistants/${TRIAL_KEY}/messages`) {
        fake.messages.push(request);
        return route.fulfill({ json: answered() });
      }
      return route.fulfill({ status: 599, json: { detail: `unexpected ${method} ${path}` } });
    },
  );

  if (options.storedToken) {
    const token = options.storedToken;
    await page.addInitScript(
      ([key, value]) => window.localStorage.setItem(key, value),
      [TOKEN_KEY, token],
    );
  }
  return fake;
}

async function startTrial(page: Page, lang: "en" | "pt" = "en") {
  const strings = lang === "pt" ? PT : EN;
  await page.goto(lang === "pt" ? "/try?lang=pt" : "/try");
  await expect(page.getByRole("heading", { name: strings.title })).toBeVisible();
  await page.getByLabel(strings.accept).check();
  await page.getByRole("button", { name: strings.start }).click();
  await expect(page.getByLabel(strings.drop)).toBeAttached();
}

function pdf(name: string, size = 64) {
  const buffer = Buffer.alloc(size, 0x20);
  buffer.write("%PDF-1.4\n");
  return { name, mimeType: "application/pdf", buffer };
}

function row(page: Page, name: string) {
  return page.getByRole("list", { name: EN.files }).getByRole("listitem").filter({ hasText: name });
}

// --- Notice and start (R-UI-03, R-SBX-01, R-UI-06, D-037 point 8) ---

test("the notice comes first and Start needs the box ticked", async ({ page }) => {
  const fake = await setup(page);
  await page.goto("/try");

  await expect(page.getByRole("heading", { name: EN.title })).toBeVisible();
  await expect(page.getByText(EN.notice)).toBeVisible();
  const start = page.getByRole("button", { name: EN.start });
  await expect(start).toBeDisabled();
  await expect(page.getByLabel(EN.drop)).toHaveCount(0);
  await expect(page.getByRole("progressbar")).toHaveCount(0);
  await expect(page.getByPlaceholder("Type your question…")).toHaveCount(0);

  await page.getByLabel(EN.accept).check();
  await expect(start).toBeEnabled();
  expect(fake.visitors).toHaveLength(0);
  expect(fake.creates).toHaveLength(0);
});

test("start asks for a new visitor token and creates the trial with it", async ({ page }) => {
  const fake = await setup(page, { storedToken: "v1.old" });
  await startTrial(page);

  expect(fake.visitors).toHaveLength(1);
  expect(fake.visitors[0].postDataJSON()).toEqual({ turnstile_token: "ts-pass-1" });
  expect(fake.creates).toHaveLength(1);
  expect(fake.creates[0].headers()["authorization"]).toBe("Bearer v1.new-1");
  expect(fake.creates[0].postDataJSON()).toEqual({ accept_notice: true, locale: "en" });
  await expect.poll(() => fake.statuses.length).toBeGreaterThan(0);
  expect(fake.statuses[0].headers()["authorization"]).toBe("Bearer v1.new-1");
  expect(await page.evaluate((key) => window.localStorage.getItem(key), TOKEN_KEY)).toBe("v1.new-1");
});

test("the Portuguese page creates a Portuguese trial", async ({ page }) => {
  const fake = await setup(page);
  await page.goto("/try?lang=pt");

  await expect(page.getByRole("heading", { name: PT.title })).toBeVisible();
  await expect(page.getByText(PT.notice)).toBeVisible();
  await page.getByLabel(PT.accept).check();
  await page.getByRole("button", { name: PT.start }).click();
  await expect(page.getByLabel(PT.drop)).toBeAttached();
  expect(fake.creates[0].postDataJSON()).toEqual({ accept_notice: true, locale: "pt" });
});

test("a start that fails shows an error and can be retried", async ({ page }) => {
  const fake = await setup(page);
  fake.createAnswers.push(500);
  await page.goto("/try");
  await expect(page.getByRole("heading", { name: EN.title })).toBeVisible();
  await page.getByLabel(EN.accept).check();
  await page.getByRole("button", { name: EN.start }).click();

  await expect(page.getByText(EN.error)).toBeVisible();
  await expect(page.getByLabel(EN.drop)).toHaveCount(0);
  await expect(page.getByRole("button", { name: EN.start })).toBeEnabled();

  await page.getByRole("button", { name: EN.start }).click();
  await expect(page.getByLabel(EN.drop)).toBeAttached();
  expect(fake.creates).toHaveLength(2);
});

// --- Upload, files and budget (R-SBX-04, ui-brief 4.2 and 4.3, D-038) ---

test("limits under the drop zone come from configuration", async ({ page }) => {
  await setup(page);
  await startTrial(page);
  await expect(page.getByText(EN.limits)).toBeVisible();
});

test("uploads go one at a time with the token and show each file status", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  const fake = await setup(page, {
    onUpload: async (name, index) => {
      if (index === 0) await gate;
      return { status: 201, pages: name === "a.pdf" ? 12 : 7 };
    },
  });
  await startTrial(page);

  await page.getByLabel(EN.drop).setInputFiles([pdf("a.pdf"), pdf("b.pdf")]);
  await expect(row(page, "a.pdf")).toContainText(EN.reading);
  await expect(row(page, "b.pdf")).toContainText(EN.waiting);
  expect(fake.uploads).toHaveLength(1);

  release();
  await expect.poll(() => fake.uploads.length).toBe(2);
  expect(fake.maxInFlight).toBe(1);
  for (const upload of fake.uploads) {
    expect(upload.headers()["authorization"]).toBe("Bearer v1.new-1");
    expect(upload.headers()["content-type"]).toMatch(/^multipart\/form-data; boundary=/);
  }
  expect(fake.uploads.map(uploadedName)).toEqual(["a.pdf", "b.pdf"]);

  fake.docs[0].status = "ready";
  fake.docs[1].status = "processing";
  await expect(row(page, "a.pdf")).toContainText("Ready · 12 pages");
  await expect(row(page, "b.pdf")).toContainText(EN.reading);

  const meter = page.getByRole("progressbar", { name: EN.pages });
  await expect(meter).toHaveAttribute("aria-valuenow", "19");
  await expect(meter).toHaveAttribute("aria-valuemax", "100");
  await expect(meter).toHaveAttribute("aria-valuemin", "0");
  await expect(page.getByText("19 of 100")).toBeVisible();
  await expect(page.getByText("2 of 5")).toBeVisible();
  await expect(page.getByText("Deleted in 12 h")).toBeVisible();
});

const REASONS: Array<[string, UploadAnswer, string]> = [
  ["r-size.pdf", { status: 413, json: { reason: "file_too_large" } }, "the file is larger than 2 MB."],
  ["r-type.pdf", { status: 422, json: { reason: "not_pdf" } }, "it isn't a PDF."],
  ["r-pages.pdf", { status: 422, json: { reason: "too_many_pages" } }, "it has more than 30 pages."],
  ["r-budget.pdf", { status: 422, json: { reason: "page_budget" } }, "it would go over your 90-page budget."],
  ["r-notext.pdf", { status: 422, json: { reason: "no_text" } }, "no readable text. Is it a scanned image?"],
  ["r-chars.pdf", { status: 422, json: { reason: "page_too_long" } }, "a page has more than 5000 characters of text."],
  ["r-text.pdf", { status: 422, json: { reason: "text_budget" } }, "it would go over your text budget."],
  ["r-global.pdf", { status: 429, json: { reason: "limit_reached" } }, "the demo has reached today's upload limit. Try again tomorrow."],
  ["r-timeout.pdf", { status: 422, json: { reason: "parse_timeout" } }, "it took too long to read."],
  ["r-files.pdf", { status: 422, json: { reason: "too_many_files" } }, "you already have 4 files."],
  ["r-busy.pdf", { status: 429, json: { reason: "busy" } }, "another file is being read right now. Try again in a moment."],
  ["r-bad.pdf", { status: 422, json: { reason: "bad_request" } }, EN.other],
  ["r-storage.pdf", { status: 503, json: { reason: "storage_unavailable" } }, EN.other],
  ["r-new.pdf", { status: 422, json: { reason: "a_future_code" } }, EN.other],
  ["r-noreason.pdf", { status: 422, json: { detail: "x" } }, EN.other],
  ["r-html.pdf", { status: 502, body: "<html>Bad Gateway</html>" }, EN.other],
];

test("a rejected file shows its reason", async ({ page }) => {
  const byName = new Map(REASONS.map(([name, answer]) => [name, answer]));
  const fake = await setup(page, { onUpload: (name) => byName.get(name) ?? { status: 599 } });
  await startTrial(page);

  await page.getByLabel(EN.drop).setInputFiles(REASONS.map(([name]) => pdf(name)));
  await expect.poll(() => fake.uploads.length).toBe(REASONS.length);
  for (const [name, , text] of REASONS) {
    await expect(row(page, name)).toContainText(`Rejected: ${text}`);
  }
  expect(fake.maxInFlight).toBe(1);
  expect(fake.docs).toHaveLength(0);
});

test("a file over the size limit is rejected without a request", async ({ page }) => {
  const fake = await setup(page);
  await startTrial(page);

  await page.getByLabel(EN.drop).setInputFiles([pdf("big.pdf", 2 * MIB + 1), pdf("edge.pdf", 2 * MIB)]);
  await expect(row(page, "big.pdf")).toContainText("Rejected: the file is larger than 2 MB.");
  await expect.poll(() => fake.uploads.length).toBe(1);
  expect(fake.uploads.map(uploadedName)).toEqual(["edge.pdf"]);
});

test("a file the worker failed shows as rejected", async ({ page }) => {
  await setup(page, {
    docs: [
      doc("scan.pdf", "failed", 4, "no_text"),
      doc("broken.pdf", "failed", 2, "embedding_failed"),
      doc("late.pdf", "failed", 2, "limit_reached"),
    ],
  });
  await startTrial(page);

  await expect(row(page, "scan.pdf")).toContainText("Rejected: no readable text. Is it a scanned image?");
  await expect(row(page, "broken.pdf")).toContainText(`Rejected: ${EN.other}`);
  await expect(row(page, "late.pdf")).toContainText(
    "Rejected: the demo has reached today's upload limit. Try again tomorrow.",
  );
});

test("the status is polled until no file is waiting or reading", async ({ page }) => {
  const fake = await setup(page, { docs: [doc("slow.pdf", "pending", 5)] });
  await startTrial(page);

  await expect(row(page, "slow.pdf")).toContainText(EN.waiting);
  await expect(page.getByPlaceholder("Type your question…")).toHaveCount(0);
  const before = fake.statuses.length;
  await expect.poll(() => fake.statuses.length, { timeout: 10_000 }).toBeGreaterThan(before);

  fake.docs[0].status = "ready";
  await expect(row(page, "slow.pdf")).toContainText("Ready · 5 pages");
  const settled = fake.statuses.length;
  await page.waitForTimeout(5_000);
  expect(fake.statuses.length).toBe(settled);
});

// --- Chat (ui-brief 4.4) ---

test("the chat appears once a file is ready and asks the trial", async ({ page }) => {
  const fake = await setup(page, { docs: [doc("handbook.pdf", "ready", 3)] });
  await startTrial(page);

  await expect(page.getByText(EN.chatEmpty)).toBeVisible();
  await expect(page.getByRole("button", { name: "Close" })).toHaveCount(0);
  await expect(page.getByText("Try asking:")).toHaveCount(0);

  await page.getByPlaceholder("Type your question…").fill("How long is the warranty?");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("The warranty lasts two years.")).toBeVisible();

  expect(fake.visitors).toHaveLength(1);
  expect(fake.configs[0].headers()["authorization"]).toBe("Bearer v1.new-1");
  expect(fake.messages).toHaveLength(1);
  expect(fake.messages[0].headers()["authorization"]).toBe("Bearer v1.new-1");
});

// --- Lost trial (T-033 point 8) and safe text ---

test("a lost trial asks to start again", async ({ page }) => {
  const fake = await setup(page, { docs: [doc("slow.pdf", "pending", 5)] });
  await startTrial(page);
  await expect(row(page, "slow.pdf")).toContainText(EN.waiting);

  fake.statusAnswers.push(404);
  await expect(page.getByText(EN.lost)).toBeVisible();
  await expect(page.getByRole("button", { name: EN.start })).toBeVisible();
  const settled = fake.statuses.length;
  await page.waitForTimeout(5_000);
  expect(fake.statuses.length).toBe(settled);
});

test("an upload refused with 401 also asks to start again", async ({ page }) => {
  await setup(page, { onUpload: () => ({ status: 401, json: { detail: "Unauthorized" } }) });
  await startTrial(page);

  await page.getByLabel(EN.drop).setInputFiles([pdf("a.pdf")]);
  await expect(page.getByText(EN.lost)).toBeVisible();
  await expect(page.getByRole("button", { name: EN.start })).toBeVisible();
});

test("file names are shown as text", async ({ page }) => {
  const name = "<img src=x onerror=window.__t034=1>.pdf";
  await setup(page);
  await startTrial(page);

  await page.getByLabel(EN.drop).setInputFiles([pdf(name)]);
  await expect(row(page, name)).toBeVisible();
  await expect(page.getByRole("list", { name: EN.files }).locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).__t034)).toBeUndefined();
});
