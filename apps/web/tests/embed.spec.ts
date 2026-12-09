import { expect, type Page, type Request, test } from "@playwright/test";

// Acceptance tests for T-030: the embed page /embed/<key> (R-WID-05, R-WID-06, R-ANS-07,
// docs/spec/ui-brief.md sections 2, 3 and 7). Every /v1 call and the Turnstile script
// are answered inside the browser; nothing reaches the API or Cloudflare.

const TOKEN_KEY = "crosscheck.visitor_token";
const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";

// Replaces Cloudflare's script: render() calls back with a fixed token, reset() calls
// the last callback again, and an onload=<name> query parameter is honoured.
const TURNSTILE_STUB = `
(() => {
  let last = null;
  let count = 0;
  window.turnstile = {
    render(container, options) {
      last = options;
      window.__turnstileSitekey = options.sitekey;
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

const AVIATION = {
  key: "pk_aviation_demo",
  config: {
    name: "Ridgeline Aero Maintenance",
    locale: "en",
    suggested_questions: [
      "How long must maintenance records be kept?",
      "Is my aircraft airworthy?",
      "Quem pode aprovar um avião para retorno ao serviço?",
    ],
    notices: [],
  },
};

const CLINIC = {
  key: "pk_clinic_demo",
  config: {
    name: "Clínica Serra Clara",
    locale: "pt",
    suggested_questions: ["Qual é o horário de atendimento?"],
    notices: [],
  },
};

const USAGE_FREE = {
  latency_ms: 1840,
  tokens_in: 2950,
  tokens_out: 210,
  cost_usd: 0,
  provider_slot: "free-gemini",
};

const LONG_WORD = "x".repeat(240);

function answered(overrides: Record<string, unknown> = {}) {
  return {
    conversation_id: "11111111-1111-4111-8111-111111111111",
    outcome: "answered",
    language: "en",
    statements: [
      { text: "Records of maintenance must be kept until the work is repeated.", sources: [1] },
      { text: "Total time in service must be kept permanently.", sources: [1, 2] },
    ],
    sources: [
      {
        n: 1,
        document_id: "d0000000-0000-4000-8000-000000000001",
        title: "Aviation Maintenance Technician Handbook",
        page: 72,
        quote: "the records shall be retained until the work is repeated or superseded",
        revision: "FAA-H-8083-30B",
        url: "/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.abc#page=72",
      },
      {
        n: 2,
        document_id: "d0000000-0000-4000-8000-000000000002",
        title: "Advisory Circular 43-9D",
        page: 3,
        quote: "total time in service of the airframe",
        revision: null,
        url: "/v1/documents/d0000000-0000-4000-8000-000000000002/file?t=f1.def#page=3",
      },
    ],
    related: [],
    usage: USAGE_FREE,
    ...overrides,
  };
}

type Recorded = { visitors: Request[]; configs: Request[]; messages: Request[] };

type MessageHandler = (request: Request, index: number) => Promise<unknown> | unknown;

async function setup(
  page: Page,
  options: {
    tenant?: typeof AVIATION;
    storedToken?: string;
    configStatuses?: number[];
    onMessage?: MessageHandler;
  } = {},
): Promise<Recorded> {
  const tenant = options.tenant ?? AVIATION;
  const recorded: Recorded = { visitors: [], configs: [], messages: [] };
  const configStatuses = [...(options.configStatuses ?? [])];

  await page.route(TURNSTILE_SCRIPT, (route) =>
    route.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );
  await page.route("**/v1/visitors", (route) => {
    recorded.visitors.push(route.request());
    return route.fulfill({
      status: 201,
      json: { visitor_token: `v1.new-${recorded.visitors.length}` },
    });
  });
  await page.route(`**/v1/assistants/${tenant.key}`, (route) => {
    recorded.configs.push(route.request());
    const status = configStatuses.shift() ?? 200;
    return status === 200
      ? route.fulfill({ json: tenant.config })
      : route.fulfill({ status, json: { detail: "error" } });
  });
  await page.route(`**/v1/assistants/${tenant.key}/messages`, async (route) => {
    const index = recorded.messages.push(route.request()) - 1;
    const result = options.onMessage
      ? await options.onMessage(route.request(), index)
      : answered();
    if (typeof result === "number") {
      return route.fulfill({ status: result, json: { detail: "error" } });
    }
    return route.fulfill({ json: result });
  });

  if (options.storedToken) {
    const token = options.storedToken;
    await page.addInitScript(
      ([key, value]) => window.localStorage.setItem(key, value),
      [TOKEN_KEY, token],
    );
  }
  return recorded;
}

async function open(page: Page, tenant = AVIATION) {
  await page.goto(`/embed/${tenant.key}`);
  await expect(page.getByTestId("panel")).toBeVisible();
}

async function ask(page: Page, question: string) {
  await page.getByPlaceholder("Type your question…").fill(question);
  await page.getByRole("button", { name: "Send" }).click();
}

// --- Visitor token (D-007, D-019, architecture section 6) ---

test("without a stored token, runs Turnstile, stores the visitor token and loads the config with it", async ({
  page,
}) => {
  const recorded = await setup(page);
  await open(page);

  await expect(page.getByText("Ridgeline Aero Maintenance assistant")).toBeVisible();
  await expect(
    page.getByText("Answers only from this company's documents, with the page as proof."),
  ).toBeVisible();
  expect(recorded.visitors).toHaveLength(1);
  expect(recorded.visitors[0].postDataJSON()).toEqual({ turnstile_token: "ts-pass-1" });
  expect(await page.evaluate(() => (window as unknown as Record<string, string>).__turnstileSitekey)).toBe(
    "1x00000000000000000000AA",
  );
  expect(await page.evaluate((key) => window.localStorage.getItem(key), TOKEN_KEY)).toBe("v1.new-1");
  expect(recorded.configs.at(-1)?.headers()["authorization"]).toBe("Bearer v1.new-1");
});

test("with a stored token, skips Turnstile and sends the stored token", async ({ page }) => {
  const recorded = await setup(page, { storedToken: "v1.stored" });
  await open(page);

  await expect(page.getByText("Ridgeline Aero Maintenance assistant")).toBeVisible();
  expect(recorded.visitors).toHaveLength(0);
  expect(recorded.configs[0].headers()["authorization"]).toBe("Bearer v1.stored");
});

test("a 401 replaces the stored token through Turnstile and retries once", async ({ page }) => {
  const recorded = await setup(page, { storedToken: "v1.expired", configStatuses: [401] });
  await open(page);

  await expect(page.getByText("Ridgeline Aero Maintenance assistant")).toBeVisible();
  expect(recorded.visitors).toHaveLength(1);
  expect(recorded.configs.map((r) => r.headers()["authorization"])).toEqual([
    "Bearer v1.expired",
    "Bearer v1.new-1",
  ]);
  expect(await page.evaluate((key) => window.localStorage.getItem(key), TOKEN_KEY)).toBe("v1.new-1");
});

// --- Empty state and input (ui-brief 2.2) ---

test("shows the suggested questions and a click on one sends it", async ({ page }) => {
  const recorded = await setup(page, { storedToken: "v1.stored" });
  await open(page);

  await expect(page.getByText("Try asking:")).toBeVisible();
  for (const question of AVIATION.config.suggested_questions) {
    await expect(page.getByRole("button", { name: question })).toBeVisible();
  }
  await page.getByRole("button", { name: AVIATION.config.suggested_questions[0] }).click();

  await expect(page.getByText("Total time in service must be kept permanently.")).toBeVisible();
  expect(recorded.messages[0].postDataJSON()).toEqual({
    question: AVIATION.config.suggested_questions[0],
  });
  expect(recorded.messages[0].headers()["authorization"]).toBe("Bearer v1.stored");
});

test("the counter shows QUESTION_MAX_CHARS and sending is disabled above it or when blank", async ({
  page,
}) => {
  await setup(page, { storedToken: "v1.stored" });
  await open(page);
  const input = page.getByPlaceholder("Type your question…");
  const send = page.getByRole("button", { name: "Send" });

  await expect(page.getByText("0 / 120")).toBeVisible();
  await expect(send).toBeDisabled();
  await input.fill("   ");
  await expect(send).toBeDisabled();
  await input.fill("a".repeat(120));
  await expect(page.getByText("120 / 120")).toBeVisible();
  await expect(send).toBeEnabled();
  await input.fill("a".repeat(121));
  await expect(page.getByText("121 / 120")).toBeVisible();
  await expect(send).toBeDisabled();
});

test("a second question carries the conversation id of the first answer", async ({ page }) => {
  const recorded = await setup(page, { storedToken: "v1.stored" });
  await open(page);

  await ask(page, "First question?");
  await expect(page.getByText("Total time in service must be kept permanently.")).toHaveCount(1);
  await ask(page, "Second question?");
  await expect(page.getByText("Total time in service must be kept permanently.")).toHaveCount(2);

  expect(recorded.messages[0].postDataJSON()).toEqual({ question: "First question?" });
  expect(recorded.messages[1].postDataJSON()).toEqual({
    question: "Second question?",
    conversation_id: "11111111-1111-4111-8111-111111111111",
  });
  await expect(page.getByText("First question?")).toBeVisible();
  await expect(page.getByText("Second question?")).toBeVisible();
});

// --- R-WID-06: working steps ---

test("R-WID-06: while waiting, shows both steps and the question; they go away with the answer", async ({
  page,
}) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await setup(page, {
    storedToken: "v1.stored",
    onMessage: async () => {
      await gate;
      return answered();
    },
  });
  await open(page);

  await ask(page, "How long must maintenance records be kept?");
  const working = page.getByTestId("working");
  await expect(working).toBeVisible();
  await expect(working).toHaveAttribute("role", "status");
  await expect(working).toContainText("Working on it…");
  await expect(working).toContainText("Searching the documents");
  await expect(working).toContainText("Checking the sources");
  await expect(page.getByText("How long must maintenance records be kept?")).toBeVisible();

  release();
  await expect(page.getByText("Total time in service must be kept permanently.")).toBeVisible();
  await expect(working).toHaveCount(0);
});

test("R-WID-06: a Portuguese assistant shows the steps in Portuguese", async ({ page }) => {
  let release!: () => void;
  const gate = new Promise<void>((resolve) => (release = resolve));
  await setup(page, {
    tenant: CLINIC,
    storedToken: "v1.stored",
    onMessage: async () => {
      await gate;
      return answered({ language: "pt" });
    },
  });
  await open(page, CLINIC);

  await expect(page.getByText("Assistente Clínica Serra Clara")).toBeVisible();
  await expect(page.getByText("Experimente perguntar:")).toBeVisible();
  await page.getByPlaceholder("Digite sua pergunta…").fill("Qual é o horário?");
  await page.getByRole("button", { name: "Enviar" }).click();

  const working = page.getByTestId("working");
  await expect(working).toContainText("Trabalhando nisso…");
  await expect(working).toContainText("Procurando nos documentos");
  await expect(working).toContainText("Conferindo as fontes");
  release();
  await expect(working).toHaveCount(0);
});

// --- R-ANS-07: source cards ---

test("R-ANS-07: each source shows title, page, quote, revision and an Open PDF link to the page", async ({
  page,
}) => {
  await setup(page, { storedToken: "v1.stored" });
  await open(page);
  await ask(page, "How long must maintenance records be kept?");

  await expect(page.getByText("Sources", { exact: true })).toBeVisible();
  const cards = page.getByTestId("source-card");
  await expect(cards).toHaveCount(2);

  const first = cards.nth(0);
  await expect(first).toContainText("1");
  await expect(first).toContainText("Aviation Maintenance Technician Handbook");
  await expect(first).toContainText("page 72");
  await expect(first).toContainText(
    "the records shall be retained until the work is repeated or superseded",
  );
  await expect(first).toContainText("Revision FAA-H-8083-30B");
  const link = first.getByRole("link", { name: /Open PDF/ });
  expect(await link.evaluate((a) => (a as HTMLAnchorElement).href)).toBe(
    "http://127.0.0.1:3100/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.abc#page=72",
  );
  await expect(link).toHaveAttribute("target", "_blank");
  await expect(link).toHaveAttribute("rel", /noopener/);

  const second = cards.nth(1);
  await expect(second).toContainText("Advisory Circular 43-9D");
  await expect(second).toContainText("page 3");
  await expect(second).not.toContainText("Revision");
  expect(
    await second.getByRole("link", { name: /Open PDF/ }).evaluate((a) => (a as HTMLAnchorElement).href),
  ).toBe("http://127.0.0.1:3100/v1/documents/d0000000-0000-4000-8000-000000000002/file?t=f1.def#page=3");

  // Statements end with the numbers of their sources.
  await expect(page.getByTestId("panel")).toContainText("[1]");
  await expect(page.getByTestId("panel")).toContainText("[2]");
});

test("the usage line shows seconds, tokens and free when the cost is zero", async ({ page }) => {
  await setup(page, { storedToken: "v1.stored" });
  await open(page);
  await ask(page, "How long must maintenance records be kept?");

  await expect(page.getByText("1.8 s · 3,160 tokens · free")).toBeVisible();
});

test("model text is shown as inert text, never as HTML", async ({ page }) => {
  await setup(page, {
    storedToken: "v1.stored",
    onMessage: () =>
      answered({
        statements: [{ text: '<img src="/x.png" onerror="window.__pwned=1"><b>bold</b>', sources: [1] }],
      }),
  });
  await open(page);
  await ask(page, "Question?");

  await expect(page.getByText('<img src="/x.png" onerror="window.__pwned=1"><b>bold</b>')).toBeVisible();
  await expect(page.getByTestId("panel").locator("img")).toHaveCount(0);
  expect(await page.evaluate(() => (window as unknown as Record<string, unknown>).__pwned)).toBeUndefined();
});

// --- Other outcomes (ui-brief 2.5 to 2.8) ---

test("partially_verified shows the warning line above the kept statements", async ({ page }) => {
  await setup(page, {
    storedToken: "v1.stored",
    onMessage: () => answered({ outcome: "partially_verified" }),
  });
  await open(page);
  await ask(page, "Question?");

  await expect(
    page.getByText("Part of the answer could not be checked against the documents and was removed."),
  ).toBeVisible();
  await expect(page.getByTestId("source-card")).toHaveCount(2);
});

for (const outcome of ["refused_no_evidence", "refused_unverified"]) {
  test(`${outcome} shows the refusal and the possibly related sources, with no statement`, async ({
    page,
  }) => {
    await setup(page, {
      storedToken: "v1.stored",
      onMessage: () =>
        answered({
          outcome,
          statements: [],
          sources: [],
          related: [
            {
              title: "Aviation Maintenance Technician Handbook",
              page: 7,
              url: "/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.abc#page=7",
            },
          ],
        }),
    });
    await open(page);
    await ask(page, "Is my aircraft airworthy?");

    await expect(
      page.getByText(
        "I couldn't find this in Ridgeline Aero Maintenance's documents, so I won't answer it.",
      ),
    ).toBeVisible();
    await expect(page.getByText("Possibly related (not an answer):")).toBeVisible();
    const related = page.getByRole("link", { name: /Aviation Maintenance Technician Handbook/ });
    await expect(related).toContainText("page 7");
    expect(await related.evaluate((a) => (a as HTMLAnchorElement).href)).toBe(
      "http://127.0.0.1:3100/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.abc#page=7",
    );
    await expect(related).toHaveAttribute("target", "_blank");
    await expect(page.getByTestId("source-card")).toHaveCount(0);
  });
}

test("limit_reached shows the limit message, a home page link, and disables the input", async ({
  page,
}) => {
  await setup(page, {
    storedToken: "v1.stored",
    onMessage: () =>
      answered({ outcome: "limit_reached", statements: [], sources: [], related: [] }),
  });
  await open(page);
  await ask(page, "Question?");

  await expect(page.getByText("The demo has reached its limit for now. Come back later.")).toBeVisible();
  const home = page.getByRole("link", { name: "Go to the home page" });
  expect(await home.evaluate((a) => (a as HTMLAnchorElement).href)).toBe("http://127.0.0.1:3100/");
  await expect(home).toHaveAttribute("target", "_blank");
  await expect(page.getByPlaceholder("Questions are paused")).toBeDisabled();
  await expect(page.getByRole("button", { name: "Send" })).toBeDisabled();
});

test("an error outcome keeps the question in the input and Try again sends it again", async ({
  page,
}) => {
  const recorded = await setup(page, {
    storedToken: "v1.stored",
    onMessage: (_request, index) =>
      index === 0
        ? answered({ outcome: "error", statements: [], sources: [], related: [] })
        : answered(),
  });
  await open(page);
  await ask(page, "What about records?");

  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();
  await expect(page.getByPlaceholder("Type your question…")).toHaveValue("What about records?");
  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Total time in service must be kept permanently.")).toBeVisible();
  // The error response still names its conversation (the API stores the turn), so the retry continues it.
  expect(recorded.messages[1].postDataJSON()).toEqual({
    question: "What about records?",
    conversation_id: "11111111-1111-4111-8111-111111111111",
  });
});

test("a 401 on a question gets a new token and retries once without the old conversation id", async ({
  page,
}) => {
  const recorded = await setup(page, {
    storedToken: "v1.stored",
    onMessage: (_request, index) => (index === 1 ? 401 : answered()),
  });
  await open(page);
  await ask(page, "First question?");
  await expect(page.getByText("Total time in service must be kept permanently.")).toHaveCount(1);
  await ask(page, "Second question?");
  await expect(page.getByText("Total time in service must be kept permanently.")).toHaveCount(2);

  expect(recorded.visitors).toHaveLength(1);
  expect(recorded.messages).toHaveLength(3);
  expect(recorded.messages[1].postDataJSON()).toEqual({
    question: "Second question?",
    conversation_id: "11111111-1111-4111-8111-111111111111",
  });
  // A new token is a new visitor, and the API refuses another visitor's conversation.
  expect(recorded.messages[2].headers()["authorization"]).toBe("Bearer v1.new-1");
  expect(recorded.messages[2].postDataJSON()).toEqual({ question: "Second question?" });
});

test("an HTTP failure shows the error state", async ({ page }) => {
  await setup(page, { storedToken: "v1.stored", onMessage: () => 500 });
  await open(page);
  await ask(page, "What about records?");

  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();
  await expect(page.getByPlaceholder("Type your question…")).toHaveValue("What about records?");
});

// --- Close (ui-brief 2.2, 6) ---

test("Close and Esc post crosscheck:close to the parent window", async ({ page }) => {
  await setup(page, { storedToken: "v1.stored" });
  await open(page);
  await page.evaluate(() => {
    const w = window as unknown as { __closes: unknown[] };
    w.__closes = [];
    window.addEventListener("message", (event) => w.__closes.push(event.data));
  });

  await page.getByRole("button", { name: "Close" }).click();
  await page.keyboard.press("Escape");

  await expect
    .poll(() => page.evaluate(() => (window as unknown as { __closes: unknown[] }).__closes))
    .toEqual([{ type: "crosscheck:close" }, { type: "crosscheck:close" }]);
});

// --- R-WID-05: widths ---

for (const viewport of [
  { width: 360, height: 640 },
  { width: 400, height: 640 },
  { width: 1440, height: 900 },
]) {
  test(`R-WID-05: at ${viewport.width} px the panel fills the frame with no horizontal scroll`, async ({
    page,
  }) => {
    await page.setViewportSize(viewport);
    await setup(page, {
      storedToken: "v1.stored",
      onMessage: () =>
        answered({
          statements: [{ text: `A long unbroken word ${LONG_WORD}.`, sources: [1] }],
          sources: [{ ...answered().sources[0], title: `Title ${LONG_WORD}`, quote: `Quote ${LONG_WORD}` }],
        }),
    });
    await open(page);
    // Within QUESTION_MAX_CHARS (120) and still far wider than the panel if it did not wrap.
    await ask(page, `Question ${"x".repeat(100)}`);
    await expect(page.getByTestId("source-card")).toHaveCount(1);

    const box = await page.getByTestId("panel").boundingBox();
    expect(box).toEqual({ x: 0, y: 0, width: viewport.width, height: viewport.height });
    const overflow = await page.evaluate(
      () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
    );
    expect(overflow).toBeLessThanOrEqual(0);

    for (const control of [
      page.getByPlaceholder("Type your question…"),
      page.getByRole("button", { name: "Send" }),
    ]) {
      const controlBox = await control.boundingBox();
      expect(controlBox).not.toBeNull();
      expect(controlBox!.x).toBeGreaterThanOrEqual(0);
      expect(controlBox!.x + controlBox!.width).toBeLessThanOrEqual(viewport.width);
      expect(controlBox!.y + controlBox!.height).toBeLessThanOrEqual(viewport.height);
    }
  });
}
