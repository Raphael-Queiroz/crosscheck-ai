import { readFileSync } from "node:fs";
import path from "node:path";

import { expect, test } from "@playwright/test";

import { SITE_STRINGS } from "../lib/site-strings";
import { parseTryConfig, type TryRuntimeConfig } from "../lib/try-config";
import {
  extractReasonCode,
  formatTryReason,
  hoursLeft,
  isSandboxCreateResponse,
  isSandboxStatus,
} from "../lib/try-helpers";

const VALID_ENV: Record<string, string> = {
  SBX_MAX_FILES: "4",
  SBX_MAX_FILE_MB: "2",
  SBX_MAX_PAGES_PER_FILE: "30",
  SBX_MAX_PAGES_TOTAL: "90",
  SBX_MAX_CHARS_PER_PAGE: "5000",
  SBX_TTL_HOURS: "12",
};

const SAMPLE_LIMITS: TryRuntimeConfig = {
  maxFiles: 4,
  maxFileMb: 2,
  maxPagesPerFile: 30,
  maxPagesTotal: 90,
  maxCharsPerPage: 5000,
  ttlHours: 12,
};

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

test("parseTryConfig reads valid trimmed positive integers for all six keys", () => {
  expect(
    parseTryConfig({
      SBX_MAX_FILES: " 4 ",
      SBX_MAX_FILE_MB: " 2 ",
      SBX_MAX_PAGES_PER_FILE: "30",
      SBX_MAX_PAGES_TOTAL: "90",
      SBX_MAX_CHARS_PER_PAGE: "5000",
      SBX_TTL_HOURS: "12",
    }),
  ).toEqual(SAMPLE_LIMITS);
});

for (const key of Object.keys(VALID_ENV)) {
  test(`parseTryConfig rejects missing or invalid ${key} without leaking the value`, () => {
    for (const invalid of [
      undefined,
      "",
      "   ",
      "0",
      "-5",
      "+5",
      "12.5",
      "1e2",
      "bad-value-xyz",
      "9007199254740993",
    ]) {
      const { error, logged } = captureConsoleErrors(() =>
        parseTryConfig({ ...VALID_ENV, [key]: invalid }),
      );
      expect(error).toBeInstanceOf(Error);
      const message = (error as Error).message;
      expect(message).toContain(key);
      expect(logged.join("\n")).toContain(key);
      if (invalid && invalid.trim().length > 2) {
        expect(message).not.toContain(invalid.trim());
        expect(logged.join("\n")).not.toContain(invalid.trim());
      }
    }
  });
}

test("apps/web/.env.example and docker-compose.yml declare all six SBX keys", () => {
  const envExample = readFileSync(path.join(__dirname, "..", ".env.example"), "utf8");
  const compose = readFileSync(path.join(__dirname, "..", "..", "..", "docker-compose.yml"), "utf8");
  const webSection = compose.slice(compose.indexOf("\n  web:"));

  for (const [key, defaultVal] of [
    ["SBX_MAX_FILES", "5"],
    ["SBX_MAX_FILE_MB", "10"],
    ["SBX_MAX_PAGES_PER_FILE", "40"],
    ["SBX_MAX_PAGES_TOTAL", "100"],
    ["SBX_MAX_CHARS_PER_PAGE", "6000"],
    ["SBX_TTL_HOURS", "24"],
  ]) {
    expect(envExample).toMatch(new RegExp(`^${key}=$`, "m"));
    expect(webSection).toContain(`${key}: \${${key}:-${defaultVal}}`);
  }
});

test("formatTryReason maps every code in Portuguese and falls back safely for unknown or prototype keys", () => {
  expect(formatTryReason("file_too_large", "pt", SAMPLE_LIMITS)).toBe(
    "o arquivo tem mais de 2 MB.",
  );
  expect(formatTryReason("not_pdf", "pt", SAMPLE_LIMITS)).toBe("não é um PDF.");
  expect(formatTryReason("too_many_pages", "pt", SAMPLE_LIMITS)).toBe(
    "tem mais de 30 páginas.",
  );
  expect(formatTryReason("page_budget", "pt", SAMPLE_LIMITS)).toBe(
    "ultrapassaria seu limite de 90 páginas.",
  );
  expect(formatTryReason("no_text", "pt", SAMPLE_LIMITS)).toBe(
    "nenhum texto legível. É uma imagem escaneada?",
  );
  expect(formatTryReason("page_too_long", "pt", SAMPLE_LIMITS)).toBe(
    "uma página tem mais de 5000 caracteres de texto.",
  );
  expect(formatTryReason("text_budget", "pt", SAMPLE_LIMITS)).toBe(
    "ultrapassaria seu limite de texto.",
  );
  expect(formatTryReason("limit_reached", "pt", SAMPLE_LIMITS)).toBe(
    "a demonstração atingiu o limite de envios de hoje. Tente amanhã.",
  );
  expect(formatTryReason("parse_timeout", "pt", SAMPLE_LIMITS)).toBe(
    "demorou demais para ser lido.",
  );
  expect(formatTryReason("too_many_files", "pt", SAMPLE_LIMITS)).toBe(
    "você já tem 4 arquivos.",
  );
  expect(formatTryReason("busy", "pt", SAMPLE_LIMITS)).toBe(
    "outro arquivo está sendo lido agora. Tente de novo em instantes.",
  );

  for (const fallback of [null, undefined, "", "unknown", "constructor", "__proto__", "toString"]) {
    expect(formatTryReason(fallback, "pt", SAMPLE_LIMITS)).toBe(
      SITE_STRINGS.pt["try.reason.other"],
    );
    expect(formatTryReason(fallback, "en", SAMPLE_LIMITS)).toBe(
      SITE_STRINGS.en["try.reason.other"],
    );
  }
});

test("hoursLeft rounds up positive durations and clamps expired or invalid timestamps to 0", () => {
  const now = Date.parse("2026-12-11T12:00:00.000Z");
  expect(hoursLeft("2026-12-11T23:30:00.000Z", now)).toBe(12);
  expect(hoursLeft("2026-12-11T13:00:00.000Z", now)).toBe(1);
  expect(hoursLeft("2026-12-11T12:00:00.001Z", now)).toBe(1);
  expect(hoursLeft("2026-12-11T12:00:00.000Z", now)).toBe(0);
  expect(hoursLeft("2026-12-11T11:00:00.000Z", now)).toBe(0);
  expect(hoursLeft("not-a-date", now)).toBe(0);
});

test("extractReasonCode and payload type guards accept valid shapes and reject malformed input", () => {
  expect(extractReasonCode({ reason: "not_pdf" })).toBe("not_pdf");
  expect(extractReasonCode({ reason: "" })).toBeNull();
  expect(extractReasonCode({ reason: 123 })).toBeNull();
  expect(extractReasonCode(null)).toBeNull();
  expect(extractReasonCode("not_pdf")).toBeNull();

  expect(isSandboxCreateResponse({ key: "sbx_123", expires_at: "2026-12-12T00:00:00Z" })).toBe(
    true,
  );
  expect(isSandboxCreateResponse({ key: "", expires_at: "2026-12-12T00:00:00Z" })).toBe(false);
  expect(isSandboxCreateResponse({ key: "sbx_123" })).toBe(false);
  expect(isSandboxCreateResponse(null)).toBe(false);

  expect(
    isSandboxStatus({
      key: "sbx_123",
      expires_at: "2026-12-12T00:00:00Z",
      files: [
        {
          id: "1",
          title: "a.pdf",
          status: "ready",
          failure_reason: null,
          page_count: 3,
          char_count: 1000,
        },
      ],
      budget: {
        files: { used: 1, max: 5 },
        pages: { used: 3, max: 100 },
      },
    }),
  ).toBe(true);

  expect(
    isSandboxStatus({
      key: "sbx_123",
      expires_at: "2026-12-12T00:00:00Z",
      files: [{ id: "1", title: "a.pdf", status: "bogus", failure_reason: null, page_count: 1, char_count: 1 }],
      budget: { files: { used: 1, max: 5 }, pages: { used: 1, max: 100 } },
    }),
  ).toBe(false);

  expect(
    isSandboxStatus({
      key: "sbx_123",
      expires_at: "2026-12-12T00:00:00Z",
      files: [],
      budget: { files: { used: 0, max: 5 } },
    }),
  ).toBe(false);
});
