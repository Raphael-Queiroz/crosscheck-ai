export type TryRuntimeConfig = {
  maxFiles: number;
  maxFileMb: number;
  maxPagesPerFile: number;
  maxPagesTotal: number;
  maxCharsPerPage: number;
  ttlHours: number;
};

type TryConfigEnvKey =
  | "SBX_MAX_FILES"
  | "SBX_MAX_FILE_MB"
  | "SBX_MAX_PAGES_PER_FILE"
  | "SBX_MAX_PAGES_TOTAL"
  | "SBX_MAX_CHARS_PER_PAGE"
  | "SBX_TTL_HOURS";

function parsePositiveInt(
  env: Record<string, string | undefined>,
  key: TryConfigEnvKey,
): number {
  const raw = env[key];
  if (!raw || !raw.trim()) {
    console.error(`Missing required environment variable: ${key}`);
    throw new Error(`Missing required environment variable: ${key}`);
  }

  const trimmed = raw.trim();
  const parsed = Number(trimmed);
  if (!/^\d+$/.test(trimmed) || !Number.isSafeInteger(parsed) || parsed <= 0) {
    console.error(`Invalid environment variable ${key}: must be a positive integer`);
    throw new Error(`Invalid environment variable: ${key}`);
  }

  return parsed;
}

// No defaults in code: missing or invalid env fails the request and names only the key (D-038).
export function parseTryConfig(
  env: Record<string, string | undefined> = process.env,
): TryRuntimeConfig {
  return {
    maxFiles: parsePositiveInt(env, "SBX_MAX_FILES"),
    maxFileMb: parsePositiveInt(env, "SBX_MAX_FILE_MB"),
    maxPagesPerFile: parsePositiveInt(env, "SBX_MAX_PAGES_PER_FILE"),
    maxPagesTotal: parsePositiveInt(env, "SBX_MAX_PAGES_TOTAL"),
    maxCharsPerPage: parsePositiveInt(env, "SBX_MAX_CHARS_PER_PAGE"),
    ttlHours: parsePositiveInt(env, "SBX_TTL_HOURS"),
  };
}
