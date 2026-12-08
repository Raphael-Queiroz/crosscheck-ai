import { Suspense } from "react";

import { type ApiHealth, getApiHealth } from "@/lib/health";

const MESSAGES: Record<ApiHealth["state"], { title: string; detail: string }> = {
  ok: {
    title: "API is up",
    detail: "The API answered and reached the database.",
  },
  "database-unavailable": {
    title: "Database is down",
    detail: "The API answered, but it could not reach the database.",
  },
  unreachable: {
    title: "API is down",
    detail: "The web server could not reach the API.",
  },
};

async function ApiStatus() {
  const health = await getApiHealth();
  const message = MESSAGES[health.state];

  return (
    <section className="status" data-state={health.state} role="status">
      <h2>
        <span className="dot" aria-hidden="true" />
        {message.title}
      </h2>
      <p>{message.detail}</p>
      <p className="checked">
        Checked at <time dateTime={health.checkedAt}>{health.checkedAt}</time>
      </p>
    </section>
  );
}

function ApiStatusFallback() {
  return (
    <section className="status" data-state="checking" role="status">
      <h2>
        <span className="dot" aria-hidden="true" />
        Checking the API
      </h2>
    </section>
  );
}

export default function Home() {
  return (
    <main>
      <h1>Project Template</h1>
      <Suspense fallback={<ApiStatusFallback />}>
        <ApiStatus />
      </Suspense>
    </main>
  );
}
