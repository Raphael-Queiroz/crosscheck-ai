// Origin syntax allowed in frame-ancestors (D-035 point 2): http(s)://host[:port], nothing else.
const VALID_ORIGIN = /^https?:\/\/[A-Za-z0-9.-]+(?::[0-9]{1,5})?$/;

export const FRAME_ANCESTORS_NONE = "frame-ancestors 'none'";

export function parseAllowedOriginsPayload(body: unknown): string[] | null {
  if (typeof body !== "object" || body === null || Array.isArray(body)) {
    return null;
  }
  const origins = (body as Record<string, unknown>).allowed_origins;
  if (!Array.isArray(origins) || !origins.every((entry) => typeof entry === "string")) {
    return null;
  }
  return origins;
}

export function buildFrameAncestors(origins: readonly string[]): {
  directive: string;
  dropped: number;
} {
  if (origins.includes("*")) {
    return { directive: "frame-ancestors *", dropped: 0 };
  }

  const valid: string[] = [];
  let dropped = 0;
  for (const entry of origins) {
    if (VALID_ORIGIN.test(entry)) {
      valid.push(entry);
    } else {
      dropped += 1;
    }
  }

  return {
    directive: ["frame-ancestors", "'self'", ...valid].join(" "),
    dropped,
  };
}
