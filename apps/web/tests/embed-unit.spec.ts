import { expect, test } from "@playwright/test";

import { parseEmbedConfig } from "../lib/embed-config";
import {
  countChars,
  formatUsage,
  resolveWidgetLocale,
  safeHref,
} from "../lib/widget-strings";

function captureConsoleErrors(fn: () => void): { error: unknown; logged: string[] } {
  const logged: string[] = [];
  const original = console.error;
  console.error = (...args: unknown[]) => {
    logged.push(args.map(String).join(" "));
  };
  try {
    fn();
    return { error: null, logged };
  } catch (error) {
    return { error, logged };
  } finally {
    console.error = original;
  }
}

test("parseEmbedConfig reads valid trimmed values", () => {
  expect(
    parseEmbedConfig({
      TURNSTILE_SITE_KEY: " 1x00000000000000000000AA ",
      QUESTION_MAX_CHARS: " 500 ",
    }),
  ).toEqual({
    turnstileSiteKey: "1x00000000000000000000AA",
    questionMaxChars: 500,
  });
});

test("parseEmbedConfig fails and logs TURNSTILE_SITE_KEY when missing or blank", () => {
  for (const siteKey of [undefined, "", "   "]) {
    const { error, logged } = captureConsoleErrors(() =>
      parseEmbedConfig({ TURNSTILE_SITE_KEY: siteKey, QUESTION_MAX_CHARS: "500" }),
    );
    expect(error).toBeInstanceOf(Error);
    expect(logged.join("\n")).toContain("TURNSTILE_SITE_KEY");
  }
});

test("parseEmbedConfig fails and logs QUESTION_MAX_CHARS when missing or not a positive integer", () => {
  for (const invalid of [undefined, "", "   ", "0", "-5", "12.5", "120px", "abc", "1e2", "9007199254740993"]) {
    const { error, logged } = captureConsoleErrors(() =>
      parseEmbedConfig({
        TURNSTILE_SITE_KEY: "1x00000000000000000000AA",
        QUESTION_MAX_CHARS: invalid,
      }),
    );
    expect(error).toBeInstanceOf(Error);
    expect(logged.join("\n")).toContain("QUESTION_MAX_CHARS");
  }
});

test("formatUsage formats locale separators, non-zero cost without trailing zeros, and null tokens", () => {
  expect(
    formatUsage(
      { latency_ms: 1840, tokens_in: 2950, tokens_out: 210, cost_usd: 0, provider_slot: "free-gemini" },
      "en",
    ),
  ).toBe("1.8 s · 3,160 tokens · free");

  expect(
    formatUsage(
      { latency_ms: 1840, tokens_in: 2950, tokens_out: 210, cost_usd: 0, provider_slot: "free-gemini" },
      "pt",
    ),
  ).toBe("1,8 s · 3.160 tokens · gratuito");

  expect(
    formatUsage(
      { latency_ms: 2350, tokens_in: 1200, tokens_out: null, cost_usd: 0.00045, provider_slot: "paid-gemini" },
      "en",
    ),
  ).toBe("2.4 s · 1,200 tokens · $0.00045");

  expect(
    formatUsage(
      { latency_ms: 1840, tokens_in: 2950, tokens_out: 210, cost_usd: 0.12, provider_slot: "paid-gemini" },
      "pt",
    ),
  ).toBe("1,8 s · 3.160 tokens · US$ 0,12");

  expect(
    formatUsage(
      { latency_ms: 920, tokens_in: null, tokens_out: null, cost_usd: 0, provider_slot: null },
      "en",
    ),
  ).toBe("0.9 s · free");

  expect(
    formatUsage(
      { latency_ms: 1840, tokens_in: null, tokens_out: null, cost_usd: 0.0025, provider_slot: "paid-gemini" },
      "pt",
    ),
  ).toBe("1,8 s · US$ 0,0025");
});

test("countChars counts Unicode code points and safeHref allows only safe links", () => {
  expect(countChars("Olá 😀")).toBe(5);
  expect(safeHref("/v1/documents/1/file?t=f1.abc#page=3")).toBe(
    "/v1/documents/1/file?t=f1.abc#page=3",
  );
  expect(safeHref("https://example.com/doc.pdf")).toBe("https://example.com/doc.pdf");
  expect(safeHref("javascript:alert(1)")).toBeUndefined();
  expect(safeHref("//evil.example/file")).toBeUndefined();
  expect(resolveWidgetLocale("pt")).toBe("pt");
  expect(resolveWidgetLocale("en")).toBe("en");
  expect(resolveWidgetLocale("fr")).toBe("en");
  expect(resolveWidgetLocale(undefined)).toBe("en");
});
