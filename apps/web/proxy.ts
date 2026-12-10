import { type NextRequest, NextResponse } from "next/server";

// Forward /v1/* to API_URL at request time so the container image builds without API_URL.
export function proxy(request: NextRequest) {
  const apiUrl = process.env.API_URL;
  if (!apiUrl) {
    console.error("API_URL is not set");
    return NextResponse.json({ detail: "API_URL is not configured" }, { status: 502 });
  }

  let target: URL;
  try {
    target = new URL(`${request.nextUrl.pathname}${request.nextUrl.search}`, apiUrl);
  } catch {
    console.error("API_URL is not a valid URL");
    return NextResponse.json({ detail: "API_URL is not valid" }, { status: 502 });
  }

  return NextResponse.rewrite(target);
}

export const config = {
  matcher: "/v1/:path*",
};
