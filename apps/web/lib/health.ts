import { connection } from "next/server";

// Longer than the API takes to give up on the database (about 4 seconds), so
// a database outage is reported as such and not as an API outage.
const REQUEST_TIMEOUT_MS = 8000;

export type ApiHealth = {
  state: "ok" | "database-unavailable" | "unreachable";
  checkedAt: string;
};

type HealthBody = {
  status: "ok" | "error";
  database: "ok" | "unavailable";
};

function isHealthBody(value: unknown): value is HealthBody {
  if (typeof value !== "object" || value === null) {
    return false;
  }
  const body = value as Record<string, unknown>;
  return (
    (body.status === "ok" || body.status === "error") &&
    (body.database === "ok" || body.database === "unavailable")
  );
}

async function fetchState(): Promise<ApiHealth["state"]> {
  const apiUrl = process.env.API_URL;
  if (!apiUrl) {
    console.error("API_URL is not set");
    return "unreachable";
  }

  try {
    const response = await fetch(new URL("/health", apiUrl), {
      signal: AbortSignal.timeout(REQUEST_TIMEOUT_MS),
    });
    const body: unknown = await response.json();
    if (!isHealthBody(body)) {
      console.error("Unexpected response from the API health check");
      return "unreachable";
    }
    return body.database === "ok" ? "ok" : "database-unavailable";
  } catch (error) {
    // The details go to the server logs only, never to the page.
    console.error("API health check failed", error);
    return "unreachable";
  }
}

export async function getApiHealth(): Promise<ApiHealth> {
  // Wait for a request, so the check runs on every page load and API_URL is
  // read when the server runs, not when the image is built.
  await connection();
  const state = await fetchState();
  return { state, checkedAt: new Date().toISOString() };
}
