import { type NextRequest, NextResponse } from "next/server";

import { apiUrl } from "./lib/api-url";
import {
  buildFrameAncestors,
  FRAME_ANCESTORS_NONE,
  parseAllowedOriginsPayload,
} from "./lib/frame-ancestors";

function embedErrorResponse(status: 404 | 502): NextResponse {
  return new NextResponse(status === 404 ? "Not Found" : "Bad Gateway", {
    status,
    headers: { "Content-Security-Policy": FRAME_ANCESTORS_NONE },
  });
}

async function handleEmbed(request: NextRequest): Promise<NextResponse> {
  const rawKey = request.nextUrl.pathname.slice("/embed/".length);
  let key: string;
  try {
    key = decodeURIComponent(rawKey);
  } catch {
    return embedErrorResponse(404);
  }
  if (!key) {
    return embedErrorResponse(404);
  }

  const apiBase = process.env.API_URL;
  if (!apiBase) {
    console.error("API_URL is not set while loading allowed origins for", key);
    return embedErrorResponse(502);
  }

  let target: URL;
  try {
    target = apiUrl(apiBase, `/v1/assistants/${encodeURIComponent(key)}/allowed-origins`);
  } catch {
    console.error("API_URL is not a valid URL while loading allowed origins for", key);
    return embedErrorResponse(502);
  }

  let apiResponse: Response;
  try {
    apiResponse = await fetch(target, {
      method: "GET",
      cache: "no-store",
    });
  } catch (error) {
    const reason = error instanceof Error ? error.message : "network error";
    console.error(`Failed to fetch allowed origins for ${key}: ${reason}`);
    return embedErrorResponse(502);
  }

  if (apiResponse.status === 404) {
    return embedErrorResponse(404);
  }

  if (apiResponse.status !== 200) {
    console.error(`Allowed-origins API returned status ${apiResponse.status} for ${key}`);
    return embedErrorResponse(502);
  }

  let body: unknown;
  try {
    body = await apiResponse.json();
  } catch {
    console.error(`Allowed-origins API returned non-JSON body for ${key}`);
    return embedErrorResponse(502);
  }

  const origins = parseAllowedOriginsPayload(body);
  if (origins === null) {
    console.error(`Allowed-origins API returned invalid payload shape for ${key}`);
    return embedErrorResponse(502);
  }

  const { directive, dropped } = buildFrameAncestors(origins);
  if (dropped > 0) {
    console.warn(`Dropped ${dropped} invalid allowed_origins entries for ${key}`);
  }

  const response = NextResponse.next();
  response.headers.set("Content-Security-Policy", directive);
  return response;
}

// Forward /v1/* to API_URL and set frame-ancestors on /embed/<key> at request time.
export async function proxy(request: NextRequest) {
  const { pathname, search } = request.nextUrl;

  if (pathname.startsWith("/embed/")) {
    return handleEmbed(request);
  }

  const apiBase = process.env.API_URL;
  if (!apiBase) {
    console.error("API_URL is not set");
    return NextResponse.json({ detail: "API_URL is not configured" }, { status: 502 });
  }

  let target: URL;
  try {
    target = apiUrl(apiBase, `${pathname}${search}`);
  } catch {
    console.error("API_URL is not a valid URL");
    return NextResponse.json({ detail: "API_URL is not valid" }, { status: 502 });
  }

  return NextResponse.rewrite(target);
}

export const config = {
  matcher: ["/v1/:path*", "/embed/:key"],
};
