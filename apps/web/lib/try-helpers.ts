import { SITE_STRINGS, type SiteLang } from "./site-strings";
import type { TryRuntimeConfig } from "./try-config";
import { formatTemplate } from "./widget-strings";

export type SandboxFileStatus = "pending" | "processing" | "ready" | "failed";

export type SandboxFile = {
  id: string;
  title: string;
  status: SandboxFileStatus;
  failure_reason: string | null;
  page_count: number | null;
  char_count: number | null;
  created_at?: string;
};

export type SandboxBudgetEntry = {
  used: number;
  max: number;
};

export type SandboxStatus = {
  key: string;
  expires_at: string;
  files: SandboxFile[];
  budget: {
    files: SandboxBudgetEntry;
    pages: SandboxBudgetEntry;
    chars?: SandboxBudgetEntry;
  };
};

export type SandboxCreateResponse = {
  key: string;
  expires_at: string;
};

const VALID_FILE_STATUSES = new Set<string>(["pending", "processing", "ready", "failed"]);

function isBudgetEntry(value: unknown): value is SandboxBudgetEntry {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.used === "number" &&
    Number.isFinite(obj.used) &&
    typeof obj.max === "number" &&
    Number.isFinite(obj.max)
  );
}

function isSandboxFile(value: unknown): value is SandboxFile {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.id === "string" &&
    typeof obj.title === "string" &&
    typeof obj.status === "string" &&
    VALID_FILE_STATUSES.has(obj.status) &&
    (obj.failure_reason === null || typeof obj.failure_reason === "string") &&
    (obj.page_count === null ||
      (typeof obj.page_count === "number" && Number.isFinite(obj.page_count))) &&
    (obj.char_count === null ||
      (typeof obj.char_count === "number" && Number.isFinite(obj.char_count)))
  );
}

export function isSandboxCreateResponse(value: unknown): value is SandboxCreateResponse {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  return (
    typeof obj.key === "string" &&
    obj.key.length > 0 &&
    typeof obj.expires_at === "string" &&
    obj.expires_at.length > 0
  );
}

export function isSandboxStatus(value: unknown): value is SandboxStatus {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const obj = value as Record<string, unknown>;
  if (
    typeof obj.key !== "string" ||
    typeof obj.expires_at !== "string" ||
    !Array.isArray(obj.files) ||
    !obj.files.every(isSandboxFile) ||
    typeof obj.budget !== "object" ||
    obj.budget === null
  ) {
    return false;
  }
  const budget = obj.budget as Record<string, unknown>;
  return isBudgetEntry(budget.files) && isBudgetEntry(budget.pages);
}

export function extractReasonCode(value: unknown): string | null {
  if (typeof value !== "object" || value === null) {
    return null;
  }
  const reason = (value as Record<string, unknown>).reason;
  return typeof reason === "string" && reason.length > 0 ? reason : null;
}

// Map API and worker reason codes to localized strings (D-038 point 3).
export function formatTryReason(
  code: string | null | undefined,
  lang: SiteLang,
  limits: TryRuntimeConfig,
): string {
  const strings = SITE_STRINGS[lang];
  switch (code) {
    case "file_too_large":
      return formatTemplate(strings["try.reason.size"], { mb: limits.maxFileMb });
    case "not_pdf":
      return strings["try.reason.type"];
    case "too_many_pages":
      return formatTemplate(strings["try.reason.pages"], { pages: limits.maxPagesPerFile });
    case "page_budget":
      return formatTemplate(strings["try.reason.page_budget"], { total: limits.maxPagesTotal });
    case "no_text":
      return strings["try.reason.no_text"];
    case "page_too_long":
      return formatTemplate(strings["try.reason.page_chars"], { chars: limits.maxCharsPerPage });
    case "text_budget":
      return strings["try.reason.text_budget"];
    case "limit_reached":
      return strings["try.reason.global"];
    case "parse_timeout":
      return strings["try.reason.timeout"];
    case "too_many_files":
      return formatTemplate(strings["try.reason.files"], { files: limits.maxFiles });
    case "busy":
      return strings["try.reason.busy"];
    default:
      return strings["try.reason.other"];
  }
}

export function hoursLeft(expiresAt: string, nowMs: number = Date.now()): number {
  const expiresMs = Date.parse(expiresAt);
  if (!Number.isFinite(expiresMs)) {
    return 0;
  }
  const diffMs = expiresMs - nowMs;
  if (diffMs <= 0) {
    return 0;
  }
  return Math.ceil(diffMs / 3_600_000);
}
