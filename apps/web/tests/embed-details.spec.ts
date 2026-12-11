import { expect, type Page, test } from "@playwright/test";

const TURNSTILE_SCRIPT = "https://challenges.cloudflare.com/turnstile/v0/api.js**";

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
  };
})();
`;

const TURNSTILE_CHALLENGE_STUB = `
(() => {
  window.turnstile = {
    render(container, options) {
      const btn = document.createElement("button");
      btn.type = "button";
      btn.textContent = "Complete Turnstile";
      btn.onclick = () => options.callback("ts-interactive-1");
      container.appendChild(btn);
      return "widget-challenge";
    },
    reset() {},
    remove() {},
  };
})();
`;

const AVIATION_CONFIG = {
  name: "Ridgeline Aero Maintenance",
  locale: "en",
  suggested_questions: ["How long must maintenance records be kept?"],
  notices: [],
};

const CLINIC_CONFIG = {
  name: "Clínica Serra Clara",
  locale: "pt",
  suggested_questions: ["Qual é o horário de atendimento?"],
  notices: [],
};

function makeAnswer(overrides: Record<string, unknown> = {}) {
  return {
    conversation_id: "22222222-2222-4222-8222-222222222222",
    outcome: "answered",
    language: "en",
    statements: [
      { text: "First statement.", sources: [1] },
      { text: "Second statement.", sources: [2] },
    ],
    sources: [
      {
        n: 1,
        document_id: "d0000000-0000-4000-8000-000000000001",
        title: "Handbook",
        page: 10,
        quote: "Short excerpt.",
        revision: "Rev A",
        url: "/v1/documents/d0000000-0000-4000-8000-000000000001/file?t=f1.a#page=10",
      },
      {
        n: 2,
        document_id: "d0000000-0000-4000-8000-000000000002",
        title: "Circular",
        page: 4,
        quote:
          "This is a deliberately long excerpt that wraps across well more than three lines inside a narrow widget panel so that the line clamp activates and offers the visitor a button to reveal the rest of the quotation in full without cutting off the evidence.",
        revision: null,
        url: "/v1/documents/d0000000-0000-4000-8000-000000000002/file?t=f1.b#page=4",
      },
    ],
    related: [],
    usage: {
      latency_ms: 1840,
      tokens_in: 2950,
      tokens_out: 210,
      cost_usd: 0,
      provider_slot: "free-gemini",
    },
    ...overrides,
  };
}

async function seedStoredToken(page: Page, token = "v1.stored") {
  await page.addInitScript(
    ([key, value]) => window.localStorage.setItem(key, value),
    ["crosscheck.visitor_token", token],
  );
}

test("citation link highlights its card in the same turn and long quotes expand with Show more", async ({
  page,
}) => {
  await page.setViewportSize({ width: 400, height: 640 });
  await seedStoredToken(page);
  await page.route(TURNSTILE_SCRIPT, (r) =>
    r.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );
  await page.route("**/v1/assistants/pk_aviation_demo", (r) => r.fulfill({ json: AVIATION_CONFIG }));
  await page.route("**/v1/assistants/pk_aviation_demo/messages", (r) =>
    r.fulfill({ json: makeAnswer() }),
  );

  await page.goto("/embed/pk_aviation_demo");
  const input = page.getByPlaceholder("Type your question…");
  await expect(input).toBeFocused();

  // Shift+Enter inserts a newline without sending; Enter sends the question.
  await input.type("Line one");
  await input.press("Shift+Enter");
  await input.type("Line two");
  await expect(input).toHaveValue("Line one\nLine two");
  await expect(page.getByTestId("source-card")).toHaveCount(0);

  await input.press("Enter");
  const cards = page.getByTestId("source-card");
  await expect(cards).toHaveCount(2);

  // Short quote has no Show more; long quote has Show more and expands on click.
  await expect(cards.nth(0).getByRole("button", { name: "Show more" })).toHaveCount(0);
  const showMore = cards.nth(1).getByRole("button", { name: "Show more" });
  await expect(showMore).toBeVisible();
  await showMore.click();
  await expect(showMore).toHaveCount(0);

  // Following [2] highlights card 2 in that turn.
  await page.getByRole("link", { name: "[2]" }).click();
  await expect(cards.nth(1)).toHaveAttribute("data-highlighted", "true");
  await expect(cards.nth(0)).not.toHaveAttribute("data-highlighted", "true");
});

test("Portuguese paid usage line and both-null-tokens usage line format according to locale", async ({
  page,
}) => {
  let call = 0;
  await seedStoredToken(page);
  await page.route("**/v1/assistants/pk_clinic_demo", (r) => r.fulfill({ json: CLINIC_CONFIG }));
  await page.route("**/v1/assistants/pk_clinic_demo/messages", (r) => {
    call += 1;
    if (call === 1) {
      return r.fulfill({
        json: makeAnswer({
          usage: {
            latency_ms: 1840,
            tokens_in: 2950,
            tokens_out: 210,
            cost_usd: 0.00045,
            provider_slot: "paid-gemini",
          },
        }),
      });
    }
    return r.fulfill({
      json: makeAnswer({
        usage: {
          latency_ms: 1840,
          tokens_in: null,
          tokens_out: null,
          cost_usd: 0,
          provider_slot: null,
        },
      }),
    });
  });

  await page.goto("/embed/pk_clinic_demo");
  await page.getByRole("button", { name: "Qual é o horário de atendimento?" }).click();
  await expect(page.getByText("1,8 s · 3.160 tokens · US$ 0,00045")).toBeVisible();

  await page.getByPlaceholder("Digite sua pergunta…").fill("Outra pergunta");
  await page.getByRole("button", { name: "Enviar" }).click();
  await expect(page.getByText("1,8 s · gratuito")).toBeVisible();
});

test("visible Turnstile challenge appears in place of suggestions until completed", async ({
  page,
}) => {
  await page.route(TURNSTILE_SCRIPT, (r) =>
    r.fulfill({ contentType: "text/javascript", body: TURNSTILE_CHALLENGE_STUB }),
  );
  await page.route("**/v1/visitors", (r) =>
    r.fulfill({ status: 201, json: { visitor_token: "v1.interactive" } }),
  );
  await page.route("**/v1/assistants/pk_aviation_demo", (r) => r.fulfill({ json: AVIATION_CONFIG }));

  await page.goto("/embed/pk_aviation_demo");
  const challenge = page.getByRole("button", { name: "Complete Turnstile" });
  await expect(challenge).toBeVisible();
  await expect(page.getByText("Try asking:")).toHaveCount(0);

  await challenge.click();
  await expect(page.getByText("Try asking:")).toBeVisible();
  await expect(
    page.getByRole("button", { name: "How long must maintenance records be kept?" }),
  ).toBeVisible();
});

test("failed POST /v1/visitors shows error state and Try again recovers", async ({ page }) => {
  let visitorCalls = 0;
  await page.route(TURNSTILE_SCRIPT, (r) =>
    r.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );
  await page.route("**/v1/visitors", (r) => {
    visitorCalls += 1;
    if (visitorCalls === 1) {
      return r.fulfill({ status: 403, json: { detail: "challenge_failed" } });
    }
    return r.fulfill({ status: 201, json: { visitor_token: "v1.recovered" } });
  });
  await page.route("**/v1/assistants/pk_aviation_demo", (r) => r.fulfill({ json: AVIATION_CONFIG }));

  await page.goto("/embed/pk_aviation_demo");
  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();

  await page.getByRole("button", { name: "Try again" }).click();
  await expect(page.getByText("Ridgeline Aero Maintenance assistant")).toBeVisible();
  expect(visitorCalls).toBe(2);
});

test("a second 401 on config or on a question stops retrying and shows the error state", async ({
  page,
}) => {
  let configCalls = 0;
  await seedStoredToken(page, "v1.bad");
  await page.route(TURNSTILE_SCRIPT, (r) =>
    r.fulfill({ contentType: "text/javascript", body: TURNSTILE_STUB }),
  );
  await page.route("**/v1/visitors", (r) =>
    r.fulfill({ status: 201, json: { visitor_token: "v1.still-bad" } }),
  );
  await page.route("**/v1/assistants/pk_bad_key", (r) => {
    configCalls += 1;
    return r.fulfill({ status: 401, json: { detail: "unauthorized" } });
  });

  await page.goto("/embed/pk_bad_key");
  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();
  expect(configCalls).toBe(2);

  // Now verify a second 401 on POST /messages stops after 1 retry and restores the question.
  let messageCalls = 0;
  await page.route("**/v1/assistants/pk_aviation_demo", (r) => r.fulfill({ json: AVIATION_CONFIG }));
  await page.route("**/v1/assistants/pk_aviation_demo/messages", (r) => {
    messageCalls += 1;
    return r.fulfill({ status: 401, json: { detail: "unauthorized" } });
  });

  await page.goto("/embed/pk_aviation_demo");
  await page.getByPlaceholder("Type your question…").fill("Keep this text");
  await page.getByRole("button", { name: "Send" }).click();
  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();
  await expect(page.getByPlaceholder("Type your question…")).toHaveValue("Keep this text");
  expect(messageCalls).toBe(2);
});

test("unknown assistant key (404) shows the error state and home page still works", async ({
  page,
}) => {
  await seedStoredToken(page);
  await page.route("**/v1/assistants/pk_unknown", (r) =>
    r.fulfill({ status: 404, json: { detail: "not_found" } }),
  );

  await page.goto("/embed/pk_unknown");
  await expect(page.getByText("Something went wrong. Your question was not answered.")).toBeVisible();

  await page.goto("/");
  // T-032 (D-036 point 4): the home page is the ui-brief home, without the API status.
  await expect(
    page.getByRole("heading", { level: 1, name: "Customer-service assistants you can check" }),
  ).toBeVisible();
});
