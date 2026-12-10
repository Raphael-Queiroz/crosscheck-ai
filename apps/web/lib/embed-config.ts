export type EmbedRuntimeConfig = {
  turnstileSiteKey: string;
  questionMaxChars: number;
};

// No defaults in code: missing or invalid env fails the request and logs the key name.
export function parseEmbedConfig(
  env: Record<string, string | undefined> = process.env,
): EmbedRuntimeConfig {
  const rawSiteKey = env.TURNSTILE_SITE_KEY;
  if (!rawSiteKey || !rawSiteKey.trim()) {
    console.error("Missing required environment variable: TURNSTILE_SITE_KEY");
    throw new Error("Missing required environment variable: TURNSTILE_SITE_KEY");
  }

  const rawMaxChars = env.QUESTION_MAX_CHARS;
  if (!rawMaxChars || !rawMaxChars.trim()) {
    console.error("Missing required environment variable: QUESTION_MAX_CHARS");
    throw new Error("Missing required environment variable: QUESTION_MAX_CHARS");
  }

  const trimmedMaxChars = rawMaxChars.trim();
  const parsedMaxChars = Number(trimmedMaxChars);
  if (!/^\d+$/.test(trimmedMaxChars) || !Number.isSafeInteger(parsedMaxChars) || parsedMaxChars <= 0) {
    console.error(
      "Invalid environment variable QUESTION_MAX_CHARS: must be a positive integer",
    );
    throw new Error("Invalid environment variable: QUESTION_MAX_CHARS");
  }

  return {
    turnstileSiteKey: rawSiteKey.trim(),
    questionMaxChars: parsedMaxChars,
  };
}
